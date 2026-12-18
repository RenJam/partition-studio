# -*- coding: utf-8 -*-
"""Reproduit le flux utilisateur : ouverture -> rotation 180° -> alignement
-> reconnaissance Audiveris, avec traceback complet en cas d'erreur."""
import os
import sys
import tempfile
import traceback

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import app.studio as s  # noqa: E402
from app.preprocess import deskew_and_binarize  # noqa: E402
from app.audiveris import transcribe  # noqa: E402
from app.musicxml_io import read_score  # noqa: E402

img = s.load_pages(os.path.join(os.path.dirname(HERE), "violon_trois.jpg"))[0]
tr = getattr(Image, "Transpose", Image)
img = img.transpose(tr.ROTATE_180)
gray = np.asarray(img, dtype=np.uint8)
_ink, angle = deskew_and_binarize(gray)
print("angle alignement :", angle)
if angle:
    img = img.rotate(angle, resample=Image.BILINEAR, expand=True,
                     fillcolor=255)
print("image :", img.size, img.mode)

tmp = os.path.join(tempfile.mkdtemp(prefix="repro_"), "page.png")
img.save(tmp)
try:
    home = os.path.join(os.path.dirname(HERE), "tests", "debug",
                        "audiveris_console", "SourceDir", "Audiveris")
    xml = transcribe(tmp, home=home)
    print("xml :", xml)
    sc = read_score(xml, title="t")
    print("notes :", len(sc.notes))
except Exception:
    traceback.print_exc()