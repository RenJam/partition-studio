# Construire la version Windows (exe + installeur)

Procédure complète pour fabliquer **Partition Studio** en version Windows
autonome (aucune installation de Python requise sur le poste cible).

## Contenu de la version « complète »

- L'application Tkinter et ses dépendances Python (numpy, Pillow, PyMuPDF,
  pywin32, scipy, opencv-headless) — embarquées par PyInstaller.
- **FluidSynth 2.6.4** (`tools/fluidsynth/`) + banque **GeneralUser GS**
  (`tools/soundfonts/`) pour le timbre SoundFont.
- **Audiveris** avec JRE embarqué (copié depuis
  `tests/debug/audiveris_console/SourceDir/Audiveris`) pour les scans
  difficiles. Le code le détecte automatiquement à côté de l'exe
  (`_internal/Audiveris`, voir le repli « mode gelé » dans `app/studio.py`).

## Prérequis (poste de build)

- Python 3.10+ avec les dépendances du projet installées
  (`pip install -r requirements.txt`, plus `pymupdf`, `pywin32`,
  `scipy`, `opencv-python-headless` pour la version complète).
- `pip install pyinstaller`
- [Inno Setup 6](https://jrsoftware.org/isinfo.php) (compilateur `ISCC.exe`).
- FluidSynth dans `tools/fluidsynth/` et une banque `.sf2` dans
  `tools/soundfonts/` (voir README « Installer FluidSynth »).
- Audiveris portable dans `tests/debug/audiveris_console/SourceDir/Audiveris`
  (ou adapter le chemin dans la commande ci-dessous).

## Étapes

1. **Icône** (une fois) : `python make_icon.py` → `image/app-icon.ico`.

2. **Build de l'application** (dossier, ~5 min, ~430 Mo) :

   ```powershell
   python -m PyInstaller --noconfirm --clean --windowed --name "PartitionStudio" `
     --icon image\app-icon.ico `
     --add-data "tools\fluidsynth;tools/fluidsynth" `
     --add-data "tools\soundfonts;tools/soundfonts" `
     --add-data "tests\debug\audiveris_console\SourceDir\Audiveris;Audiveris" `
     build_entry.py
   ```

   Résultat : `dist\PartitionStudio\PartitionStudio.exe`.

3. **Test rapide** : double-clic sur `dist\PartitionStudio\PartitionStudio.exe`,
   puis ouvrir une partition et lancer une reconnaissance (moteur Audiveris
   par défaut ; l'audio « SoundFont » doit aussi fonctionner).

4. **Installeur** (Inno Setup, script : `installer/partition-studio.iss`) :

   ```powershell
   & "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\partition-studio.iss
   ```

   Résultat : `installer\PartitionStudio-Setup-2.0.exe` (~170 Mo compressés).

## Notes

- L'installeur s'installe **sans administrateur** (mode utilisateur), avec
  raccourcis Menu Démarrer et bureau (facultatif), et se désinstalle proprement.
- Les chemins dans le `.iss` sont relatifs au dossier du script
  (`installer\`), d'où les préfixes `..\`.
- Lancement sans installeur possible : copier simplement le dossier
  `dist\PartitionStudio` où l'on veut et double-clicquer sur
  `PartitionStudio.exe` (version portable).