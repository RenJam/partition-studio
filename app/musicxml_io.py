"""Lecteur MusicXML (partwise) -> Score du pipeline.

Conçu pour consommer la sortie d'Audiveris (ou tout MusicXML partwise simple)
et la rejouer via app.synth.render_wav / app.score.to_midi.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .score import Note, Score

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _pitch_to_midi(step: str, alter: int, octave: int) -> int:
    return (octave + 1) * 12 + _PC[step.upper()] + alter


def read_score(path: str, title: str = "MusicXML", tempo: int = 100,
               parts: list[str] | None = None) -> Score:
    """Lit un MusicXML partwise et construit un Score (toutes parties confondues).

    `parts` : liste d'ids de parties à conserver (ex. ["P1"]) ; None = toutes.
    """
    root = ET.parse(path).getroot()
    score = Score(title=title, tempo=tempo)

    # chaque partie MusicXML devient une voix du score : les portées d'un
    # grand staff (P1 = voix 0, P2 = voix 1…) restent distinctes pour
    # les exports MIDI (canaux/instruments) et MusicXML (backup).
    kept_parts = [p for p in root.findall("part")
                  if not parts or p.get("id") in parts]
    for pidx, part in enumerate(kept_parts):
        divisions = 1
        pos = 0.0          # position courante en beats
        last_start: float | None = None
        for measure in part.findall("measure"):
            for att in measure.findall("attributes"):
                d = att.findtext("divisions")
                if d:
                    try:
                        v = int(d)
                    except ValueError:
                        v = 0
                    # Audiveris peut écrire <divisions>0</divisions> : on
                    # retombe alors sur 1 plutôt que de planter (division par
                    # zéro observée sur les scans retournés/alignés).
                    if v > 0:
                        divisions = v
                t = att.find("time")
                if t is not None:
                    b = t.findtext("beats")
                    bu = t.findtext("beat-type")
                    if b:
                        score.beats_per_bar = int(b)
                    if bu:
                        score.beat_unit = int(bu)
            # On parcourt les enfants dans l'ordre du document : <note>,
            # <backup> et <forward> sont tous des enfants directs de
            # <measure>. Ignorer <backup> (le cas avant ce correctif)
            # plaçait la voix/portée suivante APRÈS la précédente au lieu
            # de la rejouer en même temps (« les 2 portées ne sont pas
            # synchronisées ») : Audiveris écrit <backup><duration>N</duration>
            # pour revenir au début de la mesure sur la voix suivante.
            for child in measure:
                if child.tag == "backup":
                    pos -= (int(child.findtext("duration") or 0)) / divisions
                    continue
                if child.tag == "forward":
                    pos += (int(child.findtext("duration") or 0)) / divisions
                    continue
                if child.tag != "note":
                    continue
                dur_beats = (int(child.findtext("duration") or 0)) / divisions
                is_chord = child.find("chord") is not None
                if is_chord and last_start is not None:
                    start = last_start
                else:
                    start = pos
                if child.find("rest") is None:
                    p = child.find("pitch")
                    if p is not None:
                        midi = _pitch_to_midi(
                            p.findtext("step") or "C",
                            int(p.findtext("alter") or 0),
                            int(p.findtext("octave") or 4),
                        )
                        score.add(Note(midi=midi, start=start,
                                       duration=dur_beats, voice=pidx))
                if not is_chord:
                    last_start = start
                    pos = start + dur_beats
    return score