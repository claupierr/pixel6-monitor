# pixel6-monitor : aide-mémoire

Diagnostic du stockage d'un téléphone Android, en lecture seule. Python 3.9+, sans dépendance. Détails complets :
[README.md](README.md).

**Depuis un ordinateur** (débogage USB activé, `adb` installé, téléphone branché) :

```
python3 stockage_android.py --html rapport.html --json rapport.json
```

**Sur le téléphone** (Termux, sans la taille des applications) :

```
pkg install python && termux-setup-storage
python stockage_android.py --local --html ~/storage/shared/Download/rapport.html
```

**Options utiles :** `--sans-doublons` plus rapide · `--age 90` seuil des vieux téléchargements, en jours ·
`--nb 30` classements plus longs · `-s SERIE` choisir l'appareil · `-q` silencieux.

**Niveaux du rapport :** ✖ critique (moins de 10 % ou de 2 Go libres) · ▲ attention (à nettoyer) · • info.

**Gains rapides habituels :** vider le cache des applications · vider la corbeille de la galerie · WhatsApp ›
Stockage et données › Gérer le stockage · trier `Download/` · supprimer les `.apk` oubliés · supprimer les doublons.

**Tests :** `python3 -m unittest discover -s tests -v`
