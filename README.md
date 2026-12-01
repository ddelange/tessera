# Tessera

An open 2D matrix symbology with no size limit: rectangular, 2 level, 3 level or 8 color, error corrected, brotli compressed, with declared holes for logos.

Status: draft spec and a browser writer. License: [BSD 3-Clause](LICENSE), spec and code.
v1 moves the data to LDPC (SPEC open question 1). The draft still writes Reed-Solomon data, so its symbols will not stay readable.

- [SPEC.md](SPEC.md): the draft specification.
- [index.html](index.html): the writer page, live at https://delange.dev/tessera/, with the JS encoder in [tessera.js](tessera.js). Run `make serve` and open http://localhost:8000. `make test` runs the self checks.
  A Content Security Policy blocks every request to another host.
  `vendor/brotli-wasm/` holds the `pkg.web` build and license of [brotli-wasm](https://github.com/httptoolkit/brotli-wasm) 3.0.1: the wasm unmodified, the glue through `npx esbuild@0.24.2 --minify --format=esm` with a license header. Upgrade it by replacing those files.
- [python/tessera.py](python/tessera.py): independent reference writer and grid reader with full error correction, written from SPEC.md alone. `make test` checks it against [vectors/](vectors/).
- [tools/capacity.py](tools/capacity.py): layout, capacity and random error tolerance from the spec, as code.
- [tools/compression_bench.py](tools/compression_bench.py): codec comparison on barcode sized payloads.
- [tools/burst_sim.py](tools/burst_sim.py): interleaver comparison under 2D burst damage.
- [tools/ecc_sim.py](tools/ecc_sim.py): Reed-Solomon against LDPC on a modeled camera channel, the basis of the error correction decision.

## Reader story

A new symbology lives or dies by its reader, not its format.
The plan is a zero install reader: a static web page.
It scans live with `getUserMedia` (1080p to 4K video frames) and takes full resolution stills through `<input type="file" accept="image/*" capture>`.
A writer can put a small QR code with the reader URL into a hole, so any phone camera finds the reader.

## Next

1. LDPC data code: the code family of SPEC open question 1, encoder and decoder in JS and Python, new vectors.
2. Camera reader in the browser: finder detection, perspective, sampling with per module confidence, glare flagging, palette calibration, and decoding in `tessera.js`, which today decodes only clean grids.
3. Capture test bench: print and display symbols, photograph them and measure the error statistics, to confirm the LDPC decision on real photos and settle SPEC open question 3 (interleaver).
4. Conformance suite: SPEC open question 8.
5. Rust core, compiled to wasm for fast browser decoding and wrapped with UniFFI for Swift and Kotlin apps, instead of hand ports.

Code level shortcuts are marked with `ponytail:` comments.
