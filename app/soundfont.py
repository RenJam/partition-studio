"""Rendu audio par SoundFont via FluidSynth (moteur externe).

Remplace le synthétiseur additif simple (app/synth.py) par un rendu
d'échantillons : le score est exporté en MIDI puis rendu en WAV par
FluidSynth avec une banque de sons .sf2 (par défaut GeneralUser GS,
S. Christian Collins, licence libre).

Recherche de FluidSynth :
    1. variable d'environnement FLUIDSYNTH_EXE
    2. tools/fluidsynth/**/bin/fluidsynth.exe (installé avec le projet)
    3. `fluidsynth` dans le PATH
Recherche de la soundbank :
    1. chemin passé en argument (choix utilisateur)
    2. variable d'environnement PARTITION_STUDIO_SOUNDFONT
    3. tools/soundfonts/*.sf2 du projet (GeneralUser GS en priorité)

Si l'un des deux est introuvable, render_wav lève RuntimeError et
l'appelant peut retomber sur app/synth.render_wav.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .score import Score

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_RATE = 44100

# Liste General MIDI (128 programmes, numéros GM standards, noms français).
# Utilisée par l'interface pour choisir l'instrument de chaque voix.
GM_INSTRUMENTS: list[tuple[int, str]] = [
    (0, "Piano"), (1, "Piano brillant"), (2, "Piano électrique"),
    (3, "Piano bar"), (4, "Piano électrique 1"), (5, "Piano électrique 2"),
    (6, "Clavecin"), (7, "Clavinet"), (8, "Célesta"), (9, "Carillon"),
    (10, "Boîte à musique"), (11, "Vibraphone"), (12, "Marimba"),
    (13, "Xylophone"), (14, "Cloches tubulaires"), (15, "Dulcimer"),
    (16, "Orgue à tirants"), (17, "Orgue percussif"), (18, "Orgue rock"),
    (19, "Orgue de chœur"), (20, "Orgue à anche"), (21, "Accordéon"),
    (22, "Harmonica"), (23, "Accordéon tango"), (24, "Guitare nylon"),
    (25, "Guitare métallique"), (26, "Guitare jazz"), (27, "Guitare clean"),
    (28, "Guitare muette"), (29, "Guitare saturée"), (30, "Guitare distordue"),
    (31, "Harmoniques de guitare"), (32, "Basse acoustique"),
    (33, "Basse doigté"), (34, "Basse médiator"), (35, "Basse sans frettes"),
    (36, "Slap basse 1"), (37, "Slap basse 2"), (38, "Basse synthé 1"),
    (39, "Basse synthé 2"), (40, "Violon"), (41, "Alto"), (42, "Violoncelle"),
    (43, "Contrebasse"), (44, "Cordes trémolo"), (45, "Cordes pizzicato"),
    (46, "Harpe"), (47, "Timbales"), (48, "Ensemble de cordes 1"),
    (49, "Ensemble de cordes 2"), (50, "Cordes synthé 1"),
    (51, "Cordes synthé 2"), (52, "Chœur « ah »"), (53, "Voix « ooh »"),
    (54, "Voix synthé"), (55, "Coup d'orchestre"), (56, "Trompette"),
    (57, "Trombone"), (58, "Tuba"), (59, "Trompette sourdine"),
    (60, "Cor d'harmonie"), (61, "Section de cuivres"),
    (62, "Cuivres synthé 1"), (63, "Cuivres synthé 2"),
    (64, "Saxophone soprano"), (65, "Saxophone alto"),
    (66, "Saxophone ténor"), (67, "Saxophone baryton"), (68, "Hautbois"),
    (69, "Cor anglais"), (70, "Basson"), (71, "Clarinette"),
    (72, "Piccolo"), (73, "Flûte"), (74, "Flûte à bec"),
    (75, "Flûte de Pan"), (76, "Bouteille soufflée"), (77, "Shakuhachi"),
    (78, "Sifflet"), (79, "Ocarina"), (80, "Solo synthé 1 (carré)"),
    (81, "Solo synthé 2 (scie)"), (82, "Solo synthé 3 (calliope)"),
    (83, "Solo synthé 4 (chiff)"), (84, "Solo synthé 5 (charang)"),
    (85, "Solo synthé 6 (voix)"), (86, "Solo synthé 7 (quintes)"),
    (87, "Solo synthé 8 (basse+solo)"), (88, "Nappe 1 (new age)"),
    (89, "Nappe 2 (chaude)"), (90, "Nappe 3 (polysynth)"),
    (91, "Nappe 4 (chœur)"), (92, "Nappe 5 (archet)"),
    (93, "Nappe 6 (métallique)"), (94, "Nappe 7 (halo)"),
    (95, "Nappe 8 (balayage)"), (96, "Effet 1 (pluie)"),
    (97, "Effet 2 (bande originale)"), (98, "Effet 3 (cristal)"),
    (99, "Effet 4 (atmosphère)"), (100, "Effet 5 (luminosité)"),
    (101, "Effet 6 (gobelins)"), (102, "Effet 7 (échos)"),
    (103, "Effet 8 (sci-fi)"), (104, "Sitar"), (105, "Banjo"),
    (106, "Shamisen"), (107, "Koto"), (108, "Kalimba"),
    (109, "Cornemuse"), (110, "Violon folk"), (111, "Shehnai"),
    (112, "Clochette"), (113, "Agogo"), (114, "Steel drums"),
    (115, "Clave de bois"), (116, "Tam-tam taiko"),
    (117, "Tom mélodique"), (118, "Batterie synthé"),
    (119, "Cymbale inversée"), (120, "Bruit de touche guitare"),
    (121, "Souffle"), (122, "Rivage"), (123, "Oiseau"),
    (124, "Sonnerie de téléphone"), (125, "Hélicoptère"),
    (126, "Applaudissements"), (127, "Coup de feu"),
]

# nom -> numéro de programme GM
GM_PROGRAMS: dict[str, int] = {name: prog for prog, name in GM_INSTRUMENTS}


def find_fluidsynth() -> str | None:
    """Chemin de l'exécutable FluidSynth, ou None."""
    exe = os.environ.get("FLUIDSYNTH_EXE")
    if exe and Path(exe).is_file():
        return exe
    root = PROJECT_ROOT / "tools" / "fluidsynth"
    if root.is_dir():
        for p in sorted(root.rglob("fluidsynth.exe")):
            return str(p)
    return shutil.which("fluidsynth")


def find_soundfont(preferred: str | None = None) -> str | None:
    """Chemin d'une banque .sf2, ou None."""
    if preferred and Path(preferred).is_file():
        return preferred
    env = os.environ.get("PARTITION_STUDIO_SOUNDFONT")
    if env and Path(env).is_file():
        return env
    root = PROJECT_ROOT / "tools" / "soundfonts"
    if root.is_dir():
        banks = sorted(root.glob("*.sf2"))
        for p in banks:
            if "generaluser" in p.name.lower():
                return str(p)
        if banks:
            return str(banks[0])
    return None


def is_available(preferred: str | None = None) -> bool:
    """True si FluidSynth ET une soundbank sont disponibles."""
    return (find_fluidsynth() is not None
            and find_soundfont(preferred) is not None)


def render_wav(score: Score, path: str, soundfont: str | None = None,
               sr: int = SAMPLE_RATE, timeout: int = 600) -> float:
    """Rend le score en WAV via FluidSynth + SoundFont.

    Retourne la durée en secondes. Lève RuntimeError si FluidSynth ou
    la banque est introuvable, ou si le rendu échoue.
    """
    fs = find_fluidsynth()
    if fs is None:
        raise RuntimeError(
            "fluidsynth introuvable (FLUIDSYNTH_EXE ou tools/fluidsynth)")
    sf = find_soundfont(soundfont)
    if sf is None:
        raise RuntimeError(
            "aucune soundbank .sf2 (PARTITION_STUDIO_SOUNDFONT ou "
            "tools/soundfonts)")
    with tempfile.TemporaryDirectory(prefix="sf_render_") as td:
        mid = os.path.join(td, "score.mid")
        score.to_midi(mid)
        cmd = [fs, "-ni", "-r", str(sr), "-F", path, sf, mid]
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if proc.returncode != 0 or not os.path.isfile(path):
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(
                f"fluidsynth a échoué (code {proc.returncode}) : "
                f"{err[-400:]}")
        # sécurité : un WAV vide (MIDI mal formé, rendu avorté) doit faire
        # retomber l'appelant sur le synthétiseur interne
        import wave
        try:
            with wave.open(path, "rb") as w:
                frames = w.getnframes()
        except Exception:  # noqa: BLE001
            frames = 0
        if frames < sr // 2:
            raise RuntimeError(
                "fluidsynth a produit un WAV vide ou trop court "
                f"({frames} trames)")
    return score.total_beats() * 60.0 / max(1, score.tempo)