"""Tests du module de scan WIA (sans scanner physique requis).

Vérifie : import propre sans pywin32 actif, énumération des scanners
(ou ScanError explicite), réglages par défaut, construction de la
fenêtre ScanDialog et validation des paramètres.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scan import ScanError, ScanSettings, list_scanners  # noqa: E402

# --- 1. énumération des scanners (liste vide acceptable) -------------------
try:
    scanners = list_scanners()
    print(f"[OK] list_scanners -> {len(scanners)} scanner(s) : "
          f"{[s['name'] for s in scanners]}")
except ScanError as e:
    print(f"[OK] ScanError propre : {e}")

# --- 2. réglages par défaut optimisés OMR ----------------------------------
s = ScanSettings()
assert s.dpi == 300, s.dpi
assert s.mode == "gris", s.mode
assert s.use_wizard is False
print("[OK] ScanSettings par défaut : 300 dpi, gris")

# --- 3. fenêtre ScanDialog avec scanners fictifs ---------------------------
import tkinter as tk  # noqa: E402

from app.studio import ScanDialog, StudioApp  # noqa: E402

root = tk.Tk()
root.withdraw()

got: dict = {}


def on_scan(settings, append):
    got["settings"] = settings
    got["append"] = append


fake = [{"index": 0, "name": "Scanner fictif"}]
dlg = ScanDialog(root, fake, on_scan)
assert dlg.dpi.get() == 300
assert dlg.device.get() == "Scanner fictif"
dlg.brightness.set(10)
dlg.contrast.set(-5)
dlg.mode.set("Noir et blanc (texte)")
dlg.append.set(True)
dlg._validate()
assert "settings" in got, "on_scan non appelé"
st = got["settings"]
assert st.mode == "noir_blanc", st.mode
assert st.brightness == 10 and st.contrast == -5
assert got["append"] is True
assert not dlg.winfo_exists(), "fenêtre non fermée"
print("[OK] ScanDialog : validation des paramètres et fermeture")

# --- 4. smoke test : l'application complète se construit ------------------
app = StudioApp()


def find_buttons(widget, out):
    import tkinter.ttk as ttk
    for child in widget.winfo_children():
        if isinstance(child, ttk.Button):
            out.append(child.cget("text"))
        find_buttons(child, out)


texts: list[str] = []
find_buttons(app, texts)
assert any("Scanner" in t for t in texts), texts
print("[OK] StudioApp : bouton « Scanner… » présent")
app.destroy()
root.destroy()

# --- 5. repli automatique : direct en échec -> assistant Windows -------------
import app.scan as scan_mod  # noqa: E402
from PIL import Image as PILImage  # noqa: E402


class _FakeImage:
    FileExtension = "png"

    def SaveFile(self, path):
        PILImage.new("L", (8, 8)).save(path)


calls: list[str] = []


def _fake_direct(win32com, settings):
    calls.append("direct")
    raise ScanError("boom (simulé)")


def _fake_wizard(win32com, settings):
    calls.append("wizard")
    return _FakeImage(), ["assistant"]


scan_mod._com = lambda: object()
scan_mod._scan_direct = _fake_direct
scan_mod._scan_wizard = _fake_wizard

imgs, saved, notes = scan_mod.scan(ScanSettings(use_wizard=True))
assert calls == ["direct", "wizard"], calls
assert len(imgs) == 1 and imgs[0].mode == "L"
assert any("assistant" in n for n in notes), notes
calls.clear()
try:
    scan_mod.scan(ScanSettings(use_wizard=False))
    raise AssertionError("ScanError attendue sans repli")
except ScanError:
    pass
assert calls == ["direct"], calls
print("[OK] Repli automatique : scan direct en échec -> assistant Windows")

print("Tous les tests du module de scan passent.")