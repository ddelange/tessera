<!-- SPDX-FileCopyrightText: 2026 ddelange -->
<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Tessera

An open 2D barcode for files and large data, where QR Code and Data Matrix run out of room.
Tessera is a matrix symbology with no size limit: rectangular in any aspect ratio, black and white, 3 levels of grey or 8 colors, LDPC error corrected, brotli compressed, with optional file names and holes for logos that cost no error correction.
Put a file into an image, show it on a screen to a phone camera or print it on paper, and read it back in the browser, with nothing uploaded.
[SPEC Appendix A](SPEC.md#appendix-a-rationale-and-prior-art) compares it with QR Code, Data Matrix, PDF417, Aztec Code, JAB Code, libcimbar and PaperBack.

Status: draft spec, a browser writer and a browser reader. License: [BSD 3-Clause](LICENSE), spec and code.

- [SPEC.md](SPEC.md): the draft specification.
- [index.html](index.html): the writer and reader page, live at https://delange.dev/tessera/ (https://delange.dev/tessera/#reader opens the reader), with the JS encoder and grid decoder in [tessera.js](tessera.js) and the image reader in [reader.js](reader.js). Run `make serve` and open http://localhost:8000. `make test` runs the self checks, the reader's on synthetic photos.
  A Content Security Policy blocks every request to another host than delange.dev, which serves the default logo.
  [sw.js](sw.js) serves the current symbol from Cache Storage at a URL that ends in .png or .webp, so open in new tab and save as get a file name.
  `vendor/brotli-wasm/` holds the `pkg.web` build of [brotli-wasm](https://github.com/httptoolkit/brotli-wasm) 3.0.1: the wasm unmodified, the glue through `npx esbuild@0.24.2 --minify --format=esm`.
  `vendor/libwebp/` holds the lossless WebP encoder: `webp_enc.wasm`, built from [libwebp](https://github.com/webmproject/libwebp) and [tools/webp_wasm/encode.c](tools/webp_wasm/encode.c) by `make webp-wasm` in Docker, and its loader `webp_enc.js`.
  Each JS file there starts with a `/*! @license */` header: permalinks to the licenses of what its wasm contains, at the versions of its lockfile or build, and the full text of every BSD 3-Clause notice in the wasm, which binary redistribution requires.
  Upgrade one by replacing its files, or by bumping the versions in the `webp-wasm` target, and rewriting that header.
- [python/tessera.py](python/tessera.py): independent reference writer and grid reader with full error correction, written from SPEC.md alone. `make test` checks it against [vectors/](vectors/).
  Its CLI writes a file into a PNG or lossless WebP symbol and reads such images back: `python/tessera.py write --format webp file.pdf > tessera.webp`, then `python/tessera.py read tessera.webp` saves file.pdf.
- [tools/capacity.py](tools/capacity.py): layout, capacity and random error tolerance from the spec, as code.
- [tools/compression_bench.py](tools/compression_bench.py): codec comparison on barcode sized payloads.
- [tools/burst_sim.py](tools/burst_sim.py): interleaver comparison under 2D burst damage.
- [tools/ecc_sim.py](tools/ecc_sim.py): Reed-Solomon against LDPC on a modeled camera channel, the basis of the error correction decision.

## Reader story

A new symbology lives or dies by its reader, not its format.
The reader is a zero install static web page.
It scans live 1080p camera frames with `getUserMedia` and stops the camera on the first symbol that decodes, and it reads full resolution photos, saved symbols and pasted images through `<input type="file" accept="image/*">`.
It previews only what runs nothing: text, images, audio and video; everything else downloads.
A writer can put a small QR code with the reader URL into a hole, so any phone camera finds the reader.

## Next

1. Reader: soft confidences per bit for LDPC, glare flagging, a position offset per P8 color channel (SPEC 8.6), decoding in a worker, and wide symbols.
2. Capture test bench: print and display symbols, photograph them and measure the error statistics, to confirm the LDPC choice on real photos (SPEC open question 1) and settle SPEC open question 3 (interleaver).
3. Conformance suite: SPEC open question 8.
4. Rust core, compiled to wasm for fast browser decoding and wrapped with UniFFI for Swift and Kotlin apps, instead of hand ports.

Code level shortcuts are marked with `ponytail:` comments.
