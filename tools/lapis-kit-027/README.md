# lapis kit for Elvlin v0.2.7 (lapis72)

Rebuild: `python3 -I port_auto.py libgame.so a.so .` then `python3 -I speed10.py a.so b.so 10` then `python3 -I autoplay0.py b.so c.so`, then
`LAPIS_MANIFEST=<manifest with Lapis activity supportsPictureInPicture> LAPIS_CLASSES3=classes3-lapis71.dex python3 -I build026.py exvius-offline-v0.2.7.apk - game-assets-50.apk c.so classes8-027-lapis.dex out.apk 50000 9158 fpdraws=30 multidraws=30 multiprice dropx=10 kingpots=50 tmrmulti chest=500000 stmr=10 crysts=1000 supercite=50 esperore=50`

- speed10.py: Elvlin's battle speed button cycles 1,2,3,4; step 4 runs 10 logic updates per frame (4 chevrons on the icon).
- autoplay0.py: the "Confirm Autoplay" countdown starts at 0 s instead of 3 s.
- classes3-lapis71.dex: game activity no longer pauses on focus loss, and enters Picture-in-Picture when you leave the app (manifest: supportsPictureInPicture, extra configChanges).
- classes8-027-lapis.dex: data revision cap is 50 (0x32).
