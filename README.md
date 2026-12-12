# pixel6-monitor

Outils de surveillance d'un Google Pixel 6 (ou de tout téléphone Android). Le premier analyse l'occupation du
stockage et diagnostique ce qui le remplit.

Pour la version courte, voir [AIDE-MEMOIRE.md](AIDE-MEMOIRE.md).

## `stockage_android.py` : analyse et diagnostic du stockage

Un seul script Python, sans autre dépendance que la bibliothèque standard (Python 3.9+). Il est **en lecture
seule** : il ne supprime ni ne modifie rien sur le téléphone. Il mesure, puis propose quoi nettoyer.

### Ce qu'il examine

| Source | Ce qu'elle donne |
|---|---|
| `df` | place libre sur `/data` (stockage interne), sur le stockage partagé et sur `/system` |
| `dumpsys diskstats` (par adb seulement) | la répartition selon Android (photos, vidéos, audio, téléchargements, applications, système, autres), ainsi que la taille du code, des données et du cache de chaque application |
| inventaire complet de `/storage/emulated/0` | dossiers et fichiers les plus lourds, répartition par type de fichier, vieux téléchargements, APK oubliés, corbeilles, miniatures de la galerie, médias WhatsApp et Telegram, données de jeux (OBB), doublons (même taille, puis même MD5) |

### Le diagnostic

Chaque constat est classé **critique**, **attention** ou **info**. Chacun est accompagné d'une action conseillée
et, le cas échéant, de la place qu'elle libérerait. Principaux seuils :

| Constat | Niveau |
|---|---|
| stockage interne libre à moins de 10 %, ou moins de 2 Go libres | critique |
| stockage interne libre à moins de 20 % | attention |
| caches d'applications de plus de 1 Go au total, ou de plus de 500 Mo pour une seule application | attention |
| médias WhatsApp, Telegram, réseaux sociaux ou données OBB de plus de 1 Go | attention |
| miniatures de la galerie ou corbeilles de plus de 200 Mo | attention |
| téléchargements de plus de 180 jours totalisant plus de 200 Mo | attention |
| fichiers APK de plus de 100 Mo, doublons gaspillant plus de 100 Mo | attention |
| une application gardant plus de 4 Go de données, un fichier unique de plus de 2 Go | info |

### Depuis un ordinateur (rapport le plus complet)

1. Sur le téléphone, activer les options pour les développeurs : *Paramètres › À propos du téléphone › appuyer
   7 fois sur « Numéro de build »*. Puis activer *Paramètres › Système › Options pour les développeurs ›
   Débogage USB*.
2. Sur l'ordinateur, installer les Android SDK Platform Tools (`adb`). Brancher le téléphone et accepter
   l'empreinte de l'ordinateur sur le téléphone.
3. Lancer :

```
python3 stockage_android.py --html rapport.html --json rapport.json
```

Le rapport texte s'affiche dans le terminal ; `rapport.html` est une page autonome, `rapport.json` contient les
données collectées et l'analyse.

### Sur le téléphone, dans Termux

```
pkg install python
termux-setup-storage
python stockage_android.py --local --html ~/storage/shared/Download/rapport.html
```

Android ne permet pas à Termux de lire `dumpsys diskstats` : la taille de chaque application manque dans ce mode.

### Options

| Option | Effet |
|---|---|
| `--local` | exécuter sur le téléphone lui-même (Termux) au lieu de passer par adb |
| `-s SERIE` | numéro de série adb, si plusieurs appareils sont branchés |
| `--racine CHEMIN` | stockage partagé à inventorier (par défaut `/storage/emulated/0`) |
| `--nb N` | longueur des classements (15 par défaut) |
| `--age JOURS` | âge d'un « vieux » téléchargement (180 par défaut) |
| `--sans-doublons` | ne pas chercher les doublons (plus rapide) |
| `--doublons-min MO` | taille minimale d'un fichier pour la recherche de doublons (1 Mo par défaut) |
| `--html FICHIER` / `--json FICHIER` | écrire aussi un rapport HTML / les données en JSON |
| `-q` | pas de messages de progression |

### Limites

- Depuis Android 11, `Android/data` n'est pas lisible depuis le stockage partagé. Ces données sont comptées dans
  la taille de chaque application (mode ordinateur).
- Android recalcule la taille des applications environ une fois par jour, téléphone en charge et inactif. Sur un
  téléphone tout juste réinitialisé, elle peut manquer.
- L'inventaire du stockage partagé et l'empreinte des doublons peuvent prendre quelques minutes sur un téléphone
  plein. `--sans-doublons` accélère l'analyse.

## Organisation du dépôt

| Chemin | Rôle |
|---|---|
| `stockage_android.py` | l'outil d'analyse du stockage |
| `tests/test_stockage_android.py` | tests (aucun téléphone nécessaire) : lecture de sorties réelles de `df` et `dumpsys`, analyse, diagnostic, rapports, essai de bout en bout sur des fichiers factices |
| `AIDE-MEMOIRE.md` | résumé en une page |

## Tests

```
python3 -m unittest discover -s tests -v
```
