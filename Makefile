# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
.PHONY: serve test

# The writer page imports an ES module, so it needs http, not file://.
serve:
	python3 -m http.server 8000 --bind 127.0.0.1

test:
	node tessera.js
	node reader.js
	uv run --script tools/capacity.py 25 25 >/dev/null
	uv run --script python/tessera.py --selftest
	uv run --script python/tessera.py check vectors/vectors.json >/dev/null
