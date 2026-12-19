"""Modèle de score musical + exports MIDI et MusicXML."""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape

TICKS_PER_QUARTER = 480

# nom de note (diatonique) -> classe de hauteur
_PITCH_CLASS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_STEP_FROM_PC = {v: k for k, v in _PITCH_CLASS.items()}
# ordre des lettres pour monter/descendre d'un degré diatonique
_LETTERS = ["C", "D", "E", "F", "G", "A", "B"]


@dataclass
class Note:
    midi: int
    start: float          # début en temps (saison : beats)
    duration: float       # durée en beats
    voice: int = 0
    velocity: int = 90

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class Score:
    tempo: int = 100                 # BPM
    beats_per_bar: int = 4
    beat_unit: int = 4
    title: str = "Partition extraite"
    notes: list[Note] = field(default_factory=list)
    systems: list[list[int]] = field(default_factory=list)  # indices de portées par système
    # instrument GM par voix (voix 0 = portée haute, voix 1 = portée basse…) ;
    # une voix absente de ce dictionnaire utilise le programme par défaut
    programs: dict[int, int] = field(default_factory=dict)

    def add(self, note: Note) -> None:
        self.notes.append(note)

    def sorted_notes(self) -> list[Note]:
        return sorted(self.notes, key=lambda n: (n.start, n.midi))

    def total_beats(self) -> float:
        return max((n.end for n in self.notes), default=0.0)

    # ------------------------------------------------------------------ MIDI
    def to_midi(self, path: str, program: int = 40) -> None:
        """Écrit un fichier MIDI format 0 (une piste, plusieurs canaux).

        Chaque voix du score part sur son propre canal MIDI avec son
        programme (Score.programs[voix], ou `program` par défaut) : les
        portées d'un grand staff peuvent ainsi avoir des instruments
        différents."""
        div = TICKS_PER_QUARTER
        events: list[tuple[int, int, bytes]] = []

        # tempo (borné : 0 diviserait, un tempo très élevé ferait déborder
        # le champ MIDI de 3 octets — us_per_quarter doit tenir dans 1..2^24-1)
        tempo = max(1, self.tempo)
        us_per_quarter = max(1, min(0xFFFFFF, int(round(60_000_000 / tempo))))
        events.append((0, 0, b"\xff\x51\x03" + us_per_quarter.to_bytes(3, "big")))
        # program change par voix présente (canal = voix, 0-15)
        voices = sorted({max(0, min(15, n.voice)) for n in self.notes}) or [0]
        for v in voices:
            prog = self.programs.get(v, program) & 0x7F
            events.append((0, 1, bytes([0xC0 | v, prog])))

        for n in self.notes:
            v = max(0, min(15, n.voice))
            on = int(round(n.start * div))
            off = int(round(n.end * div))
            events.append((on, 2, bytes([0x90 | v, n.midi & 0x7F,
                                         n.velocity & 0x7F])))
            events.append((off, 1, bytes([0x80 | v, n.midi & 0x7F, 0x40])))

        events.sort(key=lambda e: (e[0], e[1]))

        track = bytearray()
        last = 0
        for tick, _, data in events:
            delta = tick - last
            last = tick
            # variable-length quantity
            vlq = [delta & 0x7F]
            delta >>= 7
            while delta:
                vlq.insert(0, (delta & 0x7F) | 0x80)
                delta >>= 7
            track += bytes(vlq) + data
        track += b"\x00\xff\x2f\x00"  # end of track

        with open(path, "wb") as f:
            f.write(b"MThd" + (6).to_bytes(4, "big"))
            f.write((0).to_bytes(2, "big") + (1).to_bytes(2, "big"))
            f.write(div.to_bytes(2, "big"))
            f.write(b"MTrk" + len(track).to_bytes(4, "big"))
            f.write(track)

    # -------------------------------------------------------------- MusicXML
    def _midi_to_pitch(self, midi: int) -> tuple[str, int, int]:
        # reconstruction simple : on préfère les dièses (C#, D#...)
        pc = midi % 12
        octave = midi // 12 - 1
        if pc == 10:
            # si bémol : pas de dièse équivalent dans la table, on écrit Bb
            return "B", octave, -1
        table = {0: ("C", 0), 1: ("C", 1), 2: ("D", 0), 3: ("D", 1),
                 4: ("E", 0), 5: ("F", 0), 6: ("F", 1), 7: ("G", 0),
                 8: ("G", 1), 9: ("A", 0), 11: ("B", 0)}
        step, alter = table[pc]
        return step, octave, alter

    def _duration_type(self, beats: float) -> tuple[str, int]:
        table = [(4.0, "whole", 0), (3.0, "half", 1), (2.0, "half", 0),
                 (1.5, "quarter", 1), (1.0, "quarter", 0),
                 (0.75, "eighth", 1), (0.5, "eighth", 0),
                 (0.375, "16th", 1), (0.25, "16th", 0)]
        for beats_, name, dots in table:
            if abs(beats - beats_) < 1e-6:
                return name, dots
        return "quarter", 0

    def to_musicxml(self, path: str) -> None:
        divisions = self.beat_unit  # 1 battement = divisions unités
        notes = self.sorted_notes()
        total = self.total_beats()
        n_bars = max(1, int(total // self.beats_per_bar) + (1 if total % self.beats_per_bar else 0))
        # une voix MusicXML par « voix » du score (portées d'un grand staff) :
        # chaque voix est écrite séquentiellement dans la mesure, puis un
        # <backup> ramène au début de la mesure pour la voix suivante — ainsi
        # les deux portées se superposent au lieu de s'écraser.
        voices = sorted({n.voice for n in notes}) or [0]

        xml: list[str] = []
        xml.append('<?xml version="1.0" encoding="UTF-8"?>')
        xml.append('<score-partwise version="3.1">')
        # titre échappé : un titre contenant <, > ou & ne doit pas pouvoir
        # casser (ou injecter du markup dans) le MusicXML généré
        xml.append(f"  <work><work-title>{escape(self.title)}</work-title></work>")
        xml.append('  <part-list><score-part id="P1"><part-name>Partition</part-name>'
                   '</score-part></part-list>')
        xml.append('  <part id="P1">')

        def emit(n: Note, dur: float, chord: bool, voice: int) -> None:
            """Écrit une note ; chord=True ajoute <chord/> (note simultanée
            avec la précédente, sans avancer le temps)."""
            step, octave, alter = self._midi_to_pitch(n.midi)
            type_name, dots = self._duration_type(dur)
            xml.append("      <note>")
            if chord:
                xml.append("        <chord/>")
            xml.append("        <voice>%d</voice>" % (voice + 1))
            xml.append("        <pitch>")
            xml.append(f"          <step>{step}</step>")
            if alter:
                xml.append(f"          <alter>{alter}</alter>")
            xml.append(f"          <octave>{octave}</octave>")
            xml.append("        </pitch>")
            xml.append(f"        <duration>{int(round(dur * divisions))}</duration>")
            xml.append(f"        <type>{type_name}</type>")
            xml.extend("        <dot/>" for _ in range(dots))
            xml.append("      </note>")

        def emit_rest(dur: float, voice: int) -> None:
            xml.append("      <note>")
            xml.append("        <voice>%d</voice>" % (voice + 1))
            xml.append("        <rest/>")
            xml.append(f"        <duration>{int(round(dur * divisions))}</duration>")
            type_name, dots = self._duration_type(dur)
            xml.append(f"        <type>{type_name}</type>")
            xml.extend("        <dot/>" for _ in range(dots))
            xml.append("      </note>")

        bar_divs = int(round(self.beats_per_bar * divisions))
        for bar in range(1, n_bars + 1):
            xml.append(f'    <measure number="{bar}">')
            if bar == 1:
                xml.append("      <attributes>")
                xml.append(f"        <divisions>{divisions}</divisions>")
                xml.append(f"        <time><beats>{self.beats_per_bar}</beats>"
                           f"<beat-type>{self.beat_unit}</beat-type></time>")
                xml.append('        <clef><sign>G</sign><line>2</line></clef>')
                xml.append("      </attributes>")
            bar_start = (bar - 1) * self.beats_per_bar
            bar_end = bar * self.beats_per_bar
            for vi, voice in enumerate(voices):
                if vi:
                    xml.append(f"      <backup><duration>{bar_divs}</duration>"
                               f"</backup>")
                vn = [n for n in notes if n.voice == voice]
                pos = bar_start
                idx = 0
                # ignorer les notes déjà écrites aux mesures précédentes
                while idx < len(vn) and vn[idx].start < bar_start - 1e-9:
                    idx += 1
                while pos < bar_end - 1e-9:
                    # ignorer les notes déjà passées (durées incohérentes
                    # venant d'un OMR externe : notes qui se chevauchent)
                    while idx < len(vn) and vn[idx].start < pos - 1e-6:
                        idx += 1
                    if idx < len(vn) and abs(vn[idx].start - pos) < 1e-6:
                        n = vn[idx]
                        idx += 1
                        dur = min(n.duration, bar_end - pos)
                        if dur <= 1e-9:
                            # durée nulle : note ignorée plutôt que boucle
                            # infinie
                            continue
                        emit(n, dur, chord=False, voice=voice)
                        # notes simultanées dans la même voix (accords)
                        while (idx < len(vn)
                               and abs(vn[idx].start - n.start) < 1e-6):
                            n2 = vn[idx]
                            idx += 1
                            emit(n2, min(n2.duration, bar_end - pos),
                                 chord=True, voice=voice)
                        # voix monophonique : la note suivante commence
                        # toujours après la fin de celle-ci ; le silence
                        # éventuel jusqu'à elle est écrit par la branche else
                        pos = n.start + dur
                    else:
                        # silence jusqu'à la note suivante ou fin de mesure
                        nxt = vn[idx].start if idx < len(vn) else bar_end
                        nxt = min(max(nxt, pos), bar_end)
                        if nxt <= pos + 1e-9:
                            # garde anti-boucle-infinie : on remplit la
                            # mesure restante d'un seul repos
                            nxt = bar_end
                        rest = nxt - pos
                        emit_rest(rest, voice)
                        pos = nxt
            xml.append("    </measure>")
        xml.append("  </part>")
        xml.append("</score-partwise>")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(xml))