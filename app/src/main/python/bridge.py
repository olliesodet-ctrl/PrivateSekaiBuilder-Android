"""The "run" command of the web page, done with the same code as the computer version.

The page puts its input files in one folder; results are written back into it. Music arrives already
decoded as raw 16-bit 44100 Hz stereo (pcm_1, pcm_2 ... and maybe preview_1).
"""
import array
import hashlib
import io
import json
import subprocess
import traceback
import wave
import warnings
import zipfile
from pathlib import Path

import bases  # noqa: F401  (makes the app unpack the template files)
import charts
import ffmpeg
import gs6_encode as gs6
import package
import reader
from charts import DIFFS, SongError

BASES = Path(__file__).resolve().parent / "bases"
RATE = 44100
FRAME = 4  # bytes: two 16-bit channels
PREVIEW = 30.0


def run(folder, text):
    try:
        command, *args = text.split("\n")
        return json.dumps({"check": check, "pack": pack, "gs6": gs6_info, "gs6pack": gs6_pack, "open": open_song}[command](Path(folder), *args))
    except SongError as e:
        return json.dumps({"error": str(e)})
    except MemoryError:
        return json.dumps({"error": "The phone ran out of memory. Close other apps and try again."})
    except Exception as e:
        traceback.print_exc()
        return json.dumps({"error": f"Something broke that I didn't expect ({type(e).__name__}: {str(e)[:200]})"})


def setup_unity():
    import UnityPy
    from UnityPy.helpers import TypeTreeHelper  # noqa: F401  (fails early if the install is broken)

    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.62f2"
    warnings.simplefilter("ignore", UnityPy.exceptions.UnityVersionFallbackWarning)


def check(folder, name):
    score = charts.read((folder / name).read_bytes(), "The chart")
    return {"notes": charts.notes(score), "offset": charts.offset_ms(score)}


# --- sound

def silence_in_front(pcm, seconds):
    frames = int(int(seconds * 1000) * RATE / 1000)
    return bytes(frames * FRAME) + pcm


def cut_preview(pcm):
    """The loudest 30 seconds, faded in and out."""
    total = len(pcm) // FRAME
    size = min(int(PREVIEW * RATE), total)
    start = 0
    if total // RATE > int(PREVIEW):
        samples = array.array("h")
        samples.frombytes(pcm[:total * FRAME])
        second = RATE * 2
        loud = [sum(x * x for x in samples[i:i + second:22]) for i in range(0, len(samples) - second + 1, second)]
        n = int(PREVIEW)
        best = max(range(len(loud) - n + 1), key=lambda i: sum(loud[i:i + n]))
        start = min(best * RATE, total - size)
    out = array.array("h")
    out.frombytes(pcm[start * FRAME:(start + size) * FRAME])
    fade = min(RATE, size)
    for i in range(fade):
        for j in (i * 2, i * 2 + 1, len(out) - 1 - i * 2, len(out) - 2 - i * 2):
            out[j] = int(out[j] * i / fade)
    return out.tobytes()


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


# --- music video

def make_video(folder, offset, seconds):
    video = str(folder / "video")
    if not ffmpeg.has_video(video):
        raise SongError("The music video doesn't work. Try an mp4.")
    try:
        gs6._transcode_m1v(video, str(folder / "mv.m1v"), offset, limit=seconds)
        gs6._transcode_usm(str(folder / "mv.usm"), str(folder / "mv.m1v"))
    except subprocess.CalledProcessError as e:
        print(e.stderr)
        raise SongError("The music video can't be converted. Try an mp4.")
    (folder / "video").unlink()
    (folder / "mv.m1v").unlink()


# --- making a song

def cover_bundles(folder, name):
    """The cover for both platforms. Compressing it is slow and gives the same picture, so it's done once."""
    from UnityPy.export import Texture2DConverter as conv
    real, done = conv.image_to_texture2d, []

    def once(*a, **k):
        if not done:
            done.append(real(*a, **k))
        return done[0]

    conv.image_to_texture2d = once
    try:
        for p in package.PLATFORMS:
            gs6._compile_jacket(str(folder / p / "music/jacket" / name), str(folder / "jacket.png"), name, str(BASES / f"jacket_{p}"), {})
    finally:
        conv.image_to_texture2d = real


def pack(folder, _templates, _name, offset, voice_count, info_ios, _info_android):
    from PIL import Image

    setup_unity()
    offset, voice_count = int(offset), int(voice_count)
    wanted = json.loads(info_ios)
    info = {k: str(wanted.get(k) or "").strip()[:200] or "-" for k in package.TEXTS}
    info.update(id=wanted["id"], asset=wanted["asset"], voices=wanted["voices"], mv=bool(wanted.get("mv")),
                duration=wanted["duration"], offset_ms=offset)
    ident = info["asset"]

    scores = {d: charts.read((folder / f"chart_{d}").read_bytes(), f"The {d} chart") for d in DIFFS if d in wanted["difficulties"]}
    texts, counts, hints = charts.game_texts(scores)
    rows = {}
    for d in scores:
        if not counts[d]:
            raise SongError(f"The {d} chart has no notes.")
        rows[d] = {"level": wanted["difficulties"][d]["level"], "notes": counts[d]}
    info["difficulties"] = rows

    if info["mv"]:  # first, so a video that doesn't work is noticed before the slow parts
        make_video(folder, offset, info["duration"])

    cover = Image.frombytes("RGBA", (740, 740), (folder / "cover.rgba").read_bytes()).convert("RGB")
    cover.save(folder / "jacket.png")
    small = io.BytesIO()
    cover.resize((256, 256), Image.Resampling.LANCZOS).save(small, "PNG")
    cover_bundles(folder, f"jacket_s_{ident}")

    for n in range(1, voice_count + 1):
        name = f"{ident}_{n:02d}"
        music = (folder / f"pcm_{n}").read_bytes()
        given = folder / "preview_1"
        if n == 1 and given.exists():
            preview = given.read_bytes()
            if len(preview) > 45 * RATE * FRAME:
                preview = cut_preview(preview)
        else:
            preview = cut_preview(music)
            if n == 1:
                hints.append("No preview given, so the loudest 30 seconds of the song were used.")
        for kind, pcm in (("long", silence_in_front(music, 9 + offset / 1000)), ("short", preview)):
            wav = folder / f"{kind}.wav"
            write_wav(wav, pcm)
            cue = name + ("_short" if kind == "short" else "")
            gs6._transcode_acb(str(folder / f"{kind}{n}.acb"), cue, str(wav), str(BASES / f"example_{kind}.acb"))
            wav.unlink()

    for p in package.PLATFORMS:
        o = folder / p
        base = lambda k: str(BASES / f"{k}_{p}")
        gs6._compile_music_scores(str(o / f"music/music_score/{ident}_01"), texts, f"{ident}_01", base("music_score"))
        for n in range(1, voice_count + 1):
            name = f"{ident}_{n:02d}"
            gs6._compile_music(str(o / "music/long" / name), str(folder / f"long{n}.acb"), name, name, "long", base("long"))
            gs6._compile_music(str(o / "music/short" / name), str(folder / f"short{n}.acb"), name, f"{name}_short", "short", base("short"))
        if info["mv"]:
            gs6._compile_mv(str(o / "live/2dmode/original_mv" / ident), str(folder / "mv.usm"), ident, "original_mv", base("original_mv"))
        files = {"jacket.png": small.getvalue(), **{n: (o / n).read_bytes() for n in package.bundle_names(info)}}
        data = package.write(info, p, files)
        package.check_info(json.loads(zipfile.ZipFile(io.BytesIO(data)).read("sekaipv.json")))
        (folder / f"out.{p}").write_bytes(data)
    return {"hints": hints}


# --- .gs6

def gs6_info(folder, name):
    try:
        z = zipfile.ZipFile(folder / name)
        d = json.loads(z.read("ChartInfo.json"))
        d["platform"] = d.get("platform") or z.read("platform").decode().strip()
        return {"info": json.dumps(d), "names": z.namelist()}
    except Exception:
        raise SongError("This isn't a working .gs6 file.")


def sound_length(env, box, kind, name):
    """Instead of reader.sound, which needs ffmpeg: the length is written in the HCA header."""
    from cricodecs import hca

    path = next(k for k in box if k.endswith(".bytes") or k.endswith(".acb"))
    acb = reader.script(box[path])
    fmt = hca.load(acb[acb.find(b"HCA\0", acb.find(b"AFS2")):]).header().fmt
    return b"", (fmt.frame_count * 1024 - getattr(fmt, "encoder_delay", 0) - getattr(fmt, "encoder_padding", 0)) / fmt.sample_rate


def gs6_pack(folder, name, _info, *_names):
    import build

    setup_unity()
    reader.sound = sound_length
    _, data, _, hints = build.convert((folder / name).read_bytes())
    (folder / "out.gs6").write_bytes(data)
    return {"hints": hints}


# --- check a file

def open_song(folder, name):
    setup_unity()
    try:
        z = zipfile.ZipFile(folder / name)
        if len(z.infolist()) > 40 or sum(r.file_size for r in z.infolist()) > package.MAX_TOTAL:
            raise SongError("This .pvsekai file has the wrong contents.")
        text = z.read("sekaipv.json").decode()
        files = {}
        for n in z.namelist():
            b = z.read(n)
            files[n] = {"size": len(b), "md5": hashlib.md5(b).hexdigest()}
    except SongError:
        raise
    except Exception:
        raise SongError("This file is damaged or not a .pvsekai file.")
    info, contents = package.read((folder / name).read_bytes())
    jacket = package.bundle_names(info)[0]
    env, box = reader.unpack(jacket, contents[jacket])
    picture = next(o for k, o in box.items() if k.endswith(".png")).read().image.convert("RGB")
    picture.resize((400, 400)).save(folder / "found.png", "PNG")
    return {"info": text, "files": files}
