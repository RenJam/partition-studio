# Partition Studio — reconnaissance optique de partitions (OMR) → audio

Application bureau qui lit une **photo, un scan ou un PDF de partition**, en
extrait les notes et le rythme — en français on parle de **reconnaissance
optique de partitions**, l'acronyme international étant **OMR**
(*Optical Music Recognition*) — puis génère une **écoute audio (WAV)**, un
**MIDI** et un **MusicXML** réutilisable dans MuseScore, Logic, etc.

Interface en français (Tkinter), pensée pour les musiciens non informaticiens :
on charge l'image, on lance la reconnaissance manuellement, on écoute, on exporte.

## Préambule — développement assisté par IA

Ce projet a été développé **avec l'assistance d'un agent IA**, sur une machine
équipée d'un **GPU Nvidia RTX 4080 Super**, de **128 Go de RAM** et d'un
**SSD NVMe**, dans l'environnement **Strata**. Le code, les correctifs et la
documentation ont été produits en collaboration homme/IA ; les choix musicaux,
les recadrages et les validations artistiques viennent de l'auteur humain.

## Installation

1. Installer **Python 3.10 ou plus récent** (https://www.python.org —
   cocher « Add Python to PATH »).
2. À la racine du projet :

   ```powershell
   pip install -r requirements.txt
   ```

   Le pipeline de base ne nécessite que **numpy** et **Pillow**.
   Les autres paquets sont optionnels (voir plus bas).
3. Lancer l'application : double-clic sur **`Lancer Partition Studio.bat`**,
   ou `python -m app.studio`.

### Dépendances optionnelles

| Dépendance | Usage | Licence |
|---|---|---|
| **PyMuPDF** (`pip install pymupdf`) | ouvrir des entrées **PDF** | **AGPL-3.0** |
| **FluidSynth** | rendu audio par **SoundFont** (timbre échantillonné, plus riche que le synthétiseur interne) | **LGPL-2.1** |
| **Audiveris** | moteur OMR externe pour les **scans bruités / photos** | **AGPL-3.0** |
| scipy / opencv-python-headless | améliorent la détection (alternatives intégrées sinon) | BSD |
| pywin32 | bouton « Scanner… » (acquisition WIA depuis un scanner) | PSF |

Ces composants restent **optionnels** : sans eux, l'application fonctionne
avec le synthétiseur interne et le moteur OMR intégré, et retombe
automatiquement sur eux s'ils sont présents.

#### Installer FluidSynth (timbre SoundFont)

1. Télécharger le build officiel Windows x64 (v2.6.x) depuis
   https://github.com/FluidSynth/fluidsynth/releases.
2. Décompresser dans `tools/fluidsynth/` (ou indiquer l'exécutable via la
   variable d'environnement `FLUIDSYNTH_EXE`).
3. Placer une banque de sons `.sf2` dans `tools/soundfonts/`
   (par défaut **GeneralUser GS** de S. Christian Collins, licence libre —
   voir le fichier license fourni avec la banque), ou indiquer un autre
   fichier via `PARTITION_STUDIO_SOUNDFONT`.

Si l'exécutable ou la banque est introuvable, l'app utilise le synthétiseur
additif interne (`app/synth.py`) sans rien signaler d'alarmant.

#### Installer Audiveris (scans difficiles)

Audiveris est un moteur OMR complet (Java). Installation « portable » :

1. Télécharger Audiveris (build Windows avec JRE embarqué) depuis
   https://audiveris.github.io/.
2. Décompresser dans un dossier contenant `runtime/` (JRE) et `app/` (jars).
3. Indiquer ce dossier par la variable d'environnement `AUDIVERIS_HOME`,
   ou le laisser dans `tests/debug/audiveris_console/SourceDir/Audiveris`
   (détecté automatiquement).

Dans l'app, choisir **Moteur : Audiveris**. Si Audiveris échoue ou ne produit
aucun résultat, l'app **replie automatiquement** sur le moteur interne et le
signale dans le journal — le flux de travail n'est jamais bloqué.

## Utilisation

### Application « Partition Studio » (recommandée)

1. **« Ouvrir une partition… »** (image jpg/png/bmp/tiff ou PDF) ou
   **« Scanner… »** (scanner WIA). Les PDF multipages se naviguent avec ◀ ▶ ;
   la case **« Toutes les pages »** enchaîne toutes les pages d'un même
   morceau (le temps est cumulé d'une page à l'autre).
2. **« Détecter les portées »** : la détection **n'est jamais automatique**
   après le chargement — c'est volontaire, pour garder la main sur le flux.
3. Onglet **« Portées »** : cocher les portées à conserver (ou cliquer une
   portée / son accolade dans l'aperçu pour l'exclure). Option **« Pièce en
   double portée »** pour fusionner les portées par paires (grand staff).
4. Si besoin, outiller l'image avant reconnaissance : **« Recadrage à la
   souris »** puis **« Valider le recadrage »** (découper un système —
   recommandé sur les pages denses), **« ↻ 90° »**, **« ↕ 180° »** et
   **« ⟲ Aligner »** (redressement automatique des scans de travers).
5. Choisir le **Moteur** (Interne ou Audiveris) et le **Timbre**
   (Synthétiseur ou SoundFont), régler le **Tempo (BPM)**, puis
   **« ▶ Convertir en MIDI »**.
6. Onglet **« MIDI »** : piano roll des notes reconnues — hauteur (vertical)
   × temps (horizontal), voix colorées.
7. Onglet **« Audio »** : **« ♪ Générer l'audio »**, **« ▶ Écouter »**,
   **« Exporter »** et choix de l'instrument (écoute rapide ; le
   MIDI exporté peut ensuite être affiné dans un DAW). Le tempo se modifie à
   chaud : le MIDI se met à jour sans relancer la reconnaissance.
8. Export **WAV / MIDI / MusicXML** dans le dossier `<nom_du_fichier>_export`
   à côté de la source.

Guide complet pas à pas : `GUIDE_UTILISATION.md`.

### Ligne de commande

```powershell
python -m app.cli ma_partition.jpg -o sortie
python -m app.cli ma_partition.pdf -o sortie --staves 3-8
python -m app.cli --demo -o demo        # démo sans image
```

`--staves 3-8` limite le traitement aux portées n° 3 à 8 (comptées à partir
de 1). Génère `sortie.wav`, `sortie.mid`, `sortie.musicxml` et un aperçu
`sortie_debug.png` des éléments détectés.

## Captures d'écran

Les captures sont stockées dans `docs/screenshots/` :

![Fenêtre principale](docs/screenshots/01-fenetre-principale.png)
_Fenêtre principale : aperçu avec les portées détectées (Violon / Violoncelle),
moteur Audiveris, tempo, onglets Portées / MIDI / Audio et journal._

![Recadrage : sélection de la zone à la souris](docs/screenshots/04-recadrage-selection.png)
_Recadrage à la souris : on entoure le système à conserver avant reconnaissance._

![Recadrage : zone validée](docs/screenshots/05-recadrage-valide.png)
_Recadrage validé : seul le système entouré est envoyé au moteur OMR._

![Onglet MIDI : piano roll](docs/screenshots/02-midi-piano-roll.png)
_Onglet MIDI : piano roll des notes reconnues (hauteur × temps), voix colorées._

![Onglet Audio](docs/screenshots/03-audio-instrument.png)
_Onglet Audio : « ♪ Générer l'audio », « ▶ Écouter », dossier d'export et
choix de l'instrument pour l'écoute rapide._

## Comment l'application lit une partition

1. **Prétraitement** : ouverture image, niveau de gris, binarisation (Otsu),
   nettoyage du bruit.
2. **Portées** : détection des lignes de portée par longues runs horizontales
   (le texte des noms d'instruments ne perturbe plus le repérage), regroupement
   en systèmes, détection des accolades.
3. **Clés** : clé de sol ou de fa détectée par la position des points autour
   de la ligne de fa.
4. **Notes** : têtes de notes (position verticale = hauteur), queues et
   drapeaux (durée), points d'augmentation.
5. **Lièges (barres reliant les croches)** : quand plusieurs croches sont
   reliées par un petit trait, l'application ne devine pas chaque note une par
   une — elle reconnaît **le groupe entier d'un coup**, puis répartit la
   durée du groupe entre les notes. Le trait donne la réponse directement,
   c'est donc plus fiable que la lecture note par note.
6. **Score → audio** : construction d'un objet `Score` (une voix par portée,
   synchronisées sur la même grille de temps), export MIDI (une voix par
   canal), MusicXML multi-voix, puis rendu WAV par synthétiseur interne ou
   FluidSynth.

## Structure du projet

```
partition-audio/
├── app/
│   ├── studio.py        # application complète (tkinter)
│   ├── cli.py           # point d'entrée CLI
│   ├── preprocess.py    # image → image binaire propre
│   ├── scan.py          # acquisition scanner (WIA)
│   ├── staff.py         # détection des portées et systèmes
│   ├── omr.py           # détection notes/rythme → Score
│   ├── score.py         # modèle Score, export MIDI
│   ├── musicxml_io.py   # lecture/écriture MusicXML multi-voix
│   ├── synth.py         # synthétiseur additif interne → WAV
│   ├── soundfont.py     # rendu FluidSynth → WAV
│   └── audiveris.py     # pont vers le moteur OMR Audiveris
├── tests/               # tests automatisés (test_*.py) et script de
│                        # référence audio (gen_reference_audio.py)
├── docs/                # documentation et captures d'écran
├── Lancer Partition Studio.bat
├── GUIDE_UTILISATION.md
├── requirements.txt
└── README.md
```

Le corpus de vérité terrain (`base_connaissance/`) et les dossiers
`tools/`, `tests/debug/`, `scans/` ne sont pas versionnés (volumineux ou
données personnelles) ; voir `.gitignore`.

## Limites connues

- Optimisé pour les portées simples à doubles (mélodie + accompagnement) ;
  les partitions à plusieurs voix par portée ou très complexes gagnent à
  passer par Audiveris ou un outil complet type MuseScore.
- Sur les pages très denses (beaucoup de portées), la détection automatique
  peut rater des lignes : le **recadrage à la souris** système par système
  donne alors de bien meilleurs résultats.
- La reconnaissance des durées s'appuie sur la forme des têtes, drapeaux et
  lièges ; **les partitions manuscrites restent hors périmètre et peu
  fiables** : sur le benchmark, pour deux manuscrits écrits à la main,
  Audiveris ne produit aucun résultat et le moteur interne renvoie soit 0
  note, soit — pire — une centaine de « notes » faussement détectées sur des
  taches d'encre (125 sur le manuscrit Scarlatti). Un manuscrit peut donc
  sembler « reconnu » alors que le résultat est du bruit : à vérifier à
  l'oreille, jamais à considérer comme fiable.
- Les deux moteurs attendent de l'encre sombre sur fond clair. Une polarité
  inversée (fond sombre) n'est pas lue : l'inversion automatique avant
  décodage a été testée sur le benchmark et casse la reconnaissance
  (0 note interne, aucune sortie Audiveris). Aucun traitement de ce type
  n'est donc appliqué ; les pages sombres doivent être ré-inversées en amont.

## Licence

Distribué sous licence **GNU AGPL-3.0** — voir le fichier [LICENSE](LICENSE).

Cohérente avec les dépendances principales (Audiveris et PyMuPDF, toutes
deux AGPL-3.0) : toute version dérivée, distribuée ou offerte en réseau,
doit partager ses modifications sous la même licence.