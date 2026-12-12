# pixel6-monitor

Tools for monitoring a Google Pixel 6 (or any Android phone). The first tool analyses storage usage and diagnoses
what is filling it up.

For the short version, see [CHEATSHEET.md](CHEATSHEET.md).

## `stockage_android.py`: storage analysis and diagnosis

A single Python script, standard library only (Python 3.9+). It is **read-only**: it never deletes or changes
anything on the phone. It measures, then suggests what to clean up. Its messages and reports are in French.

### What it examines

| Source | What it gives |
|---|---|
| `df` | free space on `/data` (internal storage), shared storage and `/system` |
| `dumpsys diskstats` (over adb only) | Android's own breakdown (photos, videos, audio, downloads, apps, system, other), plus code, data and cache size of every app |
| full inventory of `/storage/emulated/0` | heaviest folders and files, breakdown by file type, old downloads, leftover APKs, trash folders, gallery thumbnails, WhatsApp and Telegram media, game data (OBB), duplicates (same size, then same MD5) |

### The diagnosis

Each finding is ranked **critique** (critical), **attention** (warning) or **info**. Each one comes with an action
and, where it applies, the space it would free. Main thresholds:

| Finding | Level |
|---|---|
| internal storage under 10 % free or under 2 GB free | critical |
| internal storage under 20 % free | warning |
| app caches over 1 GB in total, or one app over 500 MB | warning |
| WhatsApp, Telegram, social media or OBB data over 1 GB | warning |
| gallery thumbnails or trash folders over 200 MB | warning |
| downloads older than 180 days over 200 MB | warning |
| APK files over 100 MB, duplicates over 100 MB wasted | warning |
| one app keeping over 4 GB of data, a single file over 2 GB | info |

### Running it from a computer (most complete report)

1. On the phone, enable developer options: *Settings › About phone › tap "Build number" 7 times*. Then turn on
   *Settings › System › Developer options › USB debugging*.
2. On the computer, install the Android SDK Platform Tools (`adb`). Plug in the phone and accept the computer's
   fingerprint on the phone.
3. Run:

```
python3 stockage_android.py --html rapport.html --json rapport.json
```

The text report is printed in the terminal; `rapport.html` is a self-contained page, `rapport.json` holds the
collected data and the analysis.

### Running it on the phone, in Termux

```
pkg install python
termux-setup-storage
python stockage_android.py --local --html ~/storage/shared/Download/rapport.html
```

Android does not let Termux read `dumpsys diskstats`, so per-app sizes are missing in this mode.

### Options

| Option | Effect |
|---|---|
| `--local` | run on the phone itself (Termux) instead of through adb |
| `-s SERIAL` | adb serial number, when several devices are plugged in |
| `--racine PATH` | shared storage to inventory (default `/storage/emulated/0`) |
| `--nb N` | length of the rankings (default 15) |
| `--age DAYS` | age of an "old" download (default 180) |
| `--sans-doublons` | skip the duplicate search (faster) |
| `--doublons-min MB` | smallest file checked for duplicates (default 1 MB) |
| `--html FILE` / `--json FILE` | also write an HTML report / JSON data |
| `-q` | no progress messages |

### Limits

- Since Android 11, `Android/data` cannot be read from shared storage. That data is counted in each app's size
  instead (computer mode).
- Android recomputes the per-app sizes about once a day, while the phone is charging and idle. On a freshly
  reset phone they may be missing.
- Scanning shared storage and hashing duplicates can take a few minutes on a full phone. `--sans-doublons` speeds
  it up.

## Repository layout

| Path | Role |
|---|---|
| `stockage_android.py` | the storage analysis tool |
| `tests/test_stockage_android.py` | tests (no phone needed): parsing of real `df` and `dumpsys` output, analysis, diagnosis, reports, an end-to-end run on fake files |
| `CHEATSHEET.md` | one-page summary |

## Tests

```
python3 -m unittest discover -s tests -v
```
