"""Analyse comparative : journal Audiveris sur le scan photo violon_trois.

Reconstruit l'image du flux utilisateur (180° + alignement), lance Audiveris
avec un dossier de sortie persistant pour récupérer son journal, puis affiche
les lignes clés (segmentation, portées, mesures, notes).

Usage : python tests/diag_audiveris_log.py
"""
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.audiveris import transcribe
from app.musicxml_io import read_score
from tests.diag_recognition import build_app_image

OUT = os.path.join(ROOT, "tests", "debug", "audiveris_violon_out")


def main():
    img = build_app_image()
    png = os.path.join(ROOT, "tests", "debug", "violon_page.png")
    img.save(png)
    print(f"image : {img.size} mode={img.mode}")

    os.makedirs(OUT, exist_ok=True)
    xml = transcribe(png, outdir=OUT, home=os.path.join(
        ROOT, "tests", "debug", "audiveris_console", "SourceDir", "Audiveris"))
    sc = read_score(xml)
    print(f"[violon] {len(sc.notes)} note(s)")

    logs = sorted(glob.glob(os.path.join(OUT, "*.log")))
    if not logs:
        print("pas de journal produit")
        return
    with open(logs[-1], encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    keys = ("WARN", "ERROR", "system", "Staff", "staff", "measure",
            "Head", "head", "Part", "part", "Segment", "segment",
            "page", "Page", "crop", "Crop", "tilt", "Tilt", "skew",
            "Deskew", "deskew", "resolution", "Resolution", "dpi", "DPI")
    print(f"--- journal ({len(lines)} lignes), lignes clés :")
    for ln in lines:
        if any(k in ln for k in keys):
            print(ln)


if __name__ == "__main__":
    main()