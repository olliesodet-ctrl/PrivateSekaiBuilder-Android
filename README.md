# PrivateSekaiBuilder
builder for charts for pvsekai
web.zip -> html builder (source)
sekaipv-builder -> python (releases)
# How to use? (sekaipv builder)
- unzip the zip
- cd /path/to/folder
- pip install -r requirements.txt
- click start.command 

# Android app
Download `SongBuilder.apk` from the [Releases page](../../releases/tag/apk). It needs a 64-bit phone with Android 9 or newer.

The app is the page from web.zip plus the Python code of the [desktop builder](https://github.com/mizuuakiyaa/PrivateSekaiBuilder/releases/tag/builder), which is licensed GNU AGPL v3 (see `app/LICENSE`).

Music videos are converted with [FFmpeg](https://ffmpeg.org) 7.1.1 (LGPL), built by `tools/ffmpeg.sh`.
