"""Tests de outils/stockage_android.py : lecture des sorties Android, analyse, diagnostic, rapports.

    python -m unittest discover -s tests -v

Aucun téléphone n'est nécessaire : les sorties de df et dumpsys sont des extraits réels, et l'essai de bout en bout
lance le script en mode --local sur une arborescence factice dans un dossier temporaire.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stockage_android as sa  # noqa: E402

DF = """Filesystem            1K-blocks     Used Available Use% Mounted on
/dev/root               5000000  4900000    100000  98% /
tmpfs                   3800000     1200   3798800   1% /dev
/dev/block/dm-45      115000000 109000000   6000000  95% /data
/dev/fuse             115000000 109000000   6000000  95% /storage/emulated
/dev/block/dm-45      115000000 109000000   6000000  95% /data
"""

DISKSTATS = """Latency: 3ms [512B Data Write]
Recent Disk Write Speed (kB/s) = 41237
Data-Free: 6000000K / 115000000K total = 5% free
Cache-Free: 6000000K / 115000000K total = 5% free
System-Free: 0K / 5000000K total = 0% free
File-based Encryption: true
App Size: 9000000000
App Data Size: 20000000000
App Cache Size: 3000000000
Photos Size: 30000000000
Videos Size: 25000000000
Audio Size: 1000000000
Downloads Size: 4000000000
System Size: 16000000000
Other Size: 6000000000
Package Names: ["com.whatsapp","com.android.chrome","com.spotify.music"]
App Sizes: [120000000,300000000,90000000]
App Data Sizes: [5000000000,400000000,6000000000]
Cache Sizes: [200000000,1500000000,800000000]
"""


class Lecture(unittest.TestCase):
    def test_df_sans_doublon_ni_partition_vide(self):
        parts = sa.lire_df(DF)
        points = [p.point for p in parts]
        self.assertEqual(points, ["/", "/dev", "/data", "/storage/emulated"])
        data = parts[2]
        self.assertEqual(data.libre, 6000000 * 1024)
        self.assertAlmostEqual(data.taux, 109 / 115, places=3)

    def test_diskstats(self):
        ds = sa.lire_diskstats(DISKSTATS)
        self.assertEqual(ds.data_libre, 6000000 * 1024)
        self.assertEqual(ds.categories["Photos"], 30000000000)
        self.assertEqual(len(ds.applications), 3)
        chrome = ds.applications[1]
        self.assertEqual((chrome.paquet, chrome.cache), ("com.android.chrome", 1500000000))
        self.assertEqual(chrome.total, 300000000 + 400000000 + 1500000000)

    def test_diskstats_refuse(self):
        ds = sa.lire_diskstats("Permission Denial: can't dump diskstats from pid=123")
        self.assertEqual((ds.categories, ds.applications), ({}, []))

    def test_inventaire(self):
        sortie = ("1024|1700000000|/storage/emulated/0/DCIM/Camera/a.jpg\n"
                  "5|1700000000.5|/storage/emulated/0/Download/x|y.pdf\n"
                  "find: permission denied\n")
        f = sa.lire_inventaire(sortie, "/storage/emulated/0")
        self.assertEqual([x.chemin for x in f], ["DCIM/Camera/a.jpg", "Download/x|y.pdf"])
        self.assertEqual(f[1].extension, "pdf")
        self.assertEqual(sa.categorie(f[0]), "Images")
        self.assertEqual(sa.lire_inventaire("1|1|/storage/emulated/0/.nomedia", "/storage/emulated/0")[0].extension,
                         "")

    def test_taille(self):
        self.assertEqual(sa.taille(512), "512 o")
        self.assertEqual(sa.taille(1536 * 1024 ** 2), "1.5 Go")


class Analyse(unittest.TestCase):
    def setUp(self):
        maintenant = time.time()
        vieux = int(maintenant - 400 * 86400)
        Go = sa.Gio
        self.fichiers = [
            sa.Fichier(3 * Go, int(maintenant), "Movies/film.mkv"),
            sa.Fichier(400 * sa.Mio, vieux, "Download/ancien.zip"),
            sa.Fichier(150 * sa.Mio, vieux, "Download/jeu.apk"),
            sa.Fichier(2 * Go, int(maintenant), "Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Video/v.mp4"),
            sa.Fichier(300 * sa.Mio, int(maintenant), "DCIM/.thumbnails/t.jpg"),
            sa.Fichier(10, int(maintenant), "Documents/a.txt"),
        ]
        ds = sa.lire_diskstats(DISKSTATS)
        self.donnees = {"date": "2026-12-12", "appareil": {"ro.product.model": "Test"},
                        "partitions": [p.__dict__ for p in sa.lire_df(DF)],
                        "diskstats": {"categories": ds.categories,
                                      "applications": [x.__dict__ for x in ds.applications]},
                        "fichiers": self.fichiers, "remarques": [],
                        "doublons": [{"taille": 200 * sa.Mio, "md5": "x", "chemins": ["a", "b"],
                                      "gaspille": 200 * sa.Mio}]}
        self.a = sa.analyser(self.donnees, maintenant=maintenant)

    def test_classements(self):
        self.assertEqual(self.a["gros_fichiers"][0][0], "Movies/film.mkv")
        self.assertEqual(self.a["dossiers_niveau1"][0][0], "Movies")
        self.assertEqual(self.a["vieux_telechargements"]["nb"], 2)
        self.assertEqual(self.a["apk"]["nb"], 1)
        self.assertEqual(self.a["apps_lourdes"][0]["paquet"], "com.spotify.music")
        self.assertEqual(self.a["apps_cache"][0]["paquet"], "com.android.chrome")
        noms = {e["nom"] for e in self.a["emplacements_connus"]}
        self.assertIn("Médias WhatsApp", noms)
        self.assertIn("Miniatures de la galerie", noms)

    def test_diagnostic(self):
        diag = self.a["diagnostic"]
        self.assertEqual(diag[0]["niveau"], "critique")  # 5 % libre sur /data
        textes = " ".join(x["constat"] for x in diag)
        for attendu in ("caches d'applications", "com.android.chrome", "Médias WhatsApp", "Miniatures",
                        "téléchargements de plus de 180 jours", "APK", "doublons", "très volumineux"):
            self.assertIn(attendu, textes)
        niveaux = [x["niveau"] for x in diag]
        self.assertEqual(niveaux, sorted(niveaux, key=["critique", "attention", "info"].index))

    def test_rapports(self):
        texte = sa.rapport_texte(self.donnees, self.a)
        self.assertIn("DIAGNOSTIC", texte)
        self.assertIn("com.whatsapp", texte)
        page = sa.rapport_html(self.donnees, self.a)
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertIn("Movies/film.mkv", page)
        j = json.loads(sa.en_json(self.donnees, self.a))
        self.assertNotIn("fichiers", j)
        self.assertIn("diagnostic", j["analyse"])


@unittest.skipUnless(shutil.which("find") and shutil.which("md5sum"), "find et md5sum nécessaires")
class BoutEnBout(unittest.TestCase):
    def test_mode_local(self):
        tmp = Path(tempfile.mkdtemp(prefix="stockage-tests-"))
        try:
            racine = tmp / "partage"
            for rel, contenu in {"DCIM/Camera/a b.jpg": b"x" * 2048, "Download/copie 'a'.jpg": b"x" * 2048,
                                 "Music/s.mp3": b"m" * 100}.items():
                (racine / rel).parent.mkdir(parents=True, exist_ok=True)
                (racine / rel).write_bytes(contenu)
            sortie_html, sortie_json = tmp / "r.html", tmp / "r.json"
            tampon = io.StringIO()
            with redirect_stdout(tampon):
                code = sa.principal(["--local", "--racine", str(racine), "--doublons-min", "0.001", "-q",
                                     "--html", str(sortie_html), "--json", str(sortie_json)])
            self.assertEqual(code, 0)
            self.assertIn("3 fichiers", tampon.getvalue())
            j = json.loads(sortie_json.read_text(encoding="utf-8"))
            self.assertEqual(j["analyse"]["nb_fichiers"], 3)
            self.assertEqual(j["doublons"][0]["chemins"], ["DCIM/Camera/a b.jpg", "Download/copie 'a'.jpg"])
            self.assertTrue(sortie_html.exists())
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
