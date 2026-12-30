"""The .pvsekai file: a ZIP with sekaipv.json and the files the game loads.

  sekaipv.json                         song details, and size + md5 of every file
  jacket.png                           small cover for lists
  music/jacket/jacket_s_<name>         cover            \
  music/music_score/<name>_01          charts            | Unity files for one platform,
  music/long/<name>_01, _02 ...        song, per vocal   | same format as the game's own
  music/short/<name>_01, _02 ...       preview           |
  live/2dmode/original_mv/<name>       video, if any    /

Every song has its own id, like PvSk-12234-10976-34584. <name> is "asset" in sekaipv.json; files without one use the id.
"voices" has one {type, caption} per vocal, "mv" is true when there is a video. The game needs these exact file names.
"""
import hashlib
import io
import json
import re
import secrets
import zipfile

from charts import DIFFS, SongError

VERSION = 2  # files from version 1 still work
PLATFORMS = ("ios", "android")
MAX_TOTAL = 400 * 1024 * 1024
ID = re.compile(r"PvSk-\d{5}-\d{5}-\d{5}|pv_[0-9a-f]{32}", re.A)
VOCALS = {"original_song": "Original", "sekai": "Sekai", "virtual_singer": "Virtual Singer", "another_vocal": "Another vocal", "instrumental": "Instrumental"}
TEXTS = ("title", "artist", "composer", "lyricist", "arranger", "vocals", "charter")


def new_id():
    """A new one every time. There are 1,000,000,000,000,000 of them, so two songs won't get the same."""
    n = f"{secrets.randbelow(10 ** 15):015d}"
    return f"PvSk-{n[:5]}-{n[5:10]}-{n[10:]}"


def asset(info):
    return info.get("asset") or info["id"]


def voices(info):
    return info.get("voices") or [{"type": "", "caption": info["vocals"]}]


def bundle_names(info):  # the names the game uses for its own songs
    a = asset(info)
    names = [f"music/jacket/jacket_s_{a}", f"music/music_score/{a}_01"]
    for n in range(1, len(voices(info)) + 1):
        names += [f"music/long/{a}_{n:02d}", f"music/short/{a}_{n:02d}"]
    return names + ([f"live/2dmode/original_mv/{a}"] if info.get("mv") else [])


def file_name(title, platform):
    safe = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", title).strip(" .")[:80] or "chart"
    return f"{safe}.{platform}.pvsekai"


def write(info, platform, files):
    info = dict(info, format="sekaipv", version=VERSION, platform=platform,
                files={n: {"size": len(b), "md5": hashlib.md5(b).hexdigest()} for n, b in files.items()})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("sekaipv.json", json.dumps(info, ensure_ascii=False, indent=1))
        for n, b in files.items():
            z.writestr(n, b, zipfile.ZIP_DEFLATED if n.endswith(".png") else zipfile.ZIP_STORED)
    return out.getvalue()


def check_info(d):
    if not isinstance(d, dict) or d.get("format") != "sekaipv":
        raise SongError("This is not a .pvsekai file.")
    if d.get("version") not in (1, 2):
        raise SongError("This file was made with another version of the builder.")
    if d.get("platform") not in PLATFORMS or not ID.fullmatch(str(d.get("id"))):
        raise SongError("The song details in this file are broken.")
    if not all(isinstance(d.get(k), str) and len(d[k]) <= 200 for k in TEXTS) or not d["title"].strip():
        raise SongError("The song details in this file are broken.")
    rows = d.get("difficulties")
    whole = lambda v, lo, hi: type(v) is int and lo <= v <= hi
    if not isinstance(rows, dict) or not rows or any(
            k not in DIFFS or not isinstance(v, dict) or not whole(v.get("level"), 1, 99) or not whole(v.get("notes"), 1, 20000)
            for k, v in rows.items()):
        raise SongError("The difficulties in this file are broken.")
    if type(d.get("duration")) not in (int, float) or not 1 <= d["duration"] <= 1800:
        raise SongError("The song length in this file is broken.")
    vs = d.get("voices", [{"type": "", "caption": ""}])
    if not re.fullmatch(r"[0-9A-Za-z_-]{1,120}", str(d.get("asset", "x")), re.A) or type(d.get("mv", False)) is not bool:
        raise SongError("The song details in this file are broken.")
    if not isinstance(vs, list) or not 1 <= len(vs) <= 9 or any(
            not isinstance(v, dict) or v.get("type") not in ("", *VOCALS) or not isinstance(v.get("caption"), str) or len(v["caption"]) > 200 for v in vs):
        raise SongError("The vocals in this file are broken.")


def read(raw, platform=None):
    """bytes -> (details, {name: bytes}). Never writes to disk; refuses anything unexpected."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        rows = z.infolist()
        if len(rows) > 40 or sum(r.file_size for r in rows) > MAX_TOTAL:
            raise SongError("This .pvsekai file has the wrong contents.")
        if z.getinfo("sekaipv.json").file_size > 100_000:
            raise SongError("The song details in this file are broken.")
        info = json.loads(z.read("sekaipv.json"))
        check_info(info)
        want = {"jacket.png", *bundle_names(info)}
        if len(rows) != len(want) + 1 or {r.filename for r in rows} != want | {"sekaipv.json"} or not isinstance(info.get("files"), dict) or set(info["files"]) != want:
            raise SongError("This .pvsekai file has the wrong contents.")
        files = {n: z.read(n) for n in want}
    except SongError:
        raise
    except Exception:
        raise SongError("This file is damaged or not a .pvsekai file.")
    for n, b in files.items():
        if info["files"][n] != {"size": len(b), "md5": hashlib.md5(b).hexdigest()}:
            raise SongError(f"This file is damaged ({n}).")
    if platform and info["platform"] != platform:
        raise SongError(f"This file is for {info['platform']}, not {platform}.")
    return info, files
