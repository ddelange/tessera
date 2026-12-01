.PHONY: serve test

# The writer page imports an ES module, so it needs http, not file://.
serve:
	python3 -m http.server 8000 --bind 127.0.0.1 --directory web

test:
	node web/tessera.js
	uv run --script tools/capacity.py 41 41 >/dev/null
