# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
.PHONY: serve test wasm

# The writer page imports an ES module, so it needs http, not file://.
serve:
	python3 -m http.server 8000 --bind 127.0.0.1

test:
	node tessera.js
	node reader.js
	uv run --script tools/capacity.py 25 25 >/dev/null
	uv run --script python/tessera.py --selftest
	uv run --script python/tessera.py check vectors/vectors.json >/dev/null

# Rebuilds vendor/libwebp/webp_enc.wasm and vendor/brotli/brotli.wasm in Docker; update the license headers of the JS beside them with the versions.
wasm:
	docker run --rm -v "$(CURDIR)":/src emscripten/emsdk:7.0.1 sh /src/tools/wasm/build.sh v1.6.0 v1.2.1
