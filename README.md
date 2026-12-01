# Tessera

An open 2D matrix symbology with no size limit: rectangular, 2 level, 3 level or 8 color, Reed-Solomon protected, brotli compressed, with declared holes for logos.

Working name. Status: draft spec and a browser writer. License: [BSD 3-Clause](LICENSE), spec and code.

- [SPEC.md](SPEC.md): the draft specification.
- [web/](web/): writer page and the JS encoder (`web/tessera.js`). Run `make serve` and open http://localhost:8000. `make test` runs the self checks.
  A Content Security Policy blocks every request to another host.
  `web/vendor/brotli-wasm/` holds the unmodified `pkg.web` build and license of [brotli-wasm](https://github.com/httptoolkit/brotli-wasm) 3.0.1: upgrade it by replacing those files.
- [python/tessera.py](python/tessera.py): independent reference writer and grid reader with full error correction, written from SPEC.md alone. `make test` checks it against [vectors/](vectors/).
- [tools/capacity.py](tools/capacity.py): layout, capacity and random error tolerance from the spec, as code.
- [tools/compression_bench.py](tools/compression_bench.py): codec comparison on barcode sized payloads.
- [tools/burst_sim.py](tools/burst_sim.py): interleaver comparison under 2D burst damage.

## Reader story

A new symbology lives or dies by its reader, not its format.
The plan is a zero install reader: a static web page.
It scans live with `getUserMedia` (1080p to 4K video frames) and takes full resolution stills through `<input type="file" accept="image/*" capture>`.
A writer can put a small QR code with the reader URL into a hole, so any phone camera finds the reader.

## Implementation plan

1. Python reference (spec clarity, test vector generator).
2. Pure JS (independent second implementation, browser reader and writer). Two independent implementations that agree on the test vectors prove the spec.
3. Rust core later, compiled to wasm for fast browser decoding and wrapped with UniFFI for Swift and Kotlin apps, instead of hand ports.
