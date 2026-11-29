# lapis kit for Elvlin's v0.1.92 (lapis62+)

Same package as the lapis app (`com.exvius.offline.test`), so it installs over it and keeps the save.
Dropped because v0.1.92 has its own: auto-play limit, raid auto-play, battle speed / speed button, Bulk Fusion 5/6-star buttons, unit search fix. (The summon speed-up is kept, standalone: summon.s.)

1. `clang --target=aarch64-linux-gnu -nostdlib -fuse-ld=lld -Wl,-Ttext=0x4352e80 -Wl,--defsym=UUIL=0x136bba0 ../lapis-kit-036/newunit.s -o nu.elf && llvm-objcopy -O binary -j .text nu.elf newunit92.bin`
   `clang ... -Wl,-Ttext=0x4352f90 -Wl,--defsym=ZB=0x36c1270 -Wl,--defsym=ZG=0x37643c8 -Wl,--defsym=ZR=0x37721f8 -Wl,--defsym=DC=0x2dba408 -Wl,--defsym=FL=0x4734200 summon.s` -> summon92.bin
2. `python3 port092.py <libgame from v0.1.92> newunit92.bin <out libgame> summon92.bin` (rules/ -> rulez/, Friend Points 50,000, mission challenges, new-unit reveal)
3. `python3 build092.py <exvius-offline-v0.1.92.apk> - <game-assets.apk from exvius-story-recovery-r38.zip> <out libgame> classes8-092-lapis.dex <out-unsigned.apk> 50000 9149 fpdraws=30 multidraws=30 multiprice dropx=10 kingpots=50 tmrmulti chest=500000 stmr=10 crysts=1000`
   (build092.py execs ../lapis-kit-036/patch036.py's rule editor and needs patch_axml.py and tmr_rewards.json next to it.)
4. Sign on the PC with `sign-v030.bat`.

classes8: game data frozen at revision 38 (the rulez/ copies are r38). App updates never trigger (versionCode above Elvlin's).
