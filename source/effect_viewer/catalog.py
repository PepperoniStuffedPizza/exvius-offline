"""What can be played: every skill in the master tables, tied to the effects it triggers.

A skill holds clauses "frame:group:layer:target:travel", a group in F_EFFECT_GROUP_MST holds
"delay:effect:reversed effect:unused:x anchor:y anchor:x:y", and F_EFFECT_MST names the .bmb file.
The column names are the client's own scrambled ones.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

EFFECTS, HITS, NAME, TARGET = '5A8SmwyC', 'a9DvZ70c', 'G4L0YIB2', 'a4hXTIm0'
NOTHING = 99999999                 # the placeholder effect
BISHAMON, UNIT_SPRITE = 5, 1       # F_EFFECT_MST types

# The preview stage of the game's own unit library (LibraryUnitDetailScene): 640 wide, y down.
FIELD = (0, 100, 640, 540)
ENEMY_AREA = (0, 100, 274, 540)
ENEMY = (104, 448, 80, 80)
HERO = (274, 448, 80, 80)

SERVER = Path(__file__).resolve().parents[1] / 'server'


def number(text, default=0):
    match = re.match(r'\s*(-?\d+)', text or '')
    return int(match[1]) if match else default


def centre(rect):
    return rect[0] + rect[2] / 2, rect[1] + rect[3] / 2


def anchor(kind, start, size):
    """1/4 = start, 2/5 = middle, 3/6 = end. 1-3 also jitter by 8 in battle, which the library skips."""
    return start + size * ((kind - 1) % 3) / 2 if 1 <= kind <= 6 else 0


class Catalog:
    def __init__(self, packs):
        self.packs = packs
        self.effects = {}
        for row in packs.table('F_EFFECT_MST'):
            file, *rotation = row['2HjxCGo6'].split(':')
            name = file.strip()
            self.effects[number(row['h5t4yBm2'])] = {
                'name': row['o2ye8th6'], 'kind': number(row['I1B7wNWc']),
                'file': name[:-4] if name.lower().endswith('.bmb') else name,
                'rotation': [float(number(r)) for r in (rotation + ['0', '0', '0'])[:3]],
                'scale': number(row['avX1k34K'], 100) / 100}
        self.groups, self.group_names = {}, {}
        for row in packs.table('F_EFFECT_GROUP_MST'):
            group = number(row['qIy86WvJ'])
            clauses = [clause.split(':') for clause in row[EFFECTS].split(',') if clause.count(':') >= 7]
            self.groups[group] = [(number(c[0]), number(c[1]), number(c[4]), number(c[5]), number(c[6]),
                                   number(c[7])) for c in clauses]
            self.group_names[group] = row['h9UFW3qt']
        self.entries = []
        self._playable = {}
        self._seen = {}
        self._skills()
        self._raw()

    # --- names ---------------------------------------------------------------------------------
    def _text(self, table, prefix):
        out = {}
        for row in self.packs.table('F_TEXT_' + table):
            if row.get('v') and row['v'][0].strip():
                out[row['key'][len(prefix):]] = row['v'][0].strip()
        return out

    # --- building ------------------------------------------------------------------------------
    def _group_plays(self, group):
        if group not in self._playable:
            self._playable[group] = any(
                e['kind'] == BISHAMON and e['file'].lower() + '.bmb' in self.packs.members
                for e in (self.effects.get(c[1]) for c in self.groups.get(group, ())) if e)
        return self._playable[group]

    def _add(self, category, name, ident, frames, hits='', target='1', owner='', hint=''):
        clauses = []
        # "@" separates the parts of a skill with several effects; together they are what one sees.
        for clause in re.split('[&@]', frames or ''):
            f = clause.split(':')
            if len(f) < 3 or number(f[1]) == NOTHING or not self._group_plays(number(f[1])):
                continue
            item = (number(f[0]), number(f[1]), number(f[2], 1), number(f[3], 1) if len(f) > 3 else 1,
                    number(f[4]) if len(f) > 4 else 0)
            if item not in clauses:
                clauses.append(item)
        if not clauses:
            return
        targets = [number(t) for t in re.split('[@,]', target or '1')]
        entry = {'c': category, 'n': name or hint or ident, 'i': ident, 'a': 1 in targets, 'o': owner,
                 'j': hint if hint != name else '', 'clauses': clauses, 'ally': 1 not in targets,
                 'hits': [number(h.split(':')[0]) for part in (hits or '').split('@') for h in part.split('-') if h]}
        # The tables repeat the same skill for every rank, rarity and event: show it once.
        key = (category, entry['n'], entry['a'], tuple(clauses))
        same = self._seen.get(key)
        if same is not None:
            if owner and owner not in same['o'].split(', ') and len(same['o']) < 120:
                same['o'] = (same['o'] + ', ' + owner).strip(', ')
            return
        self._seen[key] = entry
        self.entries.append(entry)

    def _skills(self):
        table = self.packs.table
        units = table('F_UNIT_MST')
        english = self._text('UNITS_NAME', 'MST_UNIT_NAME_')
        unit_name = {u['3HriTp6B']: english.get(u['3HriTp6B']) or u[NAME] for u in units}
        owner = {}
        for row in table('F_UNIT_SERIES_LV_ACQUIRE_MST'):
            name = unit_name.get(row['woghJa61'])
            for ident in (row['1Zsh27mS'], row['i6kc1jN0']):
                if name and ident:
                    names = owner.setdefault(ident, [])
                    if name not in names:
                        names.append(name)
        owners = {k: ', '.join(v[:4]) + (' …' if len(v) > 4 else '') for k, v in owner.items()}

        names = self._text('LIMIT_BURST_NAME', 'MST_LIMITBURST_NAME_')
        burst_owner = {u['PR2HIc71']: unit_name[u['3HriTp6B']] for u in units}
        for r in table('F_LIMITBURST_MST'):
            self._add('Limit Burst', names.get(r['PR2HIc71']), r['PR2HIc71'], r[EFFECTS], r[HITS], r[TARGET],
                      burst_owner.get(r['PR2HIc71'], ''), r[NAME])
        names = self._text('ABILITY_NAME', 'MST_ABILITY_NAME_')
        for r in table('F_ABILITY_MST'):
            self._add('Ability', names.get(r['Ga5V42LZ']), r['Ga5V42LZ'], r[EFFECTS], r[HITS], r[TARGET],
                      owners.get(r['Ga5V42LZ'], ''), r[NAME])
        names = self._text('MAGIC_NAME', 'MST_MAGIC_NAME_')
        for r in table('F_MAGIC_MST'):
            self._add('Magic', names.get(r['QV1HE7Wq']), r['QV1HE7Wq'], r[EFFECTS], r[HITS], r[TARGET],
                      owners.get(r['QV1HE7Wq'], ''), r[NAME])
        names = self._text('BEAST_SKILL_NAME', 'MST_BEASTSKILL_NAME_')
        beasts = self._text('BEAST_NAME', 'MST_BEAST_NAME_')
        for r in table('F_BEAST_SKILL_MST'):
            ident = r['76LymtEu']
            name = '%s (rank %s)' % (names.get(ident, r[NAME]), ident[-1])
            self._add('Esper', name, ident, r[EFFECTS], r[HITS], r[TARGET],
                      beasts.get(str(int(ident) // 100 % 100), ''))
        for u in units:
            self._add('Normal attack', unit_name[u['3HriTp6B']], u['3HriTp6B'], u[EFFECTS], u[HITS], '1')
        self._monsters()

    def _monsters(self):
        try:
            names = json.loads((SERVER / 'battle_names.json').read_text(encoding='utf-8'))
        except OSError:
            names = {}
        english = {**names.get('skill', {}), **self._text('MONSTER_SKILL_NAME', 'MST_MONSTER_SKILL_NAME_')}
        for table, category, ident, translated in (
                ('F_MONSTER_SKILL_MST', 'Monster skill', '6E5u1xrs', english),
                ('F_MONSTER_PARTS_MST', 'Monster attack', 'xqartN26', names.get('monster', {}))):
            for r in tsv(SERVER / 'content/battle' / (table + '.tsv')):
                self._add(category, translated.get(r[ident]), r[ident], r.get(EFFECTS), r.get(HITS),
                          r.get(TARGET, '1'), '', r.get(NAME, ''))

    def _raw(self):
        """Everything the skills above never use, plus every single effect by its internal name."""
        used = {c[1] for e in self.entries for c in e['clauses']}
        for group, name in self.group_names.items():
            if group not in used:
                self._add('Unused effect group', name, str(group), '0:%d:1:1:0' % group)
        listed = set()
        for ident, effect in self.effects.items():
            file = effect['file'].lower() + '.bmb'
            if effect['kind'] == BISHAMON and file in self.packs.members and ident != NOTHING:
                listed.add(file)
                self.entries.append({'c': 'Single effect', 'n': effect['name'] or effect['file'], 'i': str(ident),
                                     'a': True, 'o': '', 'j': effect['file'], 'effect': ident, 'hits': [],
                                     'ally': False})
        for file in sorted(self.packs.members):
            if file.endswith('.bmb') and file not in listed:
                self.entries.append({'c': 'Single effect', 'n': file[:-4], 'i': '', 'a': True, 'o': '',
                                     'j': 'file only', 'file': file[:-4], 'hits': [], 'ally': False})

    # --- the browser's list --------------------------------------------------------------------
    def listing(self):
        return [[e['c'], e['n'], e['o'], e['j'], e['i'], int(e['a'])] for e in self.entries]

    # --- playing -------------------------------------------------------------------------------
    def timeline(self, index):
        """Every animation of an entry: file, start frame, layer, place, travel, rotation and scale."""
        entry = self.entries[index]
        target = HERO if entry['ally'] else ENEMY
        if 'file' in entry:
            return [{'file': entry['file'], 'start': 0, 'front': True, 'at': centre(FIELD), 'to': None,
                     'travel': 0, 'rotation': [0.0, 0.0, 0.0], 'scale': 1.0}], []
        if 'effect' in entry:
            e = self.effects[entry['effect']]
            return [{'file': e['file'], 'start': 0, 'front': True, 'at': centre(FIELD), 'to': None,
                     'travel': 0, 'rotation': e['rotation'], 'scale': e['scale']}], []
        items, notes = [], []
        for frame, group, layer, where, travel in entry['clauses']:
            rect, goal = {1: (target, None), 2: (ENEMY_AREA, None), 3: (HERO, None), 4: (FIELD, None),
                          5: (HERO, ENEMY), 6: (target, HERO), 7: (HERO, None), 8: (HERO, ENEMY),
                          9: (target, HERO)}.get(where, (ENEMY_AREA, None))
            for delay, ident, ax, ay, dx, dy in self.groups.get(group, ()):
                effect = self.effects.get(ident)
                if ident == NOTHING or effect is None:
                    continue
                if effect['kind'] != BISHAMON:
                    if effect['kind'] == UNIT_SPRITE:
                        notes.append('"%s" is a unit sprite animation, which this viewer leaves out.' % effect['name'])
                    continue
                if effect['file'].lower() + '.bmb' not in self.packs.members:
                    notes.append('%s.bmb is not in the packs.' % effect['file'])
                    continue
                at = anchor(ax, rect[0], rect[2]) + dx, anchor(ay, rect[1], rect[3]) + dy
                items.append({'file': effect['file'], 'start': frame + delay, 'front': layer != 2, 'at': at,
                              'to': centre(goal) if goal else None, 'travel': travel,
                              'rotation': effect['rotation'], 'scale': effect['scale']})
        return items, sorted(set(notes))


def tsv(path):
    """The server's battle tables: a JSON header line, then escaped tab separated rows."""
    if not path.is_file():
        return
    with path.open(encoding='utf-8') as lines:
        fields = json.loads(next(lines)[1:])['fields']
        for line in lines:
            yield dict(zip(fields, line.rstrip('\r\n').split('\t')))
