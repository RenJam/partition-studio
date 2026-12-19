# Guide d'utilisation — Partition Studio

Application complète **partition → audio** : importez une partition (photo de
scan, image, PDF), le moteur reconnaît les notes (reconnaissance optique de
partitions, OMR). La reconnaissance écrit le **MIDI** et le **MusicXML** ; le
WAV est une sortie explicite, produite à la demande par « ♪ Générer l'audio »,
puis écoutable dans l'application.

## Lancer l'application

**Option 1 — double-clic** (recommandé) : ouvrez `Lancer Partition Studio.bat`
à la racine du projet (le dossier où vous avez extrait ou cloné le dépôt).

**Option 2 — ligne de commande** :

```powershell
cd partition-audio   # dossier du projet
python -m app.studio
```

Prérequis : Python 3.10+ avec `numpy` et `Pillow` ; `pip install pymupdf`
pour les PDF.

## Scanner directement depuis l'application

Le bouton **« Scanner… »** (à côté de « Ouvrir une partition… ») acquiert
une page depuis un scanner Windows via **WIA** (l'API de scan native :
tout scanner reconnu par Windows est listé). Réglages disponibles :

- **Résolution** : 300 dpi par défaut (bon compromis netteté/taille pour
  la lecture des portées ; 600 dpi pour les petites portées, 150–200 dpi
  pour aller vite).
- **Mode image** : *niveaux de gris* recommandé (Audiveris et le moteur
  interne s'en accommodent) ; *noir et blanc* pour du texte très net ;
  *couleur* si la page est colorée.
- **Luminosité / contraste** : à ajuster si la page est foncée/délavée.
- Une **copie PNG horodatée** de chaque scan est enregistrée dans
  `partition-audio\scans\` (utile pour revérifier un scan raté).

Nécessite `pywin32` (`pip install pywin32`). Si le scanner refuse le
transfert (« accès refusé »), c'est généralement le pilote : installez le
pilote officiel du fabricant, ou débranchez/rebranchez le scanner. En
attente, scannez avec un logiciel tiers puis utilisez « Ouvrir une
partition… ».

## Le flux de travail, étape par étape

![Fenêtre principale](docs/screenshots/01-fenetre-principale.png)
_La fenêtre principale : barre d'outils en haut, aperçu de la partition à
gauche, onglets Portées / MIDI / Audio à droite, journal en bas._

### 1. Ouvrir la partition

**« Ouvrir une partition… »** — choisissez une photo de scan, une image
(jpg/png/bmp/tiff) ou un PDF. Les PDF multipages se naviguent avec ◀ ▶ ;
la case **« Toutes les pages »** enchaîne toutes les pages d'un même morceau
(le temps est cumulé d'une page à l'autre).

### 2. Détecter les portées

Cliquez sur **« Détecter les portées »** : la détection **n'est jamais
automatique** au chargement — c'est volontaire, pour garder la main sur le
flux. L'onglet **« Portées »** liste alors les portées de la page courante
avec une case à cocher chacune (clé de sol / clé de fa indiquée). Décochez
celles à ignorer (autre morceau, illustration…).

Vous pouvez aussi **cliquer directement sur une portée dans l'aperçu** — ou
sur son **accolade** pour exclure/inclure tout le système d'un coup. Cochez
**« Pièce en double portée »** si le morceau se joue sur 2 portées reliées
par une barre (grand staff) : les portées sont alors fusionnées par paires.

### 3. (Option) recadrer, pivoter, aligner l'image

- **« Recadrage à la souris »** : cochez la case, tracez un rectangle
  autour du système à conserver, puis **« Valider le recadrage »**. Seul le
  système entouré est envoyé au moteur OMR — recommandé sur les pages
  denses ou mal centrées.

![Recadrage : sélection](docs/screenshots/04-recadrage-selection.png)
_Recadrage à la souris : le rectangle entoure le système à conserver._

![Recadrage : zone validée](docs/screenshots/05-recadrage-valide.png)
_Recadrage validé : seul le système entouré reste à l'écran avant
reconnaissance._

- **« ↻ 90° »** / **« ↕ 180° »** : pivotent l'image (scans à l'horizontale).
- **« ⟲ Aligner »** : redressement automatique des scans de travers
  (gère ±5° environ).

### 4. Choisir moteur, timbre et tempo

- **Moteur** : *Interne* (rapide, partitions typographisées propres) ou
  *Audiveris* (moteur externe plus robuste sur les scans bruités / photos).
  Si Audiveris échoue, l'app replie automatiquement sur le moteur interne.
- **Timbre** : *Synthétiseur* (interne, sans installation) ou *SoundFont*
  (échantillonné, plus riche — nécessite FluidSynth, voir README).
- **Tempo (BPM)** : la valeur est écrite dans le score et le MIDI ; la
  modifier ensuite met le MIDI à jour instantanément, sans relancer la
  reconnaissance.

### 5. Convertir en MIDI

Cliquez sur **« ▶ Convertir en MIDI »**. Le moteur redresse la page, lit les
clés (sol/fa automatiquement), les notes et les durées, et groupe les
portées en systèmes. La barre d'état et le journal indiquent la progression
et le nombre de notes reconnues.

### 6. Vérifier le résultat — onglet « MIDI »

![Onglet MIDI : piano roll](docs/screenshots/02-midi-piano-roll.png)
_L'onglet MIDI : piano roll des notes reconnues (hauteur × temps), voix
colorées (bleu = voix 0, vert = voix 1…)._

L'aperçu montre la page avec les portées délimitées et les **cercles rouges =
têtes de notes reconnues** (c'est votre contrôle qualité : une note sans
cercle n'a pas été lue). Le piano roll affiche les notes reconnues : hauteur
(vertical) × temps (horizontal), voix colorées.

### 7. Écouter — onglet « Audio »

![Onglet Audio](docs/screenshots/03-audio-instrument.png)
_L'onglet Audio : génération de l'écoute, lecture, dossier d'export et choix
de l'instrument._

- **« ♪ Générer l'audio »** — produit le WAV avec les réglages du moment
  (quelques secondes ; l'interface reste utilisable).
- **« ▶ Écouter »** — lecture du WAV dans l'application (le bouton devient
  « ■ Stop »). Désactivé tant qu'un WAV n'a pas été généré.
- **Instrument (écoute rapide)** — choix unique parmi les 128 instruments GM
  (ou « Synthétiseur » / « SoundFont ») ; suffisant pour une écoute rapide.
  Pour un réglage fin (instruments par voix, mixage), reprenez le fichier
  MIDI dans un autre logiciel (DAW).
- **« Dossier d'export »** — ouvre le dossier contenant les fichiers produits.

### 8. Récupérer les fichiers

La reconnaissance écrit dans un dossier `<nom_du_fichier>_export` à côté de
la source :

- `partition.mid` — MIDI, ouvrable dans MuseScore/Logic/… ;
- `partition.musicxml` — réimportable dans un éditeur de partition ;
- `partition_debug.png` — aperçu des détections ;
- `partition.wav` — ajouté par « ♪ Générer l'audio ».

## Conseils pour de bons résultats

- **Scan ou photo nette, à plat, bien éclairée** ; évitez les ombres et les
  perspectives très obliques (le redressement automatique gère ±5°).
- **Résolution 200–300 pp** : trop basse = têtes de notes fusionnées, trop
  haute = inutilement lent.
- Le moteur lit au mieux les partitions **typographisées propres** (Mutopia,
  recueils édités) : mélodie + piano, voix seule.
- Les partitions **complexes** (beaucoup de croches groupées par lièges,
  plusieurs voix par portée, tabulatures) dépassent les capacités du moteur
  actuel ; pour celles-là, le moteur Audiveris donne de meilleurs résultats,
  ou un outil complet type MuseScore.
- Sur les pages très denses, le **recadrage système par système** donne
  de bien meilleurs résultats que la détection sur la page entière.

## Variantes en ligne de commande (sans fenêtre)

```powershell
# image ou PDF -> sortie.wav / .mid / .musicxml + aperçu debug
python -m app.cli ma_partition.jpg -o sortie

# limiter aux portées 3 à 8 (page contenant plusieurs morceaux)
python -m app.cli ma_partition.pdf -o sortie --staves 3-8

# démo sans image (« Au clair de la lune »)
python -m app.cli --demo -o demo
```