# Resonance of Fate (PC) asset tools

Python scripts that read the game's archive `0000.bin` and turn its contents into ordinary files:
models, textures, animations, facial expressions, speech, music and text.

The scripts only read the archive. They never change it, never run the game, and never overwrite an existing file.

## What you need

- Python 3 with `numpy`, and `Pillow` for PNG textures: `python3 -m pip install -r requirements.txt`. If pip says that the environment is
  "externally managed", make your own first: `python3 -m venv .venv`, then `. .venv/bin/activate`. Or use the system's packages, on Ubuntu
  `python3-numpy` and `python3-pil`
- `0000.bin` in this folder. `0001.bin` is optional; it holds the high-resolution versions
- Disk space: unpacking everything makes about 55,000 files, 21 GB, from `0000.bin`, and 46,000 files, 110 GB, from `0001.bin`
- Two C libraries, already built for Linux (x86-64). On Windows build them yourself, see [Windows](#windows). To build them again you need `gcc` and `make`: run `make` in this folder, or `make slz` or
  `make cloth` for one of them. `make` builds only what is older than its source; `make -B` builds in any case
  - `librofslz.so` makes unpacking much faster. Without it the scripts still work, only slowly
  - `librofcloth.so` moves cloth and hair in cutscenes. Without it, use `rof_scene.py --no-physics`

## Windows

The scripts were written and tested on Linux. The DLLs below were built for Windows, but nothing has been run on Windows yet.

**The easiest way is WSL** (`wsl --install` in PowerShell as administrator). In its Ubuntu window everything here works as written, and the two `.so` files are ready to use.
Copy the archives into the Linux file system if you can; reading them from `/mnt/c` is slower.

**Without WSL** install 64-bit Python from python.org, then the packages: `py -m pip install -r requirements.txt`. The scripts need `librofslz.dll` and `librofcloth.dll` in this folder
instead of the `.so` files. Without the first one unpacking is very slow, without the second one you need `rof_scene.py --no-physics`. Choose one way to build them. All commands are for a terminal in this folder:

1. **Zig**, a C compiler that pip installs. You need nothing else:

   ```bat
   py -m pip install ziglang
   py -m ziglang cc -target x86_64-windows-gnu -O2 -s -shared -o librofslz.dll rof_slz.c
   py -m ziglang cc -target x86_64-windows-gnu -O2 -s -shared -o librofcloth.dll rof_cloth.c
   ```

   It also writes two `.lib` files, which you can delete.

2. **MSYS2** (msys2.org). Open "MSYS2 UCRT64" from the start menu; drive C is `/c` there. The Makefile makes `.dll` files on Windows:

   ```text
   pacman -S make mingw-w64-ucrt-x86_64-gcc
   make
   ```

3. **Visual Studio** or its Build Tools, with "Desktop development with C++". Open "x64 Native Tools Command Prompt". These two commands have not been tried:

   ```bat
   cl /O2 /LD rof_slz.c /Fe:librofslz.dll /link /EXPORT:slz_block
   cl /O2 /LD rof_cloth.c /Fe:librofcloth.dll /link /EXPORT:cloth /EXPORT:cloth_sizes
   ```

This shows whether Python finds both; it prints an error if one is missing or does not fit:

```bat
py -c "import rof_slz, rof_cloth; rof_cloth.library(); print('both work' if rof_slz._lib else 'librofslz.dll is missing or does not fit')"
```

- "cannot be loaded" usually means that Python and the DLL are for different processors. Both must be 64-bit x86; Python for ARM needs `-target aarch64-windows-gnu` with Zig.
- Type `py` instead of `python3` in the commands of this file. Commands with `for`, `awk` or `\` at the end of a line are for a Linux shell: use WSL or Git Bash.
  The `extract_....sh` scripts also need WSL; they were not tried in Git Bash.
  PowerShell and cmd do not replace `*.bin` by the file names. In PowerShell write `(Get-Item out\10404\0016_20000000_ffff4e25\*.bin)` instead.
- If Japanese text gives a `UnicodeEncodeError`, type `$env:PYTHONUTF8 = 1` in PowerShell, or `set PYTHONUTF8=1` in cmd, and try again.

## The scripts

| Script | What it does | Input | Output |
|---|---|---|---|
| `rof_list.py` | Lists the archive's entries | `0000.bin` | text or CSV |
| `rof_pack.py` | Extracts and unpacks everything, one kind of file, or one entry. Also searches the archive for a kind of file | `0000.bin` | folder of `.bin` files |
| `rof_fsa.py` | Reads models and textures | model or texture `.bin` | `.obj` + `.mtl`, `.dds`, `.png` |
| `rof_faa.py` | Puts skeleton, skin, textures, animations, expressions and speech into one file | model, animation and voice `.bin` | `.glb` (Blender) |
| `rof_blend.py` | Turns a `.glb` of a model into a Blender file. Runs inside Blender: `blender --background --factory-startup --python rof_blend.py -- MODEL.glb OUT.blend`. The viewer uses it | `.glb` | `.blend` |
| `rof_voice.py` | Shows the mouth movement and expression of a voice line | voice `.bin` | text |
| `rof_audio.py` | Converts speech, effects and music | voice or sound `.bin` | `.wav` |
| `rof_fca.py` | Reads collision shapes | collision `.bin` + model `.bin` | text or `.obj` |
| `rof_physics.py` | Reads physics bodies and joints (ragdolls) | physics `.bin` + model `.bin` | text or `.obj` |
| `rof_script.py` | Shows the scripts that run events, cutscenes and maps | script `.bin` | text |
| `rof_scene.py` | Exports a cutscene with its map, cameras, models, animations, speech, sound effects, music and subtitles | script `.bin` + `0000.bin` | text, or `.glb` (Blender) + `.wav` + `.srt` |
| `rof_map.py` | Exports one map or all maps with their own animations | `0000.bin` | `.glb` (Blender) |
| `rof_wear.py` | Finds the clothes of the heroes and puts them on. `rof_scene.py`, `rof_faa.py` and the viewer use it; it does nothing by itself | | |
| `rof_mix.py` | Places and mixes the sound of a cutscene. `rof_scene.py` uses it; it does nothing by itself | | |
| `rof_cloth.py` | Moves cloth and hair by the game's physics. `rof_scene.py` uses it; by itself it lists what is simulated in a model | model `.bin` | text |
| `rof_text.py` | Reads dialogue, menus, item names and credits in nine languages, from single files or all at once | text `.bin` or `0000.bin` | text or `.csv` |
| `rof_tables.py` | Writes items, recipes, enemies, character names and all number tables of entry 20 | `0000.bin` | `.csv` |
| `viewer/rof_view.py` | Shows extracted models, animations, sounds, pictures and cutscenes in a web browser | folder that `rof_pack.py --extract` wrote, and `0000.bin` for cutscenes | web page |
| `rof_slz.py` | Decompresses a single `.slz` file. `rof_pack.py --unpack` does this for you, so you rarely need it | `.slz` | unpacked file |

`rof_slz.c` is the source of `librofslz.so`, and `rof_cloth.c` that of `librofcloth.so`. `rof_glyphs.txt` is the character table that `rof_text.py` needs. Run any script with `--help` to see its options.
The scripts import each other, so keep them in one folder.

## Ready-made scripts for the most common jobs

Five small shell scripts call the Python scripts with sensible options. They only need `0000.bin` in this folder:

| Command | What you get | Where | Size |
|---|---|---|---|
| `./extract_all.sh` | All files of the game in normal resolution, unpacked but in the game's own formats, with names in `files.csv`. The viewer needs these. `--high` adds everything from `0001.bin` (110 GB more) | `out/all` | 21 GB |
| `./extract_heroes.sh` | Models of the three heroes and all their clothes, in high resolution (needs `0001.bin`); `--normal` for normal resolution | `out/high` | 5 GB |
| `./extract_maps.sh` | All maps as `.glb`, with relief and shine. `--list` shows them, `./extract_maps.sh out/maps_shine 15 83` writes only two | `out/maps_shine` | 7 GB |
| `./extract_cutscenes.sh` | All 157 cutscenes as `.glb` with relief and shine, `.wav` with English speech and `.srt` in nine languages; `--japanese` for Japanese speech | `out/scenes_shine` | 13 GB |
| `./extract_text.sh` | All text of the game, one `.csv` for each language | `out/text` | 22 MB |

- Each takes another folder as an argument, and `--help` shows all options. `--plain` leaves relief and shine out of maps and cutscenes.
- You can stop them with Ctrl+C. Run the same command again to go on: what is there already is skipped. Only the text starts again, which takes less than a minute.
- Cutscenes need up to 2 GB of memory each, and up to 6 are made at the same time. Use `--jobs 2` if memory is short.
- They are for a Linux shell. On Windows use WSL.
- To change something, open them in a text editor: each ends with the Python command that it runs. The rest of this file explains those commands.

To look at the files, run `./extract_all.sh` and then `python3 viewer/rof_view.py out/all`, see [Look at the files in a browser](#look-at-the-files-in-a-browser).

## Extract everything, or one kind of file

You do not need entry numbers for this:

```sh
python3 rof_pack.py 0000.bin --extract out/scripts --type script
python3 rof_pack.py 0000.bin --extract out/small --type image data --normal-only
```

Leave out `--type` to extract all files: `python3 rof_pack.py 0000.bin --extract out/all`. This needs about 21 GB, and 110 GB more if
`0001.bin` is there. `--normal-only` leaves out the high-resolution versions in `0001.bin`. `--entries 52-61` extracts only the entries with these numbers. The kinds are listed in step 1.

Each entry gets its own folder, for example `out/scripts/10404/`, and the files are always unpacked. If you stop the command, run it
again to continue: files that are already there are kept. Empty placeholders are left out.

### Which file is what?

Each `--extract` also writes `files.csv` into the output folder. It has one line for every extracted file in that folder: path, kind, size, the
scripts that can read it, and a name for models (see below). Open it in a spreadsheet, or search it, for example `grep ,model, out/all/files.csv`. For files without a listing:

```sh
python3 rof_pack.py --identify out/scripts
```

`--identify` takes files and folders and prints the same information. It looks at the contents, so most files can also be moved or renamed.

### What does a model show?

`rof_tables.py` writes `models.csv`, a list of the model files with the names of characters, enemies, weapons, items and maps. With `--names`, the pack script puts these names
into `files.csv`, and also behind the files that `--find` and `--identify` print:

```sh
python3 rof_tables.py 0000.bin out/names
python3 rof_pack.py 0000.bin 22005 --unpack --extract out/22005 --names out/names/models.csv
python3 rof_pack.py --identify out/22005 --names out/names/models.csv
```

Then for example `grep "Assault Wolf" out/22005/files.csv` finds the model. To add names to files that you already have, run the same `--extract DIR` command without an entry number again with
`--names`; nothing is extracted twice. The files keep their names, because the other scripts find them by the id in the name.

- One model can have several names: 5071 is used by all kinds of R-Commando. `part of` marks weapons, armour and other loose parts of an enemy.
- Enemies come from the tables; people and heroes come from the scripts that put them on a map or in a scene.
- Maps are shown as `map 131: Cranktown: Guild`, or only `map 20` if the game has no name for the place. Numbers from 20000 are battle maps; often many have the same name.
  A map and a person can have the same number: 20008 is a map in Lucia and Sullivan. The folder tells them apart (people are in a folder with `_20000000_`), so do not move the files out of their folders.
- Weapons and items have the names of all items that look like this. Weapons of enemies are marked `part of`.
- Models without a name are mostly things and pieces of people (hair, clothes). A few characters are missing too, because no script gives their number.

The largest kinds, in GB without and with the high-resolution versions: models 10 and 107, text 6 and 11 (it includes the fonts),
textures 1.5 and 7, sounds 2 and 3.

## Look at the files in a browser

The viewer in the folder `viewer` shows models with their textures and animations, shows pictures, and plays sounds, music, voices and cutscenes.

**The CSV files must exist first.** The viewer does not make them itself:

- `models.csv` has the names of characters, enemies, weapons and maps. `rof_tables.py` writes it. Without it everything works, but the list shows only numbers.
- `files.csv` tells the viewer which files there are. `rof_pack.py --extract` writes it into the output folder, with the names if you give `--names models.csv`.
  Without it the viewer does not start.

`./extract_all.sh` makes both, with all files of the game (21 GB). Then start the viewer:

```sh
./extract_all.sh
python3 viewer/rof_view.py out/all
```

To extract only the kinds of files that the viewer shows, run the commands yourself, in this order:

```sh
python3 rof_tables.py 0000.bin out/names
python3 rof_pack.py 0000.bin --extract out/all --normal-only --type model animation texture image sprites sound voice script --names out/names/models.csv
python3 viewer/rof_view.py out/all
```

`rof_tables.py` never overwrites files: if it says `File exists`, that folder has its tables already. Go on with the next command, or give a new folder.
If you extracted before without some of these kinds or without names, run the second command again: files that are there are kept, and `files.csv` is written anew.

Open the address that it prints, http://127.0.0.1:8000, and stop the viewer with Ctrl+C. `--port` changes the last number. For a first look a few entries are
enough: extract them to `out/22005`, `out/10404` and so on, and start the viewer with `out`. For the heroes extract entries 52 to 61: 52 to 60 are their models, 61 has their clothes.

The viewer lists high-resolution models only if they were extracted, and `--normal-only` leaves them out. You do not need all of `0001.bin`. This extracts the heroes and their
clothes (5 GB) to a folder of their own, because the viewer does not notice folders added inside `out/all`. Then tick "high-resolution versions" in the viewer:

```sh
./extract_heroes.sh
python3 viewer/rof_view.py out/all out/high --scenes out/scenes_shine
```

`./extract_heroes.sh --normal` takes the normal resolution instead (to `out/heroes`), without `0001.bin`. Both take another folder as an argument. You can stop it and run it again to continue.

- Search by name, number or entry. Copies of a file are shown once. The names come from `files.csv`; to use a newer `models.csv`, add `--names out/names/models.csv`.
- "relief" and "shine" turn the relief maps and the highlights off and on, in models, voices and cutscenes. The strength of the highlights is an estimate, and some models look greyer with them. "Save as" always includes both.
- Left mouse button: turn. Wheel: zoom. Right button: move. Double-click: turn around this point, useful in maps.
- Walking and running move the model; "follow" takes the camera along.
- Animations under "Its own" lie in the folder of the model or have its number. The others are from the same entry, or for heroes from their number range, and are shown because
  their bones fit: the lengths of the bones agree. Numbers are all the game files say about a movement.
- Four-channel music has two recordings; the buttons switch between them.
- "Scenes" shows the file name of each cutscene, such as `00000015_scene03`: the id of its script (the number of the map in hexadecimal), then the scene. `rof_scene.py --all` uses the same names. You can also search
  for words from the subtitles in all nine languages, or for a "phrase in quotation marks"; a click then starts the scene at that line. The subtitles are read from `0000.bin` when you first open "Scenes".
- "Clothes" appears beside the models of Zephyr, Leanne and Vashyron: choose an outfit (jacket, T-shirt or costume) and an item for each kind of garment, with the names from the game,
  also hair colour, lenses, glasses, belts and Leanne's headwear. An animation goes on when you change something. The heroes also wear the chosen jacket or T-shirt outfit when they speak in "Voices",
  and everything in "Scenes" ("chosen clothes" below a scene turns it off). Each new outfit means a new conversion of the scene, which stays in a folder `wear_..._shine` in the folder of the scenes (often
  25 to 140 MB for a scene). "heroes in high resolution" below a scene works with and without chosen clothes; it needs `0001.bin` beside `0000.bin`, and its folders are called `high_..._shine`.
  Folders `wear_...` and `high_...` without `_shine` are from an older version of the viewer, without relief and shine. They are not used any more.
  You can delete all these folders at any time. The choice is forgotten when you reload the page. This needs entry 61 and `0000.bin` (`--archive` if it is somewhere else).
- "Save as .glb" saves the model that you see, with its clothes and the chosen animation, for Blender and other programs.
  Relief maps (normal maps) and shine are in the file, as in the viewer. `rof_faa.py` puts them in with `--relief` and `--shine`.
  Reflections need something to reflect: in Blender choose Material Preview, or add lights or a picture of surroundings (World) for Rendered. The game makes its own
  picture of the surroundings while it runs, so there is none in its files. Where a surface shines and how sharply comes from the game, how strongly is an estimate.
- "Save as .blend" makes a Blender file of the same, with the textures inside. The button is there if Blender is installed. If the viewer does not find it, start it
  with `--blender` and the path of the program. Points without a mesh are hidden in the file; Alt+H in Blender shows them. Older Blender versions than yours cannot always open it.
- "Pictures" has the files with textures only and the PNG files: logos, loading screens, menu graphics, tutorial pages and the heroes' clothes. Most textures are inside
  the models: choose a model and click "Textures". Click a picture to see it in full size, and "save" to get it as PNG. Relief maps (normal maps) come last.
  Five pages hold many small pictures; "outline the single pictures" shows where each one lies.
  Click an outlined picture to save it as PNG, or "save all ... as ZIP" for the whole page. They are cut in the full size of the page and keep their transparency.
- "Voices" shows who speaks, the language and the scene, and you can search for all of them. The speaker's face moves with the line, with the expression from the game's
  table. "face" lets another person say the line, or only plays the sound. The speaker is known for about 95% of the files; the others are sound only.
  The face needs the model of the speaker in the folders. Without it you hear the sound, and `--names` still gives the name.
- Cutscenes play with the camera, sound and subtitles of the game. "game camera" off lets you look around while the scene runs. Speech is English or Japanese,
  subtitles are in nine languages. The search also finds the people in a scene.
- The first time, a cutscene has to be converted, which takes from 15 seconds to some minutes. The result is kept in `viewer/scenes` (25 to 140 MB for most scenes, with high-resolution heroes up to twice as much or more), or in the
  folder that you give with `--scenes`. You can
  delete the folder at any time; do so if a newer version of the scripts makes better scenes.
- To avoid the waiting, convert all cutscenes beforehand, see below.
- Cutscenes are read from `0000.bin` in this folder; `--archive` gives another place.
- The viewer converts other files when you click them and writes nothing else to disk. Only your own computer can reach it. It works without the internet: `viewer/three` holds
  the needed files of [three.js](https://threejs.org) 0.188.0 (MIT licence, see `viewer/three/LICENSE`).
- The light is simple, and water and glow are only similar to the game, as in the `.glb` files.

### Convert all cutscenes beforehand

This is optional. The first command writes all 157 scenes with English speech, the second one starts the viewer with them, and they open without conversion:

```sh
./extract_cutscenes.sh
python3 viewer/rof_view.py out/all --scenes out/scenes_shine
```

The script runs `python3 rof_scene.py --all out/scenes_shine --models 0000.bin --relief --shine` with subtitles in all languages.

- It needs about 13 GB and took about a quarter of an hour on a computer with 16 threads. You can stop it with Ctrl+C and go on later with the same command. `--jobs 2` needs less memory.
- For Japanese speech, `./extract_cutscenes.sh --japanese` writes a second set into the folder `ja` inside the first one, which needs the same space again.
- `./extract_cutscenes.sh --plain` leaves out relief and shine and writes to `out/scenes` (11 GB). The viewer plays scenes in its folder as they are, so these stay plain.
- Scenes that are missing are still converted when you click them, and are added to the same folder.
- The viewer still needs the scripts in `out/all` (kind `script`), because they give it the list of scenes.

## Extracting assets, in order

Run these from this folder. Entry 10404 is used as the example because it has characters and animations.

### 1. See what is in the archive

```sh
python3 rof_list.py 0000.bin --csv > list.csv
```

Each row is one entry. The entries have no names, only numbers. To find all files of one kind instead, for example all text:

```sh
python3 rof_pack.py 0000.bin --find text
```

The kinds are `model animation texture voice sound text collision physics image data script sprites flare shade shaders placeholder other`, or `all`.
[FILETYPES.md](FILETYPES.md) explains them.

Entries with `1` in the `file` column are in `0001.bin`. 345 entries are empty placeholders that
start with `Dumm`.

#### High-resolution versions

`0001.bin` holds high-resolution versions of 990 entries. Add 100000 to the entry number to get one: 110404 is the
high-resolution version of 10404. Always give `0000.bin` in the command; the script finds `0001.bin` next to it.
The files inside have the same names, so every step below works the same way. Textures are usually four times as wide and
high. The text is identical.

### 2. Extract and unpack an entry

```sh
python3 rof_pack.py 0000.bin 10404 --unpack --extract out/10404
```

Always use `--unpack`; the other scripts cannot read compressed files. The listing it prints shows how each file starts, and `files.csv` in the
output folder names the scripts for each file.
File names are `POSITION_TYPE_ID.bin`. The type tells you what a file is ([FILETYPES.md](FILETYPES.md) has the full list):

| Type in the name | Content | Next step |
|---|---|---|
| `00240000` | Model, with textures | 3 and 4 |
| `001c0000` | Textures, or text if the listing shows `dcm` | 3 or 7 |
| `00280000` | Animation | 4 |
| `00600000` | Sound or voice | 5 and 6 |
| `00000000` to `00000004` and a few similar | Small sounds, if the listing shows `CAA` | 5 |
| `002c0000` | Collision shapes | 8 |
| `00380000` | Physics bodies and joints | 9 |
| `80000000` | Script | 10 |
| `10000000`, `00180000` | Text, if the listing shows `dcm` | 7 |

Some entries are one single file instead of a package. They are saved as `ENTRY.bin`. Most of these are music.

174 entries have several parts, one after the other. The first part goes to the folder you give, the others to
`part0001`, `part0002` and so on inside it.

### 3. Textures and still models

```sh
python3 rof_fsa.py out/10404/0004_20000000_00004e25/0000_00240000_00014e25.bin --textures out/textures
python3 rof_fsa.py out/10404/0004_20000000_00004e25/0000_00240000_00014e25.bin --obj out/character.obj
```

Skip this step if you only want animated models; step 4 includes the textures.
If a script reports `textures not in these files`, add the files that may contain them with `--also FILE...`.

### 4. Animated models

Match an animation to its character by the last four digits of the folder name: animations in `..._ffff4e25`
belong to the model in `..._00004e25`. This was right in 98 of 107 tests. The script warns you if the skeletons differ.

```sh
python3 rof_faa.py out/10404/0016_20000000_ffff4e25/*.bin --model out/10404/0004_20000000_00004e25/0000_00240000_00014e25.bin --glb out/character.glb
```

A hero in clothes of your choice, with item numbers from `clothes.csv`; the model and the clothes are read from the archive. You can add animations and voices as above:

```sh
python3 rof_faa.py --wear 577,635 --archive 0000.bin --glb out/zephyr.glb
python3 rof_faa.py --wear 577,635 --high --archive 0000.bin --glb out/zephyr_high.glb
```

`--high` takes the high-resolution versions, which are in `0001.bin`.

Open the result in Blender with File > Import > glTF 2.0. Mouth shapes and expressions should appear as shape keys.
The speed is 60 frames per second: cutscenes play one animation frame per scene frame, and the recorded speech gives about 59 scene
frames per second (measured on 1,058 lines). `--fps` changes the speed.

### 5. Sounds and music

```sh
python3 rof_pack.py 0000.bin 28265 --unpack --extract out/28265
python3 rof_audio.py out/28265/*.bin --wav out/voices
python3 rof_pack.py 0000.bin 21 --unpack --extract out/music
python3 rof_audio.py out/music/00021.bin --wav out/music
```

Music has 1, 2, 4 or 6 channels. Six channels are 5.1 surround. Four channels are two stereo pairs;
`--pairs` saves them as two stereo files.

### 6. A character that speaks

Expressions come from a table in entry 20, so extract that once:

```sh
python3 rof_pack.py 0000.bin 20 --unpack --extract out/20
python3 rof_voice.py out/28265/0001_00600000_42584e38.bin --table out/20/0003_00020000_00000003/0062_00020000_0000003e.bin
python3 rof_faa.py --model out/10404/0004_20000000_00004e25/0000_00240000_00014e25.bin --glb out/speaking.glb --voice out/28265/0001_00600000_42584e38.bin --table out/20/0003_00020000_00000003/0062_00020000_0000003e.bin
```

The `.glb` has no sound. Add the matching `.wav` from step 5 in Blender's video sequencer at the animation's first
frame, and both run together. The name of the voice file tells who speaks:

- Outside cutscenes, the last four digits are the model number of the speaker in hexadecimal: `..._42584e38` is 4e38 = 20024, Antourion (see `models.csv`).
- In cutscenes, the script names the speaker (`rof_scene.py SCRIPT --scene N`).
- Entries 27000 to 28999 are Japanese, 29000 to 30999 English. In the entries of cutscenes every line is there twice, first Japanese, then English.

The viewer finds all this by itself.

### 7. Text

```sh
python3 rof_pack.py 0000.bin 10034 --unpack --extract out/10034
python3 rof_text.py out/10034/*_10000000_*.bin --lang en
python3 rof_text.py out/10034/*_10000000_*.bin --csv out/10034.csv
```

To get all text of the game at once, use `./extract_text.sh` or the command behind it. It reads `0000.bin` directly, because the text files need 6 GB when they are extracted (each has its own font):

```sh
python3 rof_text.py --archive 0000.bin --all out/text
```

This writes a table for each language: `en.csv`, `ja.csv` and so on, together about 200,000 messages with their file and number. `other.csv` has a few hundred short texts whose language is not clear.
Copies of a file are left out. `--lang en` writes only English.

The `.csv` opens in a spreadsheet and has the file, message number, language and text. The languages are
`ja en fr de es it ko zh-Hans zh-Hant`. Entry 20 has the names of items, enemies and so on, one file per language:

```sh
python3 rof_text.py out/20/0014_*/*.bin --csv out/names.csv
```

For items there is more: prices, stats and recipes. This command reads `0000.bin` directly:

```sh
python3 rof_tables.py 0000.bin out/tables
```

It writes `items.csv`, `clothes.csv` (which file of entry 61 belongs to which item), `recipes.csv`, `enemies.csv` (health of the body and up to 8 parts), `characters.csv` (names by character number), `models.csv` (names by model file) and all tables as plain numbers in the
folder `raw`. `--lang de` gives German names. The health is the value in the table; the game multiplies it by 1 to 5 (table `3/16`, the difficulty, see below).
The level is computed with the formula of the program. Negative damage belongs to medicine and probably heals. `enemies.csv` also has other
targets, such as drums and switches. `character` is the number in `characters.csv`,
not a model file. `model` is the model of the body: 5067 is `000013cb`, and the file has `000113cb`.
`enemy_parts.csv` has the hardness, the resistances and the drops of each body and part. `x` values multiply the damage: 3 is weak, 0.5 is resistant, below 0 probably heals.
`enemy_attacks.csv` has the attacks with their kind, damage and status effects. The last three columns are used by the enemies when they choose (see "What enemies do" below): `area radius` is the area in which they
count other targets, `spares no friends` marks attacks that also count other enemies and the attacker itself as hit, and beyond `range` x `weak choice beyond range x` the attack counts only a tenth.

`battles.csv` says which enemies stand where and when: one line for each group that a battle can use. `battle_enemies.csv` has each enemy of a group. The columns:

- `place`, `level`, `hex x`, `hex y`: the map, and for battles on the world map the Level and the hex.
- `when`: `mission` (the mission in the column `mission` is active), `story` (from `from` up to, not including, `until`; 3000 is the start of chapter 3, 99999 has no end), `normal` (nothing else fits), `arena` (`from` is the
  arena rank; at every fifth rank the third fight is fixed). The program looks for them in this order: mission, story, normal.
  `other` is a second battle of the same map, or one in the Arena map, that these rules never choose. `unknown` is a group that no table names. How the game uses these two was not found.
- `time`: empty means all day. Only 34 of the 399 battles differ between day (5:30 to 16:30) and night.
- `variant`: the program takes one of the variants at random.
- `active enemies at most`: the limit on Normal; the difficulty multiplies it (table below). It is 1, 2 or 3.
- `leaders`: the enemies that the group marks. `reward` and its chance belong to the whole group; the program lowers a chance below 100 by up to a third.
- `chance to be there %` and `chance to come back %`: an enemy can be missing from the start; a dead one can return when you change the map (0: it stays dead).
- `start 1` to `start 6`: the place and the angle of the enemy, one for each side from which you can enter. Empty means the same as `start 1`.

Difficulty: the menu shows the levels you have finished and the next one.

| Level | 1 Normal | 2 Hard | 3 Advanced | 4 Professional | 5 Masochist | 6 Extreme | 7 Beyond | 8 Legendary | 9 Ultimate | 10 Zenith |
|---|---|---|---|---|---|---|---|---|---|---|
| Enemy health and attack damage x | 1 | 1.2 | 1.4 | 1.6 | 1.8 | 2.1 | 2.4 | 2.7 | 3 | 5 |
| Active enemies x | 1 | 1.5 | 2 | 2.5 | 3 | 3.5 | 4 | 4.5 | 5 | 5.5 |

`Active enemies` multiplies a limit of each battle: how many enemies can have a turn to act at the same time (rounded up, at most 16). The next part says what they do with it.

What enemies do. This was read from the program; the game was never run, so nothing here was watched in a fight. Distances are in the units of the maps, times in seconds.

- **Turns.** Enemies do not act one after the other. An enemy needs a right to move or a right to attack, and `Active enemies` is the number of rights. It gives a right back when it no longer needs it, or after 6 seconds.
  Free rights go to enemies that want to attack first, then to those that want to move. Among them the winner has the best target score, is close to the hero you control (nothing is left of the score at 3000) and has attacked less
  often than the others. An enemy whose chosen weapon heals comes before all others.
- **What it notices.** Heroes within 3000 with nothing in between. A hero once noticed is not forgotten, whatever the distance.
- **Target and weapon.** It gives every pair of weapon and hero a score and takes the best: expected damage (with the resistances) and status effects, divided by the health the hero has left, times 10 if it kills,
  divided by the square of the distance. So near and weak heroes are preferred. Heroes it cannot reach, and weapons without bullets, come last. Damage to other enemies in the area lowers the score, damage to itself 10 times as much.
  While you attack an enemy that is already hurt, the others prefer the hero you control. Weapons with negative damage are used on enemies (or itself) that lost at least 10 health.
- **Order of actions.** It does the first of these that is possible: turn a part towards you as a shield (when you attack it and it is badly hurt or has no bullets); go to an exit of the map (tried once a minute, only on maps with exits); pick up a dropped item nearby;
  go behind cover (only one kind of enemy, the Shocker class); step back until it is out of its own blast (1.3 x `area radius`); attack; hold its place, if it has the order to; walk around an obstacle;
  walk to the target until it is in range; keep away from the hero you control; turn to the target; wait. Some bosses and special enemies have their own list.
- **Attack.** In range and in view it starts to charge and turns to the target. When the charge is full it waits for a right to attack, then fires. It stops when the target changes, leaves the range or is hidden.

The experience for damage is divided by the health factor, so the higher health alone gives no more experience. The drop chances do not use the level.

Item drops in the program: the normal and the rare drop of a body or part are rolled separately, so both can fall. Each body and part drops once: the body when the enemy dies, a part when it is destroyed.

    normal: chance x item drops x terminal
    rare:   chance x (item drops x terminal + combo)

- `item drops` is the factor of the worn items of the character with the last hit (Lucky Charm 1.2, EXP Trainer 0.8).
- `terminal` is 2 with the terminal effect "Item Drop Rate" (normal) or "Rare Item Drop Rate" (rare), otherwise 1. The effect "Item Drop Rate x1.5" also has 2 in the table.
- `combo` depends on the hits in a row, with less than 3 s between them: 0 below 150 hits, 0.03 at 150, rising to 0.06 at 399, and 0.1 from 400.
- A chance of 100 always falls and a chance of 0 never falls. The roll makes every other chance up to 1 point higher: 50 % is 51 %.

A Smackdown can also release chips, for most enemies the Silver Chip and the Gold Chip. Each hit has a chance of 10 % + 3 % per charge level (at most 80 %) for silver and a tenth of that for gold,
multiplied by the same worn item and terminal factors. One Smackdown gives at most 20 silver and 5 gold.
`charge_levels.csv` has for each charge level what it multiplies and the bonus that each hero gets with each type of weapon, and the experience that this weapon level needs.
`status_effects.csv` has the time, the damage and the speed factors of each status effect. The names of 6 to 11 are not from the game; they say what the values do.

How the program computes the damage of one hit:

    amount = (damage + random 0 to 1 x random extra damage) x attacker x shot
    hit    = amount x (1 - hardness / 100 x "for soft targets" / 100) x resistance x charge x bonus x random 0.9 to 1.1

`attacker` is 1 for your characters and for enemies the factor that also multiplies their health (table `3/16`). `resistance` is the `x` value for the kind of damage.
`shot` is 1 for your characters; a few attacks set another value. Status effects and worn items multiply the hit too.

`charge` is for machine guns only: 1 + 1.1 x (charge level - 1), so 10.9 at level 10. Handguns multiply the HP break instead (1 + 1.5 x (level - 1)), thrown items the chance to knock down
(1 + 0.5 x (level - 1)). `bonus` is the factor of "Damage Up". While the hero charges, every level can give a bonus. A hero holds up to 3 bonuses of different types; a new one of the same type
replaces the old one. Before the shots, the program decides for each bonus with its chance if it works. What the bonuses do:

| Bonus | Effect in the program |
|---|---|
| Knockdown Rate Up | multiplies the chance to knock down |
| Penetration | hits the part in front, the parts on the opposite side and the body; without it a hit on a part does not reach the body |
| Damage Up | multiplies the damage |
| Stun | every body or part that takes damage adds 1.5 seconds to the stun time, up to 5 seconds |
| Full Scratch | a hit that does damage counts as the full health of the body or part. `full scratch x` in `enemies.csv` is the chance that the enemy lets it work; 0 is immune |
| Ailment | multiplies the chance of status effects |
| Charge Cancel | sets the charge of the enemy to 0 for all its targets |
| Hyper Damage | hits the body and all parts in all 16 directions, each once |

`knockdown x` in `enemies.csv` multiplies the chance to knock down. `stun by a hit on the body` is "no" for enemies that only a hit on a part can stun.

Status effects in the program:

| Effect | Time | What it does |
|---|---|---|
| Poison | 15 s | 1 % of full health each second as direct damage |
| Burning | 15 s | 2 % of full health each second as scratch damage; ends freezing and oil |
| Freezing | 15 s | speed 0; ends burning |
| Electrocution | 15 s | charge speed x 0.25 |
| Stun | 1.5 s for each hit body or part, up to 5 s | the target cannot act (many actions check for it) |
| Oil | 15 s | speed x 0.6, charging x 0.36 (both factors count); takes double fire damage; burning is 100 times as likely |
| Sonic Chug | 60 s | speed x 1.5 (the text of the item says double) |
| Anti-Damage, Anti-Heat, Anti-Ice, Anti-Bolt, Anti-Toxin | 60 s | half damage of that kind; the item Anti-All gives all five |

Effects 6 to 10 are in the tables, but no attack or item causes them. Effect 11 (charge speed x 1.5) has an attack, but no item uses it. The Cure Kit removes effects 0 to 10.

The time is game time: it runs slower in slow motion. A new hit with the same effect starts the time again; only stun adds up. Resistances change the damage; each tick does at least 1 before them.
The chance is that of the shot x the "Ailment Rate" bonus x the factor of the target. Burning a frozen target or freezing a burning one is 10 times less likely.
Scratch damage never kills: it moves health into a second counter. Direct damage takes health away and clears that counter.

For `rof_text.py`, keep the file names that `rof_pack.py` gives, because they are used to tell the language. The game stores pictures of
letters, not character codes, so `rof_text.py` recognises them with `rof_glyphs.txt`. A rare character can be wrong.

### 8. Collision shapes

These are the invisible spheres, boxes and capsules that the game tests for contact. The first command lists them, the
second writes them as meshes, placed on the model from the same folder. The third writes that model:

```sh
python3 rof_fca.py out/10404/0002_20000000_000013a2/0001_002c0000_000113a2.bin
python3 rof_fca.py out/10404/0002_20000000_000013a2/0001_002c0000_000113a2.bin --model out/10404/0002_20000000_000013a2/0000_00240000_000113a2.bin --obj out/collision.obj
python3 rof_fsa.py out/10404/0002_20000000_000013a2/0000_00240000_000113a2.bin --obj out/collision_model.obj
```

Open both `.obj` files together to compare them.

### 9. Physics

These files describe how a character collapses or how an object tumbles: solid bodies attached to bones, and joints
between them. The commands work like those in step 8:

```sh
python3 rof_pack.py 0000.bin 22094 --unpack --extract out/22094
python3 rof_physics.py out/22094/0000_20000000_00001389/0002_00380000_00011389.bin
python3 rof_physics.py out/22094/0000_20000000_00001389/0002_00380000_00011389.bin --model out/22094/0000_20000000_00001389/0000_00240000_00011389.bin --obj out/physics.obj
```

The `.obj` holds the bodies. The joints are only in the list.

### 10. Scripts

A script is the program that runs an event, a cutscene or a map. The first command shows it as readable steps, the second
lists the models, animations, sounds and voices that it names:

```sh
python3 rof_script.py out/10404/0000_80000000_000026fe.bin
python3 rof_script.py out/10404/0000_80000000_000026fe.bin --uses
```

The listing shows calculations, conditions, jumps and calls in full. Most game commands have the name that the
developers gave them. A name that ends in `?` is a guess, and `cmd_` with a number means unknown. In cutscenes, `{480 to 600}` shows
the frames in which an action runs. `FORMATS.md` explains the variables and the main actions. The ids that
`--uses` prints are the last part of the file names that `rof_pack.py --find` shows. For models,
add 10000 (hexadecimal): model `000001f8` is the file `..._000101f8.bin`.

### 11. A complete cutscene

The first command unpacks an entry with cutscenes, the second lists the scenes in its script, the third shows what is in scene 3, and the
last writes it:

```sh
python3 rof_pack.py 0000.bin 10028 --unpack --extract out/10028
python3 rof_scene.py out/10028/0000_80000000_00000015.bin
python3 rof_scene.py out/10028/0000_80000000_00000015.bin --scene 3
python3 rof_scene.py out/10028/0000_80000000_00000015.bin --scene 3 --glb out/scene3.glb --models 0000.bin
```

Set Blender's frame rate to 60 before you import the file. It holds every camera, a `camera on screen` that follows the one the game
shows, the map, the models, an arrow for each light, sound or other object, and lines for the paths. An object that never moves has no line.

`--models` reads the map, the models, their textures and their animations from the archive; you need not extract them first. Models move, change
their expression, hold on to each other and disappear as the script says. The scenes measured with their map took up to 45 seconds and 8 to 95 MB.
Without `--models` you get the cameras, arrows and paths only.

The map is everything below the node `map`. Its number comes from the name of the script file (`..._00000015.bin`), so keep that name, or give the
number with `--map 15`. `--map none` leaves the map out. Clouds, lamps and other things that move by themselves move, and doors, chairs or
lights that the script moves or hides do so too. Some maps move their lights with the time of day. The script does not contain the time, so the
export uses noon; `--hour 20` sets another hour. The signs at the exits (`MAPEXIT...`) are there with size 0, because the game turns
them on only for the player.

If someone speaks in the scene, their mouth and expression move with the line. You also get `out/scene3.wav` (stereo) with the sound of the
scene: speech, sound effects, footsteps, the background sound of the map, and music. Sounds in the scene get quieter with distance and move
between left and right, as seen from the camera on screen. `--no-effects` leaves out effects, footsteps and background, `--no-music` the music.
Cloth and hair move by the game's own physics, with the wind of the map and of the script; `--no-physics` leaves them as the animation has them.
`--tracks` writes `out/scene3_speech.wav`, `_effects.wav` and `_music.wav` instead, so that you can set their volumes yourself.

In Blender, add the `.wav` in the video sequencer at frame 0, the start of the animation, because a `.glb` cannot hold sound. The speech is
English; `--speech ja` gives the Japanese voices and `--speech none` leaves the speech out.

`out/scene3.srt` has the English subtitles. A video player shows them if the file has the same name as the video that you render. For other
languages use `--subtitles`, for example `--subtitles ja en`, which writes `out/scene3.ja.srt` and `out/scene3.en.srt`. `--subtitles none` writes none.
The languages are the ones of step 7. The times are those of the game, which shows some subtitles at another moment with `--speech ja`.
Keep the name of the script file: it tells which text belongs to it.

To write all scenes with one command, use `--all` and a folder. Without a script it takes every script in the archive:

```sh
python3 rof_scene.py out/10028/0000_80000000_00000015.bin --all out/scenes --models 0000.bin
python3 rof_scene.py --all out/scenes --models 0000.bin
```

The files are called `00000015_scene03.glb`, `.wav` and `.srt`: the id of the script, then the number of the scene. All other options work too and
count for every scene. The whole archive is 157 scenes and 11 GB; it took 11 minutes on a computer with 16 threads. Ctrl-C completes the scenes in progress and stops. Run the same command
again to go on: scenes whose `.glb` is there are skipped, so use a new folder for other options. If a scene fails, the others go on, and the
end of the output lists what is missing. `--jobs 2` works on fewer scenes at the same time and needs less memory (default: half of the processor's
threads, at most 6). If the program is killed, a folder `unfinished_...` can stay; delete it.

To give the heroes other clothes, add `--wear` with item numbers from `clothes.csv`, which `rof_tables.py` writes:

```sh
python3 rof_scene.py out/10028/0000_80000000_00000015.bin --scene 3 --glb out/scene3_dressed.glb --models 0000.bin --wear 577,635,865
```

An item belongs to one hero and one outfit (jacket, T-shirt or costume), so the numbers decide which outfit each hero wears; what you leave out is the first item of its kind, without glasses and headwear.
It also works with `--all`. With `--high` the dressed heroes are in high resolution, which needs `0001.bin` beside `0000.bin`; the map and everyone else stay as they are. The file gets much larger
(149 instead of 98 MB for this scene). Some scenes use special models of the heroes, such as Leanne in her pig shirt; these keep their clothes.

`--relief --shine` adds relief maps (normal maps) and shine for Blender, also with `--all`. The files get larger (159 instead of 99 MB for this scene) and need more memory
while they are made: that scene took 1.9 GB, so use a smaller `--jobs` if memory is short. The sound and the subtitles are the same. The viewer can play these files too, and then shows relief and shine:
give it their folder with `--scenes`. The scenes that the viewer converts itself have them too.

To use any other model, extract it and add `--use ID=FILE`, with the model id that the
listing shows: `--use 000001f8=other.bin`. It must have the same bone names. In file names, a model's id is 10000 (hexadecimal) higher:
model `000001f8` is the file `..._000101f8.bin`.

glTF cannot store a moving angle of view, so each camera only has the angle of its first frame. All angles are in the camera's
custom properties `view_frames` and `view_degrees` (horizontal). This Blender script should put them on the cameras. It has not been tried:

```python
import bpy, math
for o in bpy.data.objects:
    if o.type == 'CAMERA' and 'view_frames' in o:
        o.data.sensor_fit = 'HORIZONTAL'
        for frame, angle in zip(o['view_frames'], o['view_degrees']):
            o.data.angle = math.radians(angle)
            o.data.keyframe_insert('lens', frame=frame)
```

### Maps

`./extract_maps.sh` writes all maps with relief and shine. The commands behind it:

```sh
python3 rof_map.py 0000.bin --list --names out/names/models.csv
python3 rof_map.py 0000.bin out/maps_shine 15 83 --names out/names/models.csv --relief --shine
```

The first command lists the maps, the second writes two of them. The ids are hexadecimal, as in the names of the cutscenes. Without ids it writes all of the 528 maps, except those that are empty.
Leave out `--relief --shine` for smaller files. Maps that are in the folder already are skipped, so use a new folder for other options. You need not extract anything first.
Lights are not exported: light the map yourself. Ids from `00020000` on are parts of the map with the same last four digits.

## Messages you may see

| Message | Meaning |
|---|---|
| `not a text file`, `not a sound file` | The file has another type. Check the table in step 2 |
| `the model has none of the nodes` | The model beside the collision file does not always fit (158 of 3,826 files). Its shapes can only be listed |
| `exists with another size and was kept` | A different file is already there under this name. Remove it yourself, or choose another folder |
| `File exists` | The output is already there. Choose another folder or remove the old one yourself |
| `entry N is stored in 0001.bin, which is not here` | Copy `0001.bin` next to `0000.bin` |
| `the model has no meshes and the animations do not move it` | The file is only a helper, for example a camera position |
| `this animation is probably for another character` | Check the number match in step 4 |

## Known limits

- Models with clothes and animations, a weapon and a map were opened in Blender 5.0 and looked right. One cutscene was opened there too and looked right; the others were checked with separate test code only.
- Shine (`--shine`, "Save as .glb", "Save as .blend"): the strength is an estimate, because the game's formula was not found. If something shines too much or too little in
  Blender, change "IOR" of its material. Hair has an ordinary highlight instead of the game's stretched one.
- Apart from that, a model's surface settings are simplified to one colour texture. Which texture that is, is a guess. Holes, transparency and one-sided surfaces are
  exported. Light beams and flames, which the game adds to the picture, become transparent surfaces, because glTF has nothing closer.
- About 6% of texture references point to files that were not found (counted in the first part of each entry of `0000.bin`).
- Text: capital letters in the decorative title font also stand for its small capitals. Control codes such as colours
  are left out unless you use `--codes`; the meaning of most is not known.
- Not exported: `meshWave`, the game's water ripples (75 in 53 models). On the large water surfaces they move the surface by about a tenth of a unit
  at most (calculated, see `FORMATS.md`), too little to see. Everywhere else the game draws them into a texture while it runs, and glTF cannot hold a texture that moves.
  The small flat squares that carry these ripples (such as `NormalMapGenerator`) are hidden by the game, so the exports leave their mesh out and keep only the empty node.
  Models and scenes exported before this was added still have the squares; hide them or export again to a new folder.
- Bone constraints (46, mostly sleeves) are not exported either, but nothing is lost:
  the normal tracks of the same bones already hold their result, see `FORMATS.md`.
- Scripts: under 1% of the lines in the listings are commands without a known name, but the meaning of many values is not known. Scripts can be read, not changed.
- Scene paths: the direction in which a camera rolls is a guess, and so is the use of the 36 mm film width for the horizontal angle of view. Without `--models`, lights,
  map parts and wind that the script takes from the map stand at 0, 0, 0, because their position is only in the map. With it, this is so for the few that the map does not have. Camera shake, blur, light and fade effects are not exported.
- Maps in scenes: lights are arrows, so light the scene yourself. It is not known at which point the map's own movements are when a scene starts; the export starts
  them at their beginning. Fog, weather and other effects are not included.
- Subtitles: a line can end before its English voice does, or overlap the next one; the script has it that way. Colours and icons are left out.
- Sound of scenes: the volumes are those of the game with all volume settings at 0 dB; the game's own default is not known. The listener is assumed to be
  the camera, every floor sounds like the program's default floor, and the order of the channels in 4- and 6-channel files is assumed.
  Not included: footsteps that the game adds by itself when a character walks, and music that was already playing before the scene.
- Cloth and hair: the calculation was read from the game's code and never compared with the running game. The wind has
  the game's strength and direction, but its gusts are random: in the game they differ from the export. Where a map's wind changes by itself, the
  export starts it at its beginning, like the map's other movements. Bones without an animation track start from the model's rest pose, which is an assumption.
  One creature model (`000113a4`) has parts that keep trembling. `rof_faa.py` files have no physics. Scenes exported before physics or wind was added do
  not have them: export them to a new folder, because `--all` skips scenes that are there already.
- Scenes with models: for 154 of 1,408 spoken lines the script
  does not say who speaks; they are only in the `.wav`. Nine lines have no voice file. One animation changes into the next
  at once, as in the game: no scene asks for blending. Parts of a model that the script hides separately stay visible.
- The shine on eyes and lips is a thin, clear film with a sharp highlight. Its colour and opacity are the game's; the smoothness is chosen. You only see the highlight if there is light,
  and without light the film makes eyes slightly darker. Its fine bumps are left out. A few other effects that the game draws while it runs, such as rings on water, are invisible.
- Large water surfaces are smooth, grey, 85% opaque mirrors. In the game the water mirrors a picture of the surroundings that the game makes while it runs. The opacity is about
  the game's; the brightness and smoothness are chosen, so change them as you like. A mirror needs something to reflect: without light and a background it looks dark.
- The speed at which one mouth pose fades into the next is not proven.

`FILETYPES.md` helps you recognise files. `FORMATS.md` describes the file formats.
