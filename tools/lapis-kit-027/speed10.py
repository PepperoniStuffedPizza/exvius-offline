"""speed10.py <libgame (after port_auto)> <out> [N=10]: 4th battle speed step. Elvlin's speed button cycles 1,2,3 (global at the
first word of the flag page; value N = N-1 extra logic updates per frame). This makes it cycle 1,2,3,4 and treats 4 as x10 in the
extra-update loop (via a 16-byte cave after the last cave). The button icon draws the value, so the 4th step shows 4 chevrons."""
import struct, sys
src, out = sys.argv[1:3]; X = int(sys.argv[3]) if len(sys.argv) > 3 else 10
d = bytearray(open(src, 'rb').read())
ph = struct.unpack_from('<Q', d, 0x20)[0]
ENG_OFF, ENG_VA, _, FSZ, MSZ = struct.unpack_from('<QQQQQ', d, ph + 56 * 3 + 8)
NEXT = struct.unpack_from('<Q', d, ph + 56 * 4 + 8)[0]
def ef(va): return va - ENG_VA + ENG_OFF
W = [struct.unpack_from('<I', d, ENG_OFF + 4 * i)[0] for i in range(0x4df680 // 4)]
def va(i): return ENG_VA + 4 * i
# 1) cycle: ... umull x9,w8,w9; lsr x9,x9,#33; add w9,w9,w9,lsl#1; sub w8,w8,w9; add w19,w8,#1  ->  and w8,w8,#3; nops; add w19,w8,#1
CY = [0x9ba97d09, 0xd361fd29, 0x0b090529, 0x4b090108, 0x11000513]
c = [i for i in range(len(W) - 5) if W[i:i+5] == CY and W[i-4] == 0x52955569 or (W[i:i+5] == CY and 0x52955569 in W[i-8:i])]
assert len(c) == 1, [hex(va(i)) for i in c]
i = c[0]; o = ef(va(i))
d[o:o+4] = struct.pack('<I', 0x12000508); 
for k in (1, 2, 3): d[o+4*k:o+4*k+4] = struct.pack('<I', 0xd503201f)
# 2) loop count: ldr w8,[x24]; mov w9,#1; strb w9,[x21,#0x1c0]; cmp w8,#2; b.lt
LP = [0xb9400308, 0x52800029, 0x390702a9, 0x7100091f]
l = [j for j in range(len(W) - 5) if W[j:j+4] == LP and (W[j+4] & 0xff00001f) == 0x5400000b]
assert len(l) == 1, [hex(va(j)) for j in l]
j = l[0]
CAVE = (ENG_VA + FSZ + 15) & ~15
assert (CAVE + 32 - ENG_VA + ENG_OFF) <= NEXT and set(d[ef(CAVE):ef(CAVE) + 32]) == {0}
cave = [0xb9400308,                      # ldr w8,[x24]
        0x7100111f,                      # cmp w8,#4
        0x52800000 | (X << 5) | 9,       # mov w9,#X
        0x1a890108,                      # csel w8,w8,w9? placeholder fixed below
        0xd65f03c0]                      # ret
cave[3] = 0x1a890108 ^ 0                 # csel w8,w8,w9,ne  (cond ne=1)
cave[3] = 0x1a891108                     # csel w8,w8,w9,ne
# value 4 -> X : csel w8,w9,w8,eq  (rn=w9, rm=w8, cond eq=0)
cave[3] = 0x1a880128                     # csel w8,w9,w8,eq
for k, w in enumerate(cave): d[ef(CAVE) + 4 * k:ef(CAVE) + 4 * k + 4] = struct.pack('<I', w)
call = va(j); pcrel = (CAVE - call) >> 2
d[ef(call):ef(call) + 4] = struct.pack('<I', 0x94000000 | (pcrel & 0x3ffffff))
end = CAVE + 32
struct.pack_into('<QQ', d, ph + 56 * 3 + 32, end - ENG_VA, end - ENG_VA)
open(out, 'wb').write(d)
print('battle speed: cycle 1,2,3,4 (4 = x%d); cycle patch %x, loop patch %x, cave %x' % (X, va(i), call, CAVE))
