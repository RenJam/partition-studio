# Guide d'utilisation — Partition Studio

Application complète **partition → audio** : importez une partition (photo de
scan, image, PDF), le moteur reconnaît les notes (OMR). Le MIDI et le MusicXML
sont exportés immédiatement ; le WAV est une sortie explicite, produite à la
demande par « ♪ Générer l'audio », puis écoutable dans l'application.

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
- **Ajouter à la fin du document** : pour scanner plusieurs pages d'un
  même morceau (une page par appel ; le chargeur multi-pages n'est pas
  géré en v1).
- Une **copie PNG horodatée** de chaque scan est enregistrée dans
  `partition-audio\scans\` (utile pour revérifier un scan raté).

Nécessite `pywin32` (`pip install pywin32`). Si le scanner refuse le
transfert (« accès refusé »), c'est généralement le pilote : installez le
pilote officiel du fabricant, ou débranchez/rebranchez le scanner. En
attente, scannez avec un logiciel tiers puis utilisez « Ouvrir une
partition… ».

## Le flux de travail, étape par étape

1. **« Ouvrir une partition… »** — choisissez une photo de scan, une image
   (jpg/png/bmp/tiff) ou un PDF. Les PDF multipages sont navigués avec ◀ ▶.
2. **Sélection des portées** — dès l'ouverture du fichier, le moteur
   détecte les portées de la page courante et les liste avec des cases à
   cocher (clé de sol / clé de fa indiquée) ; le bouton **« Détecter les
   portées »** permet de relancer la détection. Décochez celles à ignorer
   (autre morceau, illustration…). Vous pouvez aussi **cliquer directement sur une portée
   dans l'aperçu** — ou sur son **accolade S…** pour exclure tout le système
   d'un coup : la portée exclue passe en pointillé gris avec la mention
   « exclue ». Relancez ensuite la reconnaissance pour appliquer.
   Cochez **« Pièce en double portée »** si le morceau se joue sur 2 portées
   reliées par une barre (grand staff) : les portées sont alors fusionnées
   par paires. Le moteur détecte aussi seul les accolades des partitions
   typographisées propres.
3. **« ▶ Reconnaître »** — le moteur redresse la page,
   lit les clés (sol/fa automatiquement), les notes et les durées, et groupe
   les portées en systèmes. Cochez **« Toutes les pages »** pour enchaîner
   plusieurs pages d'un même morceau (le temps est cumulé d'une page à
   l'autre ; la sélection de portées ne s'applique qu'à la page courante).
4. **L'aperçu** montre la page avec les portées délimitées en bleu et les
   **cercles rouges = têtes de notes reconnues** (c'est votre contrôle
   qualité : une note sans cercle n'a pas été lue — cas des notes fusionnées
   avec une barre d'attaque ou d'un faible contraste). À gauche, des
   **accolades de systèmes** : verte = système à 2 portées (jouées
   simultanément), orange = système à 1 portée (jouée à la suite des
   autres) ; cliquer sur une accolade exclut/inclut tout le système.
5. **Le piano roll** (à droite) affiche les notes reconnues : hauteur (vertical)
   × temps (horizontal) ; les voix sont colorées (bleu = voix 0, vert = voix 1…).
6. **Tempo (BPM)** — changer la valeur met le **MIDI à jour instantanément**,
   sans relancer la reconnaissance ; un WAV déjà généré est marqué obsolète.
7. **Audio** — l'onglet « Audio » regroupe la conversion audio (« ♪ Générer
   l'audio »), l'écoute (« ▶ Écouter ») et le choix de l'instrument parmi les
   128 instruments GM (choix unique, suffisant pour une écoute rapide ; le
   timbre global peut être « Synthétiseur » (interne) ou « SoundFont »). Le
   choix s'applique au MIDI ; pour un réglage fin (instruments par voix,
   mixage), reprenez le fichier MIDI dans un autre logiciel (DAW).
8. **« ♪ Générer l'audio »** — produit le WAV avec les réglages du moment
   (quelques secondes ; l'interface reste utilisable).
9. **« ▶ Écouter »** — lecture du WAV dans l'application (bouton qui devient
   « ■ Stop »). Désactivé tant qu'un WAV n'a pas été généré.
10. **Export** dans un dossier `<nom_du_fichier>_export` à côté de la source :
   la reconnaissance y écrit `partition.mid` (MIDI, ouvrable dans
   MuseScore/Logic/…), `partition.musicxml` (réimportable dans un éditeur de
   partition) et `partition_debug.png` (aperçu des détections) ; « ♪ Générer
   l'audio » y ajoute `partition.wav`. Bouton **« Ouvrir le dossier d'export »**
   pour tout récupérer.

## Conseils pour de bons résultats

- **Scan ou photo nette, à plat, bien éclairée** ; évitez les ombres et les
  perspectives très obliques (le redressement automatique gère ±5°).
- **Résolution 200–300 pp** : trop basse = têtes de notes fusionnées, trop
  haute = inutilement lent.
- Le moteur lit au mieux les partitions **typographisées propres** (Mutopia,
  recueils édités) : mélodie + piano, voix seule.
- Les partitions **complexe**s (beaucoup de croches groupées par lièges,
  plusieurs voix par portée, tabulatures) dépassent les capacités du moteur
  actuel ; pour celles-là, un outil complet type Audiveris reste nécessaire.

## Variantes en ligne de commande (sans fenêtre)

```powershell
# image ou PDF -> sortie.wav / .mid / .musicxml + aperçu debug
python -m app.cli ma_partition.jpg -o sortie

# limiter aux portées 3 à 8 (page contenant plusieurs morceaux)
python -m app.cli ma_partition.pdf -o sortie --staves 3-8

# démo sans image (« Au clair de la lune »)
python -m app.cli --demo -o demo
```

## Mesures de qualité (harnais `tests/harness.py`)

LCS = similarité avec la mélodie de référence (voix 0), sur le corpus Mutopia
de 8 pièces typographiées :

| pièce | LCS |
|---|---|
| blue_alsatian | 81,0 % |
| ellens_song | 76,4 % |
| swallows | 71,8 % |
| home_sweet_home | 69,3 % |
| old_songs | 68,1 % |
| sally | 61,8 % |
| good_king_wenceslas | 57,0 % |
| alice | 53,3 % |

Détail honnête dans `base_connaissance/README.md` (§ « État du moteur OMR »).