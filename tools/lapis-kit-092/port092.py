"""Apply the remaining lapis libgame patches to Elvlin's v0.1.92 (versionCode 9132).
port092.py <libgame v0.1.92> <newunit.bin assembled at 0x4352e80> <out libgame> [summon92.bin assembled at 0x4352f90]
- rules/ -> rulez/ (rules shipped in the APK under assets/rulez/)
- Friend Points bundle gives 50,000
- mission challenges count as met on clear (only an evaluator error still skips)
- multi-summon new-unit reveal (newunit.bin replaces the isNewUnit call in GachaResultScene::setLayout)
- optional summon speed-up (summon92.bin): 7x time scale and 6 extra logic steps on the summon animation/result scenes
"""
import struct, sys
d = bytearray(open(sys.argv[1], 'rb').read()); nu = open(sys.argv[2], 'rb').read(); out = sys.argv[3]
sp = open(sys.argv[4], 'rb').read() if len(sys.argv) > 4 else None
ENG_OFF, ENG_VA, ENG_SIZE, NEXT = 0x399c000, 0x3f10000, 0x442e80, 0x3de0000
def ef(va): return va - ENG_VA + ENG_OFF
def bl(pc, t): return struct.pack('<I', 0x94000000 | (((t - pc) >> 2) & 0x3ffffff))
log = []
ph = struct.unpack_from('<Q', d, 0x20)[0]
assert struct.unpack_from('<QQQQQ', d, ph + 56 * 3 + 8) == (ENG_OFF, ENG_VA, ENG_VA, ENG_SIZE, ENG_SIZE)
assert d.count(b'\x00rules/\x00') == 1
i = d.index(b'\x00rules/\x00'); d[i:i+8] = b'\x00rulez/\x00'; log.append('rules/ -> rulez/')
# Friend Points
assert d.count(b'\x0051:1:2000\x00') == 1
i = d.index(b'\x0051:1:2000\x00'); d[i:i+11] = b'\x0051:1:5000\x00'
L, M, S = ef(0x3fc47b0), ef(0x3fc47c8), ef(0x3fc47d8)
assert d[L:L+4] == bytes.fromhex('48028052') and d[M:M+4] == bytes.fromhex('08068052') and d[S:S+4] == bytes.fromhex('28130978')
d[L:L+4] = struct.pack('<I', 0x52800288); d[M:M+4] = struct.pack('<I', 0x52860608); d[S:S+4] = struct.pack('<I', 0xb8091328)
assert d.count(b'2,000 Friend Points\x00') == 2
d = bytearray(bytes(d).replace(b'2,000 Friend Points\x00', b'50,000 Friend Point\x00')); log.append('Friend Points bundle gives 50,000')
# mission challenges
CV, SKIP, RAISED = 0x40f0ff0, 0x40f16f0, 0x3fd138c
C = ef(CV)
assert d[C:C+8] == struct.pack('<II', 0x7100069f, 0x54000001 | ((((SKIP - (CV + 4)) >> 2) & 0x7ffff) << 5))
assert d[ef(RAISED)+4:ef(RAISED)+20] == bytes.fromhex('086542f91f0100f1e0079f1ac0035fd6'), d[ef(RAISED)+4:ef(RAISED)+20].hex()
d[C:C+4] = bl(CV, RAISED); d[C+4:C+8] = struct.pack('<I', 0x37000000 | ((((SKIP - (CV + 4)) >> 2) & 0x3fff) << 5))
log.append('mission challenges all count as met on clear')
# new-unit reveal
NV, CALLN = 0x4352e80, 0x217dd3c
assert NV >= ENG_VA + ENG_SIZE and ef(NV) + len(nu) <= NEXT and set(d[ef(ENG_VA + ENG_SIZE):ef(NV) + len(nu)]) == {0}
assert d[CALLN:CALLN+4] == bl(CALLN, 0x13278e0)
d[ef(NV):ef(NV) + len(nu)] = nu; d[CALLN:CALLN+4] = bl(CALLN, NV)
end = NV + len(nu)
if sp:
    SV, TS, CALLU, CALLT = 0x4352f90, 0x4352f90 + 0xc0, 0x1e3a23c, 0x2ae40cc
    FL, BSS_VA, BSS_MSZ = 0x4734200, 0x4710000, 0x241f8
    assert SV >= end and ef(SV) + len(sp) <= NEXT and set(d[ef(SV):ef(SV) + len(sp)]) == {0}
    assert sp[0xc0:0xc4] == bytes.fromhex('012440bd'), 'summon92.bin layout'
    assert d[CALLU:CALLU+4] == bytes.fromhex('00013fd6') and d[CALLT:CALLT+4] == bytes.fromhex('012440bd')
    d[ef(SV):ef(SV) + len(sp)] = sp
    d[CALLU:CALLU+4] = bl(CALLU, SV); d[CALLT:CALLT+4] = bl(CALLT, TS)
    assert struct.unpack_from('<QQQQQ', d, ph + 56 * 4 + 8)[1::3] == (BSS_VA, BSS_MSZ)
    struct.pack_into('<Q', d, ph + 56 * 4 + 40, FL + 0x10 - BSS_VA)       # .bss grows by the 16-byte flag block
    end = SV + len(sp)
    log.append('summon speed-up (7x, cave %x, flag %x)' % (SV, FL))
size = end - ENG_VA
struct.pack_into('<QQ', d, ph + 56 * 3 + 32, size, size)
log.append('multi-summon new-unit reveal (cave %x, %d bytes)' % (NV, len(nu)))
open(out, 'wb').write(d); print('\n'.join(log))
