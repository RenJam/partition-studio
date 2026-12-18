"""Détection des portées : lignes horizontales → groupes de 5 lignes."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Staff:
    lines_y: list[int]        # ordonnées (absolues) des 5 lignes
    x_start: int = 0
    x_end: int = 0

    @property
    def spacing(self) -> float:
        return float(np.mean(np.diff(self.lines_y)))

    @property
    def y_top(self) -> int:
        return self.lines_y[0]

    @property
    def y_bottom(self) -> int:
        return self.lines_y[-1]


def line_row_score(ink: np.ndarray, run_frac: float = 0.03) -> np.ndarray:
    """Pour chaque ligne : nombre de pixels appartenant à une run horizontale
    continue d'encre d'au moins `run_frac` de la largeur. Une ligne de portée
    (interrompue par les notes) obtient un score élevé."""
    h, w = ink.shape
    run_len = max(80, int(w * run_frac))
    cs = np.zeros((h, w + 1), dtype=np.int32)
    np.cumsum(ink.astype(np.int32), axis=1, out=cs[:, 1:])
    counts = cs[:, run_len:] - cs[:, :-run_len]
    in_long_run = counts >= run_len
    return in_long_run.sum(axis=1).astype(np.float64)


def find_staff_lines(ink: np.ndarray) -> list[int]:
    """Ordonnées des lignes de portée détectées dans le masque d'encre."""
    h, w = ink.shape
    score = line_row_score(ink)
    thresh = max(0.11 * w, 100)
    rows = np.where(score > thresh)[0]
    # ignorer les bords de l'image (bureau, table, bords de page)
    margin = int(0.02 * h)
    rows = rows[(rows > margin) & (rows < h - margin)]

    lines: list[int] = []
    if len(rows):
        group = [rows[0]]
        for r in rows[1:]:
            if r - group[-1] <= 2:
                group.append(r)
            else:
                lines.append(int(round(np.mean(group))))
                group = [r]
        lines.append(int(round(np.mean(group))))
    return lines


def group_staves(lines: list[int]) -> list[Staff]:
    """Regroupe les lignes déetectées en portées de 5 lignes espacées
    régulièrement."""
    if len(lines) < 5:
        return []
    gaps = np.diff(lines)
    med = float(np.median(gaps))
    if med <= 0:
        return []

    staves: list[Staff] = []
    current: list[int] = [lines[0]]
    for i in range(1, len(lines)):
        if not current:
            current = [lines[i]]
            continue
        gap = lines[i] - current[-1]
        regular = abs(gap - med) < 0.55 * med
        if regular and len(current) < 5:
            current.append(lines[i])
            if len(current) == 5:
                staves.append(Staff(lines_y=list(current)))
                current = []
        else:
            # rupture : la ligne courante démarre un nouveau groupe
            current = [lines[i]]
    # une dernière portée incomplète est ignorée
    return staves


def detect_staves(ink: np.ndarray) -> list[Staff]:
    """Pipeline complet : lignes → portées → étendue horizontale, dédoublonnées."""
    lines = find_staff_lines(ink)
    staves = group_staves(lines)

    # étendue horizontale : début/fin de la LIGNE de portée elle-même. On
    # exige une run horizontale longue : les noms d'instrument (« Violon »,
    # « Violoncelle ») traversent aussi les lignes et, avec un simple
    # comptage de pixels, reculaient x_start dans le texte et faussaient
    # la recherche de clé et l'accolade (omr.detect_clef / brace_link).
    min_run = max(100, int(0.1 * ink.shape[1]))
    for s in staves:
        starts: list[int] = []
        ends: list[int] = []
        for ly in s.lines_y:
            row = ink[max(0, ly - 1):min(ink.shape[0], ly + 2), :] \
                .sum(axis=0) > 0
            idx = np.where(row)[0]
            if not len(idx):
                continue
            splits = np.where(np.diff(idx) > 1)[0]
            run_starts = np.concatenate(([idx[0]], idx[splits + 1]))
            run_ends = np.concatenate((idx[splits], [idx[-1]]))
            keep = (run_ends - run_starts + 1) >= min_run
            if keep.any():
                starts.append(int(run_starts[keep][0]))
                ends.append(int(run_ends[keep][-1]))
        if starts:
            s.x_start = int(np.median(starts))
            s.x_end = int(np.median(ends))
        else:
            # repli : comptage simple des pixels de ligne
            line_band = np.zeros_like(ink)
            for ly in s.lines_y:
                lo, hi = max(0, ly - 1), min(ink.shape[0], ly + 2)
                line_band[lo:hi, :] |= ink[lo:hi, :]
            col_count = line_band.sum(axis=0)
            cols = np.where(col_count >= 3)[0]
            if len(cols):
                s.x_start = int(cols[0])
                s.x_end = int(cols[-1])

    # dédoublonnage (mêmes lignes détectées deux fois)
    unique: list[Staff] = []
    for s in staves:
        if not any(abs(s.y_top - u.y_top) < s.spacing * 0.8 for u in unique):
            unique.append(s)
    # supprimer les portées quasi vides ou fragments (bord de page précédent)
    if unique:
        max_w = max(s.x_end - s.x_start for s in unique)
        unique = [s for s in unique if s.x_end - s.x_start > 0.3 * max_w]
    unique.sort(key=lambda s: s.y_top)
    return unique