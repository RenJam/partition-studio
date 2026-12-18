"""Moteur OMR : image binaire + portées → notes (hauteur, durée).

Stratégie :
1. Pour chaque portée, extraire la bande et retirer les lignes de portée
   (uniquement les pixels appartenant à de longues runs horizontales, pour
   préserver les têtes de notes qui les traversent).
2. Composants connexes → classification : tête de note, queue, drapeau,
   point d'augmentation, liège, barre de mesure, altération.
3. Hauteur = position de la tête par rapport aux lignes (degrés diatoniques).
4. Durée = forme de la tête (pleine/vide) + queue + drapeaux/lièges + point.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from .score import Note, Score
from .staff import Staff

# lettres diatoniques et classes de hauteur
_LETTERS = ["C", "D", "E", "F", "G", "A", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

# clé de sol : ligne du bas = MI4 (64) ; clé de fa : ligne du bas = SOL2 (43)
_CLEF_BASE = {"treble": (2, 4), "bass": (4, 2)}  # (index lettre, octave)


@dataclass
class RawNote:
    x: float
    y: float
    midi: int
    duration: float
    staff: int
    start: float = 0.0


# --------------------------------------------------------------- composants
def connected_components(mask: np.ndarray) -> list[np.ndarray]:
    """Étiquetage des composants connexes (8-voisinage).

    Utilise scipy.ndimage si disponible, sinon un parcours en largeur.
    """
    try:
        from scipy import ndimage
        labels, n = ndimage.label(mask, structure=np.ones((3, 3)))
        return [np.argwhere(labels == i) for i in range(1, n + 1)]
    except ImportError:
        pass
    # fallback : BFS
    h, w = mask.shape
    seen = np.zeros_like(mask)
    comps: list[np.ndarray] = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        q = deque([(y0, x0)])
        seen[y0, x0] = True
        pix = []
        while q:
            y, x = q.popleft()
            pix.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        comps.append(np.array(pix))
    return comps


def _vertical_runs(band: np.ndarray) -> np.ndarray:
    """Longueur de la run verticale contiguë de True passant par chaque pixel
    (0 pour un pixel blanc). Sert à distinguer un pixel « ligne » (run 1-2 px)
    d'un pixel de tête/queue (run >= 3 px) qui traverse la ligne."""
    h, w = band.shape
    up = np.zeros((h, w), dtype=np.int32)
    cur = np.zeros(w, dtype=np.int32)
    for r in range(h):
        cur = np.where(band[r], cur + 1, 0)
        up[r] = cur
    down = np.zeros((h, w), dtype=np.int32)
    cur = np.zeros(w, dtype=np.int32)
    for r in range(h - 1, -1, -1):
        cur = np.where(band[r], cur + 1, 0)
        down[r] = cur
    return up + down - 1


def remove_staff_lines(band: np.ndarray, line_ys: list[int],
                        run_len: int | None = None, frac: float = 1.0,
                        sp: float | None = None) -> np.ndarray:
    """Retire les pixels des lignes de portée (longues runs horizontales).

    Tolérant aux trous : sur impression ancienne/scannée les lignes sont
    cassées, aucune fenêtre entièrement encre (frac=1.0) ne se déclenche et
    toutes les têtes d'une portée fusionnaient en un composant géant. On
    tolère donc ~20 % de trous dans la fenêtre, on pontent les trous de
    ≤ run_len//3 px autour des fenêtres solides, et on étend l'effacement
    aux rangées ly±2 seulement quand elles sont réellement denses
    (lignes épaisses des scans) — sur un rendu propre ces rangées sont
    propres et le comportement reste inchangé.
    """
    out = band.copy()
    h, w = band.shape
    if run_len is None:
        run_len = max(25, w // 30)
    frac = min(frac, 0.8)
    cs = np.zeros((h, w + 1), dtype=np.int32)
    np.cumsum(band.astype(np.int32), axis=1, out=cs[:, 1:])
    counts = cs[:, run_len:] - cs[:, :-run_len]      # (h, w-run_len+1)
    cond = (counts >= max(1, int(run_len * frac)))
    # la fenêtre [k, k+run_len) entièrement encre couvre les pixels
    # k..k+run_len-1 → pixel x couvert s'il existe k dans [x-run_len+1, x]
    # avec cond[k] vrai.
    cond_p = np.zeros((h, w), dtype=bool)
    cond_p[:, : cond.shape[1]] = cond
    ccs = np.zeros((h, w + 1), dtype=np.int32)
    np.cumsum(cond_p.astype(np.int32), axis=1, out=ccs[:, 1:])
    xs = np.arange(w)
    gap = max(4, run_len // 3)      # pontage des trous de ligne (scans)
    lo = np.maximum(0, xs - run_len + 1 - gap)
    covered = (ccs[:, xs + 1] - ccs[:, lo]) > 0
    # pixels à protéger : appartiennent à une structure verticale épaisse
    # (tête ~1 espace, queue ~3 espaces) croisant la ligne, pas la ligne même
    erase = covered
    if sp is not None and sp > 0:
        vrun = _vertical_runs(band)
        erase = covered & (vrun <= max(3, int(0.32 * sp)))
    for ly in line_ys:
        if 0 <= ly < h:
            rows = [ly]
            for d in (-1, 1):
                if 0 <= ly + d < h:
                    rows.append(ly + d)
            # rangées supplémentaires : seulement si la ligne est épaisse
            # (scan) et que la rangée est réellement line-like ; ±3 pour
            # épuiser les bords des lignes épaisses (restes = faux lièges
            # → durées en 0,25 partout)
            for d in (-3, -2, 2, 3):
                r = ly + d
                if 0 <= r < h and band[r].mean() >= 0.45:
                    rows.append(r)
            for r in rows:
                out[r, :] &= ~erase[r, :]
    return out


# ------------------------------------------------------------------- hauteur
def step_to_midi(step: int, clef: str) -> int:
    """`step` = nombre de degrés diatoniques au-dessus de la ligne du bas."""
    letter_i, octave = _CLEF_BASE[clef]
    total = letter_i + step
    letter = _LETTERS[total % 7]
    octv = octave + total // 7
    return 12 * (octv + 1) + _PC[letter]


def step_letter(step: int, clef: str) -> str:
    """Lettre diatonique (C..B) d'un degré donné dans une clé."""
    letter_i, octave = _CLEF_BASE[clef]
    return _LETTERS[(letter_i + step) % 7]


def _tall_bar_groups(comp, sp: float) -> int:
    """Nombre de barres verticales distinctes d'un glyphe (dièse = 2,
    bémol = 1). Sert à distinguer dièse et bémol : le bémol a une seule
    hampe + une boule, le dièse deux hampes. `comp` = pixels (r, c)."""
    cols: dict[int, list[int]] = {}
    for r, c in comp:
        cols.setdefault(int(c), []).append(int(r))
    tall = []
    for c, rows in cols.items():
        rows.sort()
        run = best = 1
        for i in range(1, len(rows)):
            run = run + 1 if rows[i] == rows[i - 1] + 1 else 1
            if best < run:
                best = run
        if best >= 0.9 * sp:
            tall.append(c)
    groups, prev = 0, None
    for c in sorted(tall):
        if prev is None or c > prev + 2:
            groups += 1
        prev = c
    return groups


# ---- armures de gamme ----------------------------------------------------
# Positions canoniques des glyphes d'armure, en degrés diatoniques au-dessus
# de la ligne du bas, CLÉ DE SOL (ordre d'apparition des altérations).
_KS_SHARP_POS = [8, 5, 9, 6, 3, 7, 4]    # Fa# Do# Sol# Ré# La# Mi# Si#
_KS_FLAT_POS = [4, 7, 3, 6, 2, 5, 1]     # Si b Mi b La b Ré b Sol b Do b Fa b
_KS_SHARP_LETTERS = ["F", "C", "G", "D", "A", "E", "B"]
_KS_FLAT_LETTERS = ["B", "E", "A", "D", "G", "C", "F"]


def detect_key_signature(cands: list[dict]) -> dict:
    """Devine l'armure à partir des glyphes d'en-tête triés par x.

    `cands` : [{"step": int, ...}] — glyphes « altération-like » (hauteur
    et largeur compatibles), du plus à gauche au plus à droite. L'armure est
    un PRÉFIXE de la séquence : les chiffres de la métrique viennent après
    et ne doivent pas déclencher de fausse armure (correspondance exacte
    des positions, sinon aucune armure = do majeur).
    Retourne {"n": int, "alter": {lettre: +1/-1}}.
    """
    steps = [c["step"] for c in cands]
    for is_flat, seq in ((False, _KS_SHARP_POS), (True, _KS_FLAT_POS)):
        for n in range(7, 0, -1):
            if n <= len(steps) and steps[:n] == seq[:n]:
                letters = _KS_FLAT_LETTERS if is_flat else _KS_SHARP_LETTERS
                sign = -1 if is_flat else 1
                return {"n": n, "alter": {L: sign for L in letters[:n]}}
    return {"n": 0, "alter": {}}


def _detect_ks(comps, x0, y0, staff, sp, clef):
    """Armure depuis les glyphes d'en-tete (comptage par hauteur).

    La zone d'en-tete est bornee par la CLEF (composant le plus a gauche,
    h >= 6 espaces) et non par la premiere barre (parfois mal detectee).
    Seule la run CONTIGUE de glyphes d'altération collee a la clé est retenue :
    les notes (a queue, h ~4 espaces) sont plus eloignees et exclues.
    Les dimes/bemols cote a cote fusionnent parfois en UN composant (ex.
    Do#+Sol# : h ~5.1 espaces au lieu de ~3.1) ; on compte donc des glyphes
    (un glyphe ~2.9 espaces de haut), pas des composants.
    """
    # --- Clef : plus haut composant a gauche (h >= 6 espaces) ---
    tall = []
    for comp in comps:
        ys, xs = comp[:, 0], comp[:, 1]
        h = ys.max() - ys.min() + 1
        cx = xs.mean() + x0
        if h >= 6.0 * sp:
            tall.append((float(cx), float(xs.max()) + x0))
    if not tall:
        return {"n": 0, "alter": {}}
    tall.sort()
    left_cx = tall[0][0]
    clef_right = max(r for (cx, r) in tall if cx <= left_cx + 6.0 * sp)
    # --- Candidats glyphes d'altération a droite de la clé ---
    cands = []
    for comp in comps:
        ys, xs = comp[:, 0], comp[:, 1]
        h = int(ys.max() - ys.min() + 1)
        w = int(xs.max() - xs.min() + 1)
        cx = float(xs.mean()) + x0
        cy = float(ys.mean()) + y0
        if cx <= clef_right:
            continue
        if not (2.3 * sp <= h <= 5.8 * sp):   # exclut fragments et cle
            continue
        if w > 2.6 * sp:                      # exclut les larges
            continue
        step_c = (staff.y_bottom - cy) / (sp / 2)
        # exclut la metrique (centree sur la portée, ~2 espaces) ; le 1er
        # bémol de l'armure siège à l'étape 4 (ligne du Mi) → borne à 3.5.
        if step_c < 3.5:
            continue
        cands.append({"h": h, "step_c": step_c, "x": cx})
    if not cands:
        return {"n": 0, "alter": {}}
    cands.sort(key=lambda c: c["x"])
    # Le 1er glyphe doit coller a la clé (sinon c'est une note, armure absente)
    if cands[0]["x"] - clef_right > 4.5 * sp:
        return {"n": 0, "alter": {}}
    # Run contiguë : on s'arrête au 1er glyphe trop eloigne (=> la musiche)
    run = [cands[0]]
    for c in cands[1:]:
        if c["x"] - run[-1]["x"] <= 3.5 * sp:
            run.append(c)
        else:
            break
    # --- Type : lettre du 1er glyphe (Fa# = dieses, Si b = bemols) ---
    sc = run[0]["step_c"]
    l_hi = step_letter(int(round(sc)), clef)
    l_lo = step_letter(int(round(sc)) - 1, clef)
    if l_hi == "F" or l_lo == "F":
        is_flat = False
    elif l_hi == "B" or l_lo == "B":
        is_flat = True
    else:
        is_flat = sc < 5.5
    # --- Comptage : 1 glyphe ~2.9 espaces ; composant fusionne ~2x ---
    n = 0
    for c in run:
        n += max(1, int(round(c["h"] / (2.9 * sp))))
    n = min(n, 7)
    letters = _KS_FLAT_LETTERS if is_flat else _KS_SHARP_LETTERS
    sign = -1 if is_flat else 1
    return {"n": n, "alter": {L: sign for L in letters[:n]}}


# ------------------------------------------------------------------ analyse
def _box_density(band: np.ndarray, wh: int, ww: int) -> np.ndarray:
    """Densité de l'encre dans une fenêtre wh×ww centrée sur chaque pixel."""
    f = band.astype(np.float32)
    h, w = f.shape
    ii = np.zeros((h + 1, w + 1), dtype=np.float32)
    ii[1:, 1:] = np.cumsum(np.cumsum(f, 0), 1)
    ya = np.clip(np.arange(h) - wh // 2, 0, h)
    yb = np.clip(np.arange(h) + wh // 2 + 1, 0, h)
    xa = np.clip(np.arange(w) - ww // 2, 0, w)
    xb = np.clip(np.arange(w) + ww // 2 + 1, 0, w)
    s = (ii[np.ix_(yb, xb)] - ii[np.ix_(ya, xb)]
         - ii[np.ix_(yb, xa)] + ii[np.ix_(ya, xa)])
    area = (yb - ya)[:, None] * (xb - xa)[None, :]
    return s / area


def _erase_line_bands(band: np.ndarray, line_ys: list[int], pad: int = 2) -> np.ndarray:
    """Efface la bande autour de chaque ligne de portée (±pad lignes)."""
    out = band.copy()
    h = band.shape[0]
    for ly in line_ys:
        lo, hi = max(0, ly - pad), min(h, ly + pad + 1)
        out[lo:hi, :] = False
    return out


def _vdilate(band: np.ndarray, it: int = 1) -> np.ndarray:
    """Dilatation verticale : recolle les fragments séparés de <= 2*it+1 px."""
    out = band.copy()
    for _ in range(it):
        new = out.copy()
        new[1:, :] |= out[:-1, :]
        new[:-1, :] |= out[1:, :]
        out = new
    return out


def _merge_head_fragments(comps: list[np.ndarray], sp: float) -> list[np.ndarray]:
    """Recolle les fragments de tête de note coupés par les lignes de portée :
    deux petits composants qui se chevauchent en x et sont proches en y
    sont réunis en un seul composant (union-find)."""
    n = len(comps)
    boxes = []
    for c in comps:
        ys, xs = c[:, 0], c[:, 1]
        boxes.append((ys.min(), ys.max(), xs.min(), xs.max()))
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        y0i, y1i, x0i, x1i = boxes[i]
        if y1i - y0i + 1 > 2.0 * sp or x1i - x0i + 1 > 2.5 * sp:
            continue
        for j in range(i + 1, n):
            y0j, y1j, x0j, x1j = boxes[j]
            if y1j - y0j + 1 > 2.0 * sp or x1j - x0j + 1 > 2.5 * sp:
                continue
            if max(y0i, y0j) - min(y1i, y1j) > 1.2 * sp:
                continue
            if min(x1i, x1j) - max(x0i, x0j) > 0.3 * sp:
                union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    out = []
    for idxs in groups.values():
        if len(idxs) == 1:
            out.append(comps[idxs[0]])
        else:
            out.append(np.vstack([comps[i] for i in idxs]))
    return out


def recognize_staff(ink: np.ndarray, staff: Staff, clef: str,
                    debug: list | None = None) -> list[RawNote]:
    sp = staff.spacing
    y0 = max(0, staff.y_top - int(2.2 * sp))
    y1 = min(ink.shape[0], staff.y_bottom + int(2.2 * sp))
    x0, x1 = staff.x_start, staff.x_end
    band = ink[y0:y1, x0:x1]
    line_ys = [ly - y0 for ly in staff.lines_y]
    # Retrait des lignes par longues runs horizontales : seules les pixels
    # des lignes partent, les queues et drapeaux qui les traversent restent
    # intacts. (Bug initial : l'effacement d'une bande de 5 lignes autour de
    # chaque ligne découpait les queues (~4 portées) en fragments < 1.6*sp ;
    # aucune queue n'était détectée et toutes les durées tombaient à 2.0.)
    orig = ink[y0:y1, x0:x1]
    band = remove_staff_lines(band, line_ys, run_len=max(20, int(3.5 * sp)), sp=sp)
    band = _vdilate(band, 1)

    comps = connected_components(band)

    heads: list[dict] = []      # têtes de notes (coordonnées absolues)
    stems: list[dict] = []      # queues
    flags: list[dict] = []      # drapeaux
    dots: list[dict] = []       # points d'augmentation
    beams: list[dict] = []      # lièges
    accidentals: list[dict] = []

    # première barre de mesure : tout ce qui est à gauche (clé, armure,
    # métrique) est ignoré pour les notes
    bars_x = []
    for comp in comps:
        ys, xs = comp[:, 0], comp[:, 1]
        # Une barre de mesure ne traverse que la portée (~4 espaces). Un
        # composant fin ET plus haut (trait de séparation de système, trait
        # vertical de la clé) n'est pas une barre : sans cette borne haute,
        # le séparateur du début de système passait pour « première barre »
        # et l'armure + la métrique (à droite de lui) étaient lues comme notes.
        if 3.8 * sp <= (ys.max() - ys.min() + 1) <= 4.8 * sp \
                and (xs.max() - xs.min() + 1) <= 0.35 * sp:
            bars_x.append(xs.mean() + x0)
    # Sans barre de mesure détectée, l'en-tête (clé + armure + métrique)
    # occupe les ~8 premiers espaces : sans ce repli, les glyphes d'armure
    # passaient pour des têtes de notes (dièse lu comme ré aigus).
    first_bar = (min(bars_x) if bars_x else float(x0) + 8.0 * sp) + 2.0
    ks = _detect_ks(comps, x0, y0, staff, sp, clef)
    ks_alter = ks["alter"]

    # Fin de la zone d'en-tête (clé, armure, métrique). Sur un système qui ne
    # répète pas la métrique (système 2 de la page 2), la règle « tout ce qui
    # est avant la première barre » avalait la première mesure : la coupe est
    # donc la droite du dernier glyphe d'en-tête, pas la barre de mesure.
    # Glyphes d'en-tête : la clé (haute et mince) ou un petit bloc dense
    # (bémol, chiffres de la métrique) dont les lignes courtes horizontales
    # font >= 0,6*sp — une tête vidée (anneau, lignes courtes) et une tête
    # pleine avec queue (haute) ne ressemblent à aucun des deux.
    hdr_right = []
    for comp in comps:
        ys, xs = comp[:, 0], comp[:, 1]
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        if xs.min() + x0 >= first_bar:
            continue
        if h >= 6.0 * sp and w <= 3.5 * sp:      # clé
            hdr_right.append(xs.max() + x0)
        elif 1.6 * sp <= h <= 4.5 * sp and w <= 1.6 * sp \
                and len(comp) >= 0.35 * h * w:
            run = 0
            for r in range(int(ys.min()), int(ys.max()) + 1):
                row = np.sort(xs[ys == r])
                cur = best = 1
                for k in range(1, len(row)):
                    cur = cur + 1 if row[k] == row[k - 1] + 1 else 1
                    best = max(best, cur)
                run = max(run, best)
            if run >= 0.6 * sp:                  # bémol / chiffres
                hdr_right.append(xs.max() + x0)
    header_end = max(hdr_right) if hdr_right else first_bar

    for comp in comps:
        ys, xs = comp[:, 0], comp[:, 1]
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        area = len(comp)
        cx, cy = xs.mean(), ys.mean()

        # barres de mesure / lignes verticales traversantes
        if h >= 3.8 * sp and w <= 0.35 * sp:
            continue

        # texte de paroles ou liaison courbe entièrement SOUS la portée :
        # un groupe de lettres collées par la dilatation passait le seuil de
        # tête et produisait une fausse note grave (C4) ; une vraie tête
        # touche toujours la zone de la portée.
        # Sous la portée : groupes de paroles (larges) OU fragments de mots
        # (petits glyphes fins, scans) ; une vraie tête sous la portée est
        # plus haute (>= 0,45 espace) qu'une lettre de paroles.
        if (ys.min() + y0 > staff.y_bottom and w >= 1.2 * sp) \
                or (ys.min() + y0 > staff.y_bottom
                    and h < 0.45 * sp and w < 0.8 * sp):
            continue

        # queue fine et haute : le retrait par runs l'a laissée entière
        if w <= 0.5 * sp and h >= 1.8 * sp:
            stems.append({"x": cx + x0, "y_top": ys.min() + y0,
                          "y_bot": ys.max() + y0})
            continue

        # liège (beam) : large et mince, mais pas d'1 px — un reste de ligne
        # de 1 px sur 75+ px passait pour un liège (durées en 0,25 partout).
        # Plafond 0,30 espace : les restes de lignes épaisses de scan font
        # des bandes de 7-8 px qui n'étaient pas des lièges.
        if w >= 3.0 * sp and 2 <= h <= min(1.5 * sp, 0.30 * sp):
            beams.append({"x0": xs.min() + x0, "x1": xs.max() + x0,
                          "y": (ys.min() + ys.max()) / 2 + y0})
            continue

        # point d'augmentation : petit blob rond. Plancher de taille : sur
        # scan les restes de lignes et traits de paroles font des fragments
        # 2-3 px qui passaient pour des points → durées en 0,375/0,75 partout.
        if max(2.0, 0.16 * sp) <= h < 0.5 * sp and w < 0.5 * sp:
            dots.append({"x": cx + x0, "y": cy + y0})
            continue

        # pause : petit blob plein, sans queue : ce n'est pas une note
        if h <= 1.2 * sp and 0.8 * sp <= w <= 2.2 * sp \
                and area / (h * w) > 0.7:
            continue

        # drapeau isolé (détaché de sa queue par le retrait des lignes)
        if h <= 2.6 * sp and w <= 0.9 * sp and area <= 1.3 * sp * sp:
            flags.append({"x": cx + x0, "y": cy + y0, "h": h, "w": w,
                          "vruns": _tall_bar_groups(comp, sp),
                          "isolated": True})
            continue

        # altération (dièse/bémol) : à gauche d'une éventuelle tête
        if h < 2.4 * sp and w < 0.8 * sp:
            accidentals.append({"x": cx + x0, "y": cy + y0, "h": h, "w": w,
                                "vruns": _tall_bar_groups(comp, sp)})
            continue

        # têtes : composant compact → classes par ligne (span horizontal de
        # chaque ligne : tête >= 1.1*sp, drapeau 0.45-1.1*sp, queue < 0.45*sp).
        # Plus robuste que la densité : sépare têtes/drapeaux/queues d'un même
        # composant même après recollage des arcs.
        if w >= 0.7 * sp and h <= 6.5 * sp:
            ymin = ys.min()
            nrows = ys.max() - ymin + 1
            rmin = np.full(nrows, 10 ** 9)
            rmax = np.full(nrows, -1)
            np.minimum.at(rmin, ys - ymin, xs)
            np.maximum.at(rmax, ys - ymin, xs)
            span = np.where(rmax >= rmin, rmax - rmin + 1, 0)
            # plus longue suite continue d'encre par ligne : la tête est un
            # blob PLEIN (large suite) alors que la queue et le drapeau sont
            # fins (suite <= 0.4*sp). Cela sépare la tête du drapeau courbé le
            # long de la queue même quand leur span horizontal se recouvre
            # (sinon la tête est surévaluée d'un degré).
            rows_idx = ys - ymin
            order = np.lexsort((xs, rows_idx))
            srows, sx = rows_idx[order], xs[order]
            maxrun = np.zeros(nrows, dtype=int)
            nruns = np.zeros(nrows, dtype=int)
            maxgap = np.zeros(nrows, dtype=int)
            r = i = 0
            while i < sx.size:
                j = i
                while j < sx.size and srows[j] == r:
                    j += 1
                xr = sx[i:j]
                if xr.size:
                    # découpe en runs continus d'encre (parois d'un anneau,
                    # queue, drapeau) pour détecter les têtes creuses
                    rs = [xr[0]]
                    re = [xr[0]]
                    for v in xr[1:]:
                        if v == re[-1] + 1:
                            re[-1] = v
                        else:
                            rs.append(v)
                            re.append(v)
                    nruns[r] = len(rs)
                    maxrun[r] = max(e - s + 1 for s, e in zip(rs, re))
                    if len(rs) >= 2:
                        maxgap[r] = max(rs[k] - re[k - 1] - 1
                                        for k in range(1, len(rs)))
                r += 1
                i = j
            # classes par ligne : liège >= 2.5*sp ; tête = suite pleine ;
            # drapeau 0.45*sp+ ; queue < 0.45*sp.
            # Seuils de tête ADAPTATIFS : la ligne la plus « pleine » du
            # composant (hors liège) est le centre de la tête ; 50 % de cette
            # largeur englobe la tête entière (pointes comprises) sans jamais
            # inclure la queue ni le drapeau (suites <= 0.3*sp).
            is_beam = span >= 2.5 * sp
            non_beam = span < 2.5 * sp
            peak = int(maxrun[non_beam].max()) if non_beam.any() \
                else int(maxrun.max())
            # Une tête n'est retenue que si le blob le plus large fait >= 1*sp
            # (exclut les caractères de paroles, pics <= 0.9*sp, qui passaient
            # avec un seuil purement adaptatif).
            head_thr = 0.5 * peak if peak >= 1.0 * sp else 10 ** 9
            is_head = (maxrun >= head_thr) & (span < 2.5 * sp)
            # têtes CREUSES (blanches/rondes) : aucune ligne pleine >= 1 espace
            # (head_thr = 10^9 ci-dessus), mais l'anneau laisse sur chaque
            # rangée 2 parois sépiaées par un trou blanc. On marque la bande
            # d'anneau comme tête pour réutiliser tout l'aval (pitch, durée).
            is_ring = (nruns >= 2) & (maxgap >= 3) & (span < 2.5 * sp)
            ring_idx = np.where(is_ring)[0]
            if ring_idx.size >= 2:
                rb = []
                a0 = p0 = int(ring_idx[0])
                for rr in ring_idx[1:]:
                    rr = int(rr)
                    if rr == p0 + 1:
                        p0 = rr
                    else:
                        rb.append((a0, p0))
                        a0 = p0 = rr
                rb.append((a0, p0))
                a, b = max(rb, key=lambda g: g[1] - g[0])
                if b - a + 1 >= 3:
                    # étend à travers les arcs (rangées larges, pas la queue)
                    while a - 1 >= 0 and span[a - 1] >= 0.5 * sp \
                            and not is_head[a - 1]:
                        a -= 1
                    while b + 1 < nrows and span[b + 1] >= 0.5 * sp \
                            and not is_head[b + 1]:
                        b += 1
                    is_head[a:b + 1] = True
            is_flag = (span >= 0.45 * sp) & ~is_head & ~is_beam
            is_stem = span < 0.45 * sp
            has_stem = bool(is_stem.any())

            def _bands(mask):
                out = []
                i = 0
                while i < nrows:
                    if mask[i]:
                        j = i
                        while j + 1 < nrows and mask[j + 1]:
                            j += 1
                        out.append([i, j])
                        i = j + 1
                    else:
                        i += 1
                return out

            # Têtes fantômes : le sommet épais d'un drapeau forme des lignes
            # « pleines » (suites de 7-8 px) qui passent le seuil adaptatif et
            # créaient une fausse tête au-dessus de la vraie. Une vraie tête
            # est épaisse (>= 0,6*sp de lignes) ou contient la ligne la plus
            # large du composant ; un sommet de drapeau est fin (3-5 lignes)
            # et ne contient jamais ce pic : on le rétrograde en drapeau, ce
            # qui recolore aussi la bande de drapeau en un seul drapeau.
            peak_row = int(np.argmax(np.where(span < 2.5 * sp, maxrun, -1)))
            for a, b in _bands(is_head):
                if a <= peak_row <= b:
                    continue                  # la vraie tête contient le pic
                thin = (b - a + 1) < 0.6 * sp
                # sommet de drapeau épais : bande plus étroite que 85 % du pic
                # ET séparée de la tête par la queue (> 1 espace) → drapeau.
                # (une accord de quinte/sixte a des têtes de même largeur que
                # le pic : jamais dégradée.)
                far = (peak_row - b) > 1.0 * sp or (a - peak_row) > 1.0 * sp
                narrow = int(maxrun[a:b + 1].max()) < 0.85 * peak
                if thin or (narrow and far):
                    is_head[a:b + 1] = False
                    is_flag[a:b + 1] = span[a:b + 1] >= 0.45 * sp

            # bandes de liège épaisses (>= 2 lignes ; une liaison courbe
            # est plus fine et reste un composant séparé)
            beam_bands = [g for g in _bands(is_beam)
                          if g[1] - g[0] + 1 >= 2]
            # bandes de têtes : fusionne les arcs d'une tête vidée (gap <= 7)
            head_bands = _bands(is_head)
            merged = []
            for g in head_bands:
                if merged and g[0] - merged[-1][1] <= 7:
                    merged[-1][1] = g[1]
                else:
                    merged.append(g)
            head_bands = merged
            # drapeaux (bandes recollées à la queue ou détachées) : la courbe
            # d'un drapeau peut laisser une ligne isolée (creux de la trace)
            # qui la coupait en deux bandes = deux drapeaux comptés ; on
            # recolore les bandes séparées de <= 2 lignes et on ignore une
            # bande d'une seule ligne (artefact).
            merged_f = []
            for g in _bands(is_flag):
                spread = (g[0] - merged_f[-1][1]) if merged_f else 99
                comb = (g[1] - merged_f[-1][0] + 1) if merged_f else 0
                # recolmage : ≤2 rangées toujours (règle d'origine) ; jusqu'à
                # 8 rangées (trou laissé par l'effacement d'une ligne épaisse
                # de scan) si la hauteur combinée tient dans un seul drapeau
                # (≤ sp) — deux vraies doubles-croches dépassent sp.
                if merged_f and (spread <= 2 or (spread <= 8 and comb <= sp)):
                    merged_f[-1][1] = g[1]
                else:
                    merged_f.append(g)
            for a, b in merged_f:
                if b - a + 1 < 2:
                    continue
                sel = (ys >= ymin + a) & (ys <= ymin + b)
                flags.append({"x": xs[sel].mean() + x0,
                              "y": ys[sel].mean() + y0,
                              "h": b - a + 1,
                              "w": int(xs[sel].max() - xs[sel].min() + 1),
                              "isolated": False})
            comp_heads = []
            for a, b in head_bands:
                sel = (ys >= ymin + a) & (ys <= ymin + b)
                hx, hy = xs[sel].mean() + x0, ys[sel].mean() + y0
                if hx < header_end:
                    continue                  # clé, armure, métrique
                step = int(round((staff.y_bottom - hy) / (sp / 2)))
                if step < -2 or step > 12:
                    continue                  # au-dessus/en-dessous de la portée
                # Remplissage : rapport d'encre de la bande de tête. Tête
                # pleine ≈ 0,8+, tête vidée (anneau) ≈ 0,5. L'ancien test
                # (pixel central + drapeau « anneau ») échouait quand la
                # queue recollée, coupée par une ligne de portée, créait des
                # rangées à deux runs près de la tête : les noires des
                # interlignes passaient pour des blanches (durée 2,0).
                sel_h = (ys >= ymin + a) & (ys <= ymin + b)
                if sel_h.any():
                    cmin = int(xs[sel_h].min())
                    cmax = int(xs[sel_h].max())
                    sub = orig[ymin + a:ymin + b + 1, cmin:cmax + 1]
                    ratio = float(sub.mean()) if sub.size else 0.0
                else:
                    ratio = 0.0
                hollow = ratio < 0.65
                filled = not hollow
                hd = {"x": hx, "y": hy - y0, "filled": filled,
                      "w": w, "h": h, "has_stem": has_stem,
                      "hollow": hollow, "nrows": b - a + 1,
                      "nflags": 0, "beam_local": False}
                heads.append(hd)
                comp_heads.append(hd)
            # lièges locaux → têtes du même composant situées sous le liège
            for a, b in beam_bands:
                by = ymin + (a + b) / 2.0 + y0
                for hd in comp_heads:
                    if 0.5 * sp < hd["y"] + y0 - by <= 4.0 * sp:
                        hd["beam_local"] = True

    # ---- drapeaux ISOLÉS à la hauteur d'une tête voisine à droite =
    # altérations : un dièse/bémol isolé passait le filtre « drapeau »
    # (h <= 2,6 sp, w <= 0,9 sp) avant d'atteindre le filtre « altération ».
    # Un vrai drapeau est >= 2 degrés au-dessus de sa tête, jamais à la
    # même hauteur qu'une tête à moins de 2,6 espaces.
    keep_flags = []
    for fl in flags:
        # Seuls les glyphes A FORME D'ALTÉRATION sont reclassés : un dièse a
        # deux barres verticales (vruns >= 2). Un fragment de drapeau est une
        # courbe fine (vruns <= 1) — sans ce garde-fou, sur un scan les
        # drapeaux détachés des notes à queue vers le bas (même hauteur que la
        # tête voisine de droite) étaient lu en faux dièses.
        if fl.get("isolated") and fl.get("vruns", 0) >= 2 and any(
                0.4 * sp < hd["x"] - fl["x"] < 2.6 * sp
                and abs((hd["y"] + y0) - fl["y"]) < 0.9 * sp
                for hd in heads):
            accidentals.append({"x": fl["x"], "y": fl["y"], "h": fl["h"],
                                "w": fl.get("w", 0.45 * fl["h"]),
                                "vruns": fl.get("vruns", 2)})
        else:
            keep_flags.append(fl)
    flags = keep_flags

    # ---- drapeaux → têtes : proximité en x ET distance verticale >= 2
    # degrés diatoniques (exclut les artefacts du bord d'une tête)
    def _step_abs(y_abs):
        return int(round((staff.y_bottom - y_abs) / (sp / 2)))

    # chaque drapeau est attribué à UNE seule tête : la plus proche en x.
    # (Anciennement : tout drapeau à moins de 2 espaces comptait pour toute
    # tête → sur un scan dense, les drapeaux des deux notes voisines tombaient
    # dans le rayon des deux → nflags=2 → tout en 0,25.)
    # Les fragments fins (≤ 0,25 espace de haut) sont des restes de ligne ou
    # des moitiés de drapeau coupé par l'effacement : ils ne comptent que si
    # aucune vraie bande (plus épaisse) n'existe pour cette tête.
    for fl in flags:
        best, best_d = None, 1e9
        fl_step = _step_abs(fl["y"])
        for hd in heads:
            hd_step = _step_abs(hd["y"] + y0)
            if abs(fl["x"] - hd["x"]) < 2.0 * sp \
                    and 2 <= abs(hd_step - fl_step) <= 8:
                d = abs(fl["x"] - hd["x"])
                if d < best_d:
                    best, best_d = hd, d
        if best is not None:
            best.setdefault("flag_list", []).append(fl)
    for hd in heads:
        fls = hd.pop("flag_list", [])
        thick = [f for f in fls if f["h"] > 0.25 * sp]
        if len(thick) >= 2:
            # deux bandes épaisses très rapprochées = un seul drapeau coupé
            # en deux composantes par l'effacement de la ligne épaisse :
            # écart ≤ 0,45 espace et hauteurs ≤ 0,55 espace → une seule
            # (les vraies doubles-croches sont plus espacées/plus hautes).
            thick.sort(key=lambda f: f["y"])
            dy = thick[-1]["y"] - thick[0]["y"]
            if dy <= 0.45 * sp and all(f["h"] <= 0.55 * sp for f in thick):
                thick = thick[:1]
        hd["nflags"] = len(thick) if thick else len(fls)

    # ---- lièges (composants séparés) → têtes avec queue, liège au-dessus
    # (exclut les liaisons courbes situées SOUS les têtes)
    for bm in beams:
        for hd in heads:
            if hd.get("has_stem") \
                    and bm["x0"] - sp <= hd["x"] <= bm["x1"] + sp \
                    and 0.5 * sp < hd["y"] + y0 - bm["y"] <= 4.0 * sp:
                hd["nbeams_iso"] = hd.get("nbeams_iso", 0) + 1

    # ---- tête ↔ queue isolée la plus proche (pour la présence d'une queue)
    for hd in heads:
        best, best_d = None, 1e9
        for st in stems:
            d = abs(st["x"] - hd["x"])
            if d < best_d:
                best, best_d = st, d
        hd["stem"] = best if best_d < 1.2 * sp else None

    # ---- points → têtes (un seul point par tête au maximum)
    for hd in heads:
        near = [dt for dt in dots
                if 0.6 * sp < dt["x"] - hd["x"] < 2.2 * sp
                and abs(dt["y"] - (hd["y"] + y0)) < 0.6 * sp]
        if near:
            near.sort(key=lambda d: d["x"])
            hd["dots"] = 1

    # ---- altérations → têtes (celle le plus proche à droite)
    for ac in accidentals:
        cands = [hd for hd in heads
                 if 0.4 * sp < hd["x"] - ac["x"] < 2.6 * sp
                 and abs(hd["y"] + y0 - ac["y"]) < 0.9 * sp]
        if cands:
            hd = min(cands, key=lambda d: d["x"])
            # dièse = 2 hampes verticales ; bémol = 1 hampe + boule.
            # (Anciennement : h > 1,35*w → « dièse » ; or un bémol est aussi
            # plus haut que large → les bémols passaient pour des dièses.)
            vruns = ac.get("vruns")
            if vruns is None:
                vruns = 2 if ac["h"] > 1.35 * ac["w"] else 1
            hd["alter"] = 1 if vruns >= 2 else -1

    # ---- notes finales
    notes: list[RawNote] = []
    for hd in heads:
        st = hd.get("stem")
        has_stem = hd.get("has_stem") or st is not None
        n_flags = hd.get("nflags", 0)
        n_beams = (1 if hd.get("beam_local") else 0) \
            + hd.get("nbeams_iso", 0)
        if not has_stem:
            if hd["filled"] and hd["h"] <= 1.6 * sp:
                continue                      # fragment de pause résiduel
            dur = 2.0                         # tête vidée sans queue = brève
        else:
            if n_flags >= 2:
                dur = 0.25
            elif n_flags == 1:
                dur = 0.5
            elif n_beams >= 2:
                dur = 0.25
            elif n_beams == 1:
                dur = 0.5
            else:
                dur = 1.0 if hd["filled"] else 2.0
        for _ in range(hd.get("dots", 0)):
            dur *= 1.5
        step = int(round((staff.y_bottom - y0 - hd["y"]) / (sp / 2)))
        local = hd.get("alter")
        if local is not None:
            midi = step_to_midi(step, clef) + local
        else:
            midi = step_to_midi(step, clef) \
                + ks_alter.get(step_letter(step, clef), 0)
        midi = max(21, min(108, midi))
        notes.append(RawNote(x=hd["x"], y=hd["y"], midi=midi,
                             duration=dur, staff=0))

    if debug is not None:
        for hd in heads:
            debug.append({"x": hd["x"], "y": hd["y"] + y0,
                          "w": hd.get("w", 0), "h": hd.get("h", 0),
                          "filled": hd.get("filled", False),
                          "hollow": hd.get("hollow", False),
                          "has_stem": hd.get("has_stem", False)})

    # temps cumulé par abscisse (accords = même x)
    notes.sort(key=lambda n: n.x)
    # accord = têtes au même x (within 0.3 espace) : même début,
    # durée commune = la PLUS GRANDE (règle de theorie_notation.md §2)
    t = 0.0
    i = 0
    n_notes = len(notes)
    while i < n_notes:
        j = i
        while (j + 1 < n_notes
               and notes[j + 1].x - notes[i].x <= 0.3 * sp):
            j += 1
        grp = notes[i:j + 1]
        grp_dur = max(g.duration for g in grp)
        for g in grp:
            g.start = t  # type: ignore[attr-defined]
        t += grp_dur
        i = j + 1
    return notes


def detect_clef(ink: np.ndarray, staff: Staff) -> str:
    """Détecte la clé d'une portée : « treble » (clé de sol) ou « bass »
    (clé de fa). Sert au regroupement des systèmes (voir recognize) : dans
    une mise en page voix + piano ou piano seul, la portée de basse clôt le
    grand staff ; une page tout-en-tréble est une suite de voix isolées.

    Discriminant retenu : la clé de fa porte DEUX points alignés
    verticalement, de part et d'autre de la 2e ligne en partant du haut
    (ligne de fa) ; la spirale de la clé de sol n'a pas cette paire. On ne
    regarde que la bande de gauche (6 espaces), lignes de portée retirées,
    et on exige que chaque point encadre VRAIMENT la ligne de fa
    (|écart| <= 1,2 espace) et reste dans la zone clé (1 à 5,5 espaces à
    droite du bord gauche). Sans ces bornes, des fragments de glyphes
    lointains (barre de mesure, paroles, têtes de notes) s'appariaient et
    donnaient des clés de fa fantômes ; en cas de doute, « treble ».
    """
    sp = staff.spacing
    y0 = max(0, staff.y_top - int(1.5 * sp))
    y1 = min(ink.shape[0], staff.y_bottom + int(1.5 * sp))
    x0 = staff.x_start
    x1 = min(ink.shape[1], staff.x_start + int(6.0 * sp))
    band = ink[y0:y1, x0:x1]
    line_ys = [ly - y0 for ly in staff.lines_y]
    band = remove_staff_lines(band, line_ys,
                              run_len=max(20, int(3.5 * sp)), sp=sp)
    f_y = staff.lines_y[1] - y0
    # candidats « point » : petits composés de la zone clé, encadrant la
    # ligne de fa. Les résidus du glyphe de la clé de fa (fils de 1 px ou
    # fragments h >= 13 px après retrait des lignes) sont écartés par le
    # plancher/plafond de taille.
    cands: list[tuple[float, float]] = []
    for comp in connected_components(band):
        ys, xs = comp[:, 0], comp[:, 1]
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        cx = float(xs.mean())
        cy = float(ys.mean())
        if 0.25 * sp <= h <= 1.3 * sp and 0.25 * sp <= w <= 1.3 * sp \
                and 1.0 * sp <= cx <= 5.5 * sp \
                and abs(cy - f_y) <= 0.9 * sp:
            cands.append((cx, cy))
    # un vrai point de clé de fa a son JUMEAU dans la colonne (même x, +-
    # 1 espace), de l'autre côté de la ligne de fa ; un fragment isolé ne
    # peut pas s'apparier et ne déclenche donc pas de fausse clé de fa.
    for cx_a, cy_a in cands:
        if cy_a >= f_y:
            continue
        for cx_b, cy_b in cands:
            if cy_b <= f_y:
                continue
            if abs(cx_a - cx_b) <= 1.0 * sp:
                return "bass"
    return "treble"

def brace_link(ink: np.ndarray, staves: list[Staff], i: int) -> bool:
    """True si une accolade (barre verticale) relie les portées i et i+1.

    L'accolade d'un grand staff est un trait continu qui s'étend sur toute
    la hauteur du système, dans la marge de gauche. On mesure la plus
    grande composante connexe de la bande de marge : si elle est HAUTE
    (>= 60 % de la hauteur du système) et LARGE (>= 12 px : l'accolade
    fusionne souvent avec les lignes de portée, alors qu'un filet de bord
    de page est étroit), c'est une accolade. Mesuré : accolades nettes
    >= 0,98, frontières de système <= 0,37.
    """
    x_left = min(staves[i].x_start, staves[i + 1].x_start)
    y0, y1 = int(staves[i].y_top) - 4, int(staves[i + 1].y_bottom) + 4
    # une accolade ne relie jamais deux portées éloignées : au-delà de
    # 20 espaces, c'est un changement de système (sinon une composante
    # verticale de marge, longue, donnait une fausse accolade).
    gap = staves[i + 1].y_top - staves[i].y_bottom
    sp = (staves[i].spacing + staves[i + 1].spacing) / 2
    if sp > 0 and gap > 20 * sp:
        return False
    x0, x1 = max(0, int(x_left) - 70), int(x_left) + 120
    sub = ink[y0:y1 + 1, x0:x1]
    h, w = sub.shape
    if h <= 0 or w <= 0:
        return False
    seen = np.zeros_like(sub, dtype=bool)
    best = 0
    for yy in range(h):
        for xx in range(w):
            if sub[yy, xx] and not seen[yy, xx]:
                stack = [(yy, xx)]
                seen[yy, xx] = True
                ymin = ymax = yy
                xmin = xmax = xx
                while stack:
                    cy, cx = stack.pop()
                    ymin = min(ymin, cy)
                    ymax = max(ymax, cy)
                    xmin = min(xmin, cx)
                    xmax = max(xmax, cx)
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1),
                                   (1, 1), (1, -1), (-1, 1), (-1, -1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and sub[ny, nx] \
                                and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                if (ymax - ymin + 1) >= 0.6 * h and (xmax - xmin + 1) >= 12:
                    best = max(best, ymax - ymin + 1)
    return best > 0


def recognize(ink: np.ndarray, staves: list[Staff], clef: str = "treble",
              debug: list | None = None, force_pair: bool = False) -> Score:
    """ Reconnaît toutes les portées et les organise en systèmes
    (portées simultanées jouées ensemble, systèmes lus à la suite).

    Le paramètre `clef` est conservé pour compatibilité d'API : la clé de
    chaque portée est désormais détectée automatiquement (detect_clef), ce
    qui corrigait aussi la lecture des portées de basse comme des portées
    de clé de sol.
    """
    score = Score()
    if not staves:
        return score

    # Regroupement des portées en systèmes par TRANSITIONS DE CLÉ. L'ancien
    # seuil d'écart vertical (14 écarts) échouait sur les mises en page
    # « voix + piano » : l'écart mélodie→piano (paroles entre les deux,
    # ~12-13 écarts) ressemblait à l'écart entre systèmes, donc toute la
    # page finissait en UN seul système et la voix 0 ne gardait que la
    # première portée. Règle structurelle (voix+piano, piano seul, voix
    # seule) :
    #   - tréble→basse : même système (grand staff du piano) ;
    #   - basse→tréble : frontière de système ;
    #   - tréble→tréble : même système si la portée suivante est basse
    #     (mélodie→clé de sol du piano) OU si l'écart vertical est petit
    #     (<= 10 écarts : mélodie→piano sans paroles, ou portée de basse
    #     mal détectée) ; sinon frontière (voix seule, écarts >= 13,7).
    #   - page sans aucune clé de fa : tréble→tréble fusionnée si l'écart
    #     est <= 8 écarts (systèmes de 2 portées « voix + voix » d'un scan
    #     monodique ; les frontières de système y sont >= 9,9 écarts).
    # Cues structurelles supplémentaires :
    #   - accolade (brace_link) entre i et i+1 : même système, sauf
    #     transition basse→tréble (qui est une frontière de système) ;
    #   - force_pair : l'utilisateur précise que le morceau est en double
    #     portée → portées fusionnées par paires consécutives.
    clefs = [detect_clef(ink, s) for s in staves]
    sp_med = float(np.median([s.spacing for s in staves])) if staves else 10.0
    # Garde « page multi-voix » : la règle de l'écart petit ci-dessous est
    # réservée aux pages où une clé de fa a été détectée. Sur une page
    # monovoix (chant seul, scan), les frontières de système sont aussi
    # serrées (4,9-11,5 écarts) que les écarts internes d'un grand staff :
    # la garde évite de fusionner deux systèmes voisins.
    has_bass = any(c == "bass" for c in clefs)
    # Pages SANS clé de fa (scan « A la claire fontaine » : 4 systèmes de
    # 2 portées, toutes en clé de sol) : les écarts internes d'un VRAI
    # système à 2 portées (accolade) sont ~5 écarts ; les paires non
    # accolées (fin d'un morceau précédent) sont plus lâches (~7,3) ; les
    # frontières de système sont >= 9,9. Seuil serré de 6 écarts : en
    # dessous deux portées tréble forment UN système, au-dessus deux
    # systèmes successifs.
    TIGHT_GAP = 6.0
    # Réparation ponctuelle des clés de fa manquées (voir ci-dessus) :
    # portée tréble accolée à une tréble par <= 10 écarts, sans basse
    # immédiate en dessous (le lookahead du regroupement couvre ce cas) et
    # sur page multi-voix. Mesuré : swallows, portée de basse finale dont
    # les lignes de portée détectées sont faussées par un fil parasite.
    if has_bass:
        for i in range(1, len(staves)):
            if clefs[i - 1] == "treble" and clefs[i] == "treble" \
                    and staves[i].y_top - staves[i - 1].y_bottom \
                    <= 10.0 * sp_med \
                    and (i + 1 >= len(clefs) or clefs[i + 1] != "bass"):
                clefs[i] = "bass"
    if force_pair:
        # « morceau en double portée » : paires consécutives [0,1],[2,3]…
        systems = [[i, i + 1] for i in range(0, len(staves) - 1, 2)]
        if len(staves) % 2:
            systems.append([len(staves) - 1])
    else:
        braces = [brace_link(ink, staves, i) for i in range(len(staves) - 1)]
        systems = [[0]]
        for i in range(1, len(staves)):
            a, b = clefs[i - 1], clefs[i]
            gap = staves[i].y_top - staves[i - 1].y_bottom
            internal = (a == "treble" and b == "bass") or (
                a == "treble" and b == "treble"
                and (i + 1 < len(clefs) and clefs[i + 1] == "bass"
                     or has_bass and gap <= 10.0 * sp_med
                     or not has_bass and gap <= TIGHT_GAP * sp_med)) or (
                braces[i - 1] and not (a == "bass" and b == "treble"))
            if internal:
                systems[-1].append(i)
            else:
                systems.append([i])
    score.systems = [list(s) for s in systems]

    offset = 0.0
    for sys_staves in systems:
        raws = [recognize_staff(ink, staves[si], clefs[si], debug)
                for si in sys_staves]
        # Synchronisation inter-portées par abscisse commune : dans une
        # partition gravée la position horizontale est proportionnelle au
        # temps, donc deux notes au même x (toutes portées confondues)
        # débutent au même instant. L'ancien schéma cumulait les durées
        # séparément par portée : silences non reconnus et durées mal lues
        # compressaient une portée sur l'autre (« les 2 portées ne sont
        # pas synchronisées »). L'échelle x→beats du système est calée sur
        # la timeline cumulée la plus longue (la portée la plus « pleine »
        # donne la vraie longueur du système).
        sys_len = max((max(n.start + n.duration for n in raw) if raw else 0.0)
                      for raw in raws)
        xs = [n.x for raw in raws for n in raw]
        scale = 0.0
        x_min = 0.0
        if xs and sys_len > 0:
            x_min = min(xs)
            scale = sys_len / max(max(xs) - x_min, 1.0)
        for voice, raw in enumerate(raws):
            for n in raw:
                start = (offset + (n.x - x_min) * scale if scale
                         else offset + getattr(n, "start", 0.0))
                score.add(Note(midi=n.midi, start=start,
                               duration=n.duration, voice=voice))
        offset += max(sys_len, 1.0)
    return score