"""Prétraitement d'image : gris, redimensionnement, binarisation d'Otsu."""
from __future__ import annotations

import numpy as np
from PIL import Image


def load_gray(path: str, max_width: int = 2400) -> np.ndarray:
    """Ouvre l'image en niveau de gris (uint8), redimensionnée si trop grande.
    Les PDF sont acceptés : la première page est rendue en 200 pp."""
    if path.lower().endswith(".pdf"):
        try:
            import pymupdf
        except ImportError as e:
            # RuntimeError (et non SystemExit) : une librairie ne doit pas
            # pouvoir terminer le processus de l'appelant.
            raise RuntimeError(
                "PDF : installez la librairie 'pymupdf' (pip install pymupdf)"
            ) from e
        doc = pymupdf.open(path)
        pix = doc[0].get_pixmap(dpi=200)
        from PIL import Image as PILImage
        img = PILImage.frombytes("RGB", (pix.width, pix.height), pix.samples)
        img = img.convert("L")
    else:
        img = Image.open(path)
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, int(img.height * ratio))),
                         Image.LANCZOS)
    return np.asarray(img.convert("L"), dtype=np.uint8)


def otsu_threshold(gray: np.ndarray) -> int:
    """Seuil d'Otsu sur un histogramme 256 niveaux."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return 128
    prob = hist / total
    omega = np.cumsum(prob)
    mu = np.cumsum(prob * np.arange(256))
    mu_t = mu[-1]
    denom = omega * (1.0 - omega)
    denom[denom == 0] = 1e-12
    sigma_b = (mu_t * omega - mu) ** 2 / denom
    return int(np.argmax(sigma_b))


def binarize(gray: np.ndarray) -> np.ndarray:
    """Retourne un masque d'encre (bool, True = noir/encre)."""
    thr = otsu_threshold(gray)
    return gray < thr


def local_binarize(gray: np.ndarray, window: int = 41, margin: int = 14,
                   min_bg: int = 0) -> np.ndarray:
    """Binarisation locale : un pixel est de l'encre s'il est nettement plus
    sombre que la moyenne de son voisinage. Robuste aux photos (éclairage
    inégal, fond sombre, ombres).

    `min_bg` : si > 0, ignore les zones dont le fond local est sombre
    (hors page : bureau, arrière-plan) — élimine le bruit de fond.
    """
    g = gray.astype(np.float64)
    h, w = g.shape
    # somme intégrale pour une moyenne de fenêtre rapide
    ii = np.zeros((h + 1, w + 1), dtype=np.float64)
    ii[1:, 1:] = np.cumsum(np.cumsum(g, axis=0), axis=1)
    r = window // 2
    y0 = np.maximum(0, np.arange(h) - r)[:, None]
    y1 = np.minimum(h, np.arange(h) + r + 1)[:, None]
    x0 = np.maximum(0, np.arange(w) - r)[None, :]
    x1 = np.minimum(w, np.arange(w) + r + 1)[None, :]
    area = (y1 - y0) * (x1 - x0)
    s = ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]
    mean = s / area
    ink = g < (mean - margin)
    if min_bg > 0:
        ink &= mean > min_bg
    return ink


def remove_frame(ink: np.ndarray, max_frac: float = 0.05,
                 frac: float = 0.6) -> np.ndarray:
    """Efface les bordures noires de page : lignes/colonnes très encrées tout
    au bord de l'image (cadre du scan), en avançant vers l'intérieur."""
    out = ink.copy()
    h, w = out.shape
    max_r, max_c = int(max_frac * h), int(max_frac * w)
    for i in range(max_r):
        if out[i, :].mean() > frac:
            out[i, :] = False
        if out[h - 1 - i, :].mean() > frac:
            out[h - 1 - i, :] = False
    for j in range(max_c):
        if out[:, j].mean() > frac:
            out[:, j] = False
        if out[:, w - 1 - j].mean() > frac:
            out[:, w - 1 - j] = False
    return out


def deskew_and_binarize(gray: np.ndarray, angles=(-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5),
                        refine: float = 0.25):
    """Binarise puis teste quelques rotations pour maximiser la netteté des
    lignes horizontales (redressement automatique de la photo).

    Deux passes : d'abord les angles entiers, puis un raffinement autour du
    meilleur (pas de `refine` degrés) — le pas entier seul laissait jusqu'à
    0,5° de résidu sur les photos et les portées restaient penchées.

    Retourne (ink, angle).
    """
    from PIL import Image as PILImage
    from .staff import line_row_score

    img = PILImage.fromarray(gray)

    def score_at(angle: float):
        rot = img.rotate(angle, resample=PILImage.BILINEAR,
                         expand=False, fillcolor=255)
        g = np.asarray(rot, dtype=np.uint8)
        ink = local_binarize(g, min_bg=95)
        ink = remove_frame(ink)
        # score : densité de pixels en longues runs horizontales (lignes de
        # portée bien redressées → runs longues et nombreuses)
        score = line_row_score(ink)
        # ignorer les bords de l'image (bureau, table)
        h = score.shape[0]
        score = score[int(0.02 * h): int(0.95 * h)]
        return ink, float(score.sum())

    best_ink, best_angle, best_score = None, 0, -1.0
    for angle in angles:
        ink, sc = score_at(angle)
        if sc > best_score:
            best_ink, best_angle, best_score = ink, angle, sc
    if refine:
        base = best_angle  # angle de référence figé (pas best_angle qui
        # bouge en cours de boucle, sinon les candidats dérivent)
        for i in range(-4, 5):
            angle = round(base + i * refine, 2)
            ink, sc = score_at(angle)
            if sc > best_score:
                best_ink, best_angle, best_score = ink, angle, sc
    # Seuil : sous 0,5° la correction est négligeable et le score est biaisé
    # par l'anti-aliasing (une image parfaitement droite « semblait » penchée
    # de 0,25° avec +20 % de score) — on ne corrige donc pas.
    if abs(best_angle) < 0.5:
        best_ink, _sc = score_at(0)
        best_angle = 0
    return best_ink, best_angle


def despeckle(mask: np.ndarray, min_size: int = 6) -> np.ndarray:
    """Retire les petits composants connexes (bruit) par filtrage voisinage.

    Alternative légère à scipy.ndimage : un pixel survit si au moins
    `min_size` pixels d'encre dans son voisinage 3x3... trop coûteux ;
    on utilise plutôt une erosion/dilation simple par décalages.
    """
    out = mask.copy()
    # érosion 3x3 puis dilatation 3x3 (ouverture) : tue les points isolés
    shifted = np.zeros_like(mask)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            shifted |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    eroded = mask.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            eroded &= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    dilated = eroded.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            dilated |= np.roll(np.roll(eroded, dy, axis=0), dx, axis=1)
    out = dilated
    return out