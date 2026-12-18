"""Génère l'audio de référence de « À la claire fontaine » depuis la
transcription manuelle base_connaissance/melodie_reference.md (portée Voix,
partition Descarries, fa majeur). Sert de morceau témoin pour comparer la
sortie du moteur OMR sur un scan.

Usage : python tests/gen_reference_audio.py
Sorties : base_connaissance/ref_claire_fontaine.wav / .mid / .musicxml
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.score import Note, Score  # noqa: E402
from app.synth import render_wav  # noqa: E402

# fa majeur : B désigné dans la transcription = si bémol (70)
MIDI = {"F4": 65, "G4": 67, "A4": 69, "B4": 70, "C5": 72, "D5": 74, "E5": 76}

# (hauteur, durée en temps) — transcription page 2 (m5-m10) + couplet p3-4
MELODIE = [
    # m5 anacrusis « À la clai- »
    ("F4", 1.0), ("F4", 0.5), ("A4", 0.5),
    # m6 « -re-fon-tai-ne »
    ("A4", 0.5), ("G4", 0.5), ("A4", 0.5), ("G4", 0.5),
    # m7 « M'en al- »
    ("F4", 1.0), ("F4", 0.5), ("A4", 0.5),
    # m8 « -lant pro- »
    ("A4", 0.5), ("G4", 0.5), ("A4", 1.0),
    # m9 « -me-ner, j'ai trou- »
    ("F4", 1.0), ("F4", 0.5), ("A4", 0.5),
    # m10 « -vé l'eau si bel-le »
    ("A4", 0.5), ("G4", 0.5), ("A4", 0.5), ("G4", 0.5),
    # couplet (p3)
    ("F4", 1.0), ("F4", 0.5), ("A4", 0.5),
    ("B4", 0.5), ("G4", 0.5), ("A4", 1.0),
    ("A4", 1.0), ("B4", 0.5), ("G4", 0.5),
    ("G4", 0.5), ("B4", 0.5), ("B4", 0.5), ("A4", 0.5),
    ("C5", 1.0), ("B4", 0.5), ("B4", 0.5),
    ("G4", 0.5), ("A4", 0.5), ("G4", 1.0),
    ("F4", 1.0), ("F4", 0.5), ("B4", 0.5),
    ("A4", 0.5), ("A4", 0.5), ("F4", 0.5), ("B4", 0.5), ("G4", 0.5),
    ("A4", 1.0), ("B4", 0.5), ("G4", 0.5), ("F4", 0.5),
    ("A4", 0.5), ("G4", 0.5), ("F4", 1.0),
]


def build_score() -> Score:
    score = Score(tempo=100, beats_per_bar=2, title="À la claire fontaine (référence)")
    t = 0.0
    for name, dur in MELODIE:
        score.add(Note(midi=MIDI[name], start=t, duration=dur))
        t += dur
    return score


def main() -> None:
    score = build_score()
    out_dir = os.path.join(ROOT, "base_connaissance")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "ref_claire_fontaine")
    dur = render_wav(score, out + ".wav")
    score.to_midi(out + ".mid")
    score.to_musicxml(out + ".musicxml")
    print(f"référence : {len(score.notes)} notes, {score.total_beats():.1f} temps, "
          f"wav {dur:.1f} s -> {out}.wav/.mid/.musicxml")


if __name__ == "__main__":
    main()