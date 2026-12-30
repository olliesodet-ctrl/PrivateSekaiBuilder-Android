"""There is no ffmpeg on the phone: the app's web page decodes the music itself (see bridge.py)."""


def run(*args, **kwargs):
    raise RuntimeError("This needs ffmpeg, which the Android app does not include.")


def length(path):
    return None


def has_video(path):
    return False
