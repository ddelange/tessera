// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// The codec brotli of SPEC 7.1, built into vendor/brotli/brotli.wasm by make wasm: browsers have no brotli streams.
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

#include <brotli/decode.h>
#include <brotli/encode.h>

static uint8_t* buffer;  // the output of the last call

// Compresses n bytes at quality 11 and returns the size, or 0 on failure. The bytes are at output() until the next call.
size_t compress(const uint8_t* in, size_t n) {
  size_t size = BrotliEncoderMaxCompressedSize(n);
  free(buffer);
  buffer = malloc(size ? size : 1);
  if (!buffer || !size) return 0;
  return BrotliEncoderCompress(11, BROTLI_DEFAULT_WINDOW, BROTLI_MODE_GENERIC, n, in, &size, buffer) ? size : 0;
}

// Decodes exactly one complete stream of n bytes, without the large window extension, into at most limit bytes.
// Returns the decoded size at output(); SIZE_MAX when the stream is invalid, truncated or followed by more bytes;
// SIZE_MAX - 1 when it decodes to more than limit bytes, where decoding stops.
size_t decompress(const uint8_t* in, size_t n, size_t limit) {
  free(buffer);
  buffer = malloc(limit ? limit : 1);
  BrotliDecoderState* state = BrotliDecoderCreateInstance(NULL, NULL, NULL);
  if (!buffer || !state) return SIZE_MAX;
  size_t avail_in = n, avail_out = limit;
  const uint8_t* next_in = in;
  uint8_t* next_out = buffer;
  const BrotliDecoderResult r = BrotliDecoderDecompressStream(state, &avail_in, &next_in, &avail_out, &next_out, NULL);
  BrotliDecoderDestroyInstance(state);
  if (r == BROTLI_DECODER_RESULT_NEEDS_MORE_OUTPUT) return SIZE_MAX - 1;
  return r == BROTLI_DECODER_RESULT_SUCCESS && !avail_in ? limit - avail_out : SIZE_MAX;
}

const uint8_t* output(void) { return buffer; }
