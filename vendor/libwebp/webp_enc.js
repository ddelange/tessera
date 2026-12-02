/*! @license libwebp 1.6.0 in webp_enc.wasm | BSD-3-Clause, below | patent grant: github.com/webmproject/libwebp/blob/v1.6.0/PATENTS
 * emmalloc and musl libc of Emscripten 7.0.1 in webp_enc.wasm | MIT | github.com/emscripten-core/emscripten/blob/7.0.1/LICENSE
 * and github.com/emscripten-core/emscripten/blob/7.0.1/system/lib/libc/musl/COPYRIGHT
 * webp_enc.wasm is built by make webp-wasm from tools/webp_wasm/encode.c, and this loader is part of Tessera, BSD-3-Clause.
 *
 * Copyright (c) 2010, Google Inc. All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are
 * met:
 *
 *   * Redistributions of source code must retain the above copyright
 *     notice, this list of conditions and the following disclaimer.
 *
 *   * Redistributions in binary form must reproduce the above copyright
 *     notice, this list of conditions and the following disclaimer in
 *     the documentation and/or other materials provided with the
 *     distribution.
 *
 *   * Neither the name of Google nor the names of its contributors may
 *     be used to endorse or promote products derived from this software
 *     without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
 * "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
 * LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
 * A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
 * HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
 * SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
 * LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
 * DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
 * THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 * (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 * OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 */

const IMPORTS = { env: { emscripten_notify_memory_growth() {} } }; // the only import: the loader reads memory.buffer anew each call
let wasm;

// Lossless WebP of an ImageData or alike: width, height and RGBA data.
export async function encode({ data, width, height }) {
  wasm ??= fetch(new URL("webp_enc.wasm", import.meta.url))
    .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(`webp_enc.wasm: HTTP ${r.status}`))))
    .then((bytes) => WebAssembly.instantiate(bytes, IMPORTS))
    .then(({ instance: { exports: x } }) => (x._initialize(), x)); // a standalone wasm reactor: run its constructors once
  const x = await wasm;
  const at = x.malloc(data.length) >>> 0; // pointers above 2 GiB come back negative
  if (!at) throw new Error("WebP encoding ran out of memory");
  new Uint8Array(x.memory.buffer, at, data.length).set(data);
  const size = x.encode(at, width, height) >>> 0;
  x.free(at);
  if (!size) throw new Error("WebP encoding failed");
  return new Uint8Array(x.memory.buffer, x.output() >>> 0, size).slice();
}
