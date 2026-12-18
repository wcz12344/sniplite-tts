"""Synthesize UTF-8 text from standard input with Microsoft Edge's online voices.

usage: python.exe -X utf8 edge_speak.py <out.mp3>
Environment: SNIPLITE_TTS_VOICE (default zh-CN-XiaoxiaoNeural),
             SNIPLITE_TTS_RATE  (default +0%),
             SNIPLITE_TTS_PUNCT (default 1; set 0 to disable punctuation restore).

A small synchronous WebSocket client (no asyncio, no loopback sockets):
asyncio's self-pipe needs a loopback socketpair, which some security
products block, leaving the process hanging forever before it connects.

OCR text often has missing or messy punctuation, so the service reads it as
one long run-on sentence. The text is normalized: punctuation is restored at
natural lengths and each sentence is synthesized separately, letting the
service produce its own pause at each full stop.

Exit code 0 on success; 1 or 2 on failure. Failures are also appended to
%TEMP%\\sniplite-tts-edge.log so the panel's error notice can be diagnosed.

License: the Sec-MS-GEC token algorithm and constants in this file are
derived from edge-tts (https://github.com/rany2/edge-tts, LGPL-3.0);
see LICENSE.edge-tts.txt next to this script. The rest of the script is
provided under the repository's MIT license (see ../LICENSE).
"""

import base64
import email.utils
import hashlib
from functools import lru_cache
from typing import Optional
from datetime import datetime as _dt
from datetime import timezone as _tz
from email.utils import parsedate_to_datetime
import os
import re
import socket
import ssl
import struct
import sys
import time
import uuid
import xml.sax.saxutils as saxutils

# Inline the GEC token algorithm and constants instead of importing edge_tts:
# importing edge_tts pulls in aiohttp etc. and costs ~2.6 s at every startup,
# which dominates time-to-first-sound. The inlined pure-Python module is ~0.1 s.
WIN_EPOCH = 11644473600
S_TO_NS = 1e9

# FIPS 180-4:
# https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf
_SHA256_INITIAL = (
    0x6A09E667,
    0xBB67AE85,
    0x3C6EF372,
    0xA54FF53A,
    0x510E527F,
    0x9B05688C,
    0x1F83D9AB,
    0x5BE0CD19,
)
_SHA256_STATE = (
    0xFD9FBEA2,
    0x91243CE7,
    0xBE499094,
    0xCD2E1E0A,
    0x6C006F49,
    0x04BD35AB,
    0xFEB0A7E4,
    0x03EFFBD2,
)
_SHA256_SCHEDULE = (
    0xEB24BF9E,
    0x1558691F,
    0xA0C09EE2,
    0x0CFA32BA,
    0xA622EE8C,
    0xD1DD9491,
    0xC0DD25A0,
    0xF9E70AB6,
    0xF0C31573,
    0x7058CE4E,
    0x7188E606,
    0x00E5AB33,
    0xD258B060,
    0x72766564,
)
_SHA256_ROUND_CONSTANTS = (
    0x428A2F98,
    0x71374491,
    0xB5C0FBCF,
    0xE9B5DBA5,
    0x3956C25B,
    0x59F111F1,
    0x923F82A4,
    0xAB1C5ED5,
    0xD807AA98,
    0x12835B01,
    0x243185BE,
    0x550C7DC3,
    0x72BE5D74,
    0x80DEB1FE,
    0x9BDC06A7,
    0xC19BF174,
    0xE49B69C1,
    0xEFBE4786,
    0x0FC19DC6,
    0x240CA1CC,
    0x2DE92C6F,
    0x4A7484AA,
    0x5CB0A9DC,
    0x76F988DA,
    0x983E5152,
    0xA831C66D,
    0xB00327C8,
    0xBF597FC7,
    0xC6E00BF3,
    0xD5A79147,
    0x06CA6351,
    0x14292967,
    0x27B70A85,
    0x2E1B2138,
    0x4D2C6DFC,
    0x53380D13,
    0x650A7354,
    0x766A0ABB,
    0x81C2C92E,
    0x92722C85,
    0xA2BFE8A1,
    0xA81A664B,
    0xC24B8B70,
    0xC76C51A3,
    0xD192E819,
    0xD6990624,
    0xF40E3585,
    0x106AA070,
    0x19A4C116,
    0x1E376C08,
    0x2748774C,
    0x34B0BCB5,
    0x391C0CB3,
    0x4ED8AA4A,
    0x5B9CCA4F,
    0x682E6FF3,
    0x748F82EE,
    0x78A5636F,
    0x84C87814,
    0x8CC70208,
    0x90BEFFFA,
    0xA4506CEB,
    0xBEF9A3F7,
    0xC67178F2,
)
_SHA256_ADJUSTMENT = 0xC9DC06A7
_SHA256_BLOCK_CONSTANTS = (
    *_SHA256_ROUND_CONSTANTS[:14],
    _SHA256_ADJUSTMENT,
    *_SHA256_ROUND_CONSTANTS[15:],
)
_SHA256_SIGMA0_ADJUSTMENT = 0x059C0B80
_SHA256_SIGMA1_ADJUSTMENT = 0x000B92C0

_CS64_COEFFICIENTS = (
    (0xE82E91B1, 0xB32700D0),
    (0x44DE24C6, 0x88DFF51D),
    (0x3BEB65BC, 0x29514038),
    (0xC89C5933, 0xB328CBDF),
    (0x8D1EC211, 0xD405B4D5),
    (0x314EF5D5, 0x26E55F3C),
    (0xE92491B1, 0x607801C6),
    (0xF0A5B9D5, 0x82B2C1FB),
    (0x06064CF3, 0xFA51A3DA),
    (0xDA79FA60, 0x207CC464),
    (0xBED20560, 0x3C3C74F3),
    (0x89F9C9F8, 0xD2D14B61),
    (0x35FA38C6, 0xBB04A2C1),
    (0xCB49E3C6, 0xC5626167),
)
_CS64_FACTOR = 0x82893933
_CS64_ADJUSTMENT0 = 0xF2F90B1A
_CS64_ADJUSTMENT1 = 0x0B1A0000

_U32_MASK = 0xFFFFFFFF


def _rol16(value: int) -> int:
    """Rotate a 32-bit value left by 16 bits."""
    value &= _U32_MASK
    return ((value << 16) | (value >> 16)) & _U32_MASK


def _words_le4_even(data: bytes) -> list[int]:
    """Split data into little-endian 32-bit words, zero-padded to an even count."""
    padded = data + b"\x00" * ((-len(data)) % 4)
    if not padded:
        return []
    words = list(struct.unpack(f"<{len(padded) // 4}I", padded))
    if len(words) % 2:
        words.append(0)
    return words


def _sigma0(value: int) -> int:
    """SHA-256 small sigma zero, truncating the combined rotations once."""
    return (
        (value >> 7) ^ (value << 25) ^ (value >> 18) ^ (value << 14) ^ (value >> 3)
    ) & _U32_MASK


def _sigma1(value: int) -> int:
    """SHA-256 small sigma one, truncating the combined rotations once."""
    return (
        (value >> 17) ^ (value << 15) ^ (value >> 19) ^ (value << 13) ^ (value >> 10)
    ) & _U32_MASK


def _sha256_rounds(
    state: tuple[int, ...], words: list[int], first_round: int = 0
) -> tuple[int, ...]:
    """Run SHA-256 rounds, optionally resuming inside the first block."""
    a, b, c, d, e, f, g, h = state
    mask = _U32_MASK
    constants = (
        _SHA256_BLOCK_CONSTANTS if first_round == 14 else _SHA256_ROUND_CONSTANTS
    )
    # Multiplying a 32-bit word by 2**32 + 1 repeats it in 64 bits.
    # A right shift then has ROTR's low 32 bits, with no separate left shift.
    # The final additions mask off the unused high bits.
    aligned = min(64, ((first_round + 7) // 8) * 8)
    for index in range(first_round, aligned):
        rot_e = e * 0x100000001
        rot_a = a * 0x100000001
        t1 = (
            h
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (g ^ (e & (f ^ g)))
            + constants[index]
            + words[index]
        )
        t2 = ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22)) + ((a & b) | (c & (a | b)))
        a, b, c, d, e, f, g, h = (t1 + t2) & mask, a, b, c, (d + t1) & mask, e, f, g
    # Eight rounds return the working-register names to their original order.
    # Rotate their roles in the expressions instead of moving eight values
    # after every round; only the two updated registers need assignments.
    for index in range(aligned, 64, 8):
        rot_e = e * 0x100000001
        rot_a = a * 0x100000001
        t1 = (
            h
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (g ^ (e & (f ^ g)))
            + constants[index]
            + words[index]
        )
        d = (d + t1) & mask
        h = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((a & b) | (c & (a | b)))
        ) & mask
        rot_e = d * 0x100000001
        rot_a = h * 0x100000001
        t1 = (
            g
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (f ^ (d & (e ^ f)))
            + constants[index + 1]
            + words[index + 1]
        )
        c = (c + t1) & mask
        g = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((h & a) | (b & (h | a)))
        ) & mask
        rot_e = c * 0x100000001
        rot_a = g * 0x100000001
        t1 = (
            f
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (e ^ (c & (d ^ e)))
            + constants[index + 2]
            + words[index + 2]
        )
        b = (b + t1) & mask
        f = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((g & h) | (a & (g | h)))
        ) & mask
        rot_e = b * 0x100000001
        rot_a = f * 0x100000001
        t1 = (
            e
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (d ^ (b & (c ^ d)))
            + constants[index + 3]
            + words[index + 3]
        )
        a = (a + t1) & mask
        e = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((f & g) | (h & (f | g)))
        ) & mask
        rot_e = a * 0x100000001
        rot_a = e * 0x100000001
        t1 = (
            d
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (c ^ (a & (b ^ c)))
            + constants[index + 4]
            + words[index + 4]
        )
        h = (h + t1) & mask
        d = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((e & f) | (g & (e | f)))
        ) & mask
        rot_e = h * 0x100000001
        rot_a = d * 0x100000001
        t1 = (
            c
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (b ^ (h & (a ^ b)))
            + constants[index + 5]
            + words[index + 5]
        )
        g = (g + t1) & mask
        c = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((d & e) | (f & (d | e)))
        ) & mask
        rot_e = g * 0x100000001
        rot_a = c * 0x100000001
        t1 = (
            b
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (a ^ (g & (h ^ a)))
            + constants[index + 6]
            + words[index + 6]
        )
        f = (f + t1) & mask
        b = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((c & d) | (e & (c | d)))
        ) & mask
        rot_e = f * 0x100000001
        rot_a = b * 0x100000001
        t1 = (
            a
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (h ^ (f & (g ^ h)))
            + constants[index + 7]
            + words[index + 7]
        )
        e = (e + t1) & mask
        a = (
            t1
            + ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22))
            + ((b & c) | (d & (b | c)))
        ) & mask
    return a, b, c, d, e, f, g, h


def _expand_sha256_schedule(words: list[int], first_word: int = 16) -> None:
    """Expand SHA-256 words, combining rotations before modular addition."""
    mask = _U32_MASK
    for index in range(first_word, 64):
        x, y = words[index - 2], words[index - 15]
        # Rotations can retain their high bits until the final sum is masked.
        sigma1 = (x >> 17) ^ (x << 15) ^ (x >> 19) ^ (x << 13) ^ (x >> 10)
        sigma0 = (y >> 7) ^ (y << 25) ^ (y >> 18) ^ (y << 14) ^ (y >> 3)
        words.append((sigma1 + words[index - 7] + sigma0 + words[index - 16]) & mask)


@lru_cache(maxsize=1)
def _sha256_init(data: bytes) -> tuple[int, ...]:
    """Compute the initial SHA-256 state for token data."""
    mask = _U32_MASK
    words = [0] * 14 + [int.from_bytes(data[:3], "big")]
    words.append(int.from_bytes(data[3:7], "big"))
    for index in range(16, 30):
        value = _SHA256_SCHEDULE[index - 16]
        if index - 2 >= 14:
            value += (
                (_sigma1(words[index - 2]) ^ _SHA256_SIGMA1_ADJUSTMENT)
                if index == 16
                else _sigma1(words[index - 2])
            )
        if index - 7 >= 14:
            value += words[index - 7]
        if index - 15 >= 14:
            value += (
                (_sigma0(words[index - 15]) ^ _SHA256_SIGMA0_ADJUSTMENT)
                if index == 29
                else _sigma0(words[index - 15])
            )
        words.append(value & mask)
    words.append(
        (
            _sigma1(words[28])
            + words[23]
            + _sigma0(words[15])
            + words[14]
            + _SHA256_ADJUSTMENT
            - _SHA256_ROUND_CONSTANTS[14]
        )
        & mask
    )
    _expand_sha256_schedule(words, 31)
    working = _sha256_rounds(_SHA256_STATE, words, 14)
    return tuple((x + y) & mask for x, y in zip(_SHA256_INITIAL, working))


def _sha256_digest(data: bytes) -> bytes:
    """Compute the SHA-256 digest for token data."""
    if len(data) < 7:
        raise ValueError("Token salt must contain at least seven bytes")
    mask = _U32_MASK
    length = 57 + len(data)
    padded = data[7:] + b"\x80" + b"\x00" * ((55 - length) % 64)
    padded += struct.pack(">Q", length * 8)
    state = _sha256_init(data[:7])
    for offset in range(0, len(padded), 64):
        words = list(struct.unpack(">16I", padded[offset : offset + 64]))
        _expand_sha256_schedule(words)
        working = _sha256_rounds(state, words)
        state = tuple((x + y) & mask for x, y in zip(state, working))
    return struct.pack(">8I", *state)


def _cs64_digest(data: bytes, digest: bytes) -> tuple[int, int]:
    """Compute the CS64 digest words for token data."""
    mask = _U32_MASK
    key_a, key_b = struct.unpack_from("<II", digest)
    key_a |= 1
    key_b |= 1
    factors = (
        (key_a * _CS64_FACTOR) & mask,
        (key_b * _CS64_FACTOR) & mask,
    )
    terms = [
        (coefficient * factors[index % 2]) & mask
        for index, (coefficient, _) in enumerate(_CS64_COEFFICIENTS)
    ]
    offsets = [offset for _, offset in _CS64_COEFFICIENTS]
    for index, word in enumerate(_words_le4_even(b"\x00" + data)):
        term = word * (key_a if index % 2 == 0 else key_b)
        offset = _rol16(word) * (0xEF0569FB if index % 2 == 0 else 0xC31713DB)
        if index == 0:
            term += _CS64_ADJUSTMENT0 * factors[0]
            offset += _CS64_ADJUSTMENT1
        terms.append(term & mask)
        offsets.append(offset & mask)
    swap_acc = swap_last = state = acc = 0
    for index in range(0, len(terms), 2):
        x, y = terms[index], terms[index + 1]
        t = _rol16((offsets[index] + x) & mask)
        q = (t * 0x76F50F34) & mask
        swap_acc += (_rol16(q) * 0xC3EFEA97 + q) & mask
        t = _rol16((offsets[index + 1] + y) & mask)
        q = (t * 0x1881CE3C) & mask
        swap_last = (_rol16(q) * 0x35BD1EC9 + q) & mask
        swap_acc = (swap_acc + swap_last) & mask

        state = (state * key_a + x) & mask
        state = (_rol16(state) * 0xCF98B111) & mask
        state = (_rol16(state) * 0x87085B9F) & mask
        state = (_rol16(state) * 0x12CEB96D) & mask
        state = (_rol16(state) * 0x257E1D83) & mask
        acc += state
        t = (state * key_b + y) & mask
        t = (_rol16(t) * 0xA27416F5) & mask
        t = (_rol16(t) * 0xD38396FF) & mask
        state = (_rol16((_rol16(t) * 0x7C932B89) & mask) * 0xBFA49F69) & mask
        acc = (acc + state) & mask
    return swap_last ^ state, swap_acc ^ acc


@lru_cache(maxsize=1)
def _token_hash(data: bytes) -> tuple[str, str]:
    """Compute the token hash components."""
    digest = _sha256_digest(data)
    cs64 = struct.pack("<II", *_cs64_digest(data, digest)).hex().upper()
    return cs64, digest.hex().upper()


def generate_sec_ms_gec_v2(unix_timestamp: Optional[float] = None) -> str:
    """
    Generates a v2 Sec-MS-GEC token value.

    The token combines CS64 and SHA256 digests in the format
    "<16 hex>-<64 hex>".

    Args:
        unix_timestamp (float): Value to use instead of the current time, for
            testing.

    Returns:
        str: The generated v2 token value.
    """
    if unix_timestamp is None:
        ticks = _dt.now(_tz.utc).timestamp() + _CLOCK_SKEW[0]
    else:
        ticks = float(unix_timestamp)
    ticks += WIN_EPOCH
    ticks -= ticks % 300
    ticks *= S_TO_NS / 100
    str_to_hash = f"{ticks:.0f}{TRUSTED_CLIENT_TOKEN}".encode("ascii")
    cs64, sha256 = _token_hash(str_to_hash)
    return f"{cs64}-{sha256}"



_CLOCK_SKEW = [0.0]

def gec_token():
    return generate_sec_ms_gec_v2()

def adjust_skew(seconds):
    _CLOCK_SKEW[0] += seconds

TRUSTED_CLIENT_TOKEN = "6A5AA1D4EAFF4E9FB37E23D68491D6F4"
WSS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    " (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Accept-Language": "en-US,en;q=0.9",
}

HOST = "speech.platform.bing.com"
WS_PATH = "/consumer/speech/synthesize/readaloud/edge/v1"
SEC_MS_GEC_VERSION = "2-143.0.3650.75"

# Characters that already mark a pause / sentence end.
END_PUNCT = "。！？!?；;"
SOFT_PUNCT = "，,、：:,.!?;"
ANY_PUNCT = END_PUNCT + SOFT_PUNCT
RESTORE_PUNCT = os.environ.get("SNIPLITE_TTS_PUNCT", "1") != "0"
# Restore a comma after this many characters with no punctuation. A comma
# gives a short neutral pause (no falling end-tone), so even if it lands near
# a word boundary it sounds like a breath, not a cut sentence.
SENTENCE_LEN = int(os.environ.get("SNIPLITE_TTS_SENT_LEN", "30"))

# OCR splits text into visual lines of ~20 chars, cutting words in half
# (e.g. 表述|矛盾, 审|批流程). A visual newline is NOT a sentence boundary:
# drop it so split words rejoin. Only a numbered item start marks a new
# paragraph, where a full stop is inserted if the previous text lacks one.
ITEM_START_RE = re.compile(
    r'^\s*(?:'
    r'[0-9]{1,3}\s*[、.．)]'          # 1、 11. 2)
    r'|[（(]\s*[0-9]+\s*[）)]'        # (1) （1）
    r'|[一二三四五六七八九十]+\s*[、.．]'  # 一、 二.
    r'|第\s*[0-9]+\s*[条款项]'       # 第5条 第2款
    r')'
)


class Failure(Exception):
    pass


DEBUG = os.environ.get("SNIPLITE_TTS_DEBUG") == "1"


def debug(message: str) -> None:
    if not DEBUG:
        return
    try:
        sys.stderr.write("%.3f %s\n" % (time.perf_counter() - T0, message.rstrip()))
        sys.stderr.flush()
    except Exception:
        pass
    try:
        path = os.path.join(os.environ.get("TEMP", os.environ.get("TMP", ".")), "sniplite-tts-edge-debug.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%.3f " % (time.perf_counter() - T0) + message.rstrip() + "\n")
    except Exception:
        pass


def log_failure(message: str) -> None:
    try:
        path = os.path.join(os.environ.get("TEMP", os.environ.get("TMP", ".")), "sniplite-tts-edge.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%.3f " % (time.perf_counter() - T0) + message.rstrip() + "\n")
    except Exception:
        pass


def date_to_string() -> str:
    return time.strftime("%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)", time.gmtime())


def make_ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class Conn:
    def __init__(self, sock: socket.socket):
        self.s = sock
        self.buf = bytearray()

    def read_exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise EOFError("connection closed")
            self.buf.extend(chunk)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read_until(self, marker: bytes) -> bytes:
        while True:
            i = self.buf.find(marker)
            if i >= 0:
                end = i + len(marker)
                out = bytes(self.buf[:end])
                del self.buf[:end]
                return out
            chunk = self.s.recv(4096)
            if not chunk:
                raise EOFError("connection closed during handshake")
            self.buf.extend(chunk)

    def send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray()
        header.append(0x80 | opcode)
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", n))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.s.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self.send_frame(0x1, text.encode("utf-8"))

    def recv_message(self) -> tuple[int, bytes]:
        fragments = bytearray()
        msg_opcode = 0
        while True:
            b0, b1 = self.read_exact(2)
            fin = b0 & 0x80
            opcode = b0 & 0x0F
            masked = b1 & 0x80
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self.read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self.read_exact(8))[0]
            mask = self.read_exact(4) if masked else None
            payload = self.read_exact(length)
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x9:  # ping
                self.send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x8:  # close
                return 0x8, payload
            if opcode != 0:
                msg_opcode = opcode
            fragments.extend(payload)
            if fin:
                return msg_opcode, bytes(fragments)


def http_upgrade(conn: Conn, gec: str) -> tuple[int, dict[str, str], str]:
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    muid = uuid.uuid4().hex.upper()
    path = (f"{WS_PATH}?TrustedClientToken={TRUSTED_CLIENT_TOKEN}"
            f"&ConnectionId={uuid.uuid4().hex}&Sec-MS-GEC={gec}"
            f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}")
    headers = {
        "Pragma": "no-cache",
        "Cache-Control": "no-cache",
        "Origin": "chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold",
        "Sec-WebSocket-Version": "13",
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Key": key,
        "Host": HOST,
        "Cookie": f"muid={muid};",
    }
    for k, v in WSS_HEADERS.items():
        if k in ("Sec-WebSocket-Version", "Pragma", "Cache-Control", "Origin") or k.startswith("Sec-WebSocket-"):
            continue
        headers[k] = v
    req = f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    debug("upgrade path=" + path + " headers=" + repr(headers))
    conn.s.sendall(req.encode("ascii"))
    raw = conn.read_until(b"\r\n\r\n").decode("latin-1")
    debug("upgrade response=" + raw.replace("\r\n", " | "))
    lines = raw.split("\r\n")
    status_parts = lines[0].split(" ", 2)
    status = int(status_parts[1]) if len(status_parts) > 1 and status_parts[1].isdigit() else 0
    hdrs = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    return status, hdrs, raw


def parse_headers(data: bytes) -> dict[str, str]:
    out = {}
    for line in data.split(b"\r\n"):
        if b":" in line:
            k, v = line.split(b":", 1)
            out[k.strip().decode("latin-1").lower()] = v.strip().decode("latin-1")
    return out


def synth_chunk(body: str, voice: str, rate: str, out_file) -> None:
    ssml = ("<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
            f"<voice name='{voice}'><prosody pitch='+0Hz' rate='{rate}' volume='+0%'>"
            f"{body}</prosody></voice></speak>")

    skew_tried = False
    while True:
        sock = None
        try:
            sock = socket.create_connection((HOST, 443), timeout=10)
            sock.settimeout(30)
            ctx = make_ssl_context()
            tls = ctx.wrap_socket(sock, server_hostname=HOST)
            conn = Conn(tls)
            status, hdrs, raw = http_upgrade(conn, gec_token())
            debug("WS_CONNECTED")
            if status != 101:
                if status == 403 and not skew_tried:
                    date = hdrs.get("date")
                    if date:
                        try:
                            server = email.utils.parsedate_to_datetime(date).timestamp()
                            adjust_skew(server - time.time())
                            skew_tried = True
                            tls.close()
                            continue
                        except Exception:
                            pass
                raise Failure(f"websocket upgrade failed: HTTP {status} {lines_first(raw)}")

            config = ("X-Timestamp:" + date_to_string() + "\r\n"
                      "Content-Type:application/json; charset=utf-8\r\n"
                      "Path:speech.config\r\n\r\n"
                      '{"context":{"synthesis":{"audio":{"metadataoptions":{'
                      '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"'
                      '},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')
            debug("sending config")
            conn.send_text(config)
            debug("sending ssml len=%d voice=%s rate=%s body=%r" % (len(ssml), voice, rate, body[:120]))
            request_id = uuid.uuid4().hex
            msg = ("X-RequestId:" + request_id + "\r\n"
                   "Content-Type:application/ssml+xml\r\n"
                   "X-Timestamp:" + date_to_string() + "Z\r\n"
                   "Path:ssml\r\n\r\n" + ssml)
            conn.send_text(msg)

            audio = bytearray()
            turn_ended = False
            while True:
                op, payload = conn.recv_message()
                if op == 0x8:
                    break
                if op == 0x1:
                    sep = payload.find(b"\r\n\r\n")
                    head = payload[:sep] if sep >= 0 else payload
                    params = parse_headers(head)
                    path = params.get("path", "")
                    if path == "turn.end":
                        turn_ended = True
                        break
                    continue
                if op == 0x2:
                    if len(payload) < 2:
                        continue
                    hl = int.from_bytes(payload[:2], "big")
                    if 2 + hl <= len(payload) and b"Path:audio" in payload[2:2 + hl]:
                        head = payload[2:2 + hl]
                        body_bytes = payload[2 + hl:]
                    else:
                        head = payload[:hl]
                        body_bytes = payload[hl + 2:]
                    params = parse_headers(head)
                    if params.get("path") == "audio" and body_bytes:
                        if not audio: debug("FIRST_AUDIO")
                        audio.extend(body_bytes)
            if not turn_ended:
                raise Failure("connection closed before the turn ended")
            if not audio:
                raise Failure("service returned no audio")
            debug("chunk audio bytes=%d" % len(audio))
            out_file.write(audio)
            return
        finally:
            try:
                if sock is not None:
                    sock.close()
            except Exception:
                pass


def lines_first(raw: str) -> str:
    return raw.split("\r\n", 1)[0].strip()


def normalize_text(text: str) -> str:
    """Join OCR visual lines into flowing text, then restore pauses.

    OCR wraps text at the image's right margin (~20 chars per line), so words
    get cut in half at line ends (表述|矛盾, 审|批流程, GB/T10058-|1997).
    A visual newline carries no pause meaning: remove it so the halves rejoin.
    Only a numbered item start (1、 2、 （1） 一、 第5条) opens a new
    paragraph; insert a full stop there if the previous text lacks one, so
    the service still pauses between items. Then add comma breaths in long
    punctuation-free runs.
    """
    text = text.replace("\r", "\n")
    lines = text.split("\n")

    # Step 1: join visual lines. Break only at numbered item starts.
    joined = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if joined and ITEM_START_RE.match(line):
            prev = joined[-1][-1] if joined[-1] else ""
            if prev not in END_PUNCT and prev not in SOFT_PUNCT:
                joined.append("。")
        joined.append(line)
    merged = "".join(joined)

    if not RESTORE_PUNCT:
        return merged

    # Step 2: comma breaths in long runs without punctuation.
    out = []
    run = 0
    for ch in merged:
        if ch in " \t":
            continue
        out.append(ch)
        if ch in ANY_PUNCT:
            run = 0
            continue
        run += 1
        if run >= SENTENCE_LEN:
            out.append("，")
            run = 0
    res = "".join(out).rstrip()
    if res and res[-1] not in END_PUNCT:
        res += "。"
    return res


def split_chunks(text: str, limit: int = 2800) -> list[str]:
    """Build escaped SSML bodies from normalized text, under `limit` bytes each."""
    normalized = normalize_text(text)
    chunks = []
    cur = []
    size = 0
    for ch in normalized:
        seg = saxutils.escape(ch)
        n = len(seg.encode("utf-8"))
        if size + n > limit and cur:
            chunks.append("".join(cur))
            cur = []
            size = 0
        cur.append(seg)
        size += n
    if cur:
        chunks.append("".join(cur))
    return chunks


def main() -> int:
    if len(sys.argv) < 2:
        return 2
    out = sys.argv[1]
    voice = os.environ.get("SNIPLITE_TTS_VOICE", "zh-CN-XiaoxiaoNeural").strip() or "zh-CN-XiaoxiaoNeural"
    rate = os.environ.get("SNIPLITE_TTS_RATE", "+0%").strip() or "+0%"
    text = sys.stdin.buffer.read().decode("utf-8", "replace").strip()
    text = "".join(ch for ch in text if ch >= " " or ch in "\t\n")
    text = text.strip()
    if not text:
        return 2
    try:
        chunks = split_chunks(text)
        debug("normalized text=%r chunks=%d punct=%s" % (normalize_text(text)[:120], len(chunks), RESTORE_PUNCT))
        tmp = out + ".part"
        with open(tmp, "wb") as f:
            for chunk in chunks:
                last = None
                for attempt in range(3):
                    try:
                        synth_chunk(chunk, voice, rate, f)
                        last = None
                        break
                    except Exception as exc:
                        last = exc
                        debug("attempt %d failed: %r" % (attempt + 1, exc))
                        time.sleep(0.5)
                if last is not None:
                    raise last
        if os.path.exists(out):
            os.remove(out)
        os.replace(tmp, out)
        debug("MP3_READY")
        return 0
    except Exception as exc:
        import traceback
        msg = f"{type(exc).__name__}: {exc}"
        log_failure(msg + "\n" + traceback.format_exc())
        debug(traceback.format_exc())
        print("edge-tts failed: " + msg, file=sys.stderr)
        try:
            if os.path.exists(out + ".part"):
                os.remove(out + ".part")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
