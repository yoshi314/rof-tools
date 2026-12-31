# File types

How to tell what a file from the archive is. `python3 rof_pack.py --types` prints a short version.

## Four ways to find out

1. **Let the script tell you.** Every `rof_pack.py ... --extract DIR` writes `DIR/files.csv` with the path, kind, size and scripts of each file.
   `python3 rof_pack.py --identify PATH` prints the same for files or folders that you already have. If a file of the kind `data` or `shade` is renamed,
   it shows as `other`, because only the type number in the name tells it apart.
2. **From the name.** `rof_pack.py` names files `POSITION_TYPE_ID.bin`. In `0000_00240000_00014e25.bin` the type is
   `00240000`: a model.
3. **From the first four bytes.** `head -c 4 FILE | xxd`. This is the surest way, because some type numbers are used for
   several kinds. Many tags start with a space, for example ` FSA`.
4. **From the printed list.** `python3 rof_pack.py 0000.bin 10404 --unpack` shows the kind of each file at the end of the line.

## Kinds you can open

| Kind | First bytes | Usual type number | What it is | Script | In `0000.bin` | In `0001.bin` |
|---|---|---|---|---|---|---|
| `model` | `FSA` | `00240000` | 3D model with its textures | `rof_fsa.py`, `rof_faa.py` | 8,505 | 8,497 |
| `animation` | `FAA` | `00280000` | Movement for a model | `rof_faa.py` | 11,013 | 10,199 |
| `texture` | `FIA` | `001c0000`, or a single file | Textures without a model | `rof_fsa.py` | 552 | 442 |
| `voice` | `86 00 00 00` | `00600000` | Speech with mouth movement | `rof_voice.py`, `rof_audio.py` | 8,053 | 2,827 |
| `sound` | `CAA` | `00600000`, small numbers, or a single file | Sound effect or music | `rof_audio.py` | 18,881 | 16,245 |
| `text` | `dcm` | `10000000`, `00180000`, `001c0000` | Dialogue, menus, names, with a font | `rof_text.py` | 818 | 719 |
| `collision` | `FCA` | `002c0000` | Invisible spheres, boxes and capsules that the game tests for contact | `rof_fca.py` | 3,826 | 3,826 |
| `physics` | `01 00 00 00`, then `DRHC` | `00380000` | Solid bodies and joints of falling characters and loose objects | `rof_physics.py` | 2,782 | 2,782 |
| `script` | `SNC-` | `80000000` | Program that runs an event, cutscene or map | `rof_script.py`, `rof_scene.py` | 171 | 170 |
| `image` | `89 50 4e 47` | `00020000` | Ordinary PNG picture; rename it to `.png` | any image viewer | 6 | 0 |

## Kinds without a script

| Kind | First bytes | Usual type number | What it is | In `0000.bin` | In `0001.bin` |
|---|---|---|---|---|---|
| `data` | varies | `00020000` | Tables of numbers; `rof_tables.py` writes those of entry 20 as `.csv`. One of them holds the expressions of the voice lines | 193 | 0 |
| `placeholder` | `Dumm` | none | Empty entry | 345 | 0 |
| `sprites` | `DTA` | `00200000` | Where each small picture (button, icon) lies in a texture | 5 | 2 |
| `flare` | `FLHC` | `00340000` | Lens flare of a map | 93 | 93 |
| `shade` | `01 01 00 01` | `00400000` | Dark edges drawn over the screen in some events | 53 | 53 |
| `shaders` | see below | none | Programs for the graphics card and their cache: entries 2, 3 and 6 | 3 | 0 |
| `other` | varies | none, `00200000` | 13 empty files, 3 directories and 2 small tables; in `0001.bin` 4 empty files and 1 directory | 18 | 5 |

The last two columns count the files. `0001.bin` holds high-resolution versions of files in `0000.bin`; see the README.

The layouts are in [FORMATS.md](FORMATS.md). Some single files:

| Entry | What it is |
|---|---|
| 2 | Cache of prepared graphics programs (`21hA`, "AHSLDiskCacheDX12" in the program). Compressed or encrypted, not decoded |
| 3 | 197 pixel shaders for DirectX, each a complete `DXBC` file |
| 6 | `OSPA`: probably the list of graphics settings to prepare at the start; the header counts 13,001. Not decoded |
| 48 | Portraits of the three heroes, 768 x 768 pixels, without a header. The type is `00020000`, so they show as `data` |
| 9000 | Directory of the 597 packages in entry 9001 |
| 50, files 23 and 24 | Directories of the 168 voice files in entries 9100 and 9101 |

To turn a portrait into a PNG (needs Pillow), after `python3 rof_pack.py 0000.bin 48 --extract out/portraits --unpack`:

```
python3 -c "import sys; from PIL import Image; Image.frombytes('RGBA', (768, 768), open(sys.argv[1], 'rb').read()).save(sys.argv[2])" out/portraits/0000_00020000_00000000.bin zephyr.png
```

## Wrappers

| First bytes | What it is | What to do |
|---|---|---|
| `P@CK` | Package that holds other files | `rof_pack.py` opens it and makes a folder |
| `SLZ` | Compressed file | `rof_pack.py --unpack`, or `rof_slz.py` for one file |

## Search the whole archive

```sh
python3 rof_pack.py 0000.bin --find text
python3 rof_pack.py 0000.bin --find model animation > models.txt
python3 rof_pack.py 0000.bin --find FLHC
python3 rof_pack.py 0000.bin --find 00340000
python3 rof_pack.py 0000.bin --find all > everything.txt
```

To write the files instead of listing them, use `--extract` with `--type` and the same words:

```sh
python3 rof_pack.py 0000.bin --extract out/textures --type texture
```

You can search for a kind, a tag or an 8-digit type number. The result looks like this:

```
ENTRY   KIND               SIZE  FILE
10404   model            333664  0001_40000000_000026fe/0000_00240000_000126fe.bin
```

A name that starts with `part0001`, `part0002`... is in a later part of the entry (many entries have several parts).

To get that file, extract its entry; `FILE` is its place inside the output folder:

```sh
python3 rof_pack.py 0000.bin 10404 --unpack --extract out/10404
```

`0001.bin` is searched too if it is in the same folder. Entries that are missing or only partly copied are skipped and counted.
