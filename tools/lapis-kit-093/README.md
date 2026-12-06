# lapis kit for Elvlin's v0.1.93 (lapis64+)

1. `python3 port_auto.py <libgame from v0.1.93> <out libgame> .` finds every engine address by signature and assembles
   newunit.s / summon.s for the free space after the engine segment (needs clang, ld.lld, llvm-objcopy).
   It also reproduces lapis63's v0.1.92 libgame byte for byte, so it should carry over to later versions.
2. `python3 build093.py <exvius-offline-v0.1.93.apk> - <game-assets.apk from exvius-trust-reward-ids-r39.zip> <out libgame> classes8-093-lapis.dex <out-unsigned.apk> 50000 9152 fpdraws=30 multidraws=30 multiprice dropx=10 kingpots=50 tmrmulti chest=500000 stmr=10 crysts=1000 supercite=50 esperore=50`
3. Sign on the PC with `sign-v030.bat`.

classes8 (unchanged from v0.1.92 apart from the cap): game data frozen at revision 39.
For a new Elvlin version: re-run 1, change the data cap in classes8 (const-wide/16 v8, <revision>) and the
versionCode patched in build093.py, and take game-assets.apk from the newest pack that has one.
