"""Read battle effects straight from the downloaded data packs, without unpacking them.

A folder may hold the original pack .zip files (data/latest.json lists them), already
extracted packs, or both. Nothing in it is ever changed.
"""
from __future__ import annotations

import io
import json
import re
import struct
import threading
import zipfile
from pathlib import Path

CPK_FOLDERS = re.compile(r'(?:^|/)(common_lang|en)/sd/(battleEffect|effectResource|mapEffect|uieffect|gacha)/'
                         r'Ver(\d+)_([^/]+\.cpk)$')
TABLES = re.compile(r'(?:^|/)(mst_decoded|text_decoded)/([A-Z_0-9]+)\.ndjson$')
CLIENT_ASSETS = re.compile(r'(?:^|/)game-assets\.apk$')
SHADERS = 'assets/bishamon/bmshaderpack.bin'


class PackError(RuntimeError):
    pass


class Source:
    """One file, either on disk or inside a zip."""

    def __init__(self, archive, name):
        self.archive, self.name = archive, name

    def read(self):
        if self.archive is None:
            return Path(self.name).read_bytes()
        with zipfile.ZipFile(self.archive) as z:
            return z.read(self.name)


class Packs:
    def __init__(self, folder):
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise PackError('There is no folder at %s' % self.folder)
        self.cpks, self.tables, self.client = {}, {}, []
        self.lock = threading.Lock()
        self._cache = {}
        self.problems = []
        self._scan()
        if not any(key[1] == 'battleEffect' for key in self.cpks):
            raise PackError('No battle effects were found in %s. Point the viewer at the folder that holds the '
                            'exvius-data-*.zip and exvius-content-*.zip packs.' % self.folder)
        self.members = {}
        self._index()

    # --- finding files -------------------------------------------------------------------------
    def _scan(self):
        order = {}
        manifest = Path(__file__).resolve().parents[2] / 'data/latest.json'
        if manifest.is_file():
            for i, pack in enumerate(json.loads(manifest.read_text(encoding='utf-8'))['packs']):
                order[pack['url'].rsplit('/', 1)[-1].lower()] = i
                order[pack['id'].lower() + '.zip'] = i
        archives = sorted((p for p in self.folder.rglob('*') if p.suffix.lower() == '.zip' and p.is_file()),
                          key=lambda p: (order.get(p.name.lower(), -1), p.name.lower()))
        for path in archives:
            try:
                with zipfile.ZipFile(path) as z:
                    names = z.namelist()
            except (OSError, zipfile.BadZipFile) as error:
                self.problems.append('%s could not be read: %s' % (path.name, error))
                continue
            for name in names:
                self._add(name, Source(path, name))
        for path in self.folder.rglob('*'):
            if path.suffix.lower() in ('.cpk', '.ndjson', '.apk') and path.is_file():
                self._add(path.as_posix(), Source(None, str(path)))

    def _add(self, name, source):
        match = CPK_FOLDERS.search(name)
        if match:
            language, folder, version, stem = match.groups()
            key, version = (language, folder, stem), int(version)
            # Later packs replace earlier ones; a newer version always wins.
            if key not in self.cpks or version >= self.cpks[key][0]:
                self.cpks[key] = (version, source)
            return
        match = TABLES.search(name)
        if match:
            self.tables[match[2]] = source
        elif CLIENT_ASSETS.search(name):
            self.client.append(source)

    def _index(self):
        # effectResource holds textures and models; the other folders hold .bmb files and a few textures.
        rank = {'battleEffect': 0, 'effectResource': 1, 'mapEffect': 2, 'gacha': 3, 'uieffect': 4}
        for key in sorted(self.cpks, key=lambda k: (rank[k[1]], 'tutorial' in k[2], k[0] != 'common_lang', k[2])):
            try:
                raw = self.cpks[key][1].read()
                rows, start = cpk_rows(raw)
            except (OSError, ValueError, KeyError, IndexError, struct.error, zipfile.BadZipFile) as error:
                self.problems.append('%s could not be read: %s' % (key[2], error))
                continue
            for row in rows:
                name = row['FileName'].lower()
                if name.endswith(('.bmb', '.m3r', '.png')):
                    self.members.setdefault(name, (key, start, row))

    # --- reading -------------------------------------------------------------------------------
    def read(self, name):
        """Decoded bytes of 'x.bmb', 'x.m3r' or 'x.png', or None."""
        entry = self.members.get(name.lower())
        if entry is None:
            return None
        key, start, row = entry
        with self.lock:
            raw = self._cache.get(key)
            if raw is None:
                raw = self._cache[key] = self.cpks[key][1].read()
        position = start + row['FileOffset']
        return cpk_member(raw[position:position + row['FileSize']], row)

    def table(self, name):
        source = self.tables.get(name)
        if source is None:
            return []
        return [json.loads(line) for line in source.read().decode('utf-8').splitlines() if line.strip()]

    def shader_pack(self):
        for source in reversed(self.client):
            with zipfile.ZipFile(io.BytesIO(source.read())) as z:
                if SHADERS in z.namelist():
                    return z.read(SHADERS)
        raise PackError('bmshaderpack.bin was not found. The viewer needs the client-assets pack '
                        '(or the newest exvius-content pack), which holds game-assets.apk.')


# --- CRI CPK ---------------------------------------------------------------------------------------
def utf_table(data):
    if data[:4] != b'@UTF':
        out, key = bytearray(data), 0x655f
        for i in range(len(out)):
            out[i] ^= key & 0xff
            key = key * 0x4115 & 0xffffffff
        data = bytes(out)
        if data[:4] != b'@UTF':
            raise ValueError('Not a CRI table.')
    rows_at, strings_at, blob_at, _, columns, row_size, count = struct.unpack_from('>IIIIHHI', data, 8)
    rows_at, strings_at, blob_at = rows_at + 8, strings_at + 8, blob_at + 8
    formats = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i', 6: 'Q', 7: 'q', 8: 'f', 9: 'd', 10: 'I', 11: 'II'}

    def text(offset):
        begin = strings_at + offset
        return data[begin:data.index(b'\0', begin)].decode('utf-8', 'replace')

    def value(kind, at):
        found = struct.unpack_from('>' + formats[kind], data, at)
        if kind == 10:
            return text(found[0])
        if kind == 11:
            return data[blob_at + found[0]:blob_at + found[0] + found[1]]
        return found[0]

    position, fields = 32, []
    for _ in range(columns):
        flags = data[position]
        position += 1
        if flags == 0:
            flags = data[position + 3]
            position += 4
        name = text(struct.unpack_from('>I', data, position)[0])
        position += 4
        kind, storage = flags & 15, flags & 0xf0
        constant = None
        if storage == 0x30:
            constant = value(kind, position)
            position += struct.calcsize('>' + formats[kind])
        fields.append((name, kind, storage, constant))
    result = []
    for i in range(count):
        at, row = rows_at + i * row_size, {}
        for name, kind, storage, constant in fields:
            if storage == 0x50:
                row[name] = value(kind, at)
                at += struct.calcsize('>' + formats[kind])
            else:
                row[name] = constant
        result.append(row)
    return result


def cpk_rows(raw):
    if raw[:4] != b'CPK ':
        raise ValueError('Not a CPK archive.')

    def table(offset):
        size = struct.unpack_from('<Q', raw, offset + 8)[0]
        return utf_table(raw[offset + 16:offset + 16 + size])

    header = table(0)[0]
    toc = header['TocOffset']
    return table(toc), min(toc, header.get('ContentOffset') or toc)


def cpk_member(raw, row):
    name, attribute = row['FileName'], row.get('UserString') or ''
    if attribute.startswith('CRI_CFATTR:') and attribute.endswith('-1'):
        raw = unscramble(raw, name)
    if raw[:8] == b'CRILAYLA':
        raw = crilayla(raw)
    if len(raw) != row['ExtractSize']:
        raise ValueError('Unexpected size for ' + name)
    return raw


def unscramble(raw, name):
    """The client's per-file transform (see source/exvius/decode_gl9_member.py)."""
    h = 0
    for c in name.encode('utf-8'):
        h = (31 * h + c) & 0xffffffff
    out, half = bytearray(raw), len(raw) // 2
    offset = half + len(raw) % 2
    for i in range(half):
        key = ((h >> (8 * (i % 4))) + i + i // 255) & 255
        out[i] = raw[i + offset] ^ key
        out[i + offset] = raw[i] ^ key ^ 255
    return bytes(out)


def crilayla(raw):
    size, packed = struct.unpack_from('<II', raw, 8)
    prefix = raw[16 + packed:16 + packed + 0x100]
    source = raw[16:16 + packed]
    out = bytearray(size)
    write, read, pool, left = size - 1, packed - 1, 0, 0

    def bits(count):
        nonlocal read, pool, left
        while left < count:
            pool = (pool << 8) | source[read]
            read -= 1
            left += 8
        left -= count
        result = pool >> left & ((1 << count) - 1)
        pool &= (1 << left) - 1
        return result

    while write >= 0:
        if bits(1):
            position = write + bits(13) + 3
            length = 3
            for width in (2, 3, 5):
                step = bits(width)
                length += step
                if step != (1 << width) - 1:
                    break
            else:
                while True:
                    step = bits(8)
                    length += step
                    if step != 255:
                        break
            for _ in range(min(length, write + 1)):
                out[write] = out[position]
                write -= 1
                position -= 1
        else:
            out[write] = bits(8)
            write -= 1
    return prefix + bytes(out)
