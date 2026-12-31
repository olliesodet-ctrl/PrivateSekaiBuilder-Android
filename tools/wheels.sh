#!/bin/bash
# Compiles the Python packages with C/C++ code for 64-bit Android.
set -euo pipefail
pip install cibuildwheel
mkdir -p wheels src
for p in lz4==4.4.5 brotli==1.2.0 texture2ddecoder==1.0.6 etcpak==0.9.15 astc_encoder_py==0.1.12 cricodecs==1.2.0 rg-converters==3.2.2 UnityPy==1.25.4; do
    curl -sSfL --retry 5 --retry-all-errors -o "src/${p/==/-}.tar.gz" "$(curl -sSf --retry 5 --retry-all-errors "https://pypi.org/pypi/${p%==*}/${p#*==}/json" | python -c 'import json,sys;print(next(u["url"] for u in json.load(sys.stdin)["urls"] if u["packagetype"]=="sdist"))')"
done
unpack() {
    local d="src/$(basename "$1" .tar.gz)"
    mkdir -p "$d"
    tar xzf "$1" -C "$d" --strip-components=1
    echo "$d"
}
build() {
    CIBW_BUILD="cp313-*" CIBW_ARCHS=arm64_v8a CIBW_TEST_SKIP="*" CIBW_AUDIT_COMMAND="" cibuildwheel --platform android --output-dir wheels "$1"
}

# cricodecs needs C++23 headers (<flat_map>) that the usual compiler (NDK 27) doesn't have. Python's build
# scripts ask for NDK 27 by its folder name, so NDK 29 stands in under that name while this one is built.
ndk="$ANDROID_HOME/ndk"
yes | "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" "ndk;29.0.14206865" >/dev/null || true
test -d "$ndk/29.0.14206865"
if [ -e "$ndk/27.3.13750724" ]; then sudo mv "$ndk/27.3.13750724" "$ndk/27.saved"; fi
sudo ln -s "$ndk/29.0.14206865" "$ndk/27.3.13750724"
d=$(unpack src/cricodecs-*.tar.gz)
# Even NDK 29 has no <flat_set>. std::set does the same job in the two places it is used.
sed -i 's/#include <flat_set>/#include <set>/; s/std::flat_set/std::set/g' "$d"/CriCodecs/src/usm/usm_reader.cpp "$d"/CriCodecs/src/cvm/cvm_reader.cpp
# Android wants extension modules linked to libpython, which this project's CMake files don't do.
echo 'target_link_libraries(cricodecs PRIVATE "${CMAKE_FIND_ROOT_PATH}/lib/libpython3.13.so")' >> "$d"/PyCriCodecs/CMakeLists.txt
CIBW_ENVIRONMENT='ANDROID_API_LEVEL=28 LDFLAGS="$LDFLAGS -static-libstdc++" CMAKE_ARGS=-DCMAKE_CXX_SCAN_FOR_MODULES=OFF' build "$d"
d=$(unpack src/rg-converters-*.tar.gz)
echo 'target_link_libraries(_rg_converters PRIVATE "${CMAKE_FIND_ROOT_PATH}/lib/libpython3.13.so")' >> "$d"/CMakeLists.txt
CIBW_ENVIRONMENT='ANDROID_API_LEVEL=28 LDFLAGS="$LDFLAGS -static-libstdc++"' build "$d"
sudo rm "$ndk/27.3.13750724"
if [ -e "$ndk/27.saved" ]; then sudo mv "$ndk/27.saved" "$ndk/27.3.13750724"; fi

for f in src/*.tar.gz; do
    case "$f" in *cricodecs*|*rg-converters*) continue ;; esac
    d=$(unpack "$f")
    # These two only know the desktop names of 64-bit ARM.
    case "$d" in *etcpak*|*astc*) sed -i 's/("arm64", "aarch64")/("arm64", "aarch64", "arm64_v8a")/' "$d/setup.py" ;; esac
    build "$d"
done
# Pure Python, but only published as source: Chaquopy wants a ready-made wheel.
pip wheel --no-deps -w wheels tpk_ar==0.2.4
ls -l wheels
