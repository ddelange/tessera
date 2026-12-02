<!-- SPDX-FileCopyrightText: 2026 ddelange -->
<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Test vectors

`vectors.json` is a list of symbols, generated from the JS encoder by `node vectors/generate.mjs`.
Regenerate after any encoder change and review the diff.

Fields of each vector:

- `name`, and `damage`: `null` for a clean symbol, else what was done to the clean grid.
- `W`, `H`: the size of `grid` as given. A mirrored vector has them swapped.
- `pal`, `level`, `codec`, `kind`: the codes of SPEC sections 6 and 7.1.
- `filename`: the file name of a named payload (SPEC 7.1), else `null`.
- `holes`: the `[hx, hy, hw, hh]` records of the clean symbol.
- `stream`: the content stream in hex before padding (SPEC 7.1). Clean vectors only, else `null`.
- `decoded`: the decoded payload in hex, with the name and media type prefixes of named and typed payloads.
- `grid`: `H` strings of `W` digits, the palette symbol of each module. Hole modules hold 0 in clean vectors.

Conformance (SPEC 11):

- Writers: for every vector with a `stream`, encoding it with `W`, `H`, `pal`, `level` and `holes` gives exactly `grid`.
- Readers: every `grid` decodes to `decoded`, `kind`, `codec` and `filename`. Damage in Reed-Solomon vectors stays within the bounds of SPEC 7.2; damaged LDPC vectors decode with layered normalized min sum (factor 0.8) on confidences ±1, and 0 for erasures, within 10 iterations (SPEC 11). The generator checks both.
