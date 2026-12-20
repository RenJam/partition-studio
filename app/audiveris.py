"""Pont vers le moteur OMR Audiveris (batch, sans interface graphique).

Audiveris lit l'image et produit un MusicXML (.mxl). Ce module lance la
reconnaissance en ligne de commande puis retourne le chemin du MusicXML décompressé.

L'installation d'Audiveris doit contenir :
    <home>/runtime/bin/java(.exe)   JRE embarque (ou un java systeme)
    <home>/app/*.jar                audiveris.jar + dependances
On peut la definir via --audiveris-home ou la variable d'environnement
AUDIVERIS_HOME. A defaut, on tente un `audiveris` present dans le PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


class AudiverisError(RuntimeError):
    pass


def _find_java(home: Path | None) -> tuple[str, Path]:
    """Retourne (executable_java, dossier_app)."""
    candidates: list[Path] = []
    if home is not None:
        candidates.append(Path(home))
    env = os.environ.get("AUDIVERIS_HOME")
    if env:
        candidates.append(Path(env))
    for c in candidates:
        for jname in ("java.exe", "java"):
            j = c / "runtime" / "bin" / jname
            if j.exists():
                return str(j), c / "app"
        # java systeme + app a cote
        if (c / "app").exists():
            sysjava = shutil.which("java")
            if sysjava:
                return sysjava, c / "app"
    raise AudiverisError(
        "Audiveris introuvable : indiquez --audiveris-home ou AUDIVERIS_HOME "
        "(dossier contenant runtime/ et app/).")


def _upscale_if_small(image: str, min_interline: int = 15) -> str:
    """Retourne le chemin de l'image à envoyer à Audiveris.

    Audiveris exige un espacement d'au moins ~15 px entre les lignes de
    portée pour détecter portées et têtes de notes de façon fiable. Si
    l'image est trop petite (rendu PDF basse résolution, recadrage
    serré…), on l'agrandit pour atteindre ~20 px d'interligne."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:  # pragma: no cover
        return image
    a = np.asarray(Image.open(image).convert("L"))
    dark = (a < 160).sum(axis=1)
    rows = np.where(dark > a.shape[1] * 0.4)[0]
    if rows.size < 5:
        return image
    # regrouper les lignes contiguës en centres de lignes de portée
    centers: list[float] = []
    start = prev = int(rows[0])
    for y in rows[1:]:
        y = int(y)
        if y - prev > 3:
            centers.append((start + prev) / 2)
            start = y
        prev = y
    centers.append((start + prev) / 2)
    if len(centers) < 2:
        return image
    diffs = np.diff(centers)
    diffs = diffs[diffs > 3]
    if diffs.size == 0:
        return image
    interline = float(np.median(diffs))
    if interline >= min_interline:
        return image
    factor = min(4, max(2, int(round(20 / interline))))
    im = Image.open(image)
    big = im.resize((im.width * factor, im.height * factor), Image.LANCZOS)
    outdir = tempfile.mkdtemp(prefix="audiveris_up_")
    path = os.path.join(outdir, os.path.basename(image))
    big.save(path)
    return path


def _count_notes(xml_paths: list[str]) -> int:
    """Nombre de <note> dans les MusicXML (comptage rapide, sans parser)."""
    total = 0
    for x in xml_paths:
        try:
            with open(x, encoding="utf-8", errors="replace") as f:
                total += f.read().count("<note")
        except OSError:
            pass
    return total


def _run_attempt(java: str, appdir: Path, image: str, timeout: int,
                 ) -> tuple[list[str], str | None]:
    """Une passe Audiveris sur `image`. Retourne (xmls, erreur)."""
    out = Path(tempfile.mkdtemp(prefix="audiveris_"))
    # heap explicite : sans cela, Audiveris peut tomber en
    # OutOfMemoryError sur certaines images et interrompre la
    # transcription en cours de route (quelques notes seulement).
    cmd = [java, "-Xmx4G", "-cp", str(appdir / "*"),
           "org.audiveris.omr.Main", "-batch", "-export",
           "-output", str(out), image]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired:
        return [], "Audiveris : timeout."
    if proc.returncode not in (0, 1):
        return [], "Audiveris a echoue :\n" + proc.stderr[-2000:]
    # décompresse chaque .mxl (zip) pour récupérer son .xml
    xmls: list[str] = []
    for mxl in sorted(out.glob("*.mxl")):
        with zipfile.ZipFile(mxl) as z:
            names = [n for n in z.namelist() if n.endswith(".xml")
                     and not n.startswith("META-INF")]
            if not names:
                continue
            z.extract(names[0], out)
            xmls.append(str(out / names[0]))
    if not xmls:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip()[-1500:]
        return [], ("Aucun .mxl produit par Audiveris."
                    + (f"\nDernière sortie Java :\n{tail}" if tail else ""))
    return xmls, None


def transcribe_all(image: str, outdir: str | None = None,
                   home: str | None = None, timeout: int = 600) -> list[str]:
    """Lance Audiveris sur `image` et retourne TOUS les MusicXML (.xml)
    produits, dans l'ordre.

    Audiveris découpe parfois une page en plusieurs « scores » (systems
    indentés, groupes séparés, pages multiples…) et exporte un .mxl par
    score : il faut les lire et les fusionner tous, sinon on ne conserve
    qu'une fraction de la partition (observé sur les scans photo où le
    premier .mxl ne contenait que 2 notes).

    Stratégie robuste : on tente d'abord l'image d'origine ; si Audiveris
    échoue (aucun .mxl, plantage) ou ne reconnaît presque rien (< 5 notes),
    on retente avec l'image agrandie par `_upscale_if_small` et on garde le
    meilleur résultat. L'agrandissement systématique casserait les pages
    déjà lisibles (export raté sur les très grandes images)."""
    java, appdir = _find_java(Path(home) if home else None)
    candidates = [image]
    upscaled = _upscale_if_small(image)
    if upscaled != image:
        candidates.append(upscaled)

    best: list[str] = []
    best_notes = -1
    last_err: str | None = None
    for cand in candidates:
        xmls, err = _run_attempt(java, appdir, cand, timeout)
        if err:
            last_err = err
            continue
        notes = _count_notes(xmls)
        if notes > best_notes:
            best, best_notes = xmls, notes
        if notes >= 5:
            return best
        last_err = f"Audiveris n'a reconnu que {notes} note(s)."
    if best:
        return best
    raise AudiverisError(last_err or "Aucun MusicXML produit par Audiveris.")


def transcribe(image: str, outdir: str | None = None,
               home: str | None = None, timeout: int = 600) -> str:
    """Lance Audiveris et retourne le chemin du PREMIER MusicXML (.xml).
    Pour récupérer tous les scores d'une page, utiliser `transcribe_all`."""
    return transcribe_all(image, outdir=outdir, home=home, timeout=timeout)[0]