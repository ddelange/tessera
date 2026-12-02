// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// The writer's lossless WebP encoder, built into vendor/libwebp/webp_enc.wasm by make webp-wasm.
// Lossless quality is effort: method 4 at quality 100 compresses within 2% of method 6 at a 20th to 40th of the time.
#include <stddef.h>
#include <stdint.h>

#include "webp/encode.h"

static WebPMemoryWriter writer;

// Encodes width x height RGBA pixels, alpha included, and returns the WebP size, or 0 on failure.
// The bytes are at output() until the next call.
size_t encode(const uint8_t* rgba, int width, int height) {
  WebPConfig config;
  WebPPicture picture;
  WebPMemoryWriterClear(&writer);
  if (!WebPConfigInit(&config) || !WebPPictureInit(&picture)) return 0;
  config.lossless = 1;
  config.method = 4;
  config.quality = 100;
  config.exact = 1;  // keeps the RGB of transparent pixels
  picture.use_argb = 1;
  picture.width = width;
  picture.height = height;
  picture.writer = WebPMemoryWrite;
  picture.custom_ptr = &writer;
  const int ok = WebPPictureImportRGBA(&picture, rgba, 4 * width) && WebPEncode(&config, &picture);
  WebPPictureFree(&picture);
  return ok ? writer.size : 0;
}

const uint8_t* output(void) { return writer.mem; }
