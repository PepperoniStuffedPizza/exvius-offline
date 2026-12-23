"""Checks that need no game data. Run: python -m unittest discover -s source/effect_viewer"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from catalog import Catalog, anchor
from packs import unscramble


class FakePacks:
    members = {'fire.bmb': 0, 'spark.bmb': 0, 'loose.bmb': 0}
    tables = {
        'F_EFFECT_MST': [
            {'h5t4yBm2': '1', 'o2ye8th6': 'fire', 'I1B7wNWc': '5', '2HjxCGo6': 'fire.bmb:0:45:0', 'avX1k34K': '80'},
            {'h5t4yBm2': '2', 'o2ye8th6': 'spark', 'I1B7wNWc': '5', '2HjxCGo6': 'spark.bmb', 'avX1k34K': '100'},
            {'h5t4yBm2': '3', 'o2ye8th6': 'unit', 'I1B7wNWc': '1', '2HjxCGo6': 'a.png:a.cgg:a.cgs', 'avX1k34K': '100'}],
        'F_EFFECT_GROUP_MST': [
            {'qIy86WvJ': '10', 'h9UFW3qt': 'both', '5A8SmwyC': '0:1:99999999:1:2:2:0:0,5:2:99999999:1:2:3:10:-20 ,0:3:0:1:2:2:0:0'}],
        'F_UNIT_MST': [], 'F_LIMITBURST_MST': [], 'F_BEAST_SKILL_MST': [],
        'F_ABILITY_MST': [
            {'Ga5V42LZ': '7', 'G4L0YIB2': 'Hi', '5A8SmwyC': '40:10:1:1:0&60:10:2:5:30@0:99999999:1:4:0', 'a9DvZ70c': '80:50:1:1-95:50:1:1', 'a4hXTIm0': '1'},
            {'Ga5V42LZ': '8', 'G4L0YIB2': 'Hi', '5A8SmwyC': '40:10:1:1:0&60:10:2:5:30', 'a9DvZ70c': '', 'a4hXTIm0': '1'},
            {'Ga5V42LZ': '9', 'G4L0YIB2': 'Help', '5A8SmwyC': '0:10:1:1:0', 'a9DvZ70c': '', 'a4hXTIm0': '2'}],
        'F_TEXT_ABILITY_NAME': [{'key': 'MST_ABILITY_NAME_7', 'v': ['Hi']}, {'key': 'MST_ABILITY_NAME_9', 'v': ['Aid']}],
    }

    def table(self, name):
        return self.tables.get(name, [])


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog(FakePacks())
        cls.abilities = [i for i, e in enumerate(cls.catalog.entries) if e['c'] == 'Ability']

    def test_repeated_skills_are_listed_once_and_support_is_marked(self):
        found = [self.catalog.entries[i] for i in self.abilities]
        self.assertEqual([(e['n'], e['a']) for e in found], [('Hi', True), ('Aid', False)])
        self.assertEqual(found[0]['hits'], [80, 95])

    def test_timeline_places_effects_like_the_unit_library(self):
        items, notes = self.catalog.timeline(self.abilities[0])
        self.assertEqual([(i['file'], i['start'], i['front']) for i in items],
                         [('fire', 40, True), ('spark', 45, True), ('fire', 60, False), ('spark', 65, False)])
        self.assertEqual(items[0]['at'], (144, 488))                  # middle of the target
        self.assertEqual(items[1]['at'], (154, 508))                  # its feet, plus the offset
        self.assertEqual((items[2]['at'], items[2]['to'], items[2]['travel']), ((314, 488), (144, 488), 30))
        self.assertEqual((items[0]['rotation'], items[0]['scale']), ([0, 45, 0], 0.8))
        self.assertEqual(len(notes), 1)                               # the unit sprite is reported, not hidden

    def test_support_skills_play_on_the_hero(self):
        self.assertEqual(self.catalog.timeline(self.abilities[1])[0][0]['at'], (314, 488))

    def test_files_no_table_mentions_are_listed(self):
        self.assertIn('loose', [e.get('file') for e in self.catalog.entries])

    def test_anchor(self):
        self.assertEqual([anchor(k, 100, 80) for k in range(1, 7)], [100, 140, 180] * 2)


class UnscrambleTest(unittest.TestCase):
    def test_halves_are_swapped_and_masked(self):
        h = 0
        for c in b'a.bmb':
            h = (31 * h + c) & 0xffffffff
        key = [((h >> (8 * (i % 4))) + i) & 255 for i in range(3)]
        plain = b'BMB\x01\x02\x03'
        packed = bytes(plain[3 + i] ^ key[i] ^ 255 for i in range(3)) + bytes(plain[i] ^ key[i] for i in range(3))
        self.assertEqual(unscramble(packed, 'a.bmb'), plain)


try:
    from player import Packer
except ImportError:
    Packer = None


@unittest.skipIf(Packer is None, 'unicorn is not installed')
class PackerTest(unittest.TestCase):
    def draw(self, first):
        vertices = b''.join(struct.pack('<5f', i, 0, 0, 0, i) for i in range(100))
        indices = struct.pack('<6H', *(first + i for i in (0, 1, 2, 2, 1, 3)))
        return {'program': 1, 'mode': 4, 'count': 6, 'first': 0, 'indexType': 0x1403, 'indexOffset': 0,
                'indices': indices, 'attributes': [(0, vertices, 3, 0x1406, False, 20, 0), (1, vertices, 2, 0x1406, False, 20, 12)],
                'uniforms': {'m': ('m4', bytes(64)), 't': ('1i', 0)}, 'textures': {}, 'state': {}}

    def test_only_used_vertices_are_sent_once(self):
        class GL:
            programs = {1: {'vertex': 'v', 'fragment': 'f', 'attributes': {}}}
        packer = Packer(GL)
        message, blob = packer.frame([], [self.draw(40), self.draw(60)])
        self.assertEqual(message['sizes'], [24, 80, 64, 80])          # shared indices and uniforms
        self.assertEqual(struct.unpack('<6I', blob[:24]), (0, 1, 2, 2, 1, 3))
        self.assertEqual(struct.unpack_from('<f', blob, 24)[0], 40.0)
        self.assertEqual(len(message['things']), 1)
        self.assertEqual(packer.frame([], [self.draw(40)])[1], b'')


if __name__ == '__main__':
    unittest.main()
