"""
XP3 archive reader for the KiriKiri / 吉里吉里 visual novel engine.

An XP3 file is a container holding the game's assets. Layout:

    [ 11-byte magic ][ ...file data... ][ index ]
      offset 11: uint64 -> absolute offset of the index

The index is a flat sequence of chunks. Each chunk is:

    [ 4-byte id ][ uint64 size ][ size bytes of body ]

Top-level chunks with id ``File`` describe one stored file. Their body holds
sub-chunks, of which two matter here:

    info  file metadata; the UTF-16LE name lives at offset 22,
          with its length (in code units) as a uint16 at offset 20
    segm  one or more 28-byte segment records (flags, offset,
          original size, compressed size) locating the bytes

A file's contents are the concatenation of its segments. A segment is
zlib-compressed when the low 3 bits of its flags are non-zero.
"""

import struct
import zlib

XP3_MAGIC = b"XP3\r\n \n\x1a\x8bg\x01"
_SEGMENT_SIZE = 28


class Xp3Error(Exception):
    """Raised when a file is not a usable XP3 archive."""


class Xp3Entry:
    """One file stored inside an XP3 archive."""

    __slots__ = ("name", "segments")

    def __init__(self, name, segments):
        self.name = name
        self.segments = segments

    @property
    def size(self):
        return sum(seg[2] for seg in self.segments)

    def __repr__(self):
        return f"<Xp3Entry {self.name!r} {self.size} bytes>"


class Xp3Archive:
    """Reads an XP3 archive fully into memory and exposes its entries."""

    def __init__(self, path):
        self.path = str(path)
        with open(self.path, "rb") as handle:
            self._data = handle.read()
        if not self._data.startswith(XP3_MAGIC):
            raise Xp3Error(f"not an XP3 archive: {self.path}")
        self.entries = self._read_index()

    def _read_index(self):
        data = self._data
        cursor = struct.unpack_from("<Q", data, len(XP3_MAGIC))[0]
        if not 0 < cursor < len(data):
            raise Xp3Error(f"index offset {cursor} outside file: {self.path}")

        flags = data[cursor]
        cursor += 1

        # 0x80 marks an indirection: the real index offset follows.
        if flags == 0x80:
            cursor = struct.unpack_from("<Q", data, cursor)[0]
            flags = data[cursor]
            cursor += 1

        if flags & 0x07:
            compressed, _original = struct.unpack_from("<QQ", data, cursor)
            cursor += 16
            index = zlib.decompress(data[cursor:cursor + compressed])
        else:
            size = struct.unpack_from("<Q", data, cursor)[0]
            cursor += 8
            index = data[cursor:cursor + size]

        return list(self._parse_index(index))

    @staticmethod
    def _parse_index(index):
        pos = 0
        limit = len(index)
        while pos + 12 <= limit:
            chunk_id = index[pos:pos + 4]
            chunk_size = struct.unpack_from("<Q", index, pos + 4)[0]
            body = index[pos + 12:pos + 12 + chunk_size]
            pos += 12 + chunk_size
            if chunk_id != b"File":
                continue
            entry = Xp3Archive._parse_file_chunk(body)
            if entry is not None:
                yield entry

    @staticmethod
    def _parse_file_chunk(body):
        name = None
        segments = []
        pos = 0
        limit = len(body)
        while pos + 12 <= limit:
            sub_id = body[pos:pos + 4]
            sub_size = struct.unpack_from("<Q", body, pos + 4)[0]
            sub = body[pos + 12:pos + 12 + sub_size]
            pos += 12 + sub_size

            if sub_id == b"info" and len(sub) >= 22:
                name_len = struct.unpack_from("<H", sub, 20)[0]
                raw = sub[22:22 + name_len * 2]
                name = raw.decode("utf-16-le", "replace").replace("\\", "/")
            elif sub_id == b"segm":
                for off in range(0, len(sub) - _SEGMENT_SIZE + 1, _SEGMENT_SIZE):
                    segments.append(struct.unpack_from("<IQQQ", sub, off))

        if name is None or not segments:
            return None
        return Xp3Entry(name, segments)

    def read(self, entry):
        """Return the decompressed bytes of ``entry``."""
        parts = []
        for flags, offset, _original_size, stored_size in entry.segments:
            raw = self._data[offset:offset + stored_size]
            parts.append(zlib.decompress(raw) if flags & 0x07 else raw)
        return b"".join(parts)

    def iter_matching(self, suffix):
        """Yield entries whose name ends with ``suffix`` (case-insensitive)."""
        want = suffix.lower()
        for entry in self.entries:
            if entry.name.lower().endswith(want):
                yield entry

    def find(self, name):
        """Return the entry whose path ends with ``name``, or None."""
        want = name.lower().lstrip("/")
        for entry in self.entries:
            if entry.name.lower() == want or entry.name.lower().endswith("/" + want):
                return entry
        return None

    def __len__(self):
        return len(self.entries)
