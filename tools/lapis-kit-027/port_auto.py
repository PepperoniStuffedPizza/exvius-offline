"""Apply the lapis libgame patches to an Elvlin libgame (v0.1.92+), finding addresses by signature.
port_auto.py <libgame original> <out libgame> <kit dir with newunit.s and summon.s>
Needs clang + ld.lld + llvm-objcopy (the caves are assembled for the addresses found here).
"""
import re, struct, subprocess, sys, os, tempfile
src, out, kit = sys.argv[1:4]
d = bytearray(open(src, 'rb').read())
log = []
ph = struct.unpack_from('<Q', d, 0x20)[0]
ENG_OFF, ENG_VA, _, ENG_SIZE, msz = struct.unpack_from('<QQQQQ', d, ph + 56 * 3 + 8)
assert (ENG_OFF, ENG_VA) == (0x399c000, 0x3f10000) and ENG_SIZE == msz
NEXT, BSS_VA, _, BFSZ, BSS_MSZ = struct.unpack_from('<QQQQQ', d, ph + 56 * 4 + 8)
def ef(va): return va - ENG_VA + ENG_OFF
def bl(pc, t): return struct.pack('<I', 0x94000000 | (((t - pc) >> 2) & 0x3ffffff))
def words():
    return struct.unpack_from('<%dI' % (ENG_SIZE // 4), d, ENG_OFF)
W = words()
def va_of(i): return ENG_VA + 4 * i
def adrp_t(w, pc):
    imm = ((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3)
    if imm & (1 << 20): imm -= 1 << 21
    return (pc & ~0xfff) + (imm << 12)
# client code (identical in 0.1.36 .. 0.1.93 at these sites)
CALLN, ISNEW, UUIL = 0x217dd3c, 0x13278e0, 0x136bba0
CALLU, CALLT = 0x1e3a23c, 0x2ae40cc
ZB, ZG, ZR, DC = 0x36c1270, 0x37643c8, 0x37721f8, 0x2dba408
assert d[CALLN:CALLN+4] == bl(CALLN, ISNEW)
assert d[CALLU:CALLU+4] == bytes.fromhex('00013fd6') and d[CALLT:CALLT+4] == bytes.fromhex('012440bd')
# rules path
assert d.count(b'\x00rules/\x00') == 1
i = d.index(b'\x00rules/\x00'); d[i:i+8] = b'\x00rulez/\x00'; log.append('rules/ -> rulez/')
# Friend Points: the inline "51:1:2000" build (mov w8,#18 ... mov w8,#0x30 ... sturh w8,[x25,#0x91]) that loads the string
s = d.index(b'\x0051:1:2000\x00') + 1; assert d.count(b'\x0051:1:2000\x00') == 1
sva = s - ENG_OFF + ENG_VA
cands = []
for k, w in enumerate(W):
    if w == 0x52800248 and W[k+6] == 0x52800608 and W[k+10] == 0x78091328:
        if (W[k+1] & 0x9f000000) == 0x90000000 and adrp_t(W[k+1], va_of(k+1)) + ((W[k+2] >> 10) & 0xfff) == sva: cands.append(k)
assert len(cands) == 1, cands
L = ef(va_of(cands[0])); d[s-1:s+10] = b'\x0051:1:5000\x00'
d[L:L+4] = struct.pack('<I', 0x52800288); d[L+0x18:L+0x1c] = struct.pack('<I', 0x52860608); d[L+0x28:L+0x2c] = struct.pack('<I', 0xb8091328)
assert d.count(b'2,000 Friend Points\x00') == 2
d = bytearray(bytes(d).replace(b'2,000 Friend Points\x00', b'50,000 Friend Point\x00')); log.append('Friend Points bundle gives 50,000 (%x)' % va_of(cands[0]))
W = words()
# mission challenges: "mov w20,w0 ... cmp w20,#1; b.ne SKIP" with SKIP = +0x700 (+4); raised-check = first of the
# two "adrp x8; ldr x8,[x8,#n]; cmp x8,#0; cset w0,ne; ret" helpers that are 0x188 apart
cv = [k for k, w in enumerate(W) if w == 0x7100069f and (W[k+1] & 0xff00001f) == 0x54000001
      and ((W[k+1] >> 5) & 0x7ffff) == (0x6fc >> 2) and 0x2a0003f4 in W[k-8:k]]
assert len(cv) == 1, [hex(va_of(k)) for k in cv]
rc = [k for k, w in enumerate(W) if (w & 0x9f00001f) == 0x90000008 and (W[k+1] & 0xffc003ff) == 0xf9400108
      and W[k+2:k+5] == (0xf100011f, 0x1a9f07e0, 0xd65f03c0)]
pairs = [k for k in rc if k + 0x188 // 4 in rc]
assert len(pairs) == 1, [hex(va_of(k)) for k in rc]
CV, SKIP, RAISED = va_of(cv[0]), va_of(cv[0]) + 0x700, va_of(pairs[0])
C = ef(CV); d[C:C+4] = bl(CV, RAISED); d[C+4:C+8] = struct.pack('<I', 0x37000000 | ((((SKIP - (CV + 4)) >> 2) & 0x3fff) << 5))
log.append('mission challenges all count as met on clear (%x, check %x)' % (CV, RAISED))
# caves after the engine segment, flag after .bss
def asm(name, at, syms):
    with tempfile.TemporaryDirectory() as t:
        e = os.path.join(t, 'a.elf'); b = os.path.join(t, 'a.bin')
        subprocess.run(['clang', '--target=aarch64-linux-gnu', '-nostdlib', '-fuse-ld=lld', '-Wl,-Ttext=0x%x' % at] +
                       ['-Wl,--defsym=%s=0x%x' % kv for kv in syms.items()] + [os.path.join(kit, name), '-o', e], check=True)
        subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', e, b], check=True)
        return open(b, 'rb').read()
NV = (ENG_VA + ENG_SIZE + 15) & ~15
nu = asm('newunit.s', NV, {'UUIL': UUIL})
SV = (NV + len(nu) + 15) & ~15
FL = (BSS_VA + BSS_MSZ + 15) & ~15
sp = asm('summon.s', SV, {'ZB': ZB, 'ZG': ZG, 'ZR': ZR, 'DC': DC, 'FL': FL})
assert sp[0xc0:0xc4] == bytes.fromhex('012440bd')
end = SV + len(sp)
assert ef(end) <= NEXT and set(d[ef(ENG_VA + ENG_SIZE):ef(end)]) == {0}
d[ef(NV):ef(NV) + len(nu)] = nu; d[CALLN:CALLN+4] = bl(CALLN, NV)
d[ef(SV):ef(SV) + len(sp)] = sp; d[CALLU:CALLU+4] = bl(CALLU, SV); d[CALLT:CALLT+4] = bl(CALLT, SV + 0xc0)
struct.pack_into('<QQ', d, ph + 56 * 3 + 32, end - ENG_VA, end - ENG_VA)
struct.pack_into('<Q', d, ph + 56 * 4 + 40, FL + 0x10 - BSS_VA)
log.append('new-unit reveal (cave %x) and summon speed-up 7x (cave %x, flag %x)' % (NV, SV, FL))
open(out, 'wb').write(d); print('\n'.join(log))
