"""Reader for Oracle classic export files (made with the `exp` tool, e.g. Falcon's BACKUP_*.dmp).

No Oracle software is needed. The file holds, per schema, a CONNECT line, then for each table its
CREATE TABLE text, an INSERT statement naming the columns, a column description block and the rows:

    INSERT INTO "T" ("A", "B") VALUES (:1, :2)\n
    <ncols:u16> then per column <type:u16><maxlen:u16> (+ <charset:u16><form:u16> for text columns)
    <0:u32>, then rows: per column <len:u16><bytes> (len 0xFFFE = NULL), row ends with <0:u16>,
    table ends with <0xFFFF>.

Only the column types Falcon uses are decoded (text, NUMBER, DATE); other types come back as hex.
Data Pump files (`expdp`) have a different layout and are refused with a clear message.
"""
from __future__ import annotations

import datetime as dt
import mmap
import os
import re
import shutil
import struct
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterator

TEXT_TYPES = {1, 96, 8}       # VARCHAR2, CHAR, LONG
EXTRA_DESC = {1, 96, 112, 8}  # these carry 4 more descriptor bytes (charset id + form)
CHARSETS = {178: "cp1256", 31: "latin-1", 1: "ascii", 871: "utf-8", 873: "utf-8", 46: "cp1252"}


class DumpError(Exception):
    pass


@dataclass
class DumpInfo:
    version: str
    user: str
    mode: str
    charset_id: int
    encoding: str
    created: str
    schemas: list[str]


def open_dump(path: str | Path, work_dir: str | Path | None = None) -> Path:
    """Return the path of the .dmp file. A .zip is extracted next to work_dir (or the zip) first."""
    p = Path(path)
    if p.suffix.lower() != ".zip":
        return p
    with zipfile.ZipFile(p) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".dmp")]
        if not names:
            raise DumpError(f"{p.name} has no .dmp file inside")
        out_dir = Path(work_dir or p.parent)
        out = out_dir / Path(names[0]).name
        info = z.getinfo(names[0])
        # Always unpack again: Falcon reuses the same names every week, so a file left from before may be an old backup.
        out_dir.mkdir(parents=True, exist_ok=True)
        with z.open(info) as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        saved = dt.datetime(*info.date_time).timestamp()
        os.utime(out, (saved, saved))  # keep the backup's own date, shown before go-live
        return out


def dec_number(b: bytes):
    """Oracle NUMBER bytes -> int or float."""
    if not b:
        return None
    e = b[0]
    if e == 0x80:
        return 0
    if e > 0x80:
        exp, digits, sign = e - 193, [x - 1 for x in b[1:]], 1
    else:
        body = b[1:]
        if body and body[-1] == 102:
            body = body[:-1]
        exp, digits, sign = 62 - e, [101 - x for x in body], -1
    v = Decimal(0)
    for i, d in enumerate(digits):
        v += Decimal(d) * (Decimal(100) ** (exp - i))
    v *= sign
    return int(v) if v == v.to_integral_value() else float(v)


def dec_date(b: bytes) -> dt.datetime | None:
    if len(b) < 7:
        return None
    try:
        return dt.datetime((b[0] - 100) * 100 + (b[1] - 100), b[2], b[3], b[4] - 1, b[5] - 1, b[6] - 1)
    except ValueError:
        return None


class Dump:
    """An open exp file. Use as a context manager."""

    _stmt = re.compile(rb'CONNECT ([A-Za-z0-9_$#]+)\n|INSERT INTO "([^"]+)" \(([^\n]*?)\) VALUES \([^\n]*\)\n')

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._f = open(self.path, "rb")
        self.data = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)
        head = self.data[:400]
        if not head[3:9] == b"EXPORT":
            if b"EXPORT" in head or b"expdp" in head.lower() or b"Data Pump" in self.data[:5000]:
                raise DumpError("This backup was made with Data Pump (expdp). It needs a different reader.")
            raise DumpError("This file is not an Oracle export (exp) backup.")
        self.charset_id = struct.unpack_from(">H", head, 1)[0]
        self.encoding = CHARSETS.get(self.charset_id, "cp1256")
        self._index: dict[tuple[str, str], int] | None = None
        self.unreadable: set[tuple[str, str]] = set()  # tables that stop half way (a damaged or half-copied file)

    def close(self) -> None:
        self.data.close()
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def info(self) -> DumpInfo:
        lines = self.data[3:200].split(b"\n")
        version = lines[0].decode("ascii", "replace").replace("EXPORT:", "")
        user = lines[1][1:].decode("ascii", "replace") if len(lines) > 1 else ""
        mode = {b"RENTIRE": "full database", b"RUSERS": "users", b"RTABLES": "tables"}.get(lines[2], lines[2].decode("ascii", "replace"))
        m = re.search(rb"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} +\d+ +\d+:\d+:\d+ \d{4}", self.data[:1000])
        return DumpInfo(version=version, user=user, mode=mode, charset_id=self.charset_id, encoding=self.encoding,
                        created=m.group(0).decode() if m else "", schemas=sorted({s for s, _ in self.index()}))

    def index(self) -> dict[tuple[str, str], int]:
        """(schema, table) -> offset of its INSERT statement. Walks the file once, skipping row data."""
        if self._index is not None:
            return self._index
        idx: dict[tuple[str, str], int] = {}
        cur, pos = "", 0
        while True:
            m = self._stmt.search(self.data, pos)
            if not m:
                break
            if m.group(1):
                cur, pos = m.group(1).decode(), m.end()
                continue
            name = m.group(2).decode(self.encoding, "replace")
            idx.setdefault((cur, name), m.start())
            end = self._skip_rows(m)
            pos = end if end else m.end()
            if not end:
                self.unreadable.add((cur, name))
        self._index = idx
        return idx

    def _header(self, m) -> tuple[list[str], list[int], int] | None:
        cols = [c.strip().strip('"') for c in m.group(3).decode(self.encoding, "replace").split(",")]
        p = m.end()
        (n,) = struct.unpack_from("<H", self.data, p)
        if n != len(cols):
            return None
        p += 2
        types = []
        for _ in range(n):
            t, _len = struct.unpack_from("<HH", self.data, p)
            p += 4 + (4 if t in EXTRA_DESC else 0)
            types.append(t)
        return cols, types, p + 4

    def _rows(self, types: list[int], p: int, decode: bool) -> Iterator[tuple[int, list | None]]:
        d = self.data
        unpack = struct.unpack_from
        enc = self.encoding
        while True:
            if d[p:p + 2] == b"\xff\xff":
                yield p + 2, None
                return
            row = [] if decode else None
            for t in types:
                (n,) = unpack("<H", d, p)
                p += 2
                if n == 0xFFFE:
                    if decode:
                        row.append(None)
                    continue
                if t in (8, 24):  # LONG / LONG RAW: chunks until a zero length
                    buf = b""
                    while n not in (0, 0xFFFE):
                        buf += d[p:p + n]
                        p += n
                        (n,) = unpack("<H", d, p)
                        p += 2
                    raw = buf
                else:
                    raw = d[p:p + n]
                    p += n
                if decode:
                    if t in TEXT_TYPES:
                        row.append(raw.decode(enc, "replace"))
                    elif t == 2:
                        row.append(dec_number(raw))
                    elif t == 12:
                        row.append(dec_date(raw))
                    else:
                        row.append(raw.hex())
            if d[p:p + 2] != b"\x00\x00":
                raise DumpError("row layout not understood")
            p += 2
            yield p, row

    def _skip_rows(self, m) -> int | None:
        h = self._header(m)
        if not h:
            return None
        try:
            for p, _ in self._rows(h[1], h[2], decode=False):
                end = p
            return end
        except (DumpError, struct.error):
            return None  # tables with LOB columns (system tables only); not needed

    def columns(self, schema: str, table: str) -> list[str]:
        off = self.index().get((schema, table))
        if off is None:
            return []
        m = self._stmt.match(self.data, off)
        return self._header(m)[0]

    def rows(self, schema: str, table: str) -> Iterator[dict]:
        """Rows of one table as dicts (column name -> value). Missing table: no rows."""
        off = self.index().get((schema, table))
        if off is None:
            return
        m = self._stmt.match(self.data, off)
        cols, types, p = self._header(m)
        for _, row in self._rows(types, p, decode=True):
            if row is None:
                return
            yield dict(zip(cols, row))

    def count(self, schema: str, table: str) -> int:
        off = self.index().get((schema, table))
        if off is None:
            return 0
        m = self._stmt.match(self.data, off)
        h = self._header(m)
        return sum(1 for _, r in self._rows(h[1], h[2], decode=False)) - 1

    def year_schemas(self) -> dict[int, str]:
        """Falcon keeps one schema per year, named like P2026_250."""
        out = {}
        for s in {s for s, _ in self.index()}:
            mm = re.fullmatch(r"P(\d{4})_\w+", s)
            if mm:
                out[int(mm.group(1))] = s
        return dict(sorted(out.items()))
