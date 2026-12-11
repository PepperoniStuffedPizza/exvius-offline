    .text
    .globl _start
// Summon speed-up (lapis62+). Hook A replaces the `blr x8` scene update call in BaseScene::update (0x1e3a23c):
// on the summon animation/result scenes it sets the flag to 7 and runs 6 extra logic steps per frame.
// Hook B (ts, at _start+TSOFF) replaces `ldr s1,[x0,#0x24]` in Scheduler::update (0x2ae40cc): time scale 7 while the flag is set.
_start:
    stp  x29, x30, [sp, #-0x20]!
    mov  x29, sp
    stp  x19, x20, [sp, #0x10]
    mov  x19, x0
    blr  x8
    mov  x0, x19
    adrp x1, ZB
    add  x1, x1, :lo12:ZB
    adrp x2, ZG
    add  x2, x2, :lo12:ZG
    mov  x3, #-1
    bl   DC
    cbnz x0, on
    mov  x0, x19
    adrp x1, ZB
    add  x1, x1, :lo12:ZB
    adrp x2, ZR
    add  x2, x2, :lo12:ZR
    mov  x3, #-1
    bl   DC
    cbnz x0, on
    adrp x1, FL
    strb wzr, [x1, :lo12:FL]
    b    out
on:
    adrp x1, FL
    mov  w2, #7
    strb w2, [x1, :lo12:FL]
    mov  w20, #6
lp:
    ldr  x9, [x19, #0x3a8]
    cbnz x9, out
    ldrb w9, [x19, #0x37a]
    cbnz w9, out
    ldrb w9, [x19, #0x390]
    cbnz w9, out
    ldrb w9, [x19, #0x378]
    cbz  w9, out
    mov  x0, x19
    ldr  x8, [x19]
    ldr  x8, [x8, #0x6d0]
    blr  x8
    subs w20, w20, #1
    b.ne lp
out:
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x20
    ret
    .p2align 4
ts:
    ldr  s1, [x0, #0x24]
    adrp x16, FL
    ldrb w17, [x16, :lo12:FL]
    cbz  w17, 1f
    fmov s1, #7.0
1:  ret
