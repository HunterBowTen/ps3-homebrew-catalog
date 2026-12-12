"""PKG header, PARAM.SFO and GitHub API helpers.

Copied from pkg-manager-ps3/tools/homebrew-catalog.py so this repo builds on its own.
Keep the two in step when either changes.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
USER_AGENT = "ps3-homebrew-catalog"
CATEGORIES = ("Utilities", "Media", "Emulators", "Games", "Other")


class RateLimited(Exception):
    pass


def http_get(url, headers=None, max_bytes=None, retries=3):
    hdrs = {"User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    for attempt in range(retries):
        request = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read(max_bytes) if max_bytes else response.read()
                return response.status, response.headers, body
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) and url.startswith(API):
                remaining = e.headers.get("X-RateLimit-Remaining")
                reset = e.headers.get("X-RateLimit-Reset")
                retry_after = e.headers.get("Retry-After")
                if remaining == "0" or retry_after:
                    wait = int(retry_after) if retry_after else max(0, int(reset or 0) - int(time.time())) + 1
                    raise RateLimited(f"GitHub rate limit reached; it resets in {wait} s. "
                                      "Set GITHUB_TOKEN (or GH_TOKEN) for 5000 requests an hour.")
            if e.code >= 500 and attempt + 1 < retries:
                time.sleep(2 * (attempt + 1))
                continue
            return e.code, e.headers, e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt + 1 < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise


def github(path):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    status, _, body = http_get(API + path, headers)
    if status != 200:
        return None
    return json.loads(body)


class RangeReader:

    CHUNK = 256 * 1024

    def __init__(self, url, size):
        self.url, self.size, self.chunks, self.requests = url, size, {}, 0

    def _fetch(self, offset, length):
        self.requests += 1
        end = min(self.size, offset + length) - 1
        status, headers, body = http_get(self.url, {"Range": f"bytes={offset}-{end}"}, max_bytes=end - offset + 1)
        if status != 206 or len(body) != end - offset + 1:
            raise IOError(f"range {offset}-{end}: HTTP {status}, {len(body)} bytes")
        return body

    def read(self, offset, length):
        if length <= 0:
            return b""
        first, last = offset // self.CHUNK, (offset + length - 1) // self.CHUNK
        missing = [i for i in range(first, last + 1) if i not in self.chunks]
        if missing:
            lo, hi = missing[0] * self.CHUNK, min(self.size, (missing[-1] + 1) * self.CHUNK)
            body = self._fetch(lo, hi - lo)
            for i in range(missing[0], missing[-1] + 1):
                self.chunks[i] = body[(i - missing[0]) * self.CHUNK:(i - missing[0] + 1) * self.CHUNK]
        data = b"".join(self.chunks[i] for i in range(first, last + 1))
        start = offset - first * self.CHUNK
        return data[start:start + length]


def _aes_tables():
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        rot = lambda v, s: ((v << s) | (v >> (8 - s))) & 0xFF
        sbox[p] = q ^ rot(q, 1) ^ rot(q, 2) ^ rot(q, 3) ^ rot(q, 4) ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


SBOX = _aes_tables()
XT = [((b << 1) ^ (0x1B if b & 0x80 else 0)) & 0xFF for b in range(256)]


def aes128_expand(key):
    words = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(words[i - 1])
        if i % 4 == 0:
            t = [SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = XT[rcon]
        words.append([a ^ b for a, b in zip(words[i - 4], t)])
    return [sum(words[r * 4:r * 4 + 4], []) for r in range(11)]


def aes128_encrypt(round_keys, block):
    s = [a ^ b for a, b in zip(block, round_keys[0])]
    for rnd in range(1, 11):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]
        if rnd != 10:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                x = a0 ^ a1 ^ a2 ^ a3
                out += [a0 ^ x ^ XT[a0 ^ a1], a1 ^ x ^ XT[a1 ^ a2], a2 ^ x ^ XT[a2 ^ a3], a3 ^ x ^ XT[a3 ^ a0]]
            s = out
        s = [a ^ b for a, b in zip(s, round_keys[rnd])]
    return bytes(s)


KEY_SHA256 = {
    "pkg_key_ps3": "9f59799419060804ae46982ba023f56c897206b951daeb507b8dcb384e597b5f",
    "pkg_key_psp": "3071f966c90bf91e16a81e14b4dc7ac24267dcd95d9311fc0be97acd910d1e5f",
}


def load_package_keys():
    path = os.environ.get("PKGM_KEYS_FILE") or os.path.expanduser("~/.config/pkg-manager/keys.txt")
    keys = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" not in line:
                    continue
                name, value = (part.strip() for part in line.split("=", 1))
                if name not in KEY_SHA256:
                    continue
                try:
                    raw = bytes.fromhex(value)
                except ValueError:
                    raw = b""
                if hashlib.sha256(raw).hexdigest() == KEY_SHA256[name]:
                    keys[name] = aes128_expand(raw)
                else:
                    print(f"keys: {name} does not match its checksum; ignored", file=sys.stderr)
    except OSError:
        pass
    return keys.get("pkg_key_ps3"), keys.get("pkg_key_psp")


PS3_KEY, PSP_KEY = load_package_keys()


class Package:
    def __init__(self, reader):
        self.reader = reader
        h = reader.read(0, 0x80)
        if h[:4] != b"\x7FPKG":
            raise ValueError("not a PS3 package")
        self.debug = (h[4] & 0x80) == 0
        self.platform = struct.unpack(">H", h[6:8])[0]
        meta_offset, meta_count, meta_size, count = struct.unpack(">IIII", h[8:0x18])
        self.data_offset, self.data_size = struct.unpack(">QQ", h[0x20:0x30])
        self.content_id = h[0x30:0x60].split(b"\0")[0].decode("ascii", "replace")
        self.digest, self.iv = h[0x60:0x70], h[0x70:0x80]
        self.content_type = 0
        if 0 < meta_size <= 0x10000:
            meta, at = reader.read(meta_offset, meta_size), 0
            for _ in range(meta_count):
                if at + 8 > len(meta):
                    break
                mid, size = struct.unpack(">II", meta[at:at + 8])
                if mid == 2 and size >= 4:
                    self.content_type = struct.unpack(">I", meta[at + 8:at + 12])[0]
                at += 8 + size
        if count > 100000:
            raise ValueError("implausible file count")
        self.entries = {}
        if not self.debug and (PS3_KEY is None or PSP_KEY is None):
            return
        table = self.crypt(self.platform == 2, 0, reader.read(self.data_offset, count * 32)) if count else b""
        for i in range(count):
            name_offset, name_size, offset, size, flags = struct.unpack(">IIQQI", table[i * 32:i * 32 + 28])
            if not 0 < name_size <= 1024:
                raise ValueError("damaged file table")
            psp = bool(flags & 0x10000000)
            name = self.crypt(psp, name_offset, reader.read(self.data_offset + name_offset, name_size))
            name = name.split(b"\0")[0].decode("utf-8", "replace")
            if (flags & 0xFF) not in (0x04, 0x12):
                self.entries[name] = (offset, size, psp)

    def crypt(self, psp_key, offset, data):
        out = bytearray(data)
        block, skip, done = offset // 16, offset % 16, 0
        high, low = struct.unpack(">QQ", self.iv)
        while done < len(out):
            if self.debug:
                seed = self.digest[:8] * 2 + self.digest[8:16] * 2 + bytes(24) + struct.pack(">Q", block)
                stream = hashlib.sha1(seed).digest()[:16]
            else:
                lo = (low + block) & 0xFFFFFFFFFFFFFFFF
                counter = struct.pack(">QQ", (high + (1 if lo < low else 0)) & 0xFFFFFFFFFFFFFFFF, lo)
                stream = aes128_encrypt(PSP_KEY if psp_key else PS3_KEY, counter)
            n = min(16 - skip, len(out) - done)
            for i in range(n):
                out[done + i] ^= stream[skip + i]
            done += n
            skip = 0
            block += 1
        return bytes(out)

    def read_entry(self, name, max_bytes=4 << 20):
        if name not in self.entries:
            return None
        offset, size, psp = self.entries[name]
        if size > max_bytes:
            return None
        return self.crypt(psp, offset, self.reader.read(self.data_offset + offset, size)) if size else b""


def sfo_values(data):
    if not data or data[:4] != b"\0PSF":
        return {}
    keys, values, count = struct.unpack("<III", data[8:20])
    out = {}
    for i in range(min(count, 1024)):
        key_off, fmt, length, _, value_off = struct.unpack("<HHIII", data[20 + i * 16:36 + i * 16])
        key = data[keys + key_off:data.index(b"\0", keys + key_off)].decode("ascii", "replace")
        raw = data[values + value_off:values + value_off + length]
        out[key] = raw.split(b"\0")[0].decode("utf-8", "replace").strip() if fmt in (0x0204, 0x0004) \
            else struct.unpack("<I", raw[:4])[0] if len(raw) >= 4 else None
    return out


