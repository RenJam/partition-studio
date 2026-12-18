# -*- coding: utf-8 -*-
"""Harnais de test : compare le moteur OMR aux MIDI de référence.

Pour chaque pièce du corpus (Mutopia) :
  1. rend le score.pdf en niveaux de gris (200 dpi), page par page :
     la musique continue d'une page à l'autre (décalage cumulé), la
     pièce ENTIÈRE est donc comparée au reference.mid complet,
  2. détecte les portées, reconnaît les notes,
  3. extrait la mélodie (portée du haut = voix 0 de chaque système),
  4. la compare à la piste mélodie du reference.mid.

Cas spécial : le scan utilisateur « à la claire fontaine » comparé à la
transcription manuscrite ref_claire_fontaine.mid (+ recherche de motif).

Usage :
    python tests/harness.py            # tous les morceaux
    python tests/harness.py --debug    # + images de débogage dans tests/debug/
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "base_connaissance" / "tools"))

import numpy as np  # noqa: E402

from app.preprocess import load_gray, deskew_and_binarize  # noqa: E402
from app.score import Note  # noqa: E402
from app.staff import detect_staves  # noqa: E402
from app import omr  # noqa: E402
import midi_lib  # noqa: E402

CORPUS = ROOT / "base_connaissance" / "corpus"
DURATIONS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]


def nearest_duration(d: float) -> float:
    return min(DURATIONS, key=lambda x: abs(x - d))


def lcs_len(a: list[int], b: list[int]) -> int:
    """Longueur de la plus longue sous-suite commune (suite de hauteurs)."""
    if not a or not b:
        return 0
    # limite la mémoire : O(min(n,m)) avec deux lignes
    if len(b) > len(a):
        a, b = b, a
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j + 1] + 1 if x == y
                       else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def contains_subsequence(seq: list[int], motif: list[int]) -> bool:
    it = iter(seq)
    return all(any(x == m for x in it) for m in motif)


def _page_gray(doc, pno: int, max_width: int = 2400) -> np.ndarray:
    """Rend la page pno d'un document pymupdf en niveaux de gris (même
    traitement que load_gray, qui ne rend que la page 0)."""
    from PIL import Image as PILImage
    pix = doc[pno].get_pixmap(dpi=200)
    img = PILImage.frombytes("RGB", (pix.width, pix.height), pix.samples)
    img = img.convert("L")
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, int(img.height * ratio))),
                         PILImage.LANCZOS)
    return np.asarray(img, dtype=np.uint8)


def engine_melody(pdf_or_img: str, clef: str = "treble", debug_dir: Path | None = None,
                  name: str = ""):
    """Rendu → portées → reconnaissance → notes de la voix 0 (mélodie).

    Les PDF multi-pages sont lus page par page : chaque page continue la
    musique de la précédente (décalage temporel cumulé), ce qui permet de
    comparer la pièce ENTIÈRE au reference.mid complet. Les images de
    débogage ne couvrent que la page 1.
    """
    path = str(pdf_or_img)
    if path.lower().endswith(".pdf"):
        import pymupdf
        doc = pymupdf.open(path)
        pages = list(range(doc.page_count))
    else:
        doc = None
        pages = [0]
    offset = 0.0
    notes: list = []
    staves: list = []
    score = None
    for pno in pages:
        gray = _page_gray(doc, pno) if doc is not None else load_gray(path)
        ink, _angle = deskew_and_binarize(gray)
        page_staves = detect_staves(ink)
        debug = [] if (debug_dir and pno == 0) else None
        page_score = omr.recognize(ink, page_staves, clef=clef, debug=debug)
        if debug_dir and debug:
            debug_dir.mkdir(parents=True, exist_ok=True)
            from app.cli import draw_debug
            draw_debug(ink, page_staves, debug,
                       str(debug_dir / f"{name}_debug.png"))
        if not staves:
            staves, score = page_staves, page_score
        page_len = max((n.start + n.duration for n in page_score.notes),
                       default=0.0)
        for n in page_score.notes:
            if n.voice == 0:
                notes.append(Note(midi=n.midi, start=n.start + offset,
                                  duration=n.duration, voice=0))
        offset += max(page_len, 1.0)
    notes.sort(key=lambda n: n.start)
    return notes, staves, score


def compare(engine_notes, ref_track, label: str, motif: list[int] | None = None) -> dict:
    eng_p = [n.midi for n in engine_notes]
    ref_p = [p for _, _, p, _ in ref_track.notes]
    res: dict = {"label": label, "engine_notes": len(eng_p),
                 "ref_notes": len(ref_p)}
    if not eng_p:
        res.update({"statut": "ECHEC (aucune note reconnue)"})
        return res
    if not ref_p:
        res.update({"statut": "référence vide ?"})
        return res

    # 1. alignement par index sur les premières notes
    n = min(len(eng_p), len(ref_p), 60)
    exact = sum(1 for i in range(n) if eng_p[i] == ref_p[i])
    near = sum(1 for i in range(n) if abs(eng_p[i] - ref_p[i]) <= 1)
    off2 = sum(1 for i in range(n) if abs(eng_p[i] - ref_p[i]) == 2)
    res["align_index"] = {"n": n, "exact": exact, "exact_pct": round(100 * exact / n, 1),
                          "±1_pct": round(100 * near / n, 1), "±2_pct": round(100 * off2 / n, 1)}

    # 2. sous-suite commune (robuste aux notes manquantes/ajoutées)
    l = lcs_len(eng_p[:120], ref_p[:120])
    res["lcs"] = {"longueur": l, "pct_ref": round(100 * l / min(len(ref_p), 120), 1)}

    # 3. durées (sur l'alignement par index)
    dur_ok = 0
    for i in range(n):
        if eng_p[i] == ref_p[i]:
            if nearest_duration(engine_notes[i].duration) == nearest_duration(ref_track.notes[i][1]):
                dur_ok += 1
    res["durees_ok_pct"] = round(100 * dur_ok / max(1, exact), 1) if exact else 0.0

    # 4. étendue
    res["portee_engine"] = [min(eng_p), max(eng_p)]
    res["portee_ref"] = [min(ref_p), max(ref_p)]

    # 5. motif éventuel
    if motif:
        res["motif"] = {"cible": motif, "trouve": contains_subsequence(eng_p, motif)}

    # verdict grossier
    score = res["lcs"]["pct_ref"]
    res["statut"] = ("OK" if score >= 80 else
                     "MÉDIocre" if score >= 50 else "MAUVAIS")
    return res


def run_piece(piece: dict, debug_dir: Path | None) -> dict:
    slug = piece["slug"]
    pdf = CORPUS / slug / "score.pdf"
    mid = CORPUS / slug / "reference.mid"
    t0 = time.time()
    try:
        eng, staves, score = engine_melody(str(pdf), debug_dir=debug_dir, name=slug)
        tracks, _ = midi_lib.parse_midi(str(mid))
        ref = midi_lib.melody_track(tracks, piece.get("melody_track"))
        res = compare(eng, ref, slug, piece.get("motif"))
        res["portees_detectees"] = len(staves)
    except Exception as exc:  # noqa: BLE001
        res = {"label": slug, "statut": f"ERREUR: {exc}"}
    res["secondes"] = round(time.time() - t0, 1)
    return res


def run_scan(debug_dir: Path | None) -> dict:
    pdf = ROOT / "a_la_claire_fontaine.pdf"
    mid = ROOT / "base_connaissance" / "ref_claire_fontaine.mid"
    motif = [65, 65, 69, 69, 67, 69, 67]  # Fa4 Fa4 La4 La4 Sol4 La4 Sol4
    t0 = time.time()
    try:
        eng, staves, score = engine_melody(str(pdf), debug_dir=debug_dir,
                                           name="claire_fontaine")
        tracks, _ = midi_lib.parse_midi(str(mid))
        ref = midi_lib.melody_track(tracks, 0)
        res = compare(eng, ref, "a_la_claire_fontaine (scan)", motif)
        res["portees_detectees"] = len(staves)
    except Exception as exc:  # noqa: BLE001
        res = {"label": "a_la_claire_fontaine (scan)", "statut": f"ERREUR: {exc}"}
    res["secondes"] = round(time.time() - t0, 1)
    return res


def main() -> int:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    debug_dir = ROOT / "tests" / "debug" if "--debug" in sys.argv else None

    results = []
    for piece in manifest["pieces"]:
        print(f"-> {piece['slug']} ...", flush=True)
        results.append(run_piece(piece, debug_dir))
    print("-> a_la_claire_fontaine (scan) ...", flush=True)
    results.append(run_scan(debug_dir))

    print("\n=== RÉSULTATS ===")
    for r in results:
        line = f"{r['label']:35s} {r['statut']:>22s}"
        if "lcs" in r:
            line += (f"  LCS={r['lcs']['pct_ref']:5.1f}%  "
                     f"align={r['align_index']['exact_pct']:5.1f}%  "
                     f"notes {r['engine_notes']}/{r['ref_notes']}  "
                     f"portées={r.get('portees_detectees', '?')}  "
                     f"{r['secondes']}s")
            if "motif" in r:
                line += f"  motif={'TROUVÉ' if r['motif']['trouve'] else 'ABSENT'}"
        print(line)

    out = ROOT / "tests" / "report_latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print(f"\nRapport écrit : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())