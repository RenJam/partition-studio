"""Vérification de bout en bout du flux utilisateur avec le moteur Audiveris
sur violon_trois.jpg (rotation 180° + alignement) : au besoin, le repli
automatique sur le moteur interne doit produire une reconnaissance correcte.

Usage : python tests/diag_e2e_audiveris.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy as np
from PIL import Image

import app.studio as s
from app.preprocess import deskew_and_binarize
from test_crop_flow import recognition_done, run_until

SRC = os.path.join(ROOT, "violon_trois.jpg")


def main():
    img = s.load_pages(SRC)[0]
    tr = getattr(Image, "Transpose", Image)
    img = img.transpose(tr.ROTATE_180)
    _ink, angle = deskew_and_binarize(np.asarray(img, dtype=np.uint8))
    print("angle alignement :", angle)
    if angle:
        img = img.rotate(angle, resample=Image.BILINEAR, expand=True,
                         fillcolor=255)

    app = s.StudioApp()
    app.engine.set("Audiveris")
    app.all_pages.set(False)
    app.images = [img]
    app.source_path = SRC
    app.page_idx = 0

    state = run_until(app, lambda a: a._run(), recognition_done, timeout=900)
    if state.get("timed_out"):
        print("ÉCHEC : reconnaissance jamais terminée")
    else:
        notes = state.get("notes", [])
        log = state.get("log", "")
        print(f"statut : {state.get('status')}")
        print(f"notes : {len(notes)}  MIDI {sorted({m for m, _ in notes})}")
        print(f"repli automatique dans le journal : {'repli' in log}")
    app.destroy()


if __name__ == "__main__":
    main()