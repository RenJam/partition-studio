# -*- coding: utf-8 -*-
"""Diagnostic : marges de score de deskew_and_binarize sur divers types
d'images (propre, 180°, penché, photo réelle) pour calibrer le seuil de
raffinement."""
import os
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import scale_bench as sb  # noqa: E402
from app.preprocess import local_binarize, remove_frame  # noqa: E402
from app.staff import line_row_score  # noqa: E402


def build_two_staves(path):
    img = Image.new("L", (1700, 700), 255)
    d = ImageDraw.Draw(img)
    for base_y, steps in ((100, (0, 2, 4)), (400, (5, 6, 7))):
        sb.LINES_Y = [base_y + i * sb.SP for i in range(5)]
        sb.Y_BOTTOM = sb.LINES_Y[-1]
        sb.draw_staff(d)
        sb.draw_clef(d)
        sb.draw_key_signature(d, 0, 0)
        x = 220.0
        for st in steps:
            sb.draw_note(d, x, st, 1.0, 0)
            x += 95
    img.save(path)
    return img


from PIL import ImageDraw  # noqa: E402


def score_at(img, angle):
    rot = img.rotate(angle, resample=Image.BILINEAR, expand=False,
                     fillcolor=255)
    g = np.asarray(rot, dtype=np.uint8)
    ink = local_binarize(g, min_bg=95)
    ink = remove_frame(ink)
    s = line_row_score(ink)
    h = s.shape[0]
    return float(s[int(0.02 * h):int(0.95 * h)].sum())


def report(label, img):
    coarse = {a: score_at(img, a) for a in (-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5)}
    base = max(coarse, key=coarse.get)
    base_sc = coarse[base]
    refine = {round(base + i * 0.25, 2): score_at(img, round(base + i * 0.25, 2))
              for i in range(-4, 5)}
    best = max(refine, key=refine.get)
    best_sc = refine[best]
    margin = (best_sc - base_sc) / base_sc * 100
    print(f"{label}: coarse {base:+.2f} ({base_sc:.0f}) -> refine {best:+.2f} "
          f"({best_sc:.0f})  marge {margin:+.2f}%")
    top = sorted(refine.items(), key=lambda kv: -kv[1])[:3]
    print("   top refine:", [(a, round(s)) for a, s in top])


def main():
    tmp = tempfile.mkdtemp(prefix="deskewdiag_")
    clean = os.path.join(tmp, "clean.png")
    build_two_staves(clean)
    img = Image.open(clean).convert("L")
    report("propre  ", img)
    report("180°    ", img.transpose(Image.ROTATE_180))
    report("penché2 ", img.rotate(2, resample=Image.BILINEAR, expand=True,
                                  fillcolor=255))
    real = os.path.join(os.path.dirname(HERE), "violon_trois.jpg")
    if os.path.isfile(real):
        report("réel    ", Image.open(real).convert("L"))


if __name__ == "__main__":
    main()