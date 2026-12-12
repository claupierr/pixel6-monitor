#!/usr/bin/env python3
"""Analyse et diagnostic de l'occupation du stockage d'un appareil Android.

Deux façons de l'utiliser, sans aucune dépendance hors de la bibliothèque standard de Python 3.9+ :

  1. Depuis un ordinateur, téléphone branché en USB avec le débogage USB activé (outil « adb » installé) :
         python3 stockage_android.py                      # rapport dans le terminal
         python3 stockage_android.py --html rapport.html --json rapport.json
         python3 stockage_android.py -s <numéro de série>  # si plusieurs appareils sont branchés

  2. Directement sur le téléphone, dans Termux (après « pkg install python » et « termux-setup-storage ») :
         python stockage_android.py --local

Ce qui est examiné :
  - les partitions (df) : place libre sur /data, le stockage partagé, /system ;
  - les catégories et la taille de chaque application (dumpsys diskstats, par adb seulement : Termux n'a pas le droit
    de le lire) : code, données, cache ;
  - le stockage partagé (/storage/emulated/0) fichier par fichier : dossiers et fichiers les plus lourds, répartition
    par type, vieux téléchargements, APK oubliés, corbeilles, miniatures, médias des messageries, doublons.

Tout est en LECTURE SEULE : le script ne supprime ni ne modifie rien sur l'appareil, il propose seulement des pistes.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field

RACINE_PARTAGEE = "/storage/emulated/0"
Kio, Mio, Gio = 1024, 1024 ** 2, 1024 ** 3

# Répartition par type de fichier (extension en minuscules)
CATEGORIES = {
    "Images": {"jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "dng", "raw", "tif", "tiff"},
    "Vidéos": {"mp4", "mkv", "mov", "avi", "3gp", "webm", "m4v", "ts", "wmv", "flv"},
    "Audio": {"mp3", "m4a", "aac", "ogg", "opus", "flac", "wav", "amr", "wma", "mid"},
    "Documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "txt", "epub", "csv", "rtf"},
    "Archives": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst", "iso"},
    "Applications (APK)": {"apk", "xapk", "apks", "apkm", "obb"},
    "Bases et caches": {"db", "sqlite", "cache", "tmp", "log", "dat", "bin"},
}

# Emplacements connus pour grossir sans qu'on s'en aperçoive (motif sur le chemin relatif à la racine partagée)
EMPLACEMENTS_CONNUS = [
    (r"^(Android/media/com\.whatsapp/WhatsApp|WhatsApp)/Media/", "Médias WhatsApp",
     "WhatsApp › Paramètres › Stockage et données › Gérer le stockage"),
    (r"^(Android/media/com\.whatsapp\.w4b/WhatsApp Business|WhatsApp Business)/Media/", "Médias WhatsApp Business",
     "WhatsApp Business › Paramètres › Stockage et données › Gérer le stockage"),
    (r"^(Telegram|Android/media/org\.telegram\.messenger)/", "Fichiers Telegram",
     "Telegram › Paramètres › Données et stockage › Utilisation du stockage"),
    (r"^(Pictures|DCIM)/(Messenger|Facebook|Instagram|Snapchat)/", "Images des réseaux sociaux",
     "Trier puis supprimer ce qui n'est pas à garder"),
    (r"(^|/)\.thumbnails/", "Miniatures de la galerie",
     "Régénérées automatiquement : leur suppression libère la place sans perte"),
    (r"(^|/)(\.trashed-[^/]*|\.Trash[^/]*|\.trash|\.recycle[^/]*)", "Corbeilles (fichiers déjà supprimés)",
     "Vider la corbeille de la galerie ou du gestionnaire de fichiers"),
    (r"^Android/obb/", "Données de jeux (OBB)", "Désinstaller les jeux auxquels vous ne jouez plus"),
    (r"^Android/data/", "Données d'applications sur le stockage partagé",
     "Effacer les données ou le cache de l'application concernée dans Paramètres › Applications"),
]


# ─────────────────────────────── Accès à l'appareil ───────────────────────────────

class ErreurAppareil(RuntimeError):
    pass


class Acces:
    """Exécute une commande shell sur l'appareil, par adb ou localement (Termux)."""

    def __init__(self, local: bool = False, serie: str | None = None, delai: int = 600):
        self.local = local
        self.serie = serie
        self.delai = delai
        if not local:
            if not shutil.which("adb"):
                raise ErreurAppareil("adb est introuvable. Installez les « Android SDK Platform Tools » ou utilisez "
                                     "--local depuis Termux sur le téléphone.")
            etat = self._lancer(self._adb("get-state"), verifier=False)
            if etat.returncode != 0 or "device" not in etat.stdout:
                raise ErreurAppareil("Aucun appareil prêt (adb get-state : " + (etat.stderr or etat.stdout).strip()
                                     + "). Branchez le téléphone, activez le débogage USB et acceptez l'empreinte.")

    def _adb(self, *args: str) -> list[str]:
        return ["adb"] + (["-s", self.serie] if self.serie else []) + list(args)

    def _lancer(self, commande: list[str], verifier: bool = True) -> subprocess.CompletedProcess:
        try:
            r = subprocess.run(commande, capture_output=True, text=True, errors="replace", timeout=self.delai)
        except subprocess.TimeoutExpired as e:
            raise ErreurAppareil(f"Délai dépassé ({self.delai} s) : {' '.join(commande)[:120]}") from e
        if verifier and r.returncode != 0 and not r.stdout:
            raise ErreurAppareil(f"Échec ({r.returncode}) : {' '.join(commande)[:120]} : {r.stderr.strip()[:300]}")
        return r

    def shell(self, commande: str, verifier: bool = False) -> str:
        """Renvoie la sortie standard ; les erreurs (permissions refusées…) ne sont pas fatales par défaut."""
        if self.local:
            r = self._lancer(["sh", "-c", commande], verifier=verifier)
        else:
            r = self._lancer(self._adb("shell", commande), verifier=verifier)
        return r.stdout


# ─────────────────────────────── Lecture des sorties ───────────────────────────────

@dataclass
class Partition:
    systeme: str
    point: str
    total: int
    utilise: int
    libre: int

    @property
    def taux(self) -> float:
        return self.utilise / self.total if self.total else 0.0


def lire_df(sortie: str) -> list[Partition]:
    """Sortie de « df -k » (toybox ou GNU)."""
    parts, vus = [], set()
    for ligne in sortie.splitlines()[1:]:
        champs = ligne.split()
        if len(champs) < 6 or not champs[1].isdigit():
            continue
        systeme, total, utilise, libre = champs[0], int(champs[1]), int(champs[2]), int(champs[3])
        point = " ".join(champs[5:])
        if total == 0 or point in vus:
            continue
        vus.add(point)
        parts.append(Partition(systeme, point, total * Kio, utilise * Kio, libre * Kio))
    return parts


@dataclass
class Application:
    paquet: str
    code: int
    donnees: int
    cache: int

    @property
    def total(self) -> int:
        return self.code + self.donnees + self.cache


@dataclass
class Diskstats:
    categories: dict[str, int] = field(default_factory=dict)
    applications: list[Application] = field(default_factory=list)
    data_libre: int | None = None
    data_total: int | None = None


def lire_diskstats(sortie: str) -> Diskstats:
    """Sortie de « dumpsys diskstats » (Android 8 et suivants)."""
    ds = Diskstats()
    m = re.search(r"Data-Free:\s*(\d+)K\s*/\s*(\d+)K", sortie)
    if m:
        ds.data_libre, ds.data_total = int(m.group(1)) * Kio, int(m.group(2)) * Kio
    for cle, nom in [("App Size", "Code des applications"), ("App Data Size", "Données des applications"),
                     ("App Cache Size", "Cache des applications"), ("Photos Size", "Photos"),
                     ("Videos Size", "Vidéos"), ("Audio Size", "Audio"), ("Downloads Size", "Téléchargements"),
                     ("System Size", "Système"), ("Other Size", "Autres fichiers")]:
        m = re.search(rf"^{cle}:\s*(\d+)\s*$", sortie, re.M)
        if m:
            ds.categories[nom] = int(m.group(1))

    def tableau(cle: str) -> list:
        m = re.search(rf"^{cle}:\s*(\[.*\])\s*$", sortie, re.M)
        if not m:
            return []
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return []

    noms, codes, donnees, caches = (tableau("Package Names"), tableau("App Sizes"),
                                    tableau("App Data Sizes"), tableau("Cache Sizes"))
    if noms and len(noms) == len(codes) == len(donnees) == len(caches):
        ds.applications = [Application(n, int(c), int(d), int(k)) for n, c, d, k in zip(noms, codes, donnees, caches)]
    return ds


@dataclass
class Fichier:
    taille: int
    modifie: int  # horodatage Unix
    chemin: str   # relatif à la racine partagée

    @property
    def extension(self) -> str:
        nom = self.chemin.rsplit("/", 1)[-1]
        return nom.rsplit(".", 1)[-1].lower() if "." in nom.lstrip(".") else ""


def lire_inventaire(sortie: str, racine: str) -> list[Fichier]:
    """Lignes « taille|mtime|chemin » produites par find + stat."""
    fichiers, prefixe = [], racine.rstrip("/") + "/"
    for ligne in sortie.splitlines():
        champs = ligne.split("|", 2)
        if len(champs) != 3 or not champs[0].isdigit():
            continue
        chemin = champs[2]
        if chemin.startswith(prefixe):
            chemin = chemin[len(prefixe):]
        try:
            modifie = int(float(champs[1]))
        except ValueError:
            modifie = 0
        fichiers.append(Fichier(int(champs[0]), modifie, chemin))
    return fichiers


def categorie(f: Fichier) -> str:
    ext = f.extension
    for nom, exts in CATEGORIES.items():
        if ext in exts:
            return nom
    return "Autres"


# ─────────────────────────────── Collecte ───────────────────────────────

def collecter(acces: Acces, racine: str, journal) -> dict:
    donnees: dict = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": "local" if acces.local else "adb",
                     "racine": racine, "remarques": []}

    journal("Identification de l'appareil…")
    props = {}
    for cle in ("ro.product.manufacturer", "ro.product.model", "ro.build.version.release", "ro.build.version.sdk"):
        props[cle] = acces.shell(f"getprop {cle}").strip()
    donnees["appareil"] = props

    journal("Partitions (df)…")
    donnees["partitions"] = [p.__dict__ for p in lire_df(acces.shell("df -k 2>/dev/null"))]

    journal("Statistiques d'Android (dumpsys diskstats)…")
    brut = acces.shell("dumpsys diskstats 2>&1")
    ds = lire_diskstats(brut)
    if not ds.categories and not ds.applications:
        donnees["remarques"].append(
            "dumpsys diskstats n'est pas lisible ici (normal sous Termux) : pas de taille par application. "
            "Lancez le script depuis un ordinateur avec adb pour l'obtenir.")
    elif not ds.applications:
        donnees["remarques"].append("dumpsys diskstats ne donne pas encore la taille des applications : Android la "
                                    "calcule une fois par jour environ, téléphone en charge et inactif.")
    donnees["diskstats"] = {"categories": ds.categories, "data_libre": ds.data_libre, "data_total": ds.data_total,
                            "applications": [a.__dict__ for a in ds.applications]}

    journal(f"Inventaire du stockage partagé ({racine}) — peut prendre quelques minutes…")
    commande = (f"find {shlex.quote(racine)}/ -type f -exec stat -c '%s|%Y|%n' {{}} + 2>/dev/null")
    fichiers = lire_inventaire(acces.shell(commande), racine)
    if not fichiers:
        donnees["remarques"].append(
            f"Aucun fichier lu dans {racine}. Sous Termux, lancez « termux-setup-storage » et accordez l'accès.")
    donnees["fichiers"] = fichiers
    if not any(f.chemin.startswith("Android/data/") for f in fichiers):
        donnees["remarques"].append("Android/data n'est pas lisible (Android 11 et suivants le protègent) : "
                                    "ces données sont comptées dans la taille de chaque application.")
    return donnees


def chercher_doublons(acces: Acces, racine: str, fichiers: list[Fichier], seuil: int, journal) -> list[dict]:
    """Groupes de fichiers identiques (même taille puis même MD5), à partir de `seuil` octets."""
    par_taille: dict[int, list[Fichier]] = defaultdict(list)
    for f in fichiers:
        if f.taille >= seuil and not f.chemin.startswith("Android/"):
            par_taille[f.taille].append(f)
    candidats = [f for groupe in par_taille.values() if len(groupe) > 1 for f in groupe]
    if not candidats:
        return []
    journal(f"Recherche de doublons : empreinte de {len(candidats)} fichiers candidats…")
    empreintes: dict[str, str] = {}
    lot = 40
    for i in range(0, len(candidats), lot):
        chemins = [f"{racine}/{f.chemin}" for f in candidats[i:i + lot]]
        sortie = acces.shell("md5sum " + " ".join(shlex.quote(c) for c in chemins) + " 2>/dev/null")
        for ligne in sortie.splitlines():
            m = re.match(r"^\\?([0-9a-f]{32})\s+\*?(.+)$", ligne)
            if m:
                empreintes[m.group(2)] = m.group(1)
    groupes: dict[tuple[int, str], list[Fichier]] = defaultdict(list)
    for f in candidats:
        e = empreintes.get(f"{racine}/{f.chemin}")
        if e:
            groupes[(f.taille, e)].append(f)
    resultat = [{"taille": t, "md5": e, "chemins": sorted(x.chemin for x in g),
                 "gaspille": t * (len(g) - 1)} for (t, e), g in groupes.items() if len(g) > 1]
    return sorted(resultat, key=lambda d: -d["gaspille"])


# ─────────────────────────────── Analyse ───────────────────────────────

def analyser(donnees: dict, maintenant: float | None = None, nb: int = 15, age_vieux: int = 180) -> dict:
    maintenant = maintenant or time.time()
    fichiers: list[Fichier] = donnees.get("fichiers", [])
    a: dict = {}

    # Dossiers : taille cumulée aux niveaux 1, 2 et 3
    dossiers: dict[str, int] = defaultdict(int)
    for f in fichiers:
        parties = f.chemin.split("/")[:-1]
        for n in range(1, min(len(parties), 3) + 1):
            dossiers["/".join(parties[:n])] += f.taille
    a["total_partage"] = sum(f.taille for f in fichiers)
    a["nb_fichiers"] = len(fichiers)
    a["dossiers_niveau1"] = sorted(((d, t) for d, t in dossiers.items() if "/" not in d), key=lambda x: -x[1])
    a["dossiers_lourds"] = sorted(((d, t) for d, t in dossiers.items() if d.count("/") >= 1),
                                  key=lambda x: -x[1])[:nb]

    par_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for f in fichiers:
        c = par_cat[categorie(f)]
        c[0] += f.taille
        c[1] += 1
    a["categories"] = sorted(((c, t, n) for c, (t, n) in par_cat.items()), key=lambda x: -x[1])

    a["gros_fichiers"] = [(f.chemin, f.taille, f.modifie) for f in sorted(fichiers, key=lambda f: -f.taille)[:nb]]

    limite = maintenant - age_vieux * 86400
    vieux = [f for f in fichiers if re.match(r"^(Download|Downloads)/", f.chemin) and 0 < f.modifie < limite]
    a["vieux_telechargements"] = {"nb": len(vieux), "taille": sum(f.taille for f in vieux), "jours": age_vieux,
                                  "exemples": [(f.chemin, f.taille) for f in sorted(vieux, key=lambda f: -f.taille)[:5]]}

    apk = [f for f in fichiers if f.extension in {"apk", "xapk", "apks", "apkm"}]
    a["apk"] = {"nb": len(apk), "taille": sum(f.taille for f in apk),
                "exemples": [(f.chemin, f.taille) for f in sorted(apk, key=lambda f: -f.taille)[:5]]}

    connus = []
    for motif, nom, conseil in EMPLACEMENTS_CONNUS:
        rx = re.compile(motif)
        sel = [f for f in fichiers if rx.search(f.chemin)]
        if sel:
            connus.append({"nom": nom, "taille": sum(f.taille for f in sel), "nb": len(sel), "conseil": conseil})
    a["emplacements_connus"] = sorted(connus, key=lambda d: -d["taille"])

    apps = [Application(**x) for x in donnees.get("diskstats", {}).get("applications", [])]
    a["apps_lourdes"] = [x.__dict__ | {"total": x.total} for x in sorted(apps, key=lambda x: -x.total)[:nb]]
    a["apps_cache"] = [x.__dict__ for x in sorted(apps, key=lambda x: -x.cache)[:nb] if x.cache > 0]
    a["cache_total"] = sum(x.cache for x in apps)
    a["doublons"] = donnees.get("doublons", [])
    a["doublons_gaspille"] = sum(d["gaspille"] for d in a["doublons"])
    a["diagnostic"] = diagnostiquer(donnees, a)
    return a


def diagnostiquer(donnees: dict, a: dict) -> list[dict]:
    """Constats classés : critique > attention > info, chacun avec une piste d'action."""
    d: list[dict] = []

    def ajouter(niveau, constat, action, gain=0):
        d.append({"niveau": niveau, "constat": constat, "action": action, "gain": gain})

    parts = [Partition(**p) for p in donnees.get("partitions", [])]
    data = next((p for p in parts if p.point == "/data"), None) or \
        next((p for p in parts if p.point.startswith("/storage/emulated")), None)
    if data:
        libre = data.libre / data.total
        txt = f"Stockage interne : {taille(data.libre)} libres sur {taille(data.total)} ({libre:.0%})"
        if libre < 0.10 or data.libre < 2 * Gio:
            ajouter("critique", txt + ". Android ralentit, les mises à jour et les photos peuvent échouer.",
                    "Libérer de la place en priorité avec les pistes ci-dessous.")
        elif libre < 0.20:
            ajouter("attention", txt + ".", "Prévoir un nettoyage : sous 10 % de place libre, Android ralentit.")
        else:
            ajouter("info", txt + ".", "Rien d'urgent.")

    cats = donnees.get("diskstats", {}).get("categories", {})
    if cats.get("Système", 0) > 0 and data and cats["Système"] > 0.35 * data.total:
        ajouter("info", f"Le système occupe {taille(cats['Système'])}.", "Partie non réductible (Android et ses "
                "mises à jour).")
    if cats.get("Autres fichiers", 0) > 5 * Gio:
        ajouter("attention", f"« Autres fichiers » : {taille(cats['Autres fichiers'])} non classés par Android.",
                "Voir les dossiers les plus lourds du stockage partagé ci-dessous.")

    if a["cache_total"] > 1 * Gio:
        noms = ", ".join(x["paquet"] for x in a["apps_cache"][:3])
        ajouter("attention", f"Les caches d'applications occupent {taille(a['cache_total'])} (surtout : {noms}).",
                "Paramètres › Applications › (application) › Stockage › Vider le cache. Sans perte de données.",
                a["cache_total"])
    for x in a["apps_cache"]:
        if x["cache"] > 500 * Mio:
            ajouter("attention", f"{x['paquet']} : {taille(x['cache'])} de cache.",
                    "Vider le cache de cette application.", x["cache"])
    for x in a["apps_lourdes"][:5]:
        if x["donnees"] > 4 * Gio:
            ajouter("info", f"{x['paquet']} garde {taille(x['donnees'])} de données.",
                    "Vérifier dans l'application (téléchargements hors ligne, médias, cartes…).")

    for e in a["emplacements_connus"]:
        seuil = 200 * Mio if "Miniatures" in e["nom"] or "Corbeilles" in e["nom"] else 1 * Gio
        if e["taille"] > seuil:
            ajouter("attention", f"{e['nom']} : {taille(e['taille'])} ({e['nb']} fichiers).", e["conseil"],
                    e["taille"])

    v = a["vieux_telechargements"]
    if v["taille"] > 200 * Mio:
        ajouter("attention", f"{v['nb']} téléchargements de plus de {v['jours']} jours : {taille(v['taille'])}.",
                "Trier le dossier Download (souvent des fichiers ouverts une fois puis oubliés).", v["taille"])
    if a["apk"]["taille"] > 100 * Mio:
        ajouter("attention", f"{a['apk']['nb']} fichiers d'installation (APK) : {taille(a['apk']['taille'])}.",
                "Une fois l'application installée, l'APK n'est plus utile.", a["apk"]["taille"])
    if a["doublons_gaspille"] > 100 * Mio:
        ajouter("attention", f"{len(a['doublons'])} groupes de doublons : {taille(a['doublons_gaspille'])} "
                "en trop.", "Ne garder qu'un exemplaire de chaque (liste dans le rapport).", a["doublons_gaspille"])
    for chemin, t, _ in a["gros_fichiers"]:
        if t > 2 * Gio:
            ajouter("info", f"Fichier très volumineux : {chemin} ({taille(t)}).",
                    "Le déplacer vers un ordinateur, un NAS ou une carte SD s'il n'est pas utile ici.")

    for r in donnees.get("remarques", []):
        ajouter("info", r, "")
    ordre = {"critique": 0, "attention": 1, "info": 2}
    return sorted(d, key=lambda x: (ordre[x["niveau"]], -x["gain"]))


# ─────────────────────────────── Restitution ───────────────────────────────

def taille(octets: float | None) -> str:
    if octets is None:
        return "?"
    for unite in ("o", "Ko", "Mo", "Go", "To"):
        if abs(octets) < 1024 or unite == "To":
            return f"{octets:.0f} {unite}" if unite == "o" else f"{octets:.1f} {unite}"
        octets /= 1024
    return ""


def barre(part: float, largeur: int = 20) -> str:
    plein = round(max(0.0, min(1.0, part)) * largeur)
    return "█" * plein + "·" * (largeur - plein)


def rapport_texte(donnees: dict, a: dict) -> str:
    L: list[str] = []
    p = donnees.get("appareil", {})
    titre = " ".join(x for x in (p.get("ro.product.manufacturer"), p.get("ro.product.model")) if x) or "Appareil"
    L.append(f"═══ Analyse du stockage — {titre} (Android {p.get('ro.build.version.release', '?')}) "
             f"— {donnees['date']} ═══")

    L.append("\n▶ DIAGNOSTIC")
    icone = {"critique": "✖", "attention": "▲", "info": "•"}
    for x in a["diagnostic"]:
        gain = f"  [gain possible : {taille(x['gain'])}]" if x["gain"] else ""
        L.append(f"  {icone[x['niveau']]} {x['constat']}{gain}")
        if x["action"]:
            L.append(f"      → {x['action']}")

    L.append("\n▶ PARTITIONS")
    for q in donnees.get("partitions", []):
        if q["point"] in ("/data", "/system", "/", "/vendor", "/product") or q["point"].startswith("/storage/emulated"):
            part = q["utilise"] / q["total"] if q["total"] else 0
            L.append(f"  {q['point']:<28} {barre(part)} {part:4.0%}  {taille(q['utilise']):>9} / "
                     f"{taille(q['total']):>9}  (libre {taille(q['libre'])})")

    cats = donnees.get("diskstats", {}).get("categories", {})
    if cats:
        L.append("\n▶ RÉPARTITION SELON ANDROID (dumpsys diskstats)")
        tot = sum(cats.values()) or 1
        for nom, t in sorted(cats.items(), key=lambda x: -x[1]):
            L.append(f"  {nom:<28} {barre(t / tot)} {taille(t):>9}")

    if a["apps_lourdes"]:
        L.append("\n▶ APPLICATIONS LES PLUS LOURDES (code + données + cache)")
        L.append(f"  {'Paquet':<45} {'Total':>9} {'Code':>9} {'Données':>9} {'Cache':>9}")
        for x in a["apps_lourdes"]:
            L.append(f"  {x['paquet'][:45]:<45} {taille(x['total']):>9} {taille(x['code']):>9} "
                     f"{taille(x['donnees']):>9} {taille(x['cache']):>9}")

    L.append(f"\n▶ STOCKAGE PARTAGÉ : {taille(a['total_partage'])} en {a['nb_fichiers']} fichiers")
    tot = a["total_partage"] or 1
    L.append("  Par type :")
    for c, t, n in a["categories"]:
        L.append(f"    {c:<24} {barre(t / tot)} {taille(t):>9}  ({n} fichiers)")
    L.append("  Dossiers principaux :")
    for d, t in a["dossiers_niveau1"][:12]:
        L.append(f"    {d[:40]:<40} {barre(t / tot)} {taille(t):>9}")
    L.append("  Sous-dossiers les plus lourds :")
    for d, t in a["dossiers_lourds"]:
        L.append(f"    {taille(t):>9}  {d}")
    L.append("  Fichiers les plus lourds :")
    for c, t, m in a["gros_fichiers"]:
        L.append(f"    {taille(t):>9}  {time.strftime('%Y-%m-%d', time.localtime(m)) if m else '?':<10}  {c}")
    if a["emplacements_connus"]:
        L.append("  Emplacements à surveiller :")
        for e in a["emplacements_connus"]:
            L.append(f"    {taille(e['taille']):>9}  {e['nom']} ({e['nb']} fichiers)")
    if a["doublons"]:
        L.append(f"  Doublons ({taille(a['doublons_gaspille'])} en trop) :")
        for g in a["doublons"][:10]:
            L.append(f"    {taille(g['taille']):>9} × {len(g['chemins'])}  " + "  |  ".join(g["chemins"][:4]))
    return "\n".join(L)


def rapport_html(donnees: dict, a: dict) -> str:
    e = html.escape

    def tableau(entetes, lignes):
        t = "<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in entetes) + "</tr>"
        for ligne in lignes:
            t += "<tr>" + "".join(f"<td>{c}</td>" for c in ligne) + "</tr>"
        return t + "</table>"

    def jauge(part):
        return f'<span class="jauge"><span style="width:{max(0, min(1, part)) * 100:.1f}%"></span></span>'

    p = donnees.get("appareil", {})
    titre = e(" ".join(x for x in (p.get("ro.product.manufacturer"), p.get("ro.product.model")) if x) or "Appareil")
    s = [f"<h1>Analyse du stockage — {titre}</h1><p class='sous'>Android {e(p.get('ro.build.version.release', '?'))}"
         f" · {e(donnees['date'])} · lecture seule, rien n'a été modifié</p>", "<h2>Diagnostic</h2><ul class='diag'>"]
    for x in a["diagnostic"]:
        gain = f" <b>gain possible : {taille(x['gain'])}</b>" if x["gain"] else ""
        act = f"<br><small>→ {e(x['action'])}</small>" if x["action"] else ""
        s.append(f"<li class='{x['niveau']}'>{e(x['constat'])}{gain}{act}</li>")
    s.append("</ul><h2>Partitions</h2>")
    s.append(tableau(["Point de montage", "Occupation", "Utilisé", "Total", "Libre"], [
        (e(q["point"]), jauge(q["utilise"] / q["total"]) + f" {q['utilise'] / q['total']:.0%}",
         taille(q["utilise"]), taille(q["total"]), taille(q["libre"]))
        for q in donnees.get("partitions", [])
        if q["point"] in ("/data", "/system", "/", "/vendor", "/product") or q["point"].startswith("/storage/emulated")]))
    cats = donnees.get("diskstats", {}).get("categories", {})
    if cats:
        tot = sum(cats.values()) or 1
        s.append("<h2>Répartition selon Android</h2>")
        s.append(tableau(["Catégorie", "", "Taille"], [(e(n), jauge(t / tot), taille(t))
                                                         for n, t in sorted(cats.items(), key=lambda x: -x[1])]))
    if a["apps_lourdes"]:
        s.append("<h2>Applications les plus lourdes</h2>")
        s.append(tableau(["Paquet", "Total", "Code", "Données", "Cache"], [
            (e(x["paquet"]), taille(x["total"]), taille(x["code"]), taille(x["donnees"]), taille(x["cache"]))
            for x in a["apps_lourdes"]]))
    tot = a["total_partage"] or 1
    s.append(f"<h2>Stockage partagé — {taille(a['total_partage'])} en {a['nb_fichiers']} fichiers</h2>")
    s.append(tableau(["Type", "", "Taille", "Fichiers"], [(e(c), jauge(t / tot), taille(t), n)
                                                          for c, t, n in a["categories"]]))
    s.append("<h3>Dossiers principaux</h3>")
    s.append(tableau(["Dossier", "", "Taille"], [(e(d), jauge(t / tot), taille(t))
                                                 for d, t in a["dossiers_niveau1"][:15]]))
    s.append("<h3>Sous-dossiers les plus lourds</h3>")
    s.append(tableau(["Dossier", "Taille"], [(e(d), taille(t)) for d, t in a["dossiers_lourds"]]))
    s.append("<h3>Fichiers les plus lourds</h3>")
    s.append(tableau(["Fichier", "Taille", "Modifié"], [
        (e(c), taille(t), time.strftime("%Y-%m-%d", time.localtime(m)) if m else "?")
        for c, t, m in a["gros_fichiers"]]))
    if a["doublons"]:
        s.append(f"<h3>Doublons — {taille(a['doublons_gaspille'])} en trop</h3>")
        s.append(tableau(["Taille", "Copies", "Chemins"], [
            (taille(g["taille"]), len(g["chemins"]), "<br>".join(e(c) for c in g["chemins"]))
            for g in a["doublons"][:50]]))
    style = """body{font:15px/1.45 system-ui,sans-serif;background:#121417;color:#e6e6e6;max-width:1100px;
margin:auto;padding:1rem}h1{margin-bottom:0}.sous{color:#9aa0a6}h2{border-bottom:1px solid #333;padding-bottom:.2rem;
margin-top:2rem}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.3rem .6rem;
border-bottom:1px solid #26292e;vertical-align:top;word-break:break-all}th{color:#9aa0a6;font-weight:500}
.jauge{display:inline-block;width:140px;height:9px;background:#2a2e34;border-radius:5px;vertical-align:middle}
.jauge span{display:block;height:100%;background:#5b9cf5;border-radius:5px}ul.diag{list-style:none;padding:0}
.diag li{padding:.5rem .8rem;margin:.4rem 0;border-left:4px solid #5f6368;background:#1b1e22;border-radius:4px}
.diag .critique{border-color:#e5534b}.diag .attention{border-color:#d29922}.diag small{color:#9aa0a6}"""
    return (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>Stockage — {titre}</title><style>{style}</style>"
            f"</head><body>{''.join(s)}</body></html>")


def en_json(donnees: dict, a: dict) -> str:
    sortie = {k: v for k, v in donnees.items() if k != "fichiers"}
    sortie["analyse"] = a
    return json.dumps(sortie, ensure_ascii=False, indent=2)


# ─────────────────────────────── Point d'entrée ───────────────────────────────

def principal(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analyse et diagnostic du stockage d'un appareil Android (lecture seule).")
    ap.add_argument("--local", action="store_true",
                    help="exécuter sur le téléphone lui-même (Termux) au lieu de passer par adb")
    ap.add_argument("-s", "--serie", help="numéro de série adb, si plusieurs appareils sont branchés")
    ap.add_argument("--racine", default=RACINE_PARTAGEE, help=f"stockage partagé à inventorier ({RACINE_PARTAGEE})")
    ap.add_argument("--nb", type=int, default=15, help="nombre de lignes des classements (15)")
    ap.add_argument("--age", type=int, default=180, help="âge en jours d'un « vieux » téléchargement (180)")
    ap.add_argument("--sans-doublons", action="store_true", help="ne pas chercher les doublons (plus rapide)")
    ap.add_argument("--doublons-min", type=float, default=1.0, help="taille minimale d'un doublon, en Mo (1)")
    ap.add_argument("--html", metavar="FICHIER", help="écrire aussi un rapport HTML")
    ap.add_argument("--json", metavar="FICHIER", help="écrire aussi les données et l'analyse en JSON")
    ap.add_argument("-q", "--silencieux", action="store_true", help="pas de messages de progression")
    args = ap.parse_args(argv)

    local = args.local or (os.path.exists("/system/build.prop") and not shutil.which("adb"))

    def journal(msg):
        if not args.silencieux:
            print("… " + msg, file=sys.stderr, flush=True)

    try:
        acces = Acces(local=local, serie=args.serie)
        donnees = collecter(acces, args.racine.rstrip("/"), journal)
        if not args.sans_doublons:
            donnees["doublons"] = chercher_doublons(acces, args.racine.rstrip("/"), donnees["fichiers"],
                                                    int(args.doublons_min * Mio), journal)
    except ErreurAppareil as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    a = analyser(donnees, nb=args.nb, age_vieux=args.age)
    print(rapport_texte(donnees, a))
    if args.html:
        with open(args.html, "w", encoding="utf-8") as f:
            f.write(rapport_html(donnees, a))
        journal(f"Rapport HTML écrit : {args.html}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(en_json(donnees, a))
        journal(f"Données JSON écrites : {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
