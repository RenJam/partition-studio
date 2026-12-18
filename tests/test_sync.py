# -*- coding: utf-8 -*-
"""Tests de synchronisation inter-portées.

Trois régressions couvertes :
1. musicxml_io.read_score doit tenir compte de <backup> (Audiveris écrit
   <backup> pour rejouer la voix/portée suivante au même instant) ; sinon
   la 2e portée est jouée APRÈS la 1re (« les 2 portées ne sont pas
   synchronisées »).
2. score.to_musicxml doit écrire les notes simultanées avec <chord/> au
   lieu de silences fantômes.
3. omr.recognize doit aligner les portées d'un même système par abscisse
   commune (x proportionnel au temps), même quand une portée contient des
   silences.

Usage : python tests/test_sync.py
"""
import os
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.musicxml_io import read_score  # noqa: E402
from app.score import Score, Note  # noqa: E402
from app.staff import Staff  # noqa: E402
from app.omr import recognize  # noqa: E402

SP = 24
FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  OK  {msg}")
    else:
        print(f"  ÉCHEC {msg}")
        FAILURES.append(msg)


# ------------------------------------------------------------------ test 1
def test_read_score_backup() -> None:
    print("Test 1 : read_score avec <backup> (voix simultanées)")
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>P</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions>
        <time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch>
        <duration>2</duration><voice>1</voice></note>
      <note><pitch><step>E</step><octave>5</octave></pitch>
        <duration>2</duration><voice>1</voice></note>
      <backup><duration>4</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch>
        <duration>4</duration><voice>2</voice></note>
    </measure>
  </part>
</score-partwise>
"""
    fd, path = tempfile.mkstemp(suffix=".musicxml")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    try:
        sc = read_score(path)
    finally:
        os.unlink(path)
    starts = sorted((n.start, n.midi) for n in sc.notes)
    check(len(sc.notes) == 3, f"3 notes lues (obtenu {len(sc.notes)})")
    # C3 (voix 2) doit débuter avec C5 (voix 1), pas après E5.
    check(any(abs(s - 0.0) < 1e-9 and m == 48 for s, m in starts),
          "C3 au même début que C5 (backup respecté)")
    check(any(abs(s - 2.0) < 1e-9 and m == 76 for s, m in starts),
          "E5 au temps 2")


# ------------------------------------------------------------------ test 2
def test_to_musicxml_chords() -> None:
    print("Test 2 : to_musicxml écrit les accords avec <chord/>")
    sc = Score(title="accords")
    sc.add(Note(midi=60, start=0.0, duration=2.0))
    sc.add(Note(midi=64, start=0.0, duration=2.0))
    sc.add(Note(midi=67, start=2.0, duration=2.0))
    fd, path = tempfile.mkstemp(suffix=".musicxml")
    os.close(fd)
    sc.to_musicxml(path)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    os.unlink(path)
    check("<chord/>" in text, "élément <chord/> présent")
    check("<rest/>" not in text, "aucun silence fantôme")
    # aller-retour : les temps de départ doivent être préservés
    fd, path2 = tempfile.mkstemp(suffix=".musicxml")
    os.close(fd)
    with open(path2, "w", encoding="utf-8") as f:
        f.write(text)
    back = read_score(path2)
    os.unlink(path2)
    starts = sorted((round(n.start, 3), n.midi) for n in back.notes)
    check(starts == [(0.0, 60), (0.0, 64), (2.0, 67)],
          f"temps préservés à l'aller-retour (obtenu {starts})")


# ------------------------------------------------------------------ test 3
def _draw(img_draw, x, y):
    """Noire : tête pleine + queue (noire = quart de note)."""
    img_draw.ellipse([(x - 15, y - 11), (x + 15, y + 11)], fill=0)
    img_draw.line([(x + 13, y), (x + 13, y - 3.5 * SP)], fill=0, width=3)


def test_recognize_two_staves_sync() -> None:
    print("Test 3 : recognize aligne 2 portées par abscisse (silences)")
    W, H = 1400, 420
    lines1 = [100, 124, 148, 172, 196]
    lines2 = [260, 284, 308, 332, 356]
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    for ly in lines1 + lines2:
        d.line([(50, ly), (1350, ly)], fill=0, width=2)
    # portée 1 : 10 noires espacées de 95 px
    xs1 = [300 + 95 * k for k in range(10)]
    for x in xs1:
        _draw(d, x, 148)
    # portée 2 : noires aux x 300, 680, 775 (silences entre)
    xs2 = [300, 680, 775]
    for x in xs2:
        _draw(d, x, 308)
    ink = np.asarray(img) < 128
    staves = [Staff(lines_y=lines1, x_start=50, x_end=1350),
              Staff(lines_y=lines2, x_start=50, x_end=1350)]
    score = recognize(ink, staves)
    check(len(score.systems) == 1,
          f"2 portées en 1 système (obtenu {score.systems})")
    v0 = sorted((n.start for n in score.notes if n.voice == 0))
    v1 = sorted((n.start for n in score.notes if n.voice == 1))
    check(len(v0) == 10 and len(v1) == 3,
          f"10 + 3 notes (obtenu {len(v0)} + {len(v1)})")
    if len(v0) == 10 and len(v1) == 3:
        # chaque note de la portée 2 doit coïncider avec une note de la
        # portée 1 placée au même x (alignement exact par construction).
        for s in v1:
            check(any(abs(s - t) < 0.15 for t in v0),
                  f"note portée 2 à {s:.2f} alignée sur la portée 1")
        # l'intervalle entre les 2 premières notes de la portée 2 couvre
        # 4 cases de la portée 1 (silence de 3 temps) : l'ancien cumul de
        # durées donnait 1 case → désynchronisation.
        gaps1 = [b - a for a, b in zip(v0, v0[1:])]
        gaps2 = [b - a for a, b in zip(v1, v1[1:])]
        check(abs(gaps2[0] - 4 * gaps1[0]) < 0.4,
              f"1er intervalle portée 2 = 4x portée 1 ({gaps2[0]:.2f} vs "
              f"{4 * gaps1[0]:.2f})")


def main() -> None:
    test_read_score_backup()
    test_to_musicxml_chords()
    test_recognize_two_staves_sync()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} échec(s)")
        sys.exit(1)
    print("Tous les tests de synchronisation passent.")


if __name__ == "__main__":
    main()