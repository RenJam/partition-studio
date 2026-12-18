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


def transcribe_all(image: str, outdir: str | None = None,
                   home: str | None = None, timeout: int = 600) -> list[str]:
    """Lance Audiveris sur `image` et retourne TOUS les MusicXML (.xml)
    produits, dans l'ordre.

    Audiveris découpe parfois une page en plusieurs « scores » (systems
    indentés, groupes séparés, pages multiples…) et exporte un .mxl par
    score : il faut les lire et les fusionner tous, sinon on ne conserve
    qu'une fraction de la partition (observé sur les scans photo où le
    premier .mxl ne contenait que 2 notes)."""
    java, appdir = _find_java(Path(home) if home else None)
    out = Path(outdir) if outdir else Path(tempfile.mkdtemp(prefix="audiveris_"))
    out.mkdir(parents=True, exist_ok=True)

    cmd = [java, "-cp", str(appdir / "*"),
           "org.audiveris.omr.Main", "-batch", "-export",
           "-output", str(out), image]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout, errors="replace")
    if proc.returncode not in (0, 1):
        raise AudiverisError("Audiveris a echoue :\n" + proc.stderr[-2000:])

    mxls = sorted(out.glob("*.mxl"))
    if not mxls:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip()[-1500:]
        raise AudiverisError("Aucun .mxl produit par Audiveris."
                             + (f"\nDernière sortie Java :\n{tail}"
                                if tail else ""))
    # décompresse chaque .mxl (zip) pour récupérer son .xml
    xmls: list[str] = []
    for mxl in mxls:
        with zipfile.ZipFile(mxl) as z:
            names = [n for n in z.namelist() if n.endswith(".xml")
                     and not n.startswith("META-INF")]
            if not names:
                continue
            z.extract(names[0], out)
            xmls.append(str(out / names[0]))
    if not xmls:
        raise AudiverisError(".mxl sans MusicXML.")
    return xmls


def transcribe(image: str, outdir: str | None = None,
               home: str | None = None, timeout: int = 600) -> str:
    """Lance Audiveris et retourne le chemin du PREMIER MusicXML (.xml).
    Pour récupérer tous les scores d'une page, utiliser `transcribe_all`."""
    return transcribe_all(image, outdir=outdir, home=home, timeout=timeout)[0]