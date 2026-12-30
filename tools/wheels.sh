#!/bin/bash
# Compiles the Python packages with C/C++ code for 64-bit Android.
set -euo pipefail
pip install cibuildwheel
mkdir -p wheels src
for p in lz4==4.4.5 brotli==1.2.0 texture2ddecoder==1.0.6 etcpak==0.9.15 astc_encoder_py==0.1.12 cricodecs==1.2.0 UnityPy==1.25.4; do
    curl -sSfL -o "src/${p/==/-}.tar.gz" "$(curl -s "https://pypi.org/pypi/${p%==*}/${p#*==}/json" | python -c 'import json,sys;print(next(u["url"] for u in json.load(sys.stdin)["urls"] if u["packagetype"]=="sdist"))')"
done
for f in src/*.tar.gz; do
    d="src/$(basename "$f" .tar.gz)"
    mkdir -p "$d"
    tar xzf "$f" -C "$d" --strip-components=1
    # These two only know the desktop names of 64-bit ARM.
    case "$d" in *etcpak*|*astc*) sed -i 's/("arm64", "aarch64")/("arm64", "aarch64", "arm64_v8a")/' "$d/setup.py" ;; esac
    CIBW_BUILD="cp313-*" CIBW_ARCHS=arm64_v8a CIBW_TEST_SKIP="*" cibuildwheel --platform android --output-dir wheels "$d"
done
ls -l wheels
