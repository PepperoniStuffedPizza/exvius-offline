"""autoplay0.py <libgame in> <out>: MissionRepeatEndScene starts its 'Confirm Autoplay' countdown at 0 s instead of 3 s."""
import struct, sys
d = bytearray(open(sys.argv[1], 'rb').read())
hits = []
for o in range(0, 0x3700000, 4):
    if struct.unpack_from('<I', d, o)[0] == 0x52a80809 and struct.unpack_from('<I', d, o+8)[0] == 0xb905e268 and struct.unpack_from('<I', d, o+12)[0] == 0xb905f269:
        hits.append(o)
assert len(hits) == 1, hits
d[hits[0]:hits[0]+4] = struct.pack('<I', 0x52800009)
open(sys.argv[2], 'wb').write(d); print('autoplay confirm countdown 0 s at %x' % hits[0])
