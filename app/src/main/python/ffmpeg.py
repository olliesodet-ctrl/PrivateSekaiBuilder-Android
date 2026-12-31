"""The computer version's ffmpeg.py, using the ffmpeg that is packed into the app. Only music videos need it."""
import os
import re
import shutil
import subprocess


def find():
    try:
        from com.chaquo.python import Python
    except ImportError:  # not on a phone
        return shutil.which("ffmpeg") or "ffmpeg"
    # Android only lets an app run programs that were installed as its libraries.
    return Python.getPlatform().getApplication().getApplicationInfo().nativeLibraryDir + "/libffmpeg.so"


def run(*args, check=False):
    return subprocess.run([find(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, args)],
                          capture_output=True, check=check)


def length(path):
    """Seconds of sound in a file, or None if there is no sound in it."""
    r = run("-i", path, "-map", "0:a:0", "-progress", "-", "-f", "null", os.devnull)
    times = re.findall(rb"out_time_us=(\d+)", r.stdout)
    return int(times[-1]) / 1e6 if r.returncode == 0 and times else None


def has_video(path):
    return run("-i", path, "-map", "0:v:0", "-frames:v", "1", "-f", "null", os.devnull).returncode == 0
