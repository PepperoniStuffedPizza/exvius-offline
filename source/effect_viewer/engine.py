"""Run the game's own Bishamon effect engine outside the game.

Battle effects (.bmb) are Bishamon particle animations. Their player is the
self-contained ml::bmfw framework inside libgame.so, which needs nothing from
Android except memory, files and about thirty OpenGL ES 2 calls. This module
maps the ARM64 library into the Unicorn CPU emulator, answers its resource
callbacks from the data packs and records the GL calls of every frame. The
browser replays those calls through WebGL, so an effect looks as it does in
the game instead of being an approximation.

The offsets below are the layouts used by BishamonData / BishamonDataList in
the Global v9.0.0 client.
"""
from __future__ import annotations

import math
import struct

from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_ALL
from unicorn.arm64_const import (UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_LR, UC_ARM64_REG_PC,
                                 UC_ARM64_REG_S0, UC_ARM64_REG_SP,
                                 UC_ARM64_REG_TPIDR_EL0, UC_ARM64_REG_X0)

BASE = 0x40000000          # libgame.so
STUBS = 0x10000000         # one "svc #0; ret" per imported function
RETURN = 0x11000000        # guest functions return here, which stops the emulator
STACK = 0x20000000
STACK_SIZE = 0x400000
HEAP = 0x100000000
HEAP_SIZE = 0x20000000
CALLBACKS = 0x800000       # offset in the stub area for the resource callbacks
LOG_END = 0x10780000       # holds the address where the next logged GL call goes
LOG = 0x30000000
LOG_SIZE = 0x4000000

# Static constructors of ml::bmfw and ml::bm (offsets in .init_array). Running only these keeps the
# rest of the game asleep.
CONSTRUCTORS = (0x18fe4dc, 0x18fe514, 0x18fe734, 0x18fe980)

# memmove and memset, compiled for ARM64 so the hottest two imports never leave the emulator:
#   for (; n >= 16; n -= 16) copy or fill 16 bytes; for (; n; n--) copy or fill one byte
MEMMOVE = bytes.fromhex(
    '1f0001eb090200542800028b1f0100eba90100545f4000f123030054294000d10a4000d1484000d12069e23c1f3d00f1'
    '4069a23ce20308aa68ffff54480200b518000014e80300aa5f4000f1c30000542004c13c424000d15f3c00f10005813c'
    '88ffff54e20100b429144038420400f109150038a1ffff540a000014e80302aa080100b4090400d12a0400d14b696838'
    '0c0500f12b692838e8030caa81ffff54c0035fd6')
MEMSET = bytes.fromhex(
    '5f4000f183010054200c014ee80300aa424000d10005813c5f3c00f1a8ffff54820000b4420400f101150038c1ffff54'
    'c0035fd6e80300aa62ffffb5fdffff17')
# An effect makes thousands of GL calls per frame, and leaving the emulator for each one is slow. Calls
# without a result go through this code instead, which appends a record to a log that Python reads
# afterwards: u32 call number, f32 s0, u64 x0-x5, u64 size, then the data the call points to.
LOGGER = bytes.fromhex(
    'eb031faa10000014ea0302aa2b5c7cd30d000014ea0302aa2b5c7ed30a000014ea0303aa2b5c7ad307000014ea0302aa'
    '5f0000f12b109f9a03000014ea0303aaeb0302aa110fa2d2290240f9300100b9200500bd208500a9228d01a9249502a9'
    '2b1d00f929010191ab0000b44c35c1a82c3581a86b4100f1a8ffff54290200f9c0035fd6')
LOGGER_AT = 0x702000
# Entry points into LOGGER by what the call points to: nothing, vec4s, ints, mat4s or buffer contents.
LOGGED = dict.fromkeys((
    'glActiveTexture glBindTexture glTexParameteri glBindBuffer glUseProgram glUniform1i glUniform1f glEnable '
    'glDisable glBlendFunc glBlendFuncSeparate glBlendEquation glBlendEquationSeparate glDepthMask glDepthFunc '
    'glCullFace glFrontFace glEnableVertexAttribArray glDisableVertexAttribArray glVertexAttribPointer '
    'glDrawArrays glDrawElements').split(), 0)
LOGGED.update(glUniform4fv=0x08, glUniform1iv=0x14, glUniformMatrix4fv=0x20, glBufferData=0x2c, glBufferSubData=0x3c)
NATIVE = {'memcpy': (0x700000, MEMMOVE), 'memmove': (0x700000, MEMMOVE), 'memset': (0x701000, MEMSET)}


class EngineError(RuntimeError):
    pass


def perspective(width, height):
    """cocos2d-x default camera: 60 degrees, looking at the centre of the design canvas."""
    eye = height / 1.1566
    near, far = 10.0, eye + height / 2
    f = 1.0 / math.tan(math.radians(60) / 2)
    aspect = width / height
    projection = (f / aspect, 0, 0, 0, 0, f, 0, 0,
                  0, 0, -(far + near) / (far - near), -1,
                  0, 0, -2 * far * near / (far - near), 0)
    view = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -width / 2, -height / 2, -eye, 1)
    return view, projection


def signed(value):
    value &= 0xffffffff
    return value - (1 << 32) if value >> 31 else value


class Engine:
    def __init__(self, library: bytes, shader_pack: bytes, read_file, width=960, height=1136):
        """read_file(name) returns the bytes of 'x.bmb', 'x.m3r', or None."""
        self.read_file = read_file
        self.width, self.height = width, height
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.heap = HEAP
        self.free_blocks = {}
        self.sizes = {}
        self.gl = GLRecorder(self)
        self.failure = None
        self._load(library)
        self._init(shader_pack)

    # --- loading -------------------------------------------------------------------------------
    def _load(self, elf):
        if elf[:5] != b'\x7fELF\x02' or struct.unpack_from('<H', elf, 18)[0] != 183:
            raise EngineError('Expected the ARM64 libgame.so from the game APK.')
        uc = self.uc
        phoff = struct.unpack_from('<Q', elf, 32)[0]
        phsize, phnum = struct.unpack_from('<HH', elf, 54)
        segments, dynamic = [], None
        for i in range(phnum):
            kind, _, offset, vaddr, _, filesz, memsz, _ = struct.unpack_from('<IIQQQQQQ', elf, phoff + i * phsize)
            if kind == 1:
                segments.append((offset, vaddr, filesz, memsz))
            elif kind == 2:
                dynamic = (offset, filesz)
        end = max(v + m for _, v, _, m in segments)
        image = bytearray((end + 0xffff) & ~0xffff)
        for offset, vaddr, filesz, _ in segments:
            image[vaddr:vaddr + filesz] = elf[offset:offset + filesz]
        tags = {}
        for tag, value in struct.iter_unpack('<QQ', elf[dynamic[0]:dynamic[0] + dynamic[1]]):
            if tag == 0:
                break
            tags[tag] = value
        symtab, strtab, strsize = tags[6], tags[5], tags[10]
        count = struct.unpack_from('<I', image, tags[4] + 4)[0]        # DT_HASH nchain
        strings = bytes(image[strtab:strtab + strsize])
        symbols = list(struct.iter_unpack('<IBBHQQ', bytes(image[symtab:symtab + 24 * count])))
        self.symbols = {}
        for name, _, _, section, value, _ in symbols:
            if section:
                self.symbols[strings[name:strings.index(b'\0', name)]] = BASE + value
        self.imports, stub_of = [], {}

        def resolve(index):
            name, _, _, section, value, _ = symbols[index]
            if section:
                return BASE + value
            if index not in stub_of:
                stub_of[index] = STUBS + 16 * len(self.imports)
                self.imports.append(strings[name:strings.index(b'\0', name)].decode())
            return stub_of[index]

        put = struct.Struct('<Q').pack_into
        for table, size in ((tags.get(7), tags.get(8)), (tags.get(23), tags.get(2))):
            if not table:
                continue
            for where, info, addend in struct.iter_unpack('<QQq', bytes(image[table:table + size])):
                kind = info & 0xffffffff
                if kind == 1027:                                      # RELATIVE
                    put(image, where, BASE + addend)
                elif kind in (257, 1025, 1026):                       # ABS64, GLOB_DAT, JUMP_SLOT
                    put(image, where, (resolve(info >> 32) + addend) & 0xffffffffffffffff)
        uc.mem_map(BASE, len(image), UC_PROT_ALL)
        uc.mem_write(BASE, bytes(image))
        uc.mem_map(STUBS, 0x1000000, UC_PROT_ALL)
        for i, name in enumerate(self.imports):
            if name in NATIVE:
                offset, code = NATIVE[name]
                uc.mem_write(STUBS + offset, code)
                uc.mem_write(STUBS + 16 * i, struct.pack('<I', 0x14000000 | (offset - 16 * i) >> 2))
            elif name in LOGGED:                                      # movz w16, #i; b LOGGER + entry
                uc.mem_write(STUBS + 16 * i, struct.pack(
                    '<II', 0x52800010 | i << 5, 0x14000000 | (LOGGER_AT + LOGGED[name] - 16 * i - 4) >> 2))
            else:
                uc.mem_write(STUBS + 16 * i, struct.pack('<II', 0xd4000001, 0xd65f03c0))
        uc.mem_write(STUBS + LOGGER_AT, LOGGER)
        uc.mem_map(LOG, LOG_SIZE, UC_PROT_ALL)
        uc.mem_write(LOG_END, struct.pack('<Q', LOG))
        uc.mem_map(RETURN, 0x1000, UC_PROT_ALL)
        uc.mem_map(STACK, STACK_SIZE, UC_PROT_ALL)
        uc.mem_map(HEAP, HEAP_SIZE, UC_PROT_ALL)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)                 # enable floating point
        uc.reg_write(UC_ARM64_REG_TPIDR_EL0, STACK + 0x1000)
        uc.hook_add(UC_HOOK_INTR, self._interrupt)
        self.callbacks = []

    # --- guest memory --------------------------------------------------------------------------
    def malloc(self, size, align=16):
        size = max(16, (size + 15) & ~15)
        blocks = self.free_blocks.get((size, align))
        if blocks:
            address = blocks.pop()
        else:
            address = (self.heap + align - 1) & ~(align - 1)
            self.heap = address + size
            if self.heap > HEAP + HEAP_SIZE:
                raise EngineError('The effect needs more memory than the viewer allows.')
        self.sizes[address] = (size, align)
        return address

    def heap_used(self):
        return self.heap - HEAP

    def free(self, address):
        key = self.sizes.pop(address, None)
        if key:
            self.free_blocks.setdefault(key, []).append(address)

    def copy_in(self, data, align=16):
        address = self.malloc(len(data) + 16, align)
        self.uc.mem_write(address, bytes(data) + b'\0')
        return address

    def u32(self, address):
        return struct.unpack('<I', self.uc.mem_read(address, 4))[0]

    def u64(self, address):
        return struct.unpack('<Q', self.uc.mem_read(address, 8))[0]

    def put(self, address, fmt, *values):
        self.uc.mem_write(address, struct.pack('<' + fmt, *values))

    def string(self, address):
        out = bytearray()
        while address and b'\0' not in out:
            step = 0x100 - (address & 0xff)
            out += self.uc.mem_read(address, step)
            address += step
        return bytes(out).split(b'\0')[0].decode('utf-8', 'replace')

    def x(self, i):
        return self.uc.reg_read(UC_ARM64_REG_X0 + i)

    # --- calls ---------------------------------------------------------------------------------
    def call(self, function, *args):
        address = self.symbols[function] if isinstance(function, bytes) else function
        uc = self.uc
        for i, value in enumerate(args):
            uc.reg_write(UC_ARM64_REG_X0 + i, value)
        uc.reg_write(UC_ARM64_REG_SP, STACK + STACK_SIZE - 0x1000)
        uc.reg_write(UC_ARM64_REG_LR, RETURN)
        self.failure = None
        try:
            uc.emu_start(address, RETURN)
        except UcError as error:
            if self.failure is None:
                self.failure = EngineError('%s at 0x%x' % (error, uc.reg_read(UC_ARM64_REG_PC) - BASE))
        if self.failure:
            raise self.failure
        result = self.x(0)
        self._read_log()
        return result

    def _read_log(self):
        end = self.u64(LOG_END)
        if end == LOG:
            return
        log = bytes(self.uc.mem_read(LOG, end - LOG))
        self.put(LOG_END, 'Q', LOG)
        header, position = struct.Struct('<If7Q'), 0
        while position < len(log):
            number, s0, *x, size = header.unpack_from(log, position)
            position += 64
            getattr(self.gl, self.imports[number])(x, s0, log[position:position + size])
            position += (size + 15) & ~15

    def _callback(self, handler):
        address = STUBS + CALLBACKS + 16 * len(self.callbacks)
        self.uc.mem_write(address, struct.pack('<II', 0xd4000001, 0xd65f03c0))
        self.callbacks.append(handler)
        return address

    def _interrupt(self, uc, number, _):
        offset = uc.reg_read(UC_ARM64_REG_PC) - 4 - STUBS
        try:
            if number != 2:
                raise EngineError('Unexpected CPU exception %d at 0x%x' % (number, offset + STUBS - BASE))
            if offset >= CALLBACKS:
                self.callbacks[(offset - CALLBACKS) // 16](self.x(0))
                return
            name = self.imports[offset // 16]
            if name.startswith('gl'):
                self._read_log()                                      # keep the calls in order
            handler = getattr(self.gl, name, None) or getattr(self, 'c_' + name, None)
            if handler is None:
                raise EngineError('The effect engine called an unsupported function: ' + name)
            result = handler()
            if result is not None:
                uc.reg_write(UC_ARM64_REG_X0, result & 0xffffffffffffffff)
        except Exception as error:                                    # stop the guest, re-raise in call()
            self.failure = error
            uc.emu_stop()

    # --- libc ----------------------------------------------------------------------------------
    def c_malloc(self): return self.malloc(self.x(0))
    def c_memalign(self): return self.malloc(self.x(1), max(16, self.x(0)))
    def c_free(self): self.free(self.x(0))
    def c_strlen(self): return len(self.string(self.x(0)).encode())
    def c___cxa_guard_acquire(self): return 1
    def c___cxa_guard_release(self): return 0

    def c___cxa_atexit(self): return 0

    def c_strcmp(self):
        a, b = self.string(self.x(0)), self.string(self.x(1))
        return (a > b) - (a < b)

    def _math(self, function):
        value = struct.unpack('<f', struct.pack('<I', self.uc.reg_read(UC_ARM64_REG_S0) & 0xffffffff))[0]
        self.uc.reg_write(UC_ARM64_REG_S0, struct.unpack('<I', struct.pack('<f', function(value)))[0])

    def c_sinf(self): self._math(math.sin)
    def c_cosf(self): self._math(math.cos)
    def c_tanf(self): self._math(math.tan)

    # --- Bishamon ------------------------------------------------------------------------------
    def _resource(self, name, suffix, record):
        data = self.read_file(name + suffix)
        if data is None:
            self.missing.append(name + suffix)
            self.put(record + 0x18, 'QI', 0, 0)
        else:
            self.put(record + 0x18, 'QI', self.copy_in(data), len(data))

    def _init(self, shader_pack):
        self.missing = []
        for offset in CONSTRUCTORS:
            self.call(BASE + offset)

        def heap(record):
            size, align = struct.unpack('<II', self.uc.mem_read(record, 8))
            self.put(record + 8, 'Q', self.malloc(size, max(16, align)))

        def texture(record):
            self.put(record + 0x20, 'I', self.gl.named_texture(self.string(self.u64(record)) + '.png'))

        handlers = {
            'ReqHeapMemory': heap,
            'DisHeapMemory': lambda r: self.free(self.u64(r)),
            'ReqShaderPackageBinary': lambda r: self.put(r, 'QI', self.copy_in(shader_pack), len(shader_pack)),
            'DisShaderPackageBinary': lambda r: self.free(self.u64(r)),
            'ReqBMBBinary': lambda r: self._resource(self.string(self.u64(r)), '.bmb', r),
            'DisBMBBinary': lambda r: self.free(self.u64(r + 8)),
            'ReqM3RBinary': lambda r: self._resource(self.string(self.u64(r)), '.m3r', r),
            'DisM3RBinary': lambda r: self.free(self.u64(r + 8)),
            'ReqGFXTexture': texture,
            'DisGFXTexture': lambda r: None,
        }
        for name, handler in handlers.items():
            symbol = '_ZN2ml4bmfw19SetResourceCallbackINS0_%d%sEEEbPFvRT_E' % (len(name), name)
            self.call(symbol.encode(), self._callback(handler))
        parameter = self.copy_in(bytes(16))
        if not self.call(b'_ZN2ml4bmfw4InitERKNS0_9InitParamE', parameter) & 1:
            raise EngineError('The effect engine did not start.')
        self.scene = self.call(b'_ZN2ml4bmfw5SceneEv')
        view, projection = perspective(self.width, self.height)
        scene = self.scene
        self.put(scene, '32f', *view, *projection)
        self.put(scene + 0x84, 'II', self.width, self.height)
        eye = self.height / 1.1566
        self.put(scene + 0x8c, '2f', 10.0, eye + self.height / 2)     # camera near and far
        # Lights and fog exactly as BishamonDataList::Initialize leaves them.
        self.put(scene + 0x98, '3f', -1.0, -1.0, 0.2)
        self.put(scene + 0xa4, 'IQQI', 0, 0, 0, 0)
        self.uc.mem_write(scene + 0xbc, bytes(self.uc.mem_read(BASE + 0x2f3e598, 8)))
        self.put(scene + 0xc4, '3f', 1.0, 0.0, 1.0)

    def create(self, name):
        """CreateParam as BishamonDataList::addAnime fills it."""
        text = self.copy_in(name.encode())
        parameter = self.copy_in(struct.pack('<QQQ12fB', text, 0, 1, *([1.0] * 12), 0) + bytes(16))
        self.missing = []
        animation = self.call(b'_ZN2ml4bmfw15CreateAnimationERKNS0_11CreateParamE', parameter)
        self.free(text)
        self.free(parameter)
        if not animation:
            raise EngineError('The engine could not open %s.' % name)
        return animation

    def place(self, animation, x, y, scale, rotation=(0.0, 0.0, 0.0), speed=1.0):
        self.put(animation + 0x10, '9f', x, y, 0.0, *(math.radians(r) for r in rotation), scale, scale, scale)
        self.put(animation + 4, 'f', speed)

    def update(self, animation):
        self.call(b'_ZN2ml4bmfw9Animation6UpdateEv', animation)

    def expired(self, animation):
        return bool(self.call(b'_ZNK2ml4bmfw9Animation9IsExpiredEv', animation) & 1)

    def draw(self, animations):
        """Draw one frame and return its GL draws."""
        self.gl.begin_frame()
        self.call(b'_ZN2ml4bmfw9DrawBeginEv')
        for animation in animations:
            self.call(b'_ZNK2ml4bmfw9Animation4DrawEv', animation)
        self.call(b'_ZN2ml4bmfw7DrawEndEv')
        return self.gl.draws

    def destroy(self, animation):
        self.call(b'_ZN2ml4bmfw16DestroyAnimationEPNS0_9AnimationE', animation)


class GLRecorder:
    """Just enough OpenGL ES 2 to know the complete state behind each draw call.

    Methods taking (x, s0, data) are replayed from the log; the others are called directly.
    """

    CAPABILITIES = {0x0be2: 'blend', 0x0b71: 'depth', 0x0b44: 'cull'}
    SAMPLING = ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x2901), (0x2803, 0x2901))   # min, mag, wrap

    def __init__(self, engine):
        self.e = engine
        self.next_name = 0
        self.texture_names, self.texture_ids = {}, {}
        self.shaders, self.programs, self.buffers = {}, {}, {}
        self.bound = {0x8892: 0, 0x8893: 0}
        self.unit, self.units = 0, {}
        self.filters = {}                 # texture -> {parameter: value}
        self.program = 0
        self.attributes = {}
        self.enabled = set()
        self.state = {'blend': False, 'depth': False, 'cull': False, 'func': [1, 0, 1, 0],
                      'equation': [0x8006, 0x8006], 'mask': True, 'depthFunc': 0x0201,
                      'cullFace': 0x0405, 'front': 0x0901}
        self.draws = []

    def begin_frame(self):
        self.draws = []

    def _name(self):
        self.next_name += 1
        return self.next_name

    # --- textures ------------------------------------------------------------------------------
    def named_texture(self, name):
        if name not in self.texture_ids:
            number = self.texture_ids[name] = self._name()
            self.texture_names[number] = name
        return self.texture_ids[name]

    def glActiveTexture(self, x, s0, data): self.unit = x[0] - 0x84c0

    def glBindTexture(self, x, s0, data): self.units[self.unit] = x[1] & 0xffffffff

    def glTexParameteri(self, x, s0, data):
        self.filters.setdefault(self.units.get(self.unit), {})[x[1] & 0xffff] = x[2] & 0xffff

    # --- buffers -------------------------------------------------------------------------------
    def _generate(self):
        for i in range(self.e.x(0) & 0xffffffff):
            self.e.put(self.e.x(1) + 4 * i, 'I', self._name())

    glGenBuffers = glGenTextures = _generate

    def glDeleteBuffers(self):
        for i in range(self.e.x(0) & 0xffffffff):
            self.buffers.pop(self.e.u32(self.e.x(1) + 4 * i), None)

    def glBindBuffer(self, x, s0, data): self.bound[x[0]] = x[1] & 0xffffffff

    def glBufferData(self, x, s0, data):
        self.buffers[self.bound[x[0]]] = data or bytes(x[1])

    def glBufferSubData(self, x, s0, data):
        name, offset, size = self.bound[x[0]], x[1], x[2]
        old = self.buffers[name]
        self.buffers[name] = old[:offset] + data + old[offset + size:]

    # --- shaders -------------------------------------------------------------------------------
    def glCreateShader(self):
        name = self._name()
        self.shaders[name] = {'type': self.e.x(0), 'source': ''}
        return name

    def glShaderSource(self):
        count, strings, lengths = self.e.x(1) & 0xffffffff, self.e.x(2), self.e.x(3)
        source = ''
        for i in range(count):
            address = self.e.u64(strings + 8 * i)
            length = struct.unpack('<i', self.e.uc.mem_read(lengths + 4 * i, 4))[0] if lengths else -1
            source += (self.e.string(address) if length < 0 else
                       bytes(self.e.uc.mem_read(address, length)).split(b'\0')[0].decode())
        self.shaders[self.e.x(0) & 0xffffffff]['source'] = source

    def glCompileShader(self): return None

    def glGetShaderiv(self): self.e.put(self.e.x(2), 'I', 1 if self.e.x(1) == 0x8b81 else 0)

    def glDeleteShader(self): return None

    def glCreateProgram(self):
        name = self._name()
        self.programs[name] = {'vertex': '', 'fragment': '', 'attributes': {}, 'names': [], 'uniforms': {}}
        return name

    def glAttachShader(self):
        shader = self.shaders[self.e.x(1) & 0xffffffff]
        kind = 'vertex' if shader['type'] == 0x8b31 else 'fragment'
        self.programs[self.e.x(0) & 0xffffffff][kind] = shader['source']

    def glDetachShader(self): return None

    def glLinkProgram(self): return None

    def glGetProgramiv(self): self.e.put(self.e.x(2), 'I', 1 if self.e.x(1) == 0x8b82 else 0)

    def glDeleteProgram(self): return None

    def glUseProgram(self, x, s0, data): self.program = x[0] & 0xffffffff

    def glBindAttribLocation(self):
        self.programs[self.e.x(0) & 0xffffffff]['attributes'][self.e.string(self.e.x(2))] = self.e.x(1) & 0xffffffff

    def glGetUniformLocation(self):
        program, name = self.programs[self.e.x(0) & 0xffffffff], self.e.string(self.e.x(1))
        if name.split('[')[0] not in program['vertex'] + program['fragment']:
            return 0xffffffff
        if name not in program['names']:
            program['names'].append(name)
        return program['names'].index(name)

    def _uniform(self, x, kind, value):
        location = signed(x[0])
        if location >= 0:
            program = self.programs[self.program]
            program['uniforms'][program['names'][location]] = (kind, value)

    # Vectors and matrices stay raw bytes, ready for the browser.
    def glUniform1i(self, x, s0, data): self._uniform(x, '1i', signed(x[1]))
    def glUniform1iv(self, x, s0, data): self._uniform(x, '1i', struct.unpack_from('<i', data)[0])
    def glUniform1f(self, x, s0, data): self._uniform(x, '1f', s0)
    def glUniform4fv(self, x, s0, data): self._uniform(x, '4f', data)
    def glUniformMatrix4fv(self, x, s0, data): self._uniform(x, 'm4', data)

    # --- fixed state ---------------------------------------------------------------------------
    def glEnable(self, x, s0, data): self.state[self.CAPABILITIES.get(x[0], 'other')] = True
    def glDisable(self, x, s0, data): self.state[self.CAPABILITIES.get(x[0], 'other')] = False

    def glBlendFunc(self, x, s0, data):
        source, target = x[0], x[1]
        self.state['func'] = [source, target, source, target]

    def glBlendFuncSeparate(self, x, s0, data): self.state['func'] = [x[i] for i in range(4)]
    def glBlendEquation(self, x, s0, data): self.state['equation'] = [x[0]] * 2
    def glBlendEquationSeparate(self, x, s0, data): self.state['equation'] = [x[0], x[1]]
    def glDepthMask(self, x, s0, data): self.state['mask'] = bool(x[0] & 1)
    def glDepthFunc(self, x, s0, data): self.state['depthFunc'] = x[0]
    def glCullFace(self, x, s0, data): self.state['cullFace'] = x[0]
    def glFrontFace(self, x, s0, data): self.state['front'] = x[0]
    def glGetError(self): return 0

    # --- drawing -------------------------------------------------------------------------------
    def glEnableVertexAttribArray(self, x, s0, data): self.enabled.add(x[0] & 0xffffffff)
    def glDisableVertexAttribArray(self, x, s0, data): self.enabled.discard(x[0] & 0xffffffff)

    def glVertexAttribPointer(self, x, s0, data):
        self.attributes[x[0] & 0xffffffff] = (self.bound[0x8892], signed(x[1]), x[2] & 0xffff,
                                              bool(x[3] & 1), signed(x[4]), x[5])

    def _draw(self, mode, count, first, index_type, index_offset):
        program = self.programs[self.program]
        self.draws.append({
            'program': self.program, 'mode': mode, 'count': count, 'first': first,
            'indexType': index_type, 'indexOffset': index_offset,
            'indices': self.buffers.get(self.bound[0x8893]) if index_type else None,
            'attributes': [(location, self.buffers[a[0]]) + a[1:]
                           for location, a in sorted(self.attributes.items()) if location in self.enabled],
            'uniforms': dict(program['uniforms']),
            'textures': {unit: (self.texture_names.get(name),
                                [self.filters.get(name, {}).get(p, d) for p, d in self.SAMPLING])
                         for unit, name in self.units.items() if name},
            'state': {key: (list(v) if isinstance(v, list) else v) for key, v in self.state.items()},
        })

    def glDrawArrays(self, x, s0, data): self._draw(x[0], x[2] & 0xffffffff, signed(x[1]), 0, 0)
    def glDrawElements(self, x, s0, data):
        self._draw(x[0], x[1] & 0xffffffff, 0, x[2] & 0xffff, x[3])
