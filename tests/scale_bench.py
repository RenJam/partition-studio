# -*- coding: utf-8 -*-
"""Banc d'essai « portées de gamme » : génère des portées synthétiques
nettes (clé, armature, altérations, rythmes) avec vérité terrain, lance
le moteur OMR complet et compare notes/rythmes. Écrit aussi le WAV de
référence et le WAV reconnu pour écoute comparative.

Usage : python tests/scale_bench.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.omr import recognize, _KS_SHARP_POS, _KS_FLAT_POS  # noqa: E402
from app.staff import detect_staves  # noqa: E402
from app.score import Score, Note  # noqa: E402
from app.synth import render_wav  # noqa: E402

SP = 24                      # écart entre lignes de portée
LINES_Y = [100, 124, 148, 172, 196]
Y_BOTTOM = LINES_Y[-1]
W, H = 1700, 320
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scale_out")


def step_y(step: float) -> float:
    """Ordonnée d'un degré diatonique au-dessus de la ligne du bas."""
    return Y_BOTTOM - step * (SP / 2)


def draw_staff(draw: ImageDraw.ImageDraw) -> None:
    for ly in LINES_Y:
        draw.line([(40, ly), (W - 40, ly)], fill=0, width=2)


def draw_clef(draw: ImageDraw.ImageDraw) -> None:
    # glyphe de clé stylisé : trait vertical haut (>= 6 espaces) et mince
    draw.line([(70, LINES_Y[0] - 2 * SP), (70, Y_BOTTOM + SP)], fill=0, width=4)


def draw_sharp(draw: ImageDraw.ImageDraw, x: float, y: float,
               h: float = 2.9 * SP) -> None:
    draw.line([(x - 4, y - h / 2), (x - 4, y + h / 2)], fill=0, width=3)
    draw.line([(x + 4, y - h / 2), (x + 4, y + h / 2)], fill=0, width=3)
    draw.line([(x - 8, y - h / 6), (x + 8, y - h / 6 - 3)], fill=0, width=3)
    draw.line([(x - 8, y + h / 6), (x + 8, y + h / 6 - 3)], fill=0, width=3)


def draw_flat(draw: ImageDraw.ImageDraw, x: float, y: float,
              h: float = 2.9 * SP) -> None:
    # Gravure réelle : la boule est CENTRÉE sur y (la note à altérer) et la
    # hampe monte ~2 espaces au-dessus. Le centroïde d'encre tombe alors
    # ~0,5-0,6 espace AU-DESSUS de y (étape ~5 pour un Si b), comme sur les
    # vrais scans — un bémol dessiné « barre centrée + boule en bas » aurait
    # un centroïde sous la note et ne serait pas reconnu comme armure.
    bowl = 14
    draw.ellipse([(x - 2, y - bowl // 2), (x + 12, y + bowl // 2)], fill=0)
    stem_top = y - bowl // 2 - (h - bowl)
    draw.line([(x + 1, stem_top), (x + 1, y)], fill=0, width=3)


def draw_key_signature(draw: ImageDraw.ImageDraw, n_sharp: int,
                       n_flat: int) -> None:
    x = 100.0
    for i in range(n_sharp):
        draw_sharp(draw, x, step_y(_KS_SHARP_POS[i]))
        x += 15
    x = 100.0
    for i in range(n_flat):
        draw_flat(draw, x, step_y(_KS_FLAT_POS[i]))
        x += 15


def draw_head(draw: ImageDraw.ImageDraw, x: float, y: float,
              filled: bool) -> None:
    box = [(x - 15, y - 11), (x + 15, y + 11)]
    if filled:
        draw.ellipse(box, fill=0)
    else:
        draw.ellipse(box, outline=0, width=5)


def draw_note(draw: ImageDraw.ImageDraw, x: float, step: float,
              dur: float, alter: int = 0) -> None:
    y = step_y(step)
    if alter:
        # altération locale : plus petite qu'un glyphe d'armure (~2 espaces)
        if alter > 0:
            draw_sharp(draw, x - 26, y, h=2.0 * SP)
        else:
            draw_flat(draw, x - 28, y, h=2.0 * SP)
    filled = dur < 2.0
    draw_head(draw, x, y, filled)
    if dur < 2.0:
        draw.line([(x + 13, y), (x + 13, y - 3.5 * SP)], fill=0, width=3)
        if dur == 0.5:  # drapeau
            draw.polygon([(x + 13, y - 3.5 * SP),
                          (x + 33, y - 3.5 * SP + 10),
                          (x + 29, y - 3.5 * SP + 30),
                          (x + 13, y - 3.5 * SP + 22)], fill=0)
    if dur in (1.5, 3.0):  # point d'augmentation
        draw.ellipse([(x + 20, y - 4), (x + 28, y + 4)], fill=0)


# ------------------------------------------------------------------ cas de test
# Chaque cas : (nom, n_dièse, n_bémol, notes [(step, durée, altération)])
# Les durées sont en temps ; la vérité terrain MIDI est dérivée des étapes
# diatoniques en clé de sol (ligne du bas = Mi4).
_C4 = -2
CASES = [
    ("scale_c_majeur", 0, 0, [(_C4 + i, 1.0, 0) for i in range(8)]),
    ("scale_sol_majeur", 1, 0, [(2 + i, 1.0, 0) for i in range(6)]
     + [(8, 1.0, 0), (9, 1.0, 0)]),
    ("scale_fa_majeur", 0, 1, [(1, 1.0, 0), (2, 1.0, 0), (3, 1.0, 0),
                               (4, 1.0, 0), (5, 1.0, 0), (6, 1.0, 0),
                               (7, 1.0, 0), (8, 1.0, 0)]),
    ("rythmes", 0, 0, [(_C4, 1.0, 0), (_C4, 1.5, 0), (_C4, 0.5, 0),
                       (_C4, 0.5, 0), (_C4, 2.0, 0), (_C4, 1.0, 1),
                       (_C4 + 1, 1.0, 0)]),
    ("scale_re_majeur", 2, 0, [(-1 + i, 1.0, 0) for i in range(6)]
     + [(5, 1.0, 0), (6, 1.0, 0)]),
]

# Correspondance étape diatonique → MIDI en clé de sol (Mi4 = étape 0).
_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_BASE = ("E", 4)


def step_to_midi_truth(step: int) -> int:
    letters = ["C", "D", "E", "F", "G", "A", "B"]
    li = letters.index(_BASE[0]) + step
    letter = letters[li % 7]
    octv = _BASE[1] + li // 7
    return 12 * (octv + 1) + _LETTER_PC[letter]


_LETTERS = ["C", "D", "E", "F", "G", "A", "B"]
_SHARP_ORDER = ["F", "C", "G", "D", "A", "E"]
_FLAT_ORDER = ["B", "E", "A", "D", "G", "C"]


def ks_alter_truth(n_sharp: int, n_flat: int) -> dict:
    alter = {}
    for L in _SHARP_ORDER[:n_sharp]:
        alter[L] = 1
    for L in _FLAT_ORDER[:n_flat]:
        alter[L] = -1
    return alter


def step_letter_truth(step: int) -> str:
    return _LETTERS[(2 + step) % 7]      # ligne du bas = Mi


def build_case(name: str, n_sharp: int, n_flat: int,
               notes_spec) -> tuple[str, list[dict]]:
    img = Image.new("L", (W, H), 255)
    draw = ImageDraw.Draw(img)
    draw_staff(draw)
    draw_clef(draw)
    draw_key_signature(draw, n_sharp, n_flat)
    truth = []
    x = 220.0
    t = 0.0
    ks = ks_alter_truth(n_sharp, n_flat)
    for step, dur, alter in notes_spec:
        draw_note(draw, x, step, dur, alter)
        midi = (step_to_midi_truth(step)
                + ks.get(step_letter_truth(step), 0) + alter)
        truth.append({"midi": midi, "start": t, "dur": dur})
        t += dur
        x += 95
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"{name}.png")
    img.save(path)
    return path, truth


def score_from_truth(truth: list[dict]) -> Score:
    sc = Score(title="référence", tempo=100)
    for n in truth:
        sc.add(Note(midi=n["midi"], start=n["start"],
                    duration=n["dur"], voice=0))
    return sc


def compare(truth: list[dict], rec: Score) -> tuple[int, int, list[str]]:
    got = sorted([(n.start, n.midi, n.duration) for n in rec.notes])
    exp = [(n["start"], n["midi"], n["dur"]) for n in truth]
    ok, msgs = 0, []
    for i, e in enumerate(exp):
        if i < len(got):
            g = got[i]
            if g[1] == e[1] and abs(g[2] - e[2]) < 0.01:
                ok += 1
            else:
                msgs.append(f"  note {i}: attendu midi={e[1]} dur={e[2]} "
                            f"-> obtenu midi={g[1]} dur={g[2]}")
        else:
            msgs.append(f"  note {i}: attendu midi={e[1]} -> MANQUANTE")
    return ok, len(exp), msgs


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    total_ok = total_n = 0
    for name, n_sharp, n_flat, spec in CASES:
        path, truth = build_case(name, n_sharp, n_flat, spec)
        gray = np.asarray(Image.open(path), dtype=np.uint8)
        ink = gray < 128
        staves = detect_staves(ink)
        score = recognize(ink, staves) if staves else Score()
        ok, n, msgs = compare(truth, score)
        total_ok += ok
        total_n += n
        # WAV de référence et WAV reconnu pour écoute comparative
        render_wav(score_from_truth(truth),
                   os.path.join(OUT, f"{name}_ref.wav"))
        render_wav(score, os.path.join(OUT, f"{name}_rec.wav"))
        print(f"{name}: {ok}/{n} notes correctes "
              f"({100.0 * ok / max(1, n):.0f}%)")
        for m in msgs[:8]:
            print(m)
    print(f"TOTAL : {total_ok}/{total_n} "
          f"({100.0 * total_ok / max(1, total_n):.1f}%)")


if __name__ == "__main__":
    main()