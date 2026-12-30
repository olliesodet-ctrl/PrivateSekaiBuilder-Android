"""Makes <song>.ios.pvsekai and <song>.android.pvsekai, from a chart or from a .gs6 file. The Unity part is from BuilderGS6 / GridlessSekai6."""
import array
import hashlib
import io
import json
import re
import subprocess
import tempfile
import warnings
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import charts
import ffmpeg
import gs6_encode as gs6
import package
from charts import DIFFS, SongError

BASES = Path(__file__).resolve().parent / "bases"
PREVIEW = 30.0


def loudest(path, total, size):
    pcm = array.array("h")
    out = ffmpeg.run("-i", path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-").stdout
    pcm.frombytes(out[:len(out) // 2 * 2])
    sec = [sum(x * x for x in pcm[i:i + 8000]) for i in range(0, len(pcm) - 7999, 8000)]
    n = int(size)
    if len(sec) <= n:
        return 0.0
    best = max(range(len(sec) - n + 1), key=lambda i: sum(sec[i:i + n]))
    return min(float(best), max(0.0, total - size))


def cut_preview(src, dst):
    total = ffmpeg.length(src)
    size = min(PREVIEW, total)
    r = ffmpeg.run("-ss", loudest(src, total, size), "-t", size, "-i", src, "-vn",
                   "-af", f"afade=t=in:d=1,afade=t=out:st={max(0, size - 1)}:d=1", dst)
    if r.returncode:
        raise SongError("The preview can't be made from this music file.")


def covers(tmp, name):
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
            gs6._compile_jacket(str(tmp / p / "music/jacket" / name), str(tmp / "cover.png"), name, str(BASES / f"jacket_{p}"), {})
    finally:
        conv.image_to_texture2d = real


def build(song, log=print):
    """song: title, artist..., jacket/music/preview (paths), charts {difficulty: {level, name, data}}
    optional: vocal_type, more_vocals [{type, caption, music}], video (path)"""
    import UnityPy
    from PIL import Image

    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.62f2"
    warnings.simplefilter("ignore", UnityPy.exceptions.UnityVersionFallbackWarning)
    hints = []
    info = {k: str(song.get(k) or "").strip()[:200] for k in package.TEXTS}
    if not info["title"]:
        raise SongError("The song needs a title.")
    info["artist"] = info["artist"] or "Unknown"
    for k in ("composer", "lyricist", "arranger", "vocals", "charter"):
        info[k] = info[k] or "-"

    log("Reading the charts")
    if not song.get("charts"):
        raise SongError("Add at least one chart.")
    scores, rows = {}, {}
    for d in DIFFS:
        c = song["charts"].get(d)
        if not c:
            continue
        try:
            level = int(c.get("level"))
        except (TypeError, ValueError):
            level = 0
        if not 1 <= level <= 99:
            raise SongError(f"The {d} chart needs a level from 1 to 99.")
        scores[d] = charts.read(c["data"], c["name"])
        rows[d] = {"level": level}
    offsets = {charts.offset_ms(s) for s in scores.values()}
    if song.get("offset") not in (None, ""):
        try:
            offset = int(song["offset"])
        except (TypeError, ValueError):
            raise SongError("The offset must be a whole number of milliseconds.")
    elif len(offsets) > 1:
        raise SongError("The charts have different offsets. All difficulties share one song file, so give one offset yourself.")
    else:
        offset = offsets.pop()
    if abs(offset) > 9000:
        raise SongError("The offset can be 9000 ms at most.")
    texts, counts, more = charts.game_texts(scores)
    for d in rows:
        rows[d]["notes"] = counts[d]
        if not counts[d]:
            raise SongError(f"The {d} chart has no notes.")
    hints += more

    total = ffmpeg.length(song["music"]) if song.get("music") else None
    if not total or not 1 <= total <= 1800:
        raise SongError("Add a working music file (up to 30 minutes).")
    try:
        with Image.open(song["jacket"]) as im:
            im.load()
            w, h = im.size
            side = min(w, h)
            cover = im.convert("RGB").crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
    except Exception:
        raise SongError("Add a working cover picture.")
    if w != h:
        hints.append("The cover isn't square, so its middle was used.")

    others = song.get("more_vocals") or []
    if len(others) > 8:
        raise SongError("A song can have 9 vocal versions at most.")
    for v in others:
        t = ffmpeg.length(v["music"]) if v.get("music") else None
        if not t or t > 1800:
            raise SongError(f"The music file for {v.get('caption') or 'another vocal'} doesn't work.")
        if abs(t - total) > 5:
            hints.append(f"The version by {v.get('caption') or '-'} is {abs(t - total):.0f} seconds {'longer' if t > total else 'shorter'} than the main one. Check that the notes still fit.")
    video = song.get("video")
    if video and not ffmpeg.has_video(video):
        raise SongError("The music video doesn't work. Try an mp4.")
    info["voices"] = [{"type": song.get("vocal_type") or "original_song", "caption": info["vocals"]}] + [
        {"type": v["type"], "caption": str(v.get("caption") or "-").strip()[:200] or "-"} for v in others]
    info["mv"] = bool(video)

    info["id"] = package.new_id()
    ident = info["asset"] = info["id"].lower().replace("-", "_")
    with tempfile.TemporaryDirectory(prefix="sekaipv_") as tmp, ThreadPoolExecutor(2) as side_job:
        tmp = Path(tmp)
        cover.resize((740, 740), Image.Resampling.LANCZOS).save(tmp / "cover.png")
        def make_video():
            gs6._transcode_m1v(str(video), str(tmp / "mv.m1v"), offset, limit=total)
            gs6._transcode_usm(str(tmp / "mv.usm"), str(tmp / "mv.m1v"))
        video_job = side_job.submit(make_video) if video else None
        cover_job = side_job.submit(covers, tmp, f"jacket_s_{ident}")
        small = io.BytesIO()
        cover.resize((256, 256), Image.Resampling.LANCZOS).save(small, "PNG")
        if song.get("preview"):
            t = ffmpeg.length(song["preview"])
            if not t:
                raise SongError("The preview file doesn't work.")
            preview = song["preview"]
            if t > 45:
                log("Shortening the preview")
                cut_preview(preview, tmp / "preview.wav")
                preview = tmp / "preview.wav"
                hints.append("The preview was longer than 45 seconds, so its loudest 30 seconds were used.")
        else:
            log("Making a preview")
            cut_preview(song["music"], tmp / "preview.wav")
            preview = tmp / "preview.wav"
            hints.append("No preview given, so the loudest 30 seconds of the song were used.")
        try:
            for n, v in enumerate([{"music": song["music"], "preview": preview}, *others], 1):
                name = f"{ident}_{n:02d}"
                if not v.get("preview"):
                    cut_preview(v["music"], tmp / f"preview{n}.wav")
                    v = dict(v, preview=tmp / f"preview{n}.wav")
                log("Converting the song" if n == 1 else f"Converting vocal {n}")
                for kind, src, off, quiet in (("long", v["music"], offset, 9), ("short", v["preview"], 0, 0)):
                    gs6._transcode_wav(str(src), str(tmp / f"{kind}.wav"), off, quiet)
                    cue = name + ("_short" if kind == "short" else "")
                    gs6._transcode_acb(str(tmp / f"{kind}{n}.acb"), cue, str(tmp / f"{kind}.wav"), str(BASES / f"example_{kind}.acb"))
        except subprocess.CalledProcessError:
            raise SongError("ffmpeg can't convert this music file.")

        info.update(difficulties=rows, duration=round(total, 3), offset_ms=offset)
        log("Finishing the cover")
        cover_job.result()
        if video_job:
            log("Converting the music video (this can take a few minutes)")
            try:
                video_job.result()
            except subprocess.CalledProcessError:
                raise SongError("ffmpeg can't convert this video. Try an mp4.")
        result = {}
        for p in package.PLATFORMS:
            log(f"Packing for {'iPhone' if p == 'ios' else 'Android'}")
            o = tmp / p
            base = lambda k: str(BASES / f"{k}_{p}")
            gs6._compile_music_scores(str(o / f"music/music_score/{ident}_01"), texts, f"{ident}_01", base("music_score"))
            for n in range(1, len(info["voices"]) + 1):
                name = f"{ident}_{n:02d}"
                gs6._compile_music(str(o / "music/long" / name), str(tmp / f"long{n}.acb"), name, name, "long", base("long"))
                gs6._compile_music(str(o / "music/short" / name), str(tmp / f"short{n}.acb"), name, f"{name}_short", "short", base("short"))
            if video:
                gs6._compile_mv(str(o / "live/2dmode/original_mv" / ident), str(tmp / "mv.usm"), ident, "original_mv", base("original_mv"))
            files = {"jacket.png": small.getvalue(), **{n: (o / n).read_bytes() for n in package.bundle_names(info)}}
            result[package.file_name(info["title"], p)] = package.write(info, p, files)
    return result, info, hints


def convert(raw):
    """A .gs6 file -> (name, .pvsekai bytes, details, hints). The game files inside stay exactly as they are."""
    import reader
    bad = SongError("This isn't a working .gs6 file.")
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        if len(z.infolist()) > 40 or sum(r.file_size for r in z.infolist()) > package.MAX_TOTAL or z.getinfo("ChartInfo.json").file_size > 200_000:
            raise bad
        d = json.loads(z.read("ChartInfo.json"))
        name, platform = d["identifier"], d.get("platform") or z.read("platform").decode().strip()
        text = lambda v: str((v.get("en") or v.get("jp") or "") if isinstance(v, dict) else v or "").strip()[:200]
        title = d["title"].get("jp") or d["title"].get("en") if isinstance(d["title"], dict) else d["title"]
        info = {k: text(d.get(k)) or "-" for k in package.TEXTS}
        info.update(title=str(title).strip()[:200], source="gs6", asset=name, offset_ms=int(d.get("offset_ms") or 0))
        # The iPhone and the Android file of one song get the same id: it's made from the song's own number.
        n = f"{int(hashlib.sha256(name.encode()).hexdigest(), 16) % 10 ** 15:015d}"
        info["id"] = f"PvSk-{n[:5]}-{n[5:10]}-{n[10:]}"
        kind = lambda c: c.get("vocal_type") if c.get("vocal_type") in package.VOCALS else "another_vocal"
        first = next((c for c in d.get("covers") or [] if c.get("default")), None)
        info["voices"] = [{"type": kind(first) if first else "original_song", "caption": info["vocals"]}]
        for c in sorted((c for c in d.get("covers") or [] if not c.get("default")), key=lambda c: int(c["id"])):
            info["voices"].append({"type": kind(c), "caption": text(c.get("vocals")) or text(c.get("name")) or "-"})
        names = set(z.namelist())
        info["mv"] = f"live/2dmode/original_mv/{name}" in names
        info["difficulties"] = {str(x["difficulty"]).lower(): {"level": min(99, max(1, int(float(x["level"])))), "notes": int(x.get("notes") or 1)} for x in d["difficulties"]}
        files = {k: z.read(k) for k in package.bundle_names(info)}
        env, box = reader.unpack(f"music/jacket/jacket_s_{name}", files[f"music/jacket/jacket_s_{name}"])
        small = io.BytesIO()
        next(o for k, o in box.items() if k.endswith(f"jacket_s_{name}.png")).read().image.convert("RGB").resize((256, 256)).save(small, "PNG")
        long = f"music/long/{name}_01"
        _, t = reader.sound(*reader.unpack(long, files[long]), "long", f"{name}_01")
        info["duration"] = round(min(1800, max(1, t - 9 - info["offset_ms"] / 1000)), 3)
        score = reader.unpack(f"music/music_score/{name}_01", files[f"music/music_score/{name}_01"])[1]
        for diff, row in info["difficulties"].items():
            try:
                row["notes"] = charts.notes(charts.read(reader.script(score[f"{reader.GAME}startapp/music/music_score/{name}_01/{diff}.txt"]), diff)) or row["notes"]
            except SongError:
                pass  # the number from the .gs6 is fine too
    except SongError:
        raise
    except Exception:
        raise bad
    hints = []
    if d.get("2d_music_video") and not info["mv"]:
        hints.append("Its 2D character video can't be used, so the song shows a still picture.")
    package.check_info(dict(info, format="sekaipv", version=package.VERSION, platform=platform))
    return package.file_name(info["title"], platform), package.write(info, platform, {"jacket.png": small.getvalue(), **files}), info, hints
