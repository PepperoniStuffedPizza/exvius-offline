# Effect viewer

Browse and play every attack effect of the game in your browser: limit bursts, abilities, magic, espers, normal attacks and monster moves, plus every single effect file.

![Limit burst playing in the viewer](screenshot.jpg)

## Start it

You need Python 3.9 or newer and the game data packs on your computer, either as the downloaded `.zip` files or extracted. The packs are only read. Nothing is uploaded or downloaded, except the `unicorn` package the first time.

On Windows, double-click `view-effects.bat`, or drop your packs folder on it.

On any system:

```bash
python -m pip install unicorn
```

```bash
python source/effect_viewer/viewer.py --packs "path/to/your/packs"
```

The page opens at `http://127.0.0.1:8377/`. It needs the `exvius-data` packs for the effects and the newest `exvius-content` packs for skill names; it is simplest to point it at the folder with all of them.

## Use it

Search by skill, unit, esper or file name. Space plays and pauses, up and down pick another effect, left and right move one frame. Set **When it ends** to **Next effect** to sit back and watch a whole list. The marks under the timeline show when the hits land.

## What it shows

The effects are not imitations. `engine.py` runs the game's own effect engine (Matchlock Bishamon, inside `libgame.so` from the APK in `release/`) in a CPU emulator and hands its drawing commands to the browser. Positions, delays, scale and rotation follow the game tables and the preview stage of the in-game unit library.

It does not show unit sprites and their movement, sounds, screen shake, esper movies or damage numbers. The two figures are stand-ins. Battle also nudges some effects by up to 8 points at random, which the unit library and this viewer do not do.

| File | Purpose |
| --- | --- |
| `viewer.py` | Command line and local web server. |
| `packs.py` | Reads CPK archives and tables straight from the packs. |
| `catalog.py` | Lists the skills and works out which effect plays when and where. |
| `engine.py` | Runs the effect engine and records its OpenGL calls. |
| `player.py` | Plays one entry and streams its frames. |
| `web/` | The page, which replays the frames with WebGL 2. |

Tests: `python -m unittest discover -s source/effect_viewer`
