# Tessera

An open 2D matrix symbology with no size limit: rectangular, 2 level, 3 level or 8 color, Reed-Solomon protected, brotli compressed, with declared holes for logos.

Working name. Status: draft spec, no implementation yet.

- [SPEC.md](SPEC.md): the draft specification.
- [tools/capacity.py](tools/capacity.py): layout and capacity rules from the spec, as code.
- [tools/compression_bench.py](tools/compression_bench.py): codec comparison on barcode sized payloads.

## Reader story

A new symbology lives or dies by its reader, not its format.
The plan is a zero install reader: a static web page with `getUserMedia`, so a printed symbol can carry its own "scan me at" hint and nobody needs an app store.

## Implementation plan

1. Python reference (spec clarity, test vector generator).
2. Pure JS (independent second implementation, browser reader and writer). Two independent implementations that agree on the test vectors prove the spec.
3. Rust core later, compiled to wasm for fast browser decoding and wrapped with UniFFI for Swift and Kotlin apps, instead of hand ports.
