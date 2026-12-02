#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# /// script
# requires-python = ">=3.14"
# dependencies = ["brotli", "zopfli"]
# ///
"""Compare payload codecs on barcode sized inputs: raw, deflate-raw (zlib 9, zopfli), brotli 11, zstd 19/22.

Usage: compression_bench.py [file...]
Without files, runs on built in short samples only.
"""

import sys
import zlib
from compression import zstd
from pathlib import Path

import brotli
import zopfli.zlib

SAMPLES = {
    "url short": b"https://example.com/p/8f3k2",
    "url long": b"https://www.example.com/checkout/confirm?order=4f9a1c2e&utm_source=newsletter&utm_medium=email&utm_campaign=winter-sale-2026",
    "mailto": b"mailto:hello@example.com?subject=Hi%20there&body=Saw%20your%20poster",
    "wifi": b"WIFI:T:WPA;S:CoffeeShop Guest;P:correct horse battery staple;;",
    "vcard": b"BEGIN:VCARD\r\nVERSION:3.0\r\nN:Doe;Jane;;;\r\nFN:Jane Doe\r\nORG:Example GmbH\r\nTEL;TYPE=CELL:+49 170 1234567\r\nEMAIL:jane@example.com\r\nURL:https://example.com\r\nEND:VCARD\r\n",
}


def deflate_raw(data, level=9):
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 9)
    return c.compress(data) + c.flush()


def zopfli_raw(data):
    # zlib container: 2 byte header + 4 byte adler32 trailer around the raw deflate stream
    out = zopfli.zlib.compress(data, numiterations=50)[2:-4]
    assert zlib.decompress(out, -15) == data
    return out


CODECS = {
    "raw": lambda d: d,
    "deflate9": deflate_raw,
    "zopfli": zopfli_raw,
    "brotli11": lambda d: brotli.compress(d, quality=11),
    "zstd19": lambda d: zstd.compress(d, level=19),
    "zstd22": lambda d: zstd.compress(d, level=22),
}


def main():
    inputs = dict(SAMPLES)
    for arg in sys.argv[1:]:
        inputs[arg] = Path(arg).read_bytes()
    print("input".ljust(22) + "".join(name.rjust(10) for name in CODECS))
    for label, data in inputs.items():
        print(label[-22:].ljust(22) + "".join(str(len(fn(data))).rjust(10) for fn in CODECS.values()))


if __name__ == "__main__":
    main()
