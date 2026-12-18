"""Expérience : Audiveris sur une version binarisée + réduite du scan."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
from PIL import Image

from app.audiveris import transcribe
from app.musicxml_io import read_score
from app.preprocess import local_binarize
from app.studio import MAX_WIDTH
from tests.diag_recognition import build_app_image, HOME


def main():
    img = build_app_image()
    gray = np.asarray(img, dtype=np.uint8)
    ink = local_binarize(gray, min_bg=95)
    bw = Image.fromarray(np.where(ink, 0, 255).astype(np.uint8), "L")
    r = 1200 / bw.width
    bw = bw.resize((1200, max(1, int(bw.height * r))), Image.LANCZOS)
    bw.save(os.path.join(ROOT, "tests", "debug", "diag_bw.png"))

    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    bw.save(tmp)
    try:
        xml = transcribe(tmp, home=HOME)
        sc = read_score(xml)
        print(f"[Audiveris binarise+1200] {len(sc.notes)} note(s)  "
              f"MIDI {sorted({n.midi for n in sc.notes})}")
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


if __name__ == "__main__":
    main()