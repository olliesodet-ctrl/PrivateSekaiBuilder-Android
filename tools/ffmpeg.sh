#!/bin/bash
# Builds ffmpeg for the phone (music videos). It goes into the APK under a library name so Android lets the app run it.
set -euo pipefail
root=$PWD
tools=${ANDROID_NDK_LATEST_HOME:-$ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/linux-x86_64/bin
git clone --depth 1 --branch n7.1.1 https://github.com/FFmpeg/FFmpeg /tmp/ffmpeg
cd /tmp/ffmpeg
./configure --target-os=android --arch=aarch64 --enable-cross-compile \
  --cc="$tools/aarch64-linux-android28-clang" --nm="$tools/llvm-nm" --ar="$tools/llvm-ar" \
  --ranlib="$tools/llvm-ranlib" --strip="$tools/llvm-strip" \
  --disable-indev=android_camera --disable-doc --disable-ffplay --disable-ffprobe --disable-network --disable-autodetect --enable-zlib \
  --extra-ldflags="-Wl,-z,max-page-size=16384"
make -j"$(nproc)" ffmpeg
mkdir -p "$root/app/src/main/jniLibs/arm64-v8a"
cp ffmpeg "$root/app/src/main/jniLibs/arm64-v8a/libffmpeg.so"
