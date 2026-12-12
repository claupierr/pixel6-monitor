# pixel6-monitor

## `stockage_android.py` — analyse et diagnostic du stockage d'un appareil Android

Script Python autonome (bibliothèque standard seulement, Python 3.9+), **en lecture seule** : il ne supprime ni ne
modifie rien, il mesure et propose des pistes.

### Depuis un ordinateur (recommandé : rapport le plus complet)

1. Sur le téléphone : *Paramètres › À propos › appuyer 7 fois sur « Numéro de build »*, puis
   *Options pour les développeurs › Débogage USB*.
2. Sur l'ordinateur : installer les *Android SDK Platform Tools* (`adb`), brancher le téléphone, accepter l'empreinte.
3. Lancer :

```
python3 stockage_android.py --html rapport.html --json rapport.json
```

### Sur le téléphone, dans Termux

```
pkg install python
termux-setup-storage
python stockage_android.py --local --html ~/storage/shared/Download/rapport.html
```

Termux n'a pas le droit de lire `dumpsys diskstats` : la taille par application manque dans ce mode.

### Ce qui est analysé

| Source | Contenu |
|---|---|
| `df` | place libre de `/data`, du stockage partagé, de `/system` |
| `dumpsys diskstats` (adb) | répartition selon Android (photos, vidéos, applications, système…), code, données et cache de chaque application |
| inventaire de `/storage/emulated/0` | dossiers et fichiers les plus lourds, répartition par type, vieux téléchargements, APK oubliés, corbeilles, miniatures, médias WhatsApp et Telegram, données de jeux (OBB), doublons (taille puis MD5) |

Le **diagnostic** classe les constats en *critique* / *attention* / *info*, chacun avec une action conseillée et
le gain de place possible. Options utiles : `--sans-doublons` (plus rapide), `--age 90` (seuil des vieux
téléchargements), `--nb 30` (longueur des classements), `-s SERIE` (plusieurs appareils branchés).

Tests : `python -m unittest discover -s tests -v` (aucun téléphone nécessaire).
