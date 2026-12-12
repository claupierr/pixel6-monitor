# pixel6-monitor: cheat sheet

Read-only storage diagnosis for an Android phone. Python 3.9+, no dependencies. Full details: [README.md](README.md).

**From a computer** (USB debugging on, `adb` installed, phone plugged in):

```
python3 stockage_android.py --html rapport.html --json rapport.json
```

**On the phone** (Termux, no per-app sizes):

```
pkg install python && termux-setup-storage
python stockage_android.py --local --html ~/storage/shared/Download/rapport.html
```

**Useful options:** `--sans-doublons` faster · `--age 90` old-download threshold in days · `--nb 30` longer
rankings · `-s SERIAL` choose a device · `-q` quiet.

**Report levels:** ✖ critique (under 10 % or 2 GB free) · ▲ attention (worth cleaning) · • info.

**Usual quick wins:** clear app caches · empty the gallery trash · WhatsApp › Storage and data › Manage storage ·
sort `Download/` · delete leftover `.apk` files · remove duplicates.

**Tests:** `python3 -m unittest discover -s tests -v`
