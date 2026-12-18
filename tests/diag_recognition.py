"""Diagnostic : compare moteur interne et Audiveris sur violon_trois.jpg
après le flux utilisateur (rotation 180° + alignement).

Usage : python tests/diag_recognition.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
from PIL import Image

from app.audiveris import transcribe
from app.musicxml_io import read_score
from app.preprocess import deskew_and_binarize
from app.staff import detect_staves
from app.studio import MAX_WIDTH, StudioApp, process_page

SRC = os.path.join(ROOT, "violon_trois.jpg")
HOME = os.path.join(ROOT, "tests", "debug", "audiveris_console",
                    "SourceDir", "Audiveris")


def build_app_image():
    """Reconstruit l'image telle que l'app la voit après rotation+alignement."""
    img = Image.open(SRC).convert("L")
    if img.width > MAX_WIDTH:
        r = MAX_WIDTH / img.width
        img = img.resize((MAX_WIDTH, max(1, int(img.height * r))),
                         Image.LANCZOS)
    tr = getattr(Image, "Transpose", Image)
    img = img.transpose(tr.ROTATE_180)
    _ink, angle = deskew_and_binarize(np.asarray(img, dtype=np.uint8))
    print("angle alignement :", angle)
    if angle:
        img = img.rotate(angle, resample=Image.BILINEAR, expand=True,
                         fillcolor=255)
    return img


def run_audiveris(img, label):
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    img.save(tmp)
    try:
        xml = transcribe(tmp, home=HOME)
        sc = read_score(xml)
        print(f"[Audiveris {label}] {len(sc.notes)} note(s)  "
              f"MIDI {sorted({n.midi for n in sc.notes})}")
        return sc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def main():
    img = build_app_image()
    print(f"image : {img.size}")

    ink, _ = deskew_and_binarize(np.asarray(img, dtype=np.uint8))
    staves = detect_staves(ink)
    print(f"[interne] portées détectées : {len(staves)}")

    sc, _ink, _st, _heads, _kept = process_page(img, log=lambda m: None)
    print(f"[interne] {len(sc.notes)} note(s)  "
          f"MIDI {sorted({n.midi for n in sc.notes})}")

    run_audiveris(img, "raw")

    cropped = StudioApp._crop_music(None, img)
    cropped.save(os.path.join(ROOT, "tests", "debug", "diag_cropped.png"))
    print(f"[crop] image recadrée : {cropped.size}")
    run_audiveris(cropped, "crop")


if __name__ == "__main__":
    main()