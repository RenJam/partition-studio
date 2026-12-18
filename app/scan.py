"""Acquisition d'images depuis un scanner via WIA (Windows Image Acquisition).

WIA est l'API de scan native de Windows : tout scanner reconnu par
« Windows Fax et Scanner » est accessible ici. Le module n'exige `pywin32`
qu'au moment du scan (import différé) ; sans lui, une `ScanError` explicite
est levée au lieu de planter l'application.

Réglages appliqués au pilote (propriétés WIA nommées, chaque pilote étant
libre de les supporter — les absences sont simplement ignorées) :
  - « Data Type »        : couleur / niveaux de gris / noir et blanc (seuil)
  - « Horizontal/Vertical Resolution » : résolution en dpi
  - « Brightness » / « Contrast »      : éclairage (échelle -100..100 -> ±1000)
  - redressement automatique           : si le pilote le propose

Repli : si « use_wizard » est activé et que le scan direct échoue,
l'assistant Windows (ShowAcquireImage) est lancé automatiquement.

Limite connue : un chargeur multi-pages renvoie une seule image par appel
`Transfer()` ; scanner plusieurs pages = plusieurs appels (l'application
propose alors d'ajouter les pages au document).
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

# Valeurs de la propriété WIA « Data Type » (WIA_DATA_*)
DATA_THRESHOLD = 0     # noir et blanc (seuil) — idéal texte/portées pures
DATA_DITHER = 1        # noir et blanc (tramage)
DATA_GRAYSCALE = 2     # niveaux de gris — recommandé pour l'OMR
DATA_COLOR = 3         # couleur

MODES = {
    "couleur": DATA_COLOR,
    "gris": DATA_GRAYSCALE,
    "noir_blanc": DATA_THRESHOLD,
}

# Intentions pour l'assistant Windows (WiaImageIntent)
_INTENT = {"couleur": 1, "gris": 2, "noir_blanc": 4}
_WIA_FORMAT_UNSPECIFIED = "{00000000-0000-0000-0000-000000000000}"
_BIAS_MAX_QUALITY = 131072  # WiaImageBias maximize_quality


class ScanError(RuntimeError):
    """Erreur d'acquisition (pas de scanner, WIA absent, scan annulé…)."""


@dataclass
class ScanSettings:
    """Réglages d'un scan. Les valeurs par défaut sont optimisées pour la
    reconnaissance de portées : 300 dpi, niveaux de gris."""
    device_index: int = 0
    dpi: int = 300
    mode: str = "gris"            # "couleur" | "gris" | "noir_blanc"
    brightness: int = 0           # -100..100
    contrast: int = 0             # -100..100
    auto_deskew: bool = True
    use_wizard: bool = False      # repli automatique sur l'assistant
                                  # Windows si le scan direct échoue


def _com():
    try:
        import win32com
        import win32com.client  # noqa: F401  (enregistre l'extension COM)
    except ImportError as e:
        raise ScanError(
            "Le scan nécessite 'pywin32' : installez-le avec "
            "'pip install pywin32'.") from e
    return win32com


def list_scanners() -> list[dict]:
    """Retourne [{"index": i, "name": nom}, ...] pour les scanners WIA.
    Liste vide si aucun scanner n'est branché/installé."""
    win32com = _com()
    try:
        dm = win32com.client.Dispatch("WIA.DeviceManager")
    except Exception as e:  # noqa: BLE001
        raise ScanError(f"WIA indisponible sur ce poste : {e}") from e
    out: list[dict] = []
    for info in dm.DeviceInfos:
        try:
            if int(info.Type) != 1:      # 1 = scanner (2 caméra, 3 vidéo)
                continue
            name = str(info.Properties("Name").Value)
        except Exception:  # noqa: BLE001
            continue
        out.append({"index": len(out), "name": name})
    return out


def _find_prop(item, *names):
    """Retourne la propriété WIA dont le nom correspond (d'abord égalité
    exacte, puis contenu), ou None."""
    try:
        props = list(item.Properties)
    except Exception:  # noqa: BLE001
        return None
    for want in names:
        for p in props:
            try:
                if p.Name.lower() == want.lower():
                    return p
            except Exception:  # noqa: BLE001
                continue
    for want in names:
        for p in props:
            try:
                if want.lower() in p.Name.lower():
                    return p
            except Exception:  # noqa: BLE001
                continue
    return None


def _set_prop(item, names, value) -> bool:
    p = _find_prop(item, *names)
    if p is None:
        return False
    try:
        p.Value = value
        return True
    except Exception:  # noqa: BLE001  (pilote en lecture seule, valeur refusée)
        return False


def _scan_direct(win32com, settings: ScanSettings):
    """Acquisition programmatique ; retourne (image WIA, notes de log)."""
    dm = win32com.client.Dispatch("WIA.DeviceManager")
    infos = []
    for info in dm.DeviceInfos:
        try:
            if int(info.Type) == 1:
                infos.append(info)
        except Exception:  # noqa: BLE001
            continue
    if not infos:
        raise ScanError("Aucun scanner WIA détecté.")
    idx = settings.device_index
    if not (0 <= idx < len(infos)):
        idx = 0
    device = infos[idx].Connect()

    # Élément d'acquisition (plateau ou chargeur) : celui qui expose
    # « Data Type ». Les éléments de type « fichier terminé » sont ignorés.
    item = None
    for it in device.Items:
        try:
            it.Properties("Data Type").Value
            item = it
            break
        except Exception:  # noqa: BLE001
            continue
    if item is None:
        raise ScanError("Aucun élément d'acquisition sur ce scanner.")

    notes: list[str] = []
    mode = MODES.get(settings.mode, DATA_GRAYSCALE)
    if _set_prop(item, ("Data Type",), mode):
        notes.append(f"Mode image : {settings.mode}")
    if _set_prop(item, ("Horizontal Resolution", "X Resolution"),
                 int(settings.dpi)):
        notes.append(f"Résolution : {settings.dpi} dpi")
        _set_prop(item, ("Vertical Resolution", "Y Resolution"),
                  int(settings.dpi))
    if settings.brightness and _set_prop(item, ("Brightness",),
                                          int(settings.brightness) * 10):
        notes.append(f"Luminosité : {settings.brightness:+d}")
    if settings.contrast and _set_prop(item, ("Contrast",),
                                       int(settings.contrast) * 10):
        notes.append(f"Contraste : {settings.contrast:+d}")
    if settings.auto_deskew:
        _set_prop(item, ("Automatic Deskew", "Deskew"), 1)

    try:
        image = item.Transfer()
    except Exception as e:  # noqa: BLE001
        raise ScanError(_friendly_transfer_error(e)) from e
    if image is None:
        raise ScanError("Le scanner n'a renvoyé aucune image.")
    return image, notes


def _friendly_transfer_error(e: Exception) -> str:
    """Transforme une erreur COM WIA en message actionnable."""
    msg = str(e)
    if "80070005" in msg or "Accès refusé" in msg or "cess denied" in msg:
        return (
            "Le scanner a refusé le transfert (accès refusé).\n\n"
            "Causes fréquentes :\n"
            "  - pilote générique trop ancien (service « usbscan ») : "
            "installez le pilote officiel du fabricant ;\n"
            "  - un scan précédent reste bloqué : débranchez puis "
            "rebranchez le scanner, ou redémarrez le PC ;\n"
            "  - un autre logiciel utilise le scanner : fermez-le.\n\n"
            "En attendant, vous pouvez scanner avec un logiciel tiers "
            "(enregistrer en JPG/PNG) puis ouvrir le fichier dans "
            "Partition Studio.")
    return f"Échec du transfert WIA : {msg}"


def _scan_wizard(win32com, settings: ScanSettings):
    """Acquisition via l'assistant Windows (ShowAcquireImage)."""
    dialog = win32com.client.Dispatch("WIA.CommonDialog")
    intent = _INTENT.get(settings.mode, 2)
    image = dialog.ShowAcquireImage(
        1,                      # type d'appareil : scanner
        intent,                 # intention (couleur / gris / texte)
        _BIAS_MAX_QUALITY,      # qualité maximale
        _WIA_FORMAT_UNSPECIFIED,
        False, False, False)    # pas de prévisualisation ni d'UI pilote
    if image is None:
        raise ScanError("Aucune image reçue de l'assistant (scan annulé ?).")
    return image, ["Acquisition via l'assistant Windows"]


def scan(settings: ScanSettings, save_dir: str | None = None,
         prefix: str = "scan") -> tuple[list, str | None, list[str]]:
    """Scanne une page et retourne (images PIL en niveau de gris,
    chemin de la copie PNG ou None, notes de log).

    `save_dir` : si donné, une copie PNG de la page est écrite dans ce
    dossier (nom horodaté), utile pour revérifier un scan raté.
    """
    from datetime import datetime

    from PIL import Image

    win32com = _com()
    if settings.use_wizard:
        # Le scan direct d'abord ; s'il échoue (pilote capricieux, accès
        # refusé…), repli automatique sur l'assistant Windows.
        try:
            image, notes = _scan_direct(win32com, settings)
        except ScanError as e:
            notes = [f"Scan direct impossible : {e}",
                     "Repli sur l'assistant Windows…"]
            image, notes_w = _scan_wizard(win32com, settings)
            notes.extend(notes_w)
    else:
        image, notes = _scan_direct(win32com, settings)

    # WIA.ImageFile -> fichier temporaire -> PIL
    ext = str(getattr(image, "FileExtension", "") or "bmp").lower()
    tmp = os.path.join(tempfile.gettempdir(),
                       f"partition_scan_{os.getpid()}.{ext}")
    image.SaveFile(tmp)
    try:
        img = Image.open(tmp)
        img.load()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    gray = img.convert("L")

    saved = None
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        saved = os.path.join(save_dir, f"{prefix}_{stamp}.png")
        gray.save(saved)
        notes.append(f"Copie de sécurité : {saved}")
    return [gray], saved, notes