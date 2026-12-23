"""Turn one catalogue entry into a stream of frames for the browser.

The stream is a series of records: u32 JSON length, u32 blob length, JSON, blob. The first record
describes the entry, then one record per frame. Shaders and vertex data are sent once and then
referred to by number, because most of an effect's geometry repeats from frame to frame.
"""
from __future__ import annotations

import hashlib
import json
import struct
import threading
from array import array

from engine import Engine

WIDTH, HEIGHT = 960, 1136          # the game's 640-wide stage sits in the middle of this
MARGIN = (WIDTH - 640) // 2
MAX_FRAMES = 1200                  # 20 seconds; only effects that loop for ever reach it


class Player:
    def __init__(self, packs, catalog, library):
        self.packs, self.catalog, self.library = packs, catalog, library
        self.shaders = packs.shader_pack()
        self.engine = None
        self.lock = threading.Lock()
        self.current = 0

    def _engine(self):
        # Freed memory is reused only for blocks of the same size, so start afresh now and then.
        if self.engine is None or self.engine.heap_used() > 0x10000000:
            self.engine = Engine(self.library, self.shaders, self.packs.read, WIDTH, HEIGHT)
        return self.engine

    def play(self, index):
        """Yield the records of one entry. A newer request stops an older one that is still running."""
        self.current += 1
        ticket = self.current
        with self.lock:
            live = []
            try:
                yield from self._play(index, lambda: self.current != ticket, live)
            except Exception as error:                   # one broken effect must not end the viewer
                self.engine = None                       # its memory can no longer be trusted
                live.clear()
                yield record({'error': str(error) or type(error).__name__})
            finally:
                if self.engine is not None:
                    for item in live:
                        self.engine.destroy(item['animation'])

    def _play(self, index, stale, live):
        timeline, notes = self.catalog.timeline(index)
        entry = self.catalog.entries[index]
        engine = self._engine()
        waiting = sorted(timeline, key=lambda item: item['start'])
        yield record({'width': WIDTH, 'height': HEIGHT, 'margin': MARGIN, 'hits': entry['hits'], 'notes': notes,
                      'files': sorted({item['file'] + '.bmb' for item in timeline}),
                      'ally': entry['ally'], 'stage': 'clauses' in entry})
        packer, missing = Packer(engine.gl), set()
        frame = 0
        while (waiting or live) and frame < MAX_FRAMES and not stale():
            while waiting and waiting[0]['start'] <= frame:
                item = dict(waiting.pop(0))
                item['animation'] = engine.create(item['file'])
                missing.update(engine.missing)
                live.append(item)
            for item in live:
                self._place(engine, item, frame)
                engine.update(item['animation'])
            layers = []
            for front in (False, True):
                shown = [item['animation'] for item in live if item['front'] == front]
                layers.append(engine.draw(shown) if shown else [])
            message, blob = packer.frame(*layers)
            if missing:
                message['missing'] = sorted(missing)
                missing.clear()
            yield record(message, blob)
            for item in [item for item in live if engine.expired(item['animation'])]:
                live.remove(item)
                engine.destroy(item['animation'])
            frame += 1
        if not stale():
            yield record({'end': True, 'cut': bool(waiting or live)})

    @staticmethod
    def _place(engine, item, frame):
        x, y = item['at']
        if item['to'] and item['travel'] > 0:
            part = min(1.0, (frame - item['start']) / item['travel'])
            x, y = x + (item['to'][0] - x) * part, y + (item['to'][1] - y) * part
        # The tables count y downwards from the top of the screen, OpenGL upwards.
        engine.place(item['animation'], x + MARGIN, HEIGHT - y, item['scale'], item['rotation'])



class Packer:
    """Shorten draws: only the vertices they use, and nothing twice."""

    INDEX = {0x1401: 'B', 0x1403: 'H', 0x1405: 'I'}

    def __init__(self, gl):
        self.gl, self.blobs, self.things, self.programs = gl, {}, {}, set()

    def frame(self, back, front):
        self.message, self.new = {'shaders': {}, 'things': [], 'sizes': []}, []
        self.message['back'] = [self._draw(draw) for draw in back]
        self.message['front'] = [self._draw(draw) for draw in front]
        return self.message, b''.join(self.new)

    def _blob(self, data):
        key = hashlib.blake2b(data, digest_size=16).digest()
        if key not in self.blobs:
            self.blobs[key] = len(self.blobs)
            self.message['sizes'].append(len(data))
            self.new.append(data)
        return self.blobs[key]

    def _thing(self, value):
        """Settings that hardly change from draw to draw."""
        key = json.dumps(value)
        if key not in self.things:
            self.things[key] = len(self.things)
            self.message['things'].append(value)
        return self.things[key]

    def _draw(self, draw):
        number, count = draw['program'], draw['count']
        if number not in self.programs:
            self.programs.add(number)
            program = self.gl.programs[number]
            self.message['shaders'][number] = [program['vertex'], program['fragment'], program['attributes']]
        indices = None
        if draw['indexType']:
            index = array(self.INDEX[draw['indexType']])
            index.frombytes(draw['indices'][draw['indexOffset']:draw['indexOffset'] + count * index.itemsize])
            first, last = min(index), max(index)
            indices = self._blob(array('I', [i - first for i in index]).tobytes())
        else:
            first, last = draw['first'], draw['first'] + count - 1
        slices, layout = [], []
        for place, data, size, kind, normalized, stride, offset in draw['attributes']:
            stride = stride or size * SIZES[kind]
            # Attributes of one interleaved buffer share a slice.
            start = first * stride + offset // stride * stride
            offset %= stride
            piece = self._blob(data[start:start + (last - first + 1) * stride])
            if piece not in slices:
                slices.append(piece)
            layout.append([place, slices.index(piece), size, kind, normalized, stride, offset])
        uniforms = draw['uniforms']
        return [self._thing([number, draw['mode'], draw['state'], draw['textures'], layout,
                             [[name, kind] for name, (kind, _) in uniforms.items()]]),
                count, indices, slices,
                [self._blob(value) if isinstance(value, bytes) else value for _, value in uniforms.values()]]


SIZES = {0x1400: 1, 0x1401: 1, 0x1402: 2, 0x1403: 2, 0x1404: 4, 0x1405: 4, 0x1406: 4}


def record(message, blob=b''):
    text = json.dumps(message, separators=(',', ':')).encode()
    return struct.pack('<II', len(text), len(blob)) + text + blob
