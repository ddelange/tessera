#!/bin/sh
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# Builds vendor/libwebp/webp_enc.wasm from libwebp tag $1 and webp.c, and vendor/brotli/brotli.wasm from brotli tag $2 and brotli.c,
# inside the emscripten/emsdk image: run make wasm. Both are standalone wasm without Emscripten JS glue, loaded by the JS beside them.
set -eu
cd /tmp
git clone -q --depth 1 -b "$1" https://github.com/webmproject/libwebp.git
git clone -q --depth 1 -b "$2" https://github.com/google/brotli.git
emcmake cmake -S libwebp -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS=-flto \
  -DWEBP_ENABLE_SIMD=OFF -DWEBP_USE_THREAD=OFF -DWEBP_NEAR_LOSSLESS=OFF -DWEBP_BUILD_EXTRAS=OFF -DWEBP_BUILD_LIBWEBPMUX=OFF \
  -DWEBP_BUILD_ANIM_UTILS=OFF -DWEBP_BUILD_CWEBP=OFF -DWEBP_BUILD_DWEBP=OFF -DWEBP_BUILD_GIF2WEBP=OFF -DWEBP_BUILD_IMG2WEBP=OFF \
  -DWEBP_BUILD_VWEBP=OFF -DWEBP_BUILD_WEBPINFO=OFF -DWEBP_BUILD_WEBPMUX=OFF >/dev/null
cmake --build build --target webp -j >/dev/null
FLAGS="-flto -sSTANDALONE_WASM --no-entry -sMALLOC=emmalloc -sALLOW_MEMORY_GROWTH -sMAXIMUM_MEMORY=4GB"
emcc -O3 $FLAGS -Ilibwebp/src /src/tools/wasm/webp.c build/libwebp.a build/libsharpyuv.a \
  -sEXPORTED_FUNCTIONS=_encode,_output,_malloc,_free -o /src/vendor/libwebp/webp_enc.wasm
emcc -Oz -DNDEBUG $FLAGS -Ibrotli/c/include /src/tools/wasm/brotli.c brotli/c/common/*.c brotli/c/enc/*.c brotli/c/dec/*.c \
  -sEXPORTED_FUNCTIONS=_compress,_decompress,_output,_malloc,_free -o /src/vendor/brotli/brotli.wasm
ls -l /src/vendor/libwebp/webp_enc.wasm /src/vendor/brotli/brotli.wasm
