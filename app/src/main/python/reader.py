"""Opens a .pvsekai like the game would: unpacks the Unity files and checks what is inside."""
import io
import tempfile
import warnings
from pathlib import Path

import charts
import ffmpeg
import package
from charts import DIFFS, SongError

GAME = "assets/sekai/assetbundle/resources/"


def plain(b):
    if b[:4] != b"\x10\0\0\0":
        raise SongError("A file inside is not in the game's format.")
    b = bytearray(b[4:])
    for i in range(0, 128, 8):
        for j in range(5):
            b[i + j] ^= 0xFF
    if b[:7] != b"UnityFS":
        raise SongError("A file inside is not in the game's format.")
    return bytes(b)


def unpack(name, raw):
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.62f2"
    warnings.simplefilter("ignore", UnityPy.exceptions.UnityVersionFallbackWarning)
    env = UnityPy.load(plain(raw))
    holder = next(o for o in env.objects if o.type.name == "AssetBundle").read()
    if holder.m_AssetBundleName != name:
        raise SongError(f"{name} has the wrong name inside.")
    return env, {k: o for k, o in env.container.items()}


def script(o):
    s = o.read().m_Script
    return s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)


def sound(env, box, kind, name):
    cue = name + ("_short" if kind == "short" else "")
    path = next((k for k in box if k.endswith(".bytes") or k.endswith(".acb")), None)
    row = next(o.read() for o in env.objects if o.type.name == "MonoBehaviour" and o.read().m_Name == "SoundBundleBuildData")
    if row.acbFiles[0].cueSheetName != cue or not path:
        raise SongError(f"The {kind} sound has the wrong name inside.")
    acb = script(box[path])
    at = acb.find(b"AFS2")
    start = acb.find(b"HCA\0", at)
    if acb[:4] != b"@UTF" or cue.encode() not in acb or at < 0 or start < 0:
        raise SongError(f"The {kind} sound is broken.")
    with tempfile.TemporaryDirectory(prefix="sekaipv_") as tmp:
        src, dst = Path(tmp) / "a.hca", Path(tmp) / "a.mp3"
        src.write_bytes(acb[start:])
        r = ffmpeg.run("-i", src, "-b:a", "192k", dst)
        t = ffmpeg.length(dst) if r.returncode == 0 else None
        if not t:
            raise SongError(f"The {kind} sound can't be played.")
        return dst.read_bytes(), t


def check(raw, platform=None):
    """-> details, list of checks, and the cover / sounds to look at and listen to"""
    info, files = package.read(raw, platform)
    ident, done = package.asset(info), [f"The file is complete and made for {'iPhone' if info['platform'] == 'ios' else 'Android'}"]
    jacket, score, *sounds_in = package.bundle_names(info)
    video = sounds_in.pop() if info.get("mv") else None
    strict = not info.get("source")  # songs made from .gs6 come from another builder, which counts notes in its own way

    env, box = unpack(jacket, files[jacket])
    name = jacket.split("/")[-1]
    pic = box.get(f"{GAME}startapp/music/jacket/{name}/{name}.png")
    if pic is None:
        raise SongError("The cover has the wrong name inside.")
    pic = pic.read().image.convert("RGB")
    out = io.BytesIO()
    pic.resize((400, 400)).save(out, "PNG")
    done.append(f"Cover opens ({pic.width}×{pic.height})")

    env, box = unpack(score, files[score])
    skills = 0
    for d in (*DIFFS, "info"):
        o = box.get(f"{GAME}startapp/music/music_score/{ident}_01/{d}.txt")
        if o is None:
            raise SongError(f"The {d} chart is missing.")
        try:
            s = charts.read(script(o), d)
        except SongError:
            if strict:
                raise
            done.append(f"{d.title()} is there")
            continue
        if d == "info":
            skills = sum(type(n).__name__ == "Skill" for n in s.notes)
            if not skills and strict:
                raise SongError("The song has no skill moments.")
        elif charts.notes(s) != info["difficulties"].get(d, {"notes": 0})["notes"] and strict:
            raise SongError(f"The {d} chart doesn't have the number of notes it says.")
        elif d in info["difficulties"]:
            done.append(f"{d.title()} {info['difficulties'][d]['level']} opens: {charts.notes(s)} notes")
    done.append(f"{skills} skill moments")
    if not strict:
        done.append("Made from a .gs6 file")

    sounds, many = {}, len(package.voices(info)) > 1
    for n, key in enumerate(sounds_in):
        kind, voice = "short" if n % 2 else "long", package.voices(info)[n // 2]
        env, box = unpack(key, files[key])
        data, t = sound(env, box, kind, key.split("/")[-1])
        sounds.setdefault(kind, data)
        if kind == "long" and n == 0 and strict and abs(t - 9 - info["offset_ms"] / 1000 - info["duration"]) > 0.3:
            raise SongError("The song isn't as long as it says.")
        who = f" ({package.VOCALS.get(voice['type'], 'Vocal')}: {voice['caption']})" if many else ""
        done.append(f"{'Song' if kind == 'long' else 'Preview'}{who} plays ({t:.1f} s{', with the 9 s the game needs at the start' if kind == 'long' else ''})")
    if video:
        env, box = unpack(video, files[video])
        path = next((k for k in box if k.endswith(".usm.bytes") or k.endswith(".usm")), None)
        if not path or script(box[path])[:4] != b"CRID":
            raise SongError("The music video is broken.")
        with tempfile.TemporaryDirectory(prefix="sekaipv_") as tmp:
            src, dst = Path(tmp) / "a.usm", Path(tmp) / "a.png"
            src.write_bytes(script(box[path]))
            r = ffmpeg.run("-ss", 12, "-i", src, "-frames:v", 1, dst)
            if r.returncode or not dst.exists():  # shorter than that
                r = ffmpeg.run("-i", src, "-frames:v", 1, dst)
            if r.returncode or not dst.exists():
                raise SongError("The music video can't be played.")
            sounds["video"] = dst.read_bytes()
        done.append("Music video plays")
    return info, done, {"cover": out.getvalue(), **sounds}
