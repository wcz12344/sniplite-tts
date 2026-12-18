# Third-party notices

## sniplite

- Upstream: https://github.com/MrTangLuyao/sniplite
- License: MIT (see [LICENSE](LICENSE))
- Copyright (c) 2026 sniplite contributors

This repository is a modified fork of sniplite 1.7.6. Modifications: read-aloud
support (`src/tts.c`, `src/tts.h`, OCR panel button, preferences entries, language
strings) and `edge/edge_speak.py`.

## edge-tts

- Upstream: https://github.com/rany2/edge-tts
- License: LGPL-3.0 (the MIT license in that project covers `srt.py` only)
- License text: [edge/LICENSE.edge-tts.txt](edge/LICENSE.edge-tts.txt)

`edge/edge_speak.py` inlines the Sec-MS-GEC token algorithm and constants from
edge-tts (file `src/edge_tts/drm.py`, as published in edge-tts 7.4.2) so the
script can run without importing the `edge_tts` package and `aiohttp`. That
inlined portion remains under LGPL-3.0; the rest of the script is MIT.

## Not included in this repository

These components are downloaded or assembled by the user / release packaging,
and keep their own licenses:

- CPython 3.13 embeddable package — PSF License (python.org)
- OCR runtime and models bundled by the upstream sniplite release
  (`ocr/`: onnxruntime, PaddleOCR models) — see the license files inside `ocr/`
- Microsoft Edge online read-aloud service — an unofficial consumer endpoint;
  synthesized text is sent to Microsoft's service and is intended for personal
  testing only.
