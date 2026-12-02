#!/bin/sh
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# Builds vendor/libwebp/webp_enc.wasm from libwebp tag $1 and encode.c, inside the emscripten/emsdk image: run make webp-wasm.
set -eu
cd /tmp
git clone -q --depth 1 -b "$1" https://github.com/webmproject/libwebp.git
emcmake cmake -S libwebp -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS=-flto \
  -DWEBP_ENABLE_SIMD=OFF -DWEBP_USE_THREAD=OFF -DWEBP_NEAR_LOSSLESS=OFF -DWEBP_BUILD_EXTRAS=OFF -DWEBP_BUILD_LIBWEBPMUX=OFF \
  -DWEBP_BUILD_ANIM_UTILS=OFF -DWEBP_BUILD_CWEBP=OFF -DWEBP_BUILD_DWEBP=OFF -DWEBP_BUILD_GIF2WEBP=OFF -DWEBP_BUILD_IMG2WEBP=OFF \
  -DWEBP_BUILD_VWEBP=OFF -DWEBP_BUILD_WEBPINFO=OFF -DWEBP_BUILD_WEBPMUX=OFF >/dev/null
cmake --build build --target webp -j >/dev/null
# Standalone wasm: no Emscripten JS glue, vendor/libwebp/webp_enc.js loads it
emcc -O3 -flto -Ilibwebp/src /src/tools/webp_wasm/encode.c build/libwebp.a build/libsharpyuv.a \
  -sSTANDALONE_WASM --no-entry -sEXPORTED_FUNCTIONS=_encode,_output,_malloc,_free -sMALLOC=emmalloc \
  -sALLOW_MEMORY_GROWTH -sMAXIMUM_MEMORY=4GB -o /src/vendor/libwebp/webp_enc.wasm
ls -l /src/vendor/libwebp/webp_enc.wasm
