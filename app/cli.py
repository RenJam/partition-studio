"""Point d'entrée en ligne de commande.

Usage :
    python -m app.cli partition.jpg -o sortie [--clef treble|bass] [--bpm 100]
    python -m app.cli --demo -o demo
"""
from __future__ import annotations

import argparse
import sys

from PIL import Image, ImageDraw

from .omr import recognize
from .preprocess import deskew_and_binarize, load_gray
from .score import Note, Score
from .staff import detect_staves
from .synth import render_wav
from .musicxml_io import read_score as read_musicxml


def draw_debug(ink: np.ndarray, staves, heads, out_path: str) -> None:
    """Dessine les détections sur l'image redressée (base blanche/encre)."""
    import numpy as np
    base = np.where(ink, 40, 255).astype(np.uint8)
    img = Image.fromarray(base).convert("RGB")
    d = ImageDraw.Draw(img)
    for s in staves:
        d.rectangle([s.x_start, s.y_top, s.x_end, s.y_bottom],
                    outline=(0, 120, 255), width=2)
    for hd in heads:
        x, y = hd["x"], hd["y"]
        d.ellipse([x - 10, y - 7, x + 10, y + 7], outline=(255, 0, 0), width=2)
    img.save(out_path)


def demo_score() -> Score:
    """Petite démo sans image : 'Au clair de la lune' (domaine public)."""
    # (midi, durée en beats) — Do5=72
    melody = [
        (67, 1), (67, 1), (67, 1),      # Au clair
        (60, 1), (64, 1), (67, 2),      # de la
        (65, 1), (65, 1), (65, 1),      # luine,
        (64, 1), (62, 1), (60, 2),      # n'ai per
        (67, 1), (67, 1), (67, 1),      # son que
        (60, 1), (64, 1), (67, 2),      # faire
        (65, 1), (64, 1), (62, 1), (60, 4),  # pour...
    ]
    score = Score(title="Démo — Au clair de la lune", tempo=110)
    t = 0.0
    for midi, dur in melody:
        score.add(Note(midi=midi, start=t, duration=dur))
        t += dur
    return score


def run(image_path: str, out_prefix: str, clef: str, bpm: int,
        no_audio: bool = False, staves_range: str | None = None) -> Score:
    print(f"[1/4] Chargement, redressement et binarisation : {image_path}")
    gray = load_gray(image_path)
    ink, angle = deskew_and_binarize(gray)
    if angle:
        print(f"      redressement automatique : {angle}°")

    print("[2/4] Détection des portées…")
    staves = detect_staves(ink)
    print(f"      {len(staves)} portée(s) détectée(s)")
    if staves_range:
        try:
            a, b = (int(v) for v in staves_range.split("-"))
            staves = staves[a - 1:b]
            print(f"      sélection : portées {a} à {b} "
                  f"({len(staves)} retenue(s))")
        except ValueError:
            print(f"      option --staves invalide : {staves_range!r} "
                  "(attendu 'debut-fin', ex. 3-8)")
    if not staves:
        print("      Aucune portée détectée — image illisible ou trop bruitée.")
        return Score()

    print(f"[3/4] Reconnaissance des notes (clé {clef})…")
    heads: list = []
    score = recognize(ink, staves, clef, debug=heads)
    score.tempo = bpm
    print(f"      {len(score.notes)} notes reconnues")

    print("[4/4] Export…")
    score.to_midi(out_prefix + ".mid")
    score.to_musicxml(out_prefix + ".musicxml")
    if not no_audio and score.notes:
        dur = render_wav(score, out_prefix + ".wav")
        print(f"      audio : {out_prefix}.wav ({dur:.1f} s)")
    try:
        draw_debug(ink, staves, heads, out_prefix + "_debug.png")
        print(f"      aperçu : {out_prefix}_debug.png")
    except Exception as e:  # noqa: BLE001
        print(f"      (aperçu impossible : {e})")
    return score


def run_audiveris(image_path: str, out_prefix: str, bpm: int,
                  audiveris_home: str | None = None,
                  no_audio: bool = False) -> Score:
    """Moteur Audiveris : image -> MusicXML -> Score -> MIDI/WAV."""
    from .audiveris import transcribe_all

    print(f"[1/3] Reconnaissance Audiveris : {image_path}")
    xmls = transcribe_all(image_path, home=audiveris_home)
    print(f"      MusicXML : {len(xmls)} fichier(s) produits")

    print("[2/3] Lecture du MusicXML…")
    # Audiveris peut découper la page en plusieurs scores : on les fusionne.
    score = Score(title="Partition (Audiveris)", tempo=bpm)
    offset = 0.0
    for xml_path in xmls:
        sc = read_musicxml(xml_path, title="Partition (Audiveris)", tempo=bpm)
        for n in sc.notes:
            score.add(Note(midi=n.midi, start=n.start + offset,
                           duration=n.duration, voice=n.voice,
                           velocity=n.velocity))
        offset += sc.total_beats()
    score.tempo = bpm
    print(f"      {len(score.notes)} notes reconnues")

    print("[3/3] Export…")
    score.to_midi(out_prefix + ".mid")
    score.to_musicxml(out_prefix + ".musicxml")
    if not no_audio and score.notes:
        dur = render_wav(score, out_prefix + ".wav")
        print(f"      audio : {out_prefix}.wav ({dur:.1f} s)")
    return score


def main(argv: list[str] | None = None) -> int:
    # console Windows souvent en cp1252 : sans cela, un caractère hors table
    # (ex. « → » de la description) faisait planter --help en UnicodeEncodeError
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass
    p = argparse.ArgumentParser(description="Partition (image) → notes → audio")
    p.add_argument("image", nargs="?", help="photo ou scan de partition")
    p.add_argument("-o", "--output", default="sortie", help="préfixe des fichiers")
    p.add_argument("--clef", choices=["treble", "bass"], default="treble")
    p.add_argument("--bpm", type=int, default=100)
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--staves", default=None,
                   help="sélection de portées, ex. 3-8 (1 = première détectée)")
    p.add_argument("--demo", action="store_true", help="démo sans image")
    p.add_argument("--engine", choices=["custom", "audiveris"], default="custom",
                   help="moteur OMR : custom (interne) ou audiveris (externe)")
    p.add_argument("--audiveris-home", default=None,
                   help="dossier Audiveris (runtime/ + app/) pour --engine audiveris")
    args = p.parse_args(argv)

    if args.demo:
        score = demo_score()
        score.to_midi(args.output + ".mid")
        score.to_musicxml(args.output + ".musicxml")
        dur = render_wav(score, args.output + ".wav")
        print(f"Démo générée : {args.output}.wav ({dur:.1f} s), "
              f"{args.output}.mid, {args.output}.musicxml")
        return 0

    if not args.image:
        p.error("indiquez une image (ou --demo)")
    # tempo borné : 0 diviserait, un tempo démesuré ferait déborder le champ
    # tempo du MIDI (les exports se protègent déjà, on évite l'effet bizarre)
    args.bpm = max(1, min(1000, args.bpm))
    try:
        if args.engine == "audiveris":
            run_audiveris(args.image, args.output, args.bpm,
                          args.audiveris_home, args.no_audio)
            return 0
        run(args.image, args.output, args.clef, args.bpm, args.no_audio,
            args.staves)
    except RuntimeError as e:  # RuntimeError couvre aussi AudiverisError
        print(f"Erreur : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())