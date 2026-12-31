# State of the project

Written 2026-12-31. For picking the work up again, by a person or by Claude. `README.md` explains how to use everything, `FORMATS.md` the file formats and
game rules, `FILETYPES.md` the kinds of files. This file has only what those do not say.

## Where it stands

Everything asked for so far is finished; nothing is half done and nothing is running.

- Readers and exporters for all important formats: models, textures, animations, faces, voices, sound, scripts, cutscenes, maps, physics, text, number tables.
- Web viewer (`viewer/`) with models, clothes, voices, cutscenes, pictures, and saving as `.glb` and `.blend`.
- Five shell scripts for the common jobs: `extract_all.sh`, `_heroes`, `_maps`, `_cutscenes`, `_text`.
- Start the viewer with everything: `python3 viewer/rof_view.py out/all out/high --scenes out/scenes_shine`

## What is in `out`

| Folder | Contents |
|---|---|
| `all` | all files in normal resolution (21 GB) |
| `high` | the heroes and their clothes in high resolution (5 GB) |
| `maps_shine`, `scenes_shine` | the current exports, with relief and shine (7 and 13 GB) |
| `names` | tables with names, from `rof_tables.py` |
| `maps`, `scenes` | older exports without relief and shine (`scenes` is 11 GB). Not needed if the `_shine` folders are used. Deleting them is the owner's decision |

`out/text` does not exist yet; `./extract_text.sh` makes it.

## Ideas that are open

None was asked for. Roughly from more to less useful:

- Behaviour of the bosses; exits of the maps (which map leads where)
- Exact formula for light and shine. The strength of the shine is an estimate (`rof_fsa.gloss`), and hair has an ordinary highlight instead of a stretched one
- Values of the lens flares (kind `flare`); columns of the tables that have no name yet
- Not tried: anything on Windows itself, the camera script for Blender in README step 11, all 110 GB of `extract_all.sh --high` (only its beginning was tested)

"Known limits" in `README.md` has the rest.

## Rules that were followed

- `0000.bin`, `0001.bin` and the `.exe` belong to the owner: only read them. The program was only analysed, never run, and no copy protection was touched.
- Scripts never overwrite an output file, and long exports go on where they stopped.
- What is a guess or an estimate is called that in the documentation.
- After a change, the export without new options must stay identical byte for byte, unless the change is meant to alter it.
- The folder is not a git repository. Copy files before larger changes.

## Tests (`dev/`)

They are for development only; the scripts do not need this folder. Run them from anywhere:

| Command | Checks | Good result |
|---|---|---|
| `python3 dev/default_glb.py [FOLDER]` | exports three models with the scripts in this folder, or in FOLDER with an older copy. Needs `out/all` | same three lines for both |
| `python3 dev/scene_test.py` | all cutscenes, without models | `BAD 0` |
| `python3 dev/script_test.py` | reads every script of the game | last line `Counter()` |
| `python3 dev/check_glb.py DIR` | finds damaged `.glb` files | `damaged` 0 |
| `python3 dev/readme_commands.py` | runs the commands of `README.md` in a temporary folder in the home folder, except the long ones | `ok 43 of 43`; if it is interrupted, delete `~/rof_readme_...` |
| `sh dev/browser/run.sh film4.mjs out/all --scenes out/scenes_shine` | drives the viewer in Chromium; `film4` plays a cutscene, `lay3` the layout, `cam2` the camera. Run it from the project folder | no `EXCEPTION`; writes pictures (`q0.png`...) to `dev/browser` |

The three lines of `default_glb.py` on 2026-12-31 began with `522d49b0`, `6c0830c3`, `4e1b5004`.
`snc.pkl` and `kinds.pkl` are the game's scripts and a list of file ids, taken from the archives for the tests.
Traps: with Python 3.14, scripts that use several processes need `if __name__ == '__main__':`. Exports need memory (up to 2 GB for each cutscene), so not more than 6 to 8 at the same time.
