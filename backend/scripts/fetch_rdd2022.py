"""Downloads the India part of RDD2022 without fetching the whole 13 GB archive.

RoadTwin is scoped to the Indian road network, so India is the only country
this script will fetch.

The FigShare release is one outer zip whose members are per-country zips,
stored uncompressed. HTTP range requests let us read just the countries we
want. Usage, from the repository root:

    python -m backend.scripts.fetch_rdd2022
    python -m backend.scripts.fetch_rdd2022 --out-dir /Volumes/Disk/rdd2022

Output lands in <out-dir>/India/{train,test}/... (default data/rdd2022,
gitignored). Interrupted downloads resume. Only
`train` has XML labels; the public `test` split is images only.
"""

from __future__ import annotations

import argparse
import pathlib
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
import zipfile

OUTER_URL = "https://ndownloader.figshare.com/files/38030910"
OUT_DIR = pathlib.Path("data/rdd2022")
PART = 4 << 20
# FigShare's front end answers 403 to a "Mozilla/5.0" User-Agent (seen 2026-11);
# urllib's default is accepted, so send no User-Agent override.
HEADERS: dict[str, str] = {}


def _resolve(url: str) -> tuple[str, int]:
    """Follows the FigShare redirect once and returns (direct url, total size)."""
    req = urllib.request.Request(url, headers={**HEADERS, "Range": "bytes=0-3"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.geturl(), int(r.headers["Content-Range"].split("/")[1])


def _read(url: str, start: int, end: int) -> bytes:
    req = urllib.request.Request(url, headers={**HEADERS, "Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


class _Source:
    """The direct (signed, expiring) URL; refreshed when S3 answers 403."""

    def __init__(self) -> None:
        self.url, self.total = _resolve(OUTER_URL)
        self._lock = threading.Lock()

    def refresh(self, stale: str) -> None:
        with self._lock:
            if self.url == stale:
                self.url, self.total = _resolve(OUTER_URL)

    def read(self, start: int, end: int) -> bytes:
        url = self.url
        try:
            return _read(url, start, end)
        except urllib.error.HTTPError as e:
            if e.code != 403:
                raise
            self.refresh(url)
            return _read(self.url, start, end)


def _members(url: str, total: int) -> dict[str, tuple[int, int, int]]:
    """Maps member name -> (local header offset, compressed size, method)."""
    tail = _read(url, total - 70000, total - 1)
    loc = tail.rfind(b"PK\x06\x06")
    if loc < 0:
        raise RuntimeError("expected a zip64 archive")
    _, _, _, _, _, _, count, _, cd_size, cd_off = struct.unpack("<IQHHIIQQQQ", tail[loc : loc + 56])
    cd = _read(url, cd_off, cd_off + cd_size - 1)
    out, p = {}, 0
    for _ in range(count):
        if cd[p : p + 4] != b"PK\x01\x02":
            raise RuntimeError("corrupt central directory")
        method = struct.unpack("<H", cd[p + 10 : p + 12])[0]
        csz, usz, nl, el, cl = struct.unpack("<IIHHH", cd[p + 20 : p + 28] + cd[p + 28 : p + 34])
        off = struct.unpack("<I", cd[p + 42 : p + 46])[0]
        name = cd[p + 46 : p + 46 + nl].decode()
        ex, q = cd[p + 46 + nl : p + 46 + nl + el], 0
        while q + 4 <= len(ex):
            tag, ln = struct.unpack("<HH", ex[q : q + 4])
            if tag == 1:
                vals = iter(struct.unpack("<" + "Q" * (ln // 8), ex[q + 4 : q + 4 + ln]))
                if usz == 0xFFFFFFFF:
                    next(vals)
                if csz == 0xFFFFFFFF:
                    csz = next(vals)
                if off == 0xFFFFFFFF:
                    off = next(vals)
            q += 4 + ln
        out[name] = (off, csz, method)
        p += 46 + nl + el + cl
    return out


def _download(src: _Source, start: int, size: int, dest: pathlib.Path, workers: int, label: str) -> None:
    """Fetches `size` bytes at `start` in parallel ranges; resumes via a sidecar."""
    n_chunks = -(-size // PART)
    marker = dest.with_suffix(".parts")
    done = {int(x) for x in marker.read_text().split()} if marker.exists() else set()
    if not dest.exists() or dest.stat().st_size != size:
        with open(dest, "wb") as fh:
            fh.truncate(size)
        done = set()
        marker.write_text("")
    lock = threading.Lock()

    def one(i: int) -> None:
        lo = i * PART
        hi = min(lo + PART, size) - 1
        for attempt in range(10):
            try:
                data = src.read(start + lo, start + hi)
                if len(data) != hi - lo + 1:
                    raise OSError("short read")
                break
            except OSError:
                if attempt == 9:
                    raise
                time.sleep(min(30, 2 * (attempt + 1)))
        with lock:
            with open(dest, "r+b") as fh:
                fh.seek(lo)
                fh.write(data)
            with open(marker, "a") as m:
                m.write(f"{i}\n")
            done.add(i)
            print(f"\r{label}: {len(done)}/{n_chunks} chunks", end="", file=sys.stderr, flush=True)

    todo = [i for i in range(n_chunks) if i not in done]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    print(file=sys.stderr)
    marker.unlink()


def fetch_country(
    country: str, src: _Source, members: dict[str, tuple[int, int, int]], out_dir: pathlib.Path = OUT_DIR, workers: int = 32
) -> pathlib.Path:
    name = f"RDD2022/{country}.zip"
    if name not in members:
        raise SystemExit(f"{country!r} not in archive; have: {sorted(m[8:-4] for m in members)}")
    off, size, method = members[name]
    if method != 0:
        raise SystemExit("member is compressed; this script only handles stored members")
    header = src.read(off, off + 29)
    name_len, extra_len = struct.unpack("<HH", header[26:30])
    start = off + 30 + name_len + extra_len

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{country}.zip"
    _download(src, start, size, zip_path, workers, country)

    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            raise SystemExit(f"{zip_path}: corrupt member {bad}; delete it and rerun")
        zf.extractall(out_dir)
    zip_path.unlink()
    return out_dir / country


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # No `default=`: argparse validates a list default against `choices` and rejects it.
    ap.add_argument("countries", nargs="*", choices=["India"])
    ap.add_argument("--out-dir", type=pathlib.Path, default=OUT_DIR)
    ap.add_argument("--workers", type=int, default=32)
    args = ap.parse_args()
    src = _Source()
    members = _members(src.url, src.total)
    for country in args.countries or ["India"]:
        print(fetch_country(country, src, members, args.out_dir, args.workers))


if __name__ == "__main__":
    main()
