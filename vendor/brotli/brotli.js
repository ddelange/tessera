/*! @license brotli 1.2.1 in brotli.wasm | (c) 2009, 2010, 2013-2016 by the Brotli Authors | MIT | github.com/google/brotli/blob/v1.2.1/LICENSE
 * emmalloc and musl libc of Emscripten 7.0.1 in brotli.wasm | MIT | github.com/emscripten-core/emscripten/blob/7.0.1/LICENSE
 * and github.com/emscripten-core/emscripten/blob/7.0.1/system/lib/libc/musl/COPYRIGHT
 * brotli.wasm is built by make wasm from tools/wasm/brotli.c, and this loader is part of Tessera, BSD-3-Clause.
 */

const nosys = () => 52; // ENOSYS: brotli.wasm writes to stderr only on its way to an abort
const IMPORTS = {
  env: { emscripten_notify_memory_growth() {} }, // the loader reads memory.buffer anew each call
  wasi_snapshot_preview1: { fd_write: nosys, fd_close: nosys, fd_seek: nosys, proc_exit: (code) => { throw new Error(`brotli.wasm aborted with ${code}`); } },
};
let wasm;

function load() {
  return (wasm ??= (async () => {
    const url = new URL("brotli.wasm", import.meta.url);
    const r = url.protocol === "file:" ? null : await fetch(url);
    if (r && !r.ok) throw new Error(`brotli.wasm: HTTP ${r.status}`);
    const bytes = r ? await r.arrayBuffer() : (await import("node:fs")).readFileSync(url);
    const { exports: x } = (await WebAssembly.instantiate(bytes, IMPORTS)).instance;
    x._initialize(); // a standalone wasm reactor: run its constructors once
    return x;
  })());
}

// Runs f(exports, pointer) on a copy of bytes in wasm memory. Pointers and sizes above 2 GiB come back negative, hence >>> 0.
async function withBytes(bytes, f) {
  const x = await load();
  const at = x.malloc(bytes.length || 1) >>> 0;
  if (!at) throw new Error("brotli ran out of memory");
  new Uint8Array(x.memory.buffer, at, bytes.length).set(bytes);
  try {
    return f(x, at);
  } finally {
    x.free(at);
  }
}
const result = (x, size) => new Uint8Array(x.memory.buffer, x.output() >>> 0, size).slice();

// Brotli at quality 11 with the default window.
export const compress = (bytes) =>
  withBytes(bytes, (x, at) => {
    const size = x.compress(at, bytes.length) >>> 0;
    if (!size) throw new Error("brotli compression failed");
    return result(x, size);
  });

// Exactly one complete stream without the large window extension, else an error; null when it decodes to more than limit bytes.
export const decompress = (bytes, limit) =>
  withBytes(bytes, (x, at) => {
    const size = x.decompress(at, bytes.length, limit) >>> 0;
    if (size === 0xffffffff) throw new Error("brotli payload is not one complete stream");
    return size === 0xfffffffe ? null : result(x, size);
  });
