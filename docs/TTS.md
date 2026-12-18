# Read-aloud (Edge TTS) fork

This repository is a fork of [MrTangLuyao/sniplite](https://github.com/MrTangLuyao/sniplite)
(MIT). It keeps the original screenshot / pin / OCR tool unchanged and adds an
optional **read-aloud** feature that speaks OCR text, plus a few preferences.

The original project is by MrTangLuyao. Changes in this fork are MIT licensed as
well, except `edge/edge_speak.py`, whose Sec-MS-GEC token algorithm comes from
edge-tts (LGPL-3.0, see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)).

## What the fork adds

- **Read button in the OCR panel.** After a capture is recognized, one click
  sends the text to Microsoft Edge's online read-aloud service and plays the
  returned audio with MCI. Clicking again stops immediately.
- **Speech settings in Preferences -> OCR page.**
  - Voice: 5 presets (Xiaoxiao / Yunxi / Yunjian / Xiaoyi / Xiaobei) and any
    other Edge voice id typed into `sniplite.ini` (`tts_voice=`).
  - Rate: -20% / -10% / +0% / +10% / +20% (`tts_rate=`).
  - Punctuation restore on/off (`tts_punct=`).
  Settings take effect on the next read; no restart needed.
- **Break / sentence handling.** OCR text usually has no punctuation and wraps
  at the image edge. The script re-joins visual line breaks (so words are not
  split at the end of a line), starts a new sentence before list markers like
  `1、` `2、` `（1）` `一、` `第5条`, and inserts a breathing comma in very long
  unpunctuated runs. Tune with `SNIPLITE_TTS_SENT_LEN` (default 30) or turn off
  with `SNIPLITE_TTS_PUNCT=0`.
- **Faster start.** The Sec-MS-GEC token algorithm of edge-tts is inlined, so
  the script does not import `edge_tts` / `aiohttp` at startup (about 2.6 s
  saved).
- **Responsive stop.** Playback polls MCI status every 40 ms instead of using
  `play ... wait`, so Stop cuts the sound at once instead of blocking the
  window for seconds.

## Runtime files (not committed here)

The repository contains source only. The portable folder also needs:

- `edge/edge_speak.py` — this repository's script (copied as-is).
- `edge/python/` — CPython 3.13 embeddable package from python.org (PSF
  License), with `edge_speak.py` copied next to `python.exe`.
- `ocr/` — the OCR runtime and models shipped in the upstream
  `sniplite_<version>_portable_with_OCR_x64.exe` release.

## Build

Needs MinGW-w64 (e.g. [w64devkit](https://github.com/skeeto/w64devkit)) on
`PATH`. From the repository root:

```sh
bash scripts/build-app.sh      # or: build.bat (full upstream build)
```

Output: `build/sniplite.exe`. CI runs the same script in
`.github/workflows/build.yml`.
