# File formats

What the scripts rely on, found by static analysis of the program and checked against the archive.
Numbers are little-endian. Offsets are in bytes. The scripts are the exact reference; this is an overview.

## Archive (`rof_list.py`)

`0000.bin` starts with an encrypted index. An index record gives size, position (in 2,048-byte sectors) and the
number of the file that holds the entry. 5,429 entries: 4,439 in `0000.bin`, 990 in `0001.bin`.

Entry N + 100000 (in `0001.bin`) is the high-resolution version of entry N. All 990 have such a counterpart.

An entry can have several parts, one after the other: packages or SLZ files that each start at a multiple of 2048 bytes
(174 entries, up to 597 parts). No table of the parts was found; how the game finds them was not traced.
The space between two parts is usually zero but
can hold leftover bytes, so `rof_pack.py` looks for the next `P@CK` version 3 or `SLZ` header at each multiple of 2048.

## Package, `P@CK` (`rof_pack.py`)

`P@CK`, u16 version (3), u16 count, then `count + 1` records of four u32: offset, type, id, flags.
A record ends where the next one starts. Packages can contain packages.

## Compression, `SLZ` (`rof_slz.py`, `rof_slz.c`)

Byte 3 is the mode: 0 stored, 1 to 3 compressed with increasing complexity. The unpacked size is a u64 at 0x10.

## Models, `FSA`, and textures, `FIA` (`rof_fsa.py`)

A tree of chunks: 4-letter tag (stored reversed), size, offset of the next chunk. Main chunks:

| Chunk | Content |
|---|---|
| `tree`, `objn` | Nodes and their names |
| `ao__`, `mbdy` | Objects and meshes |
| `bnpl`, `bnpi` | Bone lists for skinning |
| `modf` | Blend shapes, or water ripples (`meshWave`) |
| `ml__` | Materials |
| `AIF ` | Textures |
| `AMF ` | The data buffers, addressed by a 16-byte identifier |

A material (`mats`) has its surface settings at these places: byte 0x14 mixing (0 solid, 1 added to the picture, 2 transparent), byte 0x15 sides (0 front,
1 both, 2 back only, used for a second layer of hair), bit 0 of byte 0x3C cuts holes where the texture's alpha is low, 0x50 colour (4 floats). The meaning
comes from comparing about 1,600 map materials with their textures and names, not from the program. The limit for the holes is not known; the export uses 0.5.

An image record (`imgX`) has at 0x20 the format (10 bits) and at 0x24 the flags. If bits 16 to 18 of the flags hold 1, 2 or 3, the colours are stored as sRGB:
the program (0x1403b379b) then asks the graphics card for the sRGB version of the format, and the card makes the colours darker when it reads them. Only the value 2
occurs, in 120 textures of `0000.bin` (mostly maps) and 8 or more of `0001.bin`. Among those is the high-resolution texture of Zephyr's hands; the normal
one is stored without the flag. The export and the viewer do this conversion for PNG and `.glb`; a `.dds` file gets the sRGB format number instead.

Normal maps have red to the right and green up, as in glTF; format 0x15 stores no blue. A material uses its first one. The vertex attribute `tangent` points up in the
texture (towards smaller v), not to the right, and its w is the side. Roughly one in seven of the maps looks drawn with green down. Nothing in the files marks them, and
the vertices are no different, so the game should show their relief the wrong way round too; the export does not change them.

Each material also has a small shader program at 0xC0 (`gloss` in `rof_fsa.py`): instructions of u16 size, u16 number, 4 unused bytes, arguments; 0x8C is the last. The u32
at 0x20 is the place of its constants, 8 bytes each: type, 0, number, 4, u32 distance to 4 floats. Registers are 0x80 and up. Known instructions:

| Number | Meaning |
|---|---|
| 0x4E | read a texture: argument 6 is its place in the material's list, 9 the register |
| 2, 3 | load constant of type 5 or 6: number, register |
| 0x8A, 0x8B | multiply; multiply and add |
| 0x27, 0x34 | the light, 0x34 for hair: argument 1 is the colour, 4 the ambient light, 7 the relief, 12 the colour of the highlight |

Constant 0 of type 19 has the sharpness of the highlight as its 4th number, probably the exponent of the Blinn formula (the program has shader parts called `PixelNormalizedBlinn...`).
In 700 models this gave the highlight of 99% of the materials with these lights. Not known: constant 0 of type 2 and the number behind arguments 15 and 17, which looks like a
reflectance. Used directly as strength they made skin look like metal, so the export does not use them: it goes from 3% reflection for black to 50% for white.
The surroundings (`gl@t_00000080`) are a texture that the game makes while it runs.

Axes are left-handed; X is mirrored on export. A blend shape stores 20 bytes per vertex: position change
(4 half floats, the 4th only repeats a base value), normal change, unused, tangent change (each 10:10:10 bits, /511).

## Animations, `FAA` (`rof_faa.py`)

Nodes with tracks. A track has a curve (constant, step, linear, Hermite), a number format, a packing (float, 24 or
16 bit, packed quaternion) and rules for the time before and after its keys (hold, continue, loop, loop with offset,
ping-pong). "Loop with offset" behaves as a plain loop because the game's function for the offset is empty.

## Collision shapes, `FCA` (`rof_fca.py`)

After the ` FRa` block comes the header: u16 version (8), u16 groups, u16 leaves, u16 shapes, u32 offsets of the groups,
the leaves, the shape table (u32 offsets) and the three name tables, two floats (unknown). Offsets count from the start of the file.

| Record | Content |
|---|---|
| Group, 32 bytes | centre, radius, u16 0, u16 name, u16 category, five u16 children: a group, a leaf (bit 15 set), or FFFF |
| Leaf, 32 bytes | centre, radius, u16 1, u16 name, u16 category, u16 first shape, u16 shape count, zeros |
| Shape | u16 kind, u16 number, u16 unknown, u16 link (nearly always FFFF), u16 category, 6 bytes unknown, centre, radius, size |

Kind 0 is a sphere (no size). Kind 1 is a box: half sizes x, y, z. Kind 2 is a capsule along the x axis: length, radius.
Groups and leaves have the names of model nodes; coordinates are in the axes of that node. The groups form a tree, so the
game can skip whole branches.

Category is a set of 16 bits. A query has a mask and ignores everything without a common bit. The program does not name the
bits. Judged from the names in the files: 0x0800 changes a rail camera, 0x1000 is a map change, 0x8001 is mostly a map exit,
and 0x0003 is mostly a body part.

**Constraints** (track kind 7, alone in a node of kind 3): 46 in 23 animations of `0000.bin`, for sleeve, chest and shoulder bones. They make the bone's x axis
point at the node `cons_` + bone name, which hangs on the arm. All have the same values: three vectors at 0x0C, bytes 3, 6, 1 at 0x3C, weight 1 at 0x44, offset
of the target's name at 0x48 (counted from there). They can be ignored. The same bones have normal rotation tracks, and in 44 of the 46 these
already point at the target within 0.22 degrees. In the other two (animation `05a101f5`, which no script names) the stored rotation is fixed and up to 18 degrees off.
The game's loader gives these tracks no property to move, and no code was found that uses them, so the game most likely shows the stored rotation too.

## Physics (`rof_physics.py`)

u32 1, `DRHC`, u32 bodies, u32 joints, then the offsets of the bodies and joints. These two offsets are big-endian.

Body, 76 bytes: material (float), centre x y z, angles x y z (radians, turned about x, then y, then z), three sizes,
u32 kind, name of the bone (32 bytes). Centre and angles are in the axes of the bone. Kind 0 is a box (full sizes), 1 a
sphere (the second number is the radius), 2 a capsule along the y axis (length, radius). Material 1.0 is the default,
-1 to -7 pick a row of a table in the program.

Joint, 128 bytes:

| Offset | Content |
|---|---|
| 0x00 | position, in the axes of the model |
| 0x0C | cone: direction x y z. Hinge: number of the axis (0 x, 1 y, 2 z) |
| 0x18 | cone: swing, then twist at 0x1C. Hinge: lowest angle; the highest is at 0x24. In degrees |
| 0x30 | nine settings, the same in every file |
| 0x54 | numbers of the two bodies, then the kind: 0 pin, 1 cone, 2 hinge |
| 0x60 | name (32 bytes), normally the bone of the second body |

## Cloth and hair (`rof_cloth.py`, `rof_cloth.c`)

Model nodes whose type (flags & 0xFF00) is 0xC00 are managers: 356 in 124 models. Offsets count from the node's data. One step is 1/60 s.

| Offset | Meaning |
|---|---|
| 0x130, 0x134, 0x144 | gravity (980 cm/s2), pull to the animated rotation, scale of the air drag |
| 0x13A, 0x14C | number (u16) and offset of the particles, 48 bytes each |
| 0x148, 0x150 | number (u16) and offset of the links, 80 bytes each |
| 0x14A, 0x14B, 0x154 | numbers (bytes) of solid shapes and of limits, offset of their node numbers (u32), solid shapes first |
| 0x15C | offset of the byte lists that tell which limits hold each particle |

Particle: u32 node; floats mass, radius, pull, air drag, second drag; stiffness at 0x20; u16 number of links that start here at 0x24; u16 flags at 0x26
(1 fixed, 2 gravity, 4 air drag, 8 stiffness, 0x20 start from the animated rotation, 0x80 wind, 0x100 root of a chain); number of limits at 0x28.
Link: u32 particles a and b; floats softness, radius, friction, bounce, start and end of the part that collides; bytes at 0x20: soft, collides,
uses the offset at 0x30, scaled (34 links; the scale at 0x40 is not used here). Its length is the distance of the two bones in the rest pose.
Shapes are nodes of type 0x1000 box, 0x1100 ball, 0x1200 capsule (along its x axis), 0x1300 plane (y is up). Solid shapes push links out;
limits hold particles inside a box, ball or capsule, or above a plane.

Each step: move by speed and gravity, restore the links, collide, turn the bones towards their particles (lengths stay exact if a link joins the bone to its parent; else the bone takes the place of its particle), then pull them
to the animated rotation. In three models (`00014e25`, `000113f1`, `0001140b`) a few bones have no link at all; the calculation would let them fall for ever, so `rof_cloth.py` holds them.
In `000103f2` only the link from `Xskirt_FR_05` to `Xskirt_FR_06` is missing: that bone changes its length, in the game's code too.

**Cuts.** The game starts the physics again with 32 steps when the signal track `TrAsignal_DYNCO` of an animation rises. For one frame it puts the
particles on their bones, without speed, when `TrAsignal_DYNIV` rises, when an animation or path command begins, in the first and last frames of
`object_posture` (arguments 9 and 10, always 4), and when the animation moves the model more than 10 cm in a frame. `rof_scene.py` measures that on
the bone `Hips`, or else the first joint; `Hips` is the game's root bone, the joint is an assumption. `object_dynamics` (0x81): arguments 0 to 2 start the
physics again (the third is the number of steps), 3 puts the particles on their bones while it runs, 4 makes cloth and hair stand still.

**Wind.** Winds are nodes too, mostly in maps. Floats at 0x120 of the node; animations change them with the tracks in the last column:

| Type | Kind | Values | Tracks |
|---|---|---|---|
| 0x4300 | everywhere | strength, random part | 17, 18 |
| 0x4400 | ball | strength, random part, size | 19, 20, 21 |
| 0x4500 | circle | strength, random part, radius, fading | 22, 23, 24, 25 |

For every particle with flag 0x80 that is not fixed, and every wind: `x = strength + random part * r`, with a new r from 0 to 1 each time. The wind blows
along the node's y axis; a ball blows away from its centre, or around it if the size is negative. With d the distance to the node, a ball
multiplies x by size^2 / (size^2 + d^2) and a circle by fading^2 / (fading^2 + d^2); outside its radius a circle does nothing. The particle then
moves by x * scale / mass / 60 cm per step, after speed and gravity and before the links. The scale is at 0x17C of the manager. All winds work on
all models: the code can leave out groups, but no place was found that uses this.

Script commands: `create_wind` (0xA0) takes a wind from the map by its name; `create_wind_0x1be` makes one: object, kind (0 to 2 as in the table),
position, rotation in degrees, strength, radius, random part, fading. `wind_accel` (0x186) and `wind_range` (0x187) change the strength and the random
part: start value (below 0: the present one), end value, time curve, length, 0, start frame. That the script wins over the map's animation only
while such a command runs is an assumption.

## Scripts, `SNC-` (`rof_script.py`)

Header: `SNC-3.00`, then u32 values: place in the code where the script starts, 0, offset and size of the code, of the lists and
of the texts. All count 4-byte words.

Code: u16 command, u16 number of words that follow, then arguments of two words each. The first word of an argument has its kind
in the top byte (a letter), 1 in the second byte (bits 8-15) if the value is a decimal number, and a field number in the
lowest byte. The second word is the value. A list is a u32 number of words, then arguments in the same form.

| Command | Meaning |
|---|---|
| 0 | stop |
| 1 | call (place in the code) |
| 2, 3 | jump; jump if `a` is not 0 (distance from the jump itself) |
| 4 | wait until the objects in the list are ready |
| 5 | return |
| 7, 8 | put a value on the stack; remove some |
| 9 | calculate with the two top values: 1-19 are `+ - * / % > < >= <= == != & \| ^ && \|\| ! ~ =` |
| 0x0A | wait a number of frames |
| 0x0B, 0x0C | choose a group of objects; wait for that group |
| 0x0D | choose the object that the next commands act on |

A normal map change is: `prepare`, `set_locks`, `event_begin`, `save_music`, fade to black, wait 20 frames, `go_to_map`.

The program has one function per command, in a table. Command N is at position N - 1.

| Argument | Meaning |
|---|---|
| `n`, `e` | number; `e` is used where a file, object or item id is expected |
| `a` | result of the last calculation, used by command 3 |
| `r`, `c`, `u` | 16, 128 and 256 variables of the script; `c` often holds an object |
| `v`, `s` | variables and flags kept outside the script, so they are probably saved with the game |
| `g`, `x` | other flags; like `u` and `t`, the program knows them but no script uses them |
| `i` | value from the game; the field chooses which table |
| `d` | random number |
| `h` | object by number; `p`, `o`, `b`, `t` are special objects. Field 2, 3, 4 is x, y, z, and 50 the angle |
| `k` | number that comes with commands 0x11, 0x12, 0x13 and 0x18; meaning unknown |
| `&`, `@`, `$` | place in the code, list, text (all from the start of their section) |

Some game commands in detail:

| Command | Meaning |
|---|---|
| 0x13 `prepare` | get something ready. The third argument is the next map (always the one `go_to_map` names next); if it is 0, the first is a scene |
| 0x14 `event_begin` | an event starts. 1: the player can skip it, and the script then goes on at the next command 0x0F, `skip_to_here` |
| 0x15 `event_end` | the event is over |
| 0x9D `go_to_map` | change to a map: its number, x, y, z, angle in degrees, and 1 to move the game clock on by 216,000 units, half an hour (a day has 10,368,000) |
| 0x12C `media_play_bgm` | number, frames of fading in, volume in dB, 1 to loop, start frame, length, and one more. Number 0 or less stops the music and fades it out over the second argument (negative: 100 frames); 2147483647 plays the own track of the current map. If the track is playing already, nothing happens |
| 0x131 `save_music` | remember the current track and volume, at most four deep |
| 0x132 `restore_music` | go back to the remembered track; the argument is the fade |
| 0x161 `set_locks` | five switches: 0 off, 1 on, 2 change over, 3 leave alone. The third stops touch areas from starting events; the others are unknown |

The number of a map is the id of its script, the last part of the file name `0000_80000000_ID.bin` (hexadecimal there). Numbers without a
script exist too: 10000, and some above 20000.
Music numbers are listed under "Sound in scripts".

### Subtitles

The text of script N is in the same entry, type `10000000`: id N for the first six languages, N + 0x100000 Korean, N + 0x200000 Simplified and
N + 0x300000 Traditional Chinese. The list has eight message numbers. The first six are ja en fr de es it; in the other files Korean uses the
first, Simplified Chinese the second and Traditional Chinese the third. A subtitle shows from start + delay to start + length.

With English voices the program changes the times: length = argument 22 if it is above 0; delay of the voice = argument 24 if it is -1 or more;
delay of the subtitle = argument 23 if it is -1 or more, else 0 if argument 11 is above 0. A delay below 0 means none. The language of the text
does not change the times.

### Sound in scripts (`rof_mix.py`)

Volumes are dB: factor = 10^(dB / 20), and -96 or less is silence. Times are frames, counted from the start of the scene.

| Command | Arguments |
|---|---|
| 0x12D `media_foot_se` | foot: 0 = step 1, 4 = step 2, -1 = only set the volume; length, mode, start, volume of this character's steps from now on |
| 0x130 `media_volume_bgm` | from dB (below -96: from the present volume), to dB, length, start, mode (1: go straight to the end value), curve |
| 0x133 `media_direct_se` | sound id, x, y, z, dB, 1 = in 3D, start, length (not used to cut the sound), bone. On a character the position is relative to the bone |
| 0x140 `create_sound` | object, sound id, x, y, z, dB, pitch, pan, ?, number, 1 = in 3D, 1 = start at once, and more |
| 0x143 `media_replay_se` | 1 = start again if it is playing, length, start, mode |
| 0x144 `media_stop_se` | frames of fading out, length, start |
| 0x147 `media_volume_se` | like 0x130, for the selected sound object |

**Which file.** A sound id from 0x10000 on is a file of type `00600000` with that id; a few are voice lines (Japanese first, then English). Two
tables in the program turn the other numbers into entries. Numbers in a run of music go in steps of ten.

- Background sounds (table at 0x1416e1fb0): 30000–30003→6110–6113, 30004–30006→1000–1002, 30007–30012→1005–1010, 30013–30019→1012–1018, 30020–30022→1024–1026, 30024–30028→1027–1031, 30030→1032, 30031–30034→1035–1038, 30036–30041→1039–1044, 30042–30048→5100–5106, 30050–30053→5107–5110, 30055–30057→5111–5113, 30059–30062→5114–5117, 30064→5119, 30067–30068→5120–5121, 30070–30071→5122–5123, 30073–30074→5124–5125, 30075–30076→1022–1023, 30078–30080→1019–1021, 30084→5118, 30085–30086→1003–1004, 30090→5126, 30091–30092→1033–1034, 30093→1011, 30094→5127.
- Music (table at 0x1416e2150): 1010–1040→6100–6103, 1050–1090→2000–2004, 1100–1120→6104–6106, 1130–1160→2005–2008, 2010–2170→2011–2027, 2180→22, 2190–2200→2028–2029, 2300→2030, 10010–10180→5018–5035, 10190–10220→5000–5003, 10240–10250→5004–5005, 10251→5006, 10300–10301→5007–5008, 10350→5017, 20230→5009, 20260–20280→5010–5012, 20310–20340→5013–5016, 20350–20360→5037–5038, 90010→21, 90020→2010, 90030→5039, 90040→2009, 90050→5040, 90060→5036. Tracks 10010 to 20340 loop only if the command says so, the others always.

**The sounds of a map** are in entry 20. Background: `0003_00020000_00000003/0038_00020000_00000026.bin`, u32 count, then rows of 12 bytes:
u32 map, 3 × u16, u16 background number at +10. Music: `0000_00020000_00000000/0004_00020000_00000004.bin`, u32 count, then rows of 76 bytes:
u32 map, ..., u32 number at +68 (5:30 to 16:30 on the game's clock) and at +72 (the rest of the day). 0 = none.

**Distance.** With d = distance to the listener: volume × (1 - d / 3500)², silent from 3500 on. Up to 10 units the sound comes from all five
speakers alike, from 400 on from its direction, in between it is a mix. The direction is divided linearly between the two nearest of the speakers
at 0, 30, 110, 250 and 330 degrees.

**Footsteps.** Argument 16 of `create_object` is the character number. The table `0003_00020000_00000003/0013_00020000_0000000d.bin` in entry 20
(u32 count, rows of 36 bytes: u32 character, u8, u8 shoes, 14 × s16) gives the type of shoes; 7 and 10 use the sounds of 4. The sounds are in
packages `01000000_SHOES`, for the heroes in entry 20 (`0019_00600000_00000013`). Each record there has type = step, id = shoes, and flags = floor.
The program takes floor 4 if it does not know the floor. The floor comes from the map; how is not known.

### Cutscenes: camera, objects, light, screen

A scene is the part between `scene_begin(id, length, list)` and `scene_end`. Its actions act on the object that `select` chose:

| Selected | What it is |
|---|---|
| `c50` | the screen, windows and music |
| `c51` | the map |
| `c53`, `c54`, `c55` | cameras |
| `c58` | one built-in sound object: the background sound of the map |
| `h` and a number | a character, object or light |

The program has a class for almost every action, and the listing shows the developers' own class names (`CameraZoom` is
`camera_zoom`). `{480 to 600}` at the end of a line gives the frames in which the action runs, counted from the start of the scene.
Most actions that change a value have the same arguments: value at the start, value at the end, two lists, length, 0, start frame. The two lists
are a curve: time and progress, both from 0 to 1. `[0, 1], [0, 1]` is a straight line, and so are two empty lists. The game puts a natural cubic spline through the points.

Scenes run at 60 frames per second. This comes from the speech: the median is 58.7 frames per second of sound in 1,058 lines.

| Action | Arguments |
|---|---|
| `camera_course_move` | 2: 1 smooth, 0 straight lines (the slopes are then not used); 4: key frames; 5-7: camera x, y, z at each key; 8-10: the point it looks at; 11-13 and 14-16: slopes into and out of each camera key; 17-19 and 20-22: the same for the point; 23-24: curve; 26: start frame |
| `object_course_move` | 2: as above; 4: key frames; 5-7: x, y, z; 8-10 and 11-13: slopes into and out of each key; 14-15: curve; 17: start frame; 19: 1 turns the object where it goes |
| `camera_mb_move` | six groups of five lists, for camera x, y, z and point x, y, z: values, slopes in, slopes out, key frames, kind (0 hold, 1 straight, 2 smooth); 30: start frame; 31: mode; 32: length |
| `camera_mb_view`, `camera_mb_roll` | one such group; 5: start frame; 6: mode; 7: length. The view is mixed as a focal length, not as an angle |
| `camera_switch` | shows the selected camera. 0: its mode; the `camera_mb_` actions only work in their own mode |
| `camera_lens` | number of a lens in the program's table, which limits the focal length; length; start frame |
| `camera_zoom` | multiplies the focal length |
| `camera_roll` | degrees; the direction is not known |
| `object_position` | x, y, z. A height of 100000 probably means: put it on the ground |
| `object_posture` | 0-3 and 4-7: rotation at the start and end as a quaternion x, y, z, w; a start of four zeros means the present rotation; 8: length; 11-12: curve; 14: start frame |
| `object_animation` | 1, 2: first and last frame (below 0: the animation's end), repeated until the length is over; 3: frames of blending from the animation before (0: at once; no scene uses it, only 21 commands outside scenes); 4: speed; 6: length; 10: start frame; 11: package or file; 12: animation file; 13, 14: if one is not 0, the sideways movement (x, z) of the bone `Hips` is taken out of the pose, its height stays; 13 alone moves the object by it instead; 15: like 3, when the animation ends. The last pose stays |
| `object_link` | 0, 1: object and the name of its bone that this object is attached to, until its next link; 2, 3, 4: follow position, rotation, scale; 5: length; 6: start frame; 7, 9-11: use an offset, x, y, z; 8, 12-15: use a rotation, quaternion x, y, z, w |
| `wnd_script` | a spoken line with subtitle. 0: list of eight message numbers, see "Subtitles"; 1: object that speaks; 3: voice; 8: length; 10: start frame; 11, 12: delay of subtitle and voice, below 0: none; 18, 19: how long the speaker was silent before, for the Japanese and English voice; 20, 21: the same after the line; 22, 23, 24: length and delays of subtitle and voice for the English voice, see "Subtitles" |
| `object_show`, `object_parts_show` | 1 show, 0 hide, until the next one; 2: start frame; 3: length. For `parts` first the name of the mesh. On a camera, show also selects it |
| `map_animation` | plays the map's own animation. 0, 1: first and last frame (below 0: the end); 2: speed; 3: 1 once, 0 again and again; 4: length; 6: start frame |
| `map_ex_animation` | the same with another animation of the map; 8: its file id |
| `map_status` | 0: a number from 1 to 14, meaning unknown; 1: length; 2: start frame |
| `camera_view` | angle of view in degrees, probably horizontal. Focal length = 18 mm / tan(angle / 2). Below 0: the present angle |
| `camera_depth`, `camera_f_stop` | probably the focus distance and the aperture for blur |

A smooth path is a Hermite curve in each segment: with u from 0 to 1 between two keys, the slopes are per segment, not per frame.
The curve of the action gives the time on the path. `create_object` has the start position in arguments 3 to 5.

Arguments count from 0. The unit of the other values is mostly unknown.

Names without a class come from what the code of the command does, or from file ids that match the archive (model, animation, sound,
voice). `no_effect_` commands are empty in this version of the program. A model id is the id of the
file minus 0x10000. Usually the package around it has the same number as the script. Models 504, 1008 and 1507 are the three main characters; they are in entries 52, 55
and 58 without such a package, and their textures are in entry 61.

### Maps

The map of a script is in the same entry, in the package with type `40000000` and the script's id. All 70 scripts with cutscenes have one. It holds
one model, id = 0x10000 + map, and up to four kinds of animations. Below, XXXX is the number of the map:

| Animation | Use |
|---|---|
| `0001XXXX` | runs by itself, again and again: clouds, lamps, wind, rail cameras |
| `0002XXXX` | the time of day, set when the map loads: 2400 frames are 24 hours |
| `0003XXXX`, `0004XXXX` | run by themselves too; the game takes one or the other, depending on its state |
| other | started by `map_ex_animation` |

`create_map_part` and `create_light` name a node of the map model. `object_course_move` and `object_posture` on such a part set the node's position and
rotation relative to its parent; what they do not set keeps the map's own value. The program shows and hides the nodes `MAPEXIT01` to `MAPEXIT06`.

## Voices (`rof_voice.py`, `rof_audio.py`)

u32 0x86, u32 size, 8 bytes, u32 count, then `count` entries of three u16: start, end, mouth code. The time unit is
1/60 s. The sound (`CAA`) follows, aligned to 16 bytes.

Mouth code: bits 0-11 pose (table of 127 in the program; the last is a closed mouth), bits 12-14 weaken by n/8, bit 15 use the "big" shapes.
The game picks shapes by a number stored in the model:

| Number | Shape |
|---|---|
| 0 | Eyes closed |
| 4 to 9 | a, i, u, e, o, n |
| 14 to 18 | big A, I, U, E, O |
| 24, 25, 26 | Anger, pain, joy |

The game looks up the pose 3 units ahead. In a pause between words or lines of up to 70 units it uses pose 81 (n). In a pause of up to 260 units
without a pose 126 the mouth closes slowly: each unit by 1 / (19.5 + 72.5 * (1 - distance)) of the distance.

Voice lines of cutscenes are stored twice under the same id, in two packages of an entry: first Japanese, then English. The languages were told apart by
comparing the length of the sound with the length of the subtitles in 1,250 lines, not by listening.

Other lines: the lower half of the id is the model number of the speaker (504, 1008, 1507 and 20005 to 20025). This fits the pitch: in 40 lines of each of the 11 speakers,
the order from low to high is similar to that in the cutscenes, where the scripts name the speaker (rank correlation 0.88); nobody has listened to them. Japanese is in the entries 27000 to 28999, English 2,000 higher. The two languages use different mouth poses: Japanese mostly
81, 85, 4, 42 and 23, English 91, 117, 109, 95 and 115; the overlap is 0.02 to 0.08, within a language 0.8 to 0.9.

Blinking: in cutscenes it is part of the animations, which move the eyelid bones (`Xface_eyemabuta_*`, `Xfacen_eyemabuta_*`). Only the player characters
outside cutscenes (class `CPlayerCharacter`) blink by a timer: shape 0 (eyes closed) gets the target 1 for 10 time units, then 0 for 150 to 300 units, at random.

Expression table (in entry 20): u32 count, then rows of 68 bytes. Row: +0 voice number, +0xC eye closure (always 0),
+0x10 strength, +0x14 expression (0 none, 1 anger, 2 pain, 3 joy). Other fields are unknown.

## Sound, `CAA`, codec "ASKA-ADPCM" (`rof_audio.py`)

48,000 Hz, 16 bit. Blocks of 32 bytes per channel hold 56 samples per channel. A block starts with s16 value and
s16 step for each channel. Then 4 bits per sample, channel after channel, low half of each byte first:

    change = (2 * (n & 7) + 1) * step >> 3        subtract it if n & 8, else add it; limit to 16 bits
    step   = step * [57,57,57,57,77,102,128,153][n & 7] >> 6        limit to 127..24576

**Repeating part.** In the `EVAW` record: u32 a at +0x40 and z at +0x44 (bytes, whole blocks), u32 p at +0x58 and q at +0x5C (samples). z = 0: the sound
plays once. Else it repeats from sample a / block × 56 + p up to, not including, z / block × 56 - q - 1, where block = 32 × channels.

## Text, `dcm` (`rof_text.py`)

Header of u32: +0x04 size before the font, +0x10 message table, +0x14 messages, +0x18 glyph table, +0x20 font (an `FIA`),
+0x24 number of glyphs, +0x40 number of the first own glyph (401), +0x44 number of messages.
Message table: u32 number, u32 offset. Glyph table: 28 bytes each: 2 x s32 size, u32 page, 4 x f32 position. The whole
part of a position is the cell number, the rest is the place in the texture. The font has two textures: outline and plain.

A message is a list of numbers and ends with 0. A number below 128 is one byte; a larger one is two bytes, low 7 bits
first. Numbers 1-400 are in a font shared by all files (entry 20), larger ones in the file's own font. No character
codes are stored. If the second byte is 0x80, the first byte is a control code:

| Code | Bytes after it | Meaning |
|---|---|---|
| 80 | 0 | New line |
| 82, 81 | 0 | Together: probably wait for a button, then a new text box |
| 85, 87, 89, 8b, 8f, a2, a5, a6 | 0 | 85, 89, 8b, 8f, a2, a6 end what 84, 88, 8a, 8e, a1, a5 start |
| 84, 88, 99, a1 | 1 | 88 is probably a colour, 99 probably an icon |
| 94, 95 | 2 | Unknown |
| 83, 86, 8e, 97 | 4 | 83 and 8e hold a float |
| 8a | 8 | Two floats, probably the letter size |

The lengths were worked out from the data: with them all 110,410 different messages end where they should.

Language: files of type 0x10000000 have ids 0x00..., 0x10..., 0x20..., 0x30... for a group of six languages
(Japanese, English, French, German, Spanish, Italian), Korean, Simplified and Traditional Chinese. Eight message numbers belong to one line;
number % 8 gives the language, starting with Japanese at 1, or at 0 for numbers below 65,536 in files whose id has
bit 0x10000. Other files hold one language each: type 0x00180000 with the ids 0 to 8 in the order
Japanese, English, French, German, Spanish, Italian, Korean, Simplified, Traditional Chinese (the Asian menus in entry 20 have English words). For the rest `rof_text.py` judges the text.

## Water ripples (`meshWave`)

A record of kind 2 in `modf`, 112 bytes; blend shapes are kind 1. There are 75 in 53 models of `0000.bin`. The scripts here use only bit 0 at 0x54.

| Offset | Type | Content |
|---|---|---|
| 0x10 | 32 bytes | Name |
| 0x30 | u32 | Kind, 2 |
| 0x34 | u32 | Node |
| 0x40, 0x44 | u32 | Cells across and along; the grid has one point more each way |
| 0x48 | float | Steepness: the upright part of the normal before it is scaled to length 1. Smaller is steeper |
| 0x4C | float | Speed |
| 0x50 | float | Damping |
| 0x54 | u16 | Bit 0: draw the normals into a texture instead of moving the mesh. The game then hides the mesh, with the same mark that the script command `object_parts_show` sets. Bit 1: opposite edges are joined |
| 0x56 | u16 | Number of that texture. The model's data refers to it as `(number + 0xCED880E8000000) << 7` |
| 0x58 | float | Drops per second |
| 0x5C, 0x60 | float | Smallest and largest drop, in thousandths |

Two kinds of texture are made while the game runs. `gl@t_` with a ripple number (shifted by 7 bits, so number 3 is `gl@t_00000180`) is a ripple texture.
`gl@t_00000080` is number 1, a picture of the surroundings with six sides (`CFieldCubeMapRenderTask`), usually 128 x 128 pixels. The large water surfaces use only these two.

The shine on eyes and lips is a transparent material with a normal map and `gl@t_00000080`. Its shader program starts at 0xC0 of the material: u16 size, u16 instruction, 4 unused bytes, then
registers. Instruction 2 loads a constant (number, register), 0x27 is the light, 0x8C the result. The table of constants (offset at 0x20) has 8 bytes each: type (5 is a colour), 0, number, 4,
u32 offset from the entry. The colour that goes into 0x27 is (1, 1, 1, x), and x is taken as the opacity (0.05 to 0.35). The surroundings count for 0.04. This was worked out from the data, not from the program.

The heights `h` start at 0. Every step of 1/60 s adds the drops that are due, each at a random point, then for every point
`new = (2 h - before + speed / 60 * (sum of the 4 neighbours - 4 h)) / (1 + damping)`. The game runs 100 steps before it shows the model.
Without bit 0, speed and drops are also divided by a size taken from the model; it was assumed to be 1. With that, a trial calculation for
`WaterSurface` (32 x 48 cells, 7,200 x 11,200 units) gave heights of 0.12 units at most. This comes from the program's code and was not compared with the running game.

## Small types

Worked out from the files, and checked on every file of the type. No script reads them yet.

**Sprites, `DTA`.** Header: tag, u32 size, 8 bytes 0, u32 pages (always 1), u32 count, float width and height of the page. Then 28 bytes for each picture:
floats left, top, right, bottom (0 to 1), float width and height, u32 0. The page is measured for a screen 720 lines high, so a page of 1365 x 683 is a texture of 2048 x 1024.
In entry 20 the size in the header is 8 bytes short of the file. An older form without a tag has a 16-byte header and 24 bytes per picture (from the program's code).

**Lens flare, `FLHC`.** u32 number of flares (always 1), 8 bytes unused. Then for each flare 64 bytes: 4 floats, colour, u32 size of the flare (0x14), u8 number of elements (0x18), 3 switches, float, name (0x20).
Each element is u32 number, u32 kind, then its values; kinds 0 and 2 have 48 bytes, 1 and 3 have 64. The meaning of the values was not worked out. 93 maps use 16 different flares.

**Shade, type `00400000`.** Big-endian. 8 bytes `01 01 00 01 00 00 00 00`, u32 number of shapes, one byte per shape (probably the drawing order), then for each shape a u8 number of points and
12 bytes per point: float x and y on a screen of 1280 x 720, colour as red, green, blue, opacity. Three points make a triangle. All are black and fade from opacity 0 to 195 or 255.
The program's reader allows several layers and steps; every file here has one.

**Shaders, entry 3.** Big-endian u32 6, u32 count, 8 bytes 0, then a u32 offset for each; the highest bit is a mark of unknown meaning. At the offset: little-endian u32 size, then the `DXBC` file.

**Directories.** 32-byte header with the count in the last 4 bytes, then 32 bytes for each file: u32 type, offset, size, a number, id, 12 bytes 0. Entry 9000 (compressed) is big-endian, the two in entry 50 are little-endian.
They describe entries 9001, 9100 and 9101.

**Tables, `data`.** See the next section. Small ones in entries 7000 to 7215 are a single number, or u32 count and then that many numbers: u32 in the entries from 7100 to 7115, u16 in the others.

## Tables of entry 20 (`rof_tables.py`)

u32 number of rows, then the rows, all of the same length, and up to 15 bytes 0. A row starts with its number (u32). 85 of the 88 files in the packages 0, 1, 3 and 4 are like this;
files 12, 54 and 58 of package 3 hold chapter, level and save names as UTF-16. Below, `1/3` is file 3 of package 1. Offsets count from the start of a row.

Names are in package 14. Item N has the name N + 117 and the description N + 2165, character N has the name N + 95325. The proof is in `1/3` and `3/13`: some of their columns are
the alphabetical places of the names, for `1/3` 0x3E to 0x46 in English, French, German, Spanish and Italian, for `3/13` 0x16 in English. They fit only with these numbers.
Names 1 to 117 (`The Last Line`, `Drum Pixie`...) are another list; what uses it is not known.

`1/3`, items, 76 bytes: 0x04 price, 0x08 row in `1/9` (grenades, bullets, medicine), 0x0C row in `1/10` (hexes), 0x10 row in `1/11` (guns), 0x14 row in `1/7` (gun parts),
0x18 row in `1/2` (worn items), 0x1C row in `1/4` (clothes), 0x28 row in `1/6` (recipe), 0x30 u16 most you can carry, 0x32 u16 weight, 0x34 u8 probably the picture, 0x3C u16 places in the alphabet.

`1/4`, clothes: 0x04 four bytes: outfit (0 jacket, 1 T-shirt, 2 costume, 3 all), place in the outfit, type of garment, hero (0 Zephyr, 1 Leanne, 2 Vashyron); 0x08 number, only the lowest byte counts.
If there is no file with this number, the game takes number 1. Places of outfit 3: 0 hair, 1 right lens, 2 left lens, 3 glasses, 4 headwear, 5 belt.

Each hero has three models, one for each outfit: entries 52, 53, 54 (Zephyr), 55, 56, 57 (Leanne) and 58, 59, 60 (Vashyron). All scripts of cutscenes ask for the jacket model. A garment is only a file with other textures for the same mesh.
Which file it is, is in the files with id 7 (for entry 61) and 0x1E (for entry 100061) of entry 20. They start with 0x54 bytes for each hero, with the offsets of lists (0 = none):
0x14 glasses, 0x18 headwear, 0x1C skin (always used), 0x20 hair, 0x24 right lens, 0x28 left lens, 0x2C to 0x40 jacket outfit, 0x44 to 0x58 T-shirt outfit, 0x5C costumes.
In both outfits the first four lists are the places 0 to 3, the fifth is the belt and the sixth is always used. A list is a u32 number of files, the largest unpacked size, then the position in the entry
and the packed size of each file. The costumes of a hero share one model with antlers and fur: the textures of the panda and the pig are clear where the antlers are, so clear parts must be cut out,
although most materials of these models do not have the bit for it (that the game does so is a conclusion from the textures). Glasses and headwear are small models; the game puts them on the nodes `REGION_03` and `REGION_04` of the head.

`1/6`, recipes, 52 bytes: 0x04 how many it makes, 0x08 6 x u16 ingredients, 0x14 6 x u32 numbers, 0x2C cost, 0x30 is 1 for some, mostly exchanges for coins.

`1/7`, gun parts: 0x08 row in `3/36`. `3/36`: 0x18 bullets, 0x1C time between shots, 0x20 charge speed, 0x24 float spread, 0x28 float charge acceleration. For parts these are added to the gun.

`1/2`, worn items: 0x04 row in `3/46`, then floats that multiply: 0x10 experience, 0x14 item drops, 0x18 smackdown damage, 0x1C knockback, 0x20 bonus shots.
`3/46`: floats that multiply the damage: 0x08 physical, 0x0C fire, 0x10 ice, 0x14 electric, 0x18 poison.

35 numbers that the descriptions give (bullets, damage cuts) were compared with these columns, and all fit. The names of the other columns follow from which items change them.

Guns, as the program finds their values (function at 0x1412f6520): item 0x10, row in `1/11`, 0x08, row in `1/1`. There 0x04 is the model, 0x08 the type (1 handgun, 4 machine gun),
0x0C the row in `3/36` and 0x10 the row in `3/35`. `3/35`, shots, 60 bytes: 0x08 and 0x0C damage, 0x20 float knockdown chance in percent, 0x38 float HP break. Items that are used up have a
row in `1/9`. If byte 0x0C is 1, they are bullets and 0x08 is their row in `3/35`; their values replace those of the gun where they are greater than 0. If it is 0, they are thrown items
or medicine and 0x04 is a row in `1/1`, as for guns. The damage of medicine is negative, so it probably heals. The values of all parts in `3/36` are added to those of the gun.
`PDW-XN.VMAX` (item 1024) has no row in `1/11`, so it has no values.

`3/21`, 306 rows, everything that can stand in a fight: 0x08 character (row in `3/13`, not a model file), 0x10 row in `3/24`, 0x48 8 x u32 parts, rows in `3/31`, 0x80 number in the enemy record. `3/24` 0x04 and `3/31` 0x08
are rows in `3/26`, where 0x0C is the health and 0x04 the model of the body or part (the file has this number + 0x10000). The info screen (0x1415f2a20) shows the text 95325 + character, the
health of the body times the float at 0x08 of `3/16`, and a second number from 0x141566eb0: the root of (health of body and parts / 3), at least 1. That is probably the level.
`3/16`, 12 bytes, 10 rows, is the difficulty: 0x04 factor for the number of active enemies, 0x08 factor for health and attack damage. The row is in bits 0 to 3 at 0x1A0 of the save; the name is text 108357 + row.
The menu (0x1416159e0) writes it and lists one level more than have a clear count above 0 (bytes from 0x124 on, one for each level, at most 99; names from text 133760 on).
0x04 x the byte at 0x72 of the battle, rounded up, at most 16 (0 = 16), goes to 0x194 of the enemy manager (0x1414eef10). These are rights to attack or to move (see "Enemy AI").
0x141514750 divides the experience for damage by 0x08.

Battles. 0x1414dfbc0 loads the battle of the map (u16 at 0x116 of the state object) to 0x1398 of the battle object; 0x1412ce0e0 builds it from four tables, 0x1414eef10 creates the enemies.
`3/29`, 68 bytes, a battle: 0x04 map (name = text 5287 + map, 0x14136ebde), 0x08 4 times x 3 variants x u32 group (0 = none), 0x38 row in `0/0` (0x04 u8 Level) or 0, 0x3C u8 hex x, 0x3D u8 hex y, 0x3E not 0 for a battle on a hex,
0x40 number of a flag and 0x41 mask (used by 0x141577100 with a row that the battle object holds; meaning unknown).
The time (0x1412d4390) is 0 from 5:30, 1 from 9:30, 2 from 16:30, 3 from 19:00, with 432,000 clock units in an hour. A second set of limits (4:00, 7:00, 16:00, 19:00) exists for another argument. The variant is a random number at 0x119 of the object at +0x48 of the manager.
`3/28`, 28 bytes, a group: 0x04 4 x u32 leaders (rows in `3/27`), 0x14 u16 item, 0x16 u8 its chance, 0x17 not 0 for 18 boss groups, 0x18 unknown, 0x1A limit of active enemies. The battle object holds a copy at 0x58, so the limit is at 0x72 there.
`3/27`, 56 bytes, an enemy: 0x04 group, 0x08 row in `3/21`, 0x0C 6 x u32 rows in `3/25`, 0x24 6 x i16 angle in degrees (one of the six for each side of entry; 0x14156a9e0), 0x30 u16 number of the file with the data of the group,
0x32 u8 chance to be there, 0x33 u8 chance to come back (dead enemies are listed at 0x14DC of the battle object, 6 bytes each, at most 500; 0x1414e0730 rolls on a change of map), 0x34 u8 switch, unknown.
The file number is a place in the u16 table at 0x14174b0b0, which gives an entry from 22000 to 22225.
`3/25`, 16 bytes, a start place: 0x04 map, 0x08 3 x i16 x, y, z.
Choice (0x1412ce600): first the battles of active missions (0x1412ca440; `4/3`, 8 bytes: mission, battle), then `3/52` (0x04 battle, 0x08 <= story progress < 0x0C; chapter x 1000), then the first battle of the map that is in neither table and has
no hex. The first two need the right hex and skip battles marked as done. In the arena (0x1412cdda0): `3/4` (0x05 rank, 0x06 fight, 0x08 group), otherwise one of three groups at 0x10 of `3/2` (row = rank). A fixed group number can replace all this.
`4/0`, 132 bytes, a mission: title = text 107020 + row, description = 107225 + row, 0x04 and 0x08 story progress.

Enemy AI. The AI object (constructor 0x14158b800, update 0x14159b7c0) is at 0xE08 of an enemy. It runs behaviour trees; the names of the nodes are in the RTTI (`ai::bt_enemy_condition`, `bt_enemy_action`, `bt_enemy_sensor`). In a node, vtable slot 2 is the
action, slot 5 the test of a condition. 0x141599020 builds the normal tree, 0x141598870 the sensors. Special enemies override parts (Guercy, Lagerfelt, Garichan, JunkEater, Rebecca, Roen, GarbageGolem, StormWall, Kid, Norakaiko and others).
Rights: 0x20D8 of the AI object is the wish (0 none, 1 attack, 2 move), 0x20D4 = no right needed, 0x20E4 counts its attacks. The enemy manager ([0x142544160]) has slots of 16 bytes from 0x94: enemy, seconds held, score, kind; 0x194 is the limit
(0 or less: everyone may act), 0x198 is 16 while byte 0x15C of the main object is 2, else -1, and the greater one counts. 0x1415553c0 tests for a right to attack, 0x1415554c0 to move. 0x1415561a0 gives them out each frame, attack first:
score = target score x (1 - distance to the controlled hero / 3000) x (1 - own attacks / (1 + attacks of all)); the target score is 100000 for a weapon with negative damage. A slot is free again after 6 s.
Sensors: up to 10 targets of 0x50 bytes from 0x150 (kind: 6 hero, 3 enemy, 2 other object; 0x2C distance squared, 0x30 id, 0x34 seconds left: 10 for heroes, but kind 6 does not run out, 5 for enemies). 0x470 = 3000 squared is the radius.
A grid at 0x4D8 (hero x 20 weapons, 8 bytes) holds whether a place to attack from can be reached (0x1415af630, one cell for each call).
Target (0x141596a50, 0x14159b160). Heroes 0x141592050: 5000 / distance squared x (damage + status effects) x damage / health (scratch damage included) x 10 if it kills x 0.1 if farther than `3/36` 0x04 x `3/17` 0x28 (if above 0).
Damage is 0x1415b11c0. If the target is not the controlled hero, other heroes in the area (`3/35` 0x14) are added. With `3/36` 0x13, minus the damage to other enemies and minus 10 x that to itself. Not reachable: -100000 / score; no bullets (0x48 of the weapon):
x 0.000001. While byte 0x15C is 7 and the controlled hero attacks an enemy, and the attacking hero is in the list at 0xB50 of the choosing enemy (not worked out), for this hero also x max(1, `3/35` 0x28 / 10 x (1 - health of that enemy) x (1 + cos of the angle) / 2), x 10 if that enemy has less than 100 health. What `3/35` 0x28 is otherwise was not checked.
Other enemies 0x141592db0: only negative damage, score = the greater of lost health / 10 and the healing. Itself 0x141593020: by chance, more often the more health is lost. Objects 0x141591950: not worked out.
Order in the tree: without a target go to the last battle event, else the exit, else stand; then shield (0x14159b320), exit (0x1415978d0), item (0x14159a950), cover (0x141598030), distance (0x141599ac0), attack (0x14158ce00), order to hold a place (0x141590730),
obstacle (0x141590360), chase (0x14158e200), stay away (0x14159b5e0), face (0x1415975d0), random walk (0x141599f30), stand. The bytes 0x20C8 to 0x20D2 of the AI object switch them: attack, item, cover, distance, hold, obstacle, chase, stay away, face, random walk, shield.
Cover and random walk are off by default: CShocker turns cover on; the Antlion, Rebecca and Roen classes turn random walk on. Hold is on if `3/21` 0x68 is 1 (71 rows).
Distance: `3/36` 0x13 not 0 and closer than 1.3 x `3/35` 0x14. Exit: every 60 s, the nearest exit, where each hero within 1000 of it makes the way count once more; it also has a health value of 0.2, but the test (0x14158f6d0) does not read it. What happens at the
exit was not checked.

`3/26`, 36 bytes: 0x08 row in `3/46` (as for worn items), 0x0C health, 0x14 2 x u16 items that drop (normal, rare), 0x18 2 x u8 their chances in percent.

Drops in the program: 0x141555150 rolls both items: always at 100, otherwise chance x factor >= random 0 to 99. The factors are at 0x2C (normal) and 0x30 (rare) of the hit result that 0x14151f610 makes; the body keeps those of
the last hit at 0xE78 and 0xE7C, a part at 0xB58 and 0xB5C. Normal = worn items (`1/2` 0x14) x `0/5` 0x14; rare = worn items x `0/5` 0x30 + combo. The combo counter is at 0x1464 of the battle object, set to 0 after 180 frames without a hit:
0.03 + (hits - 150) x 0.004 x 0.03 from 150 to 399, 0.1 from 400.
Smackdown: `3/21` 0x74 and 0x76 are u16 items (mostly 1259 and 1260, Silver Chip and Gold Chip). 0x1414fd270 rolls them for each hit, 0x141501970 counts them (at most 20 and 5), 0x1414fc750 lets them fall.
The counted rolls use the best worn item factor (drops x smackdown) of the hits before, so the first hit gives nothing.

`0/5`, terminal effects, 68 bytes, name = text 107852 + row, description = text 107877 + row (rows 1 to 25). 0x1412d6e80 multiplies the floats of all active effects: 0x0C experience, 0x10 rubies, 0x14 normal drops, 0x18 scratch recovery,
0x1C status effects, 0x20 movement speed, 0x24 charge speed, 0x28 knockback, 0x2C encounters, 0x30 rare drops, 0x34 gravity in a knockback, 0x38 the other effects.
`3/46` 0x04 is the hardness, -99 to 99; the info screen shows it plus 100, and marks the floats from 0x08 as weak (above 1) or resistant (below 1).

`3/17`, weapons of enemies, 44 bytes: 0x0C row in `3/36`, 0x10 row in `3/35`, as for guns. `3/24` 0x18 (4 x u32) and `3/31` 0x0C and 0x10 are rows in it. `3/36` 0x04 is probably the range.
`3/35` 0x04 is a row in `3/14`, 0x30 a row in `3/57`. `3/14`, 12 bytes: 0x04 above 0 for hollow-point and below 0 for metal-coated bullets, 0x08 the kind of damage (0 physical, 1 fire,
2 ice, 3 electric, 4 poison). `3/57`, status effects: floats at 0x04 poison, 0x08 burning, 0x0C freezing, 0x10 electrocution. The function at 0x1415b11c0 multiplies the damage (0x08), the
number of bullets and the float of `3/46` for that kind. `3/35` 0x0C is the most
that is added at random, 0x2C the kind of hit (0 scratch, 1 direct; always that of the gun, not of the bullets). `3/36` 0x11 is the chance to hit in percent.

Damage in the program: 0x141500b50 makes the amount: (0x08 + random x 0x0C) x factor of the shot x factor of the attacker (at 0xCB0 of the object; from `3/16` for enemies, and for some
fights also `3/21` 0x04), rounded, at least 1. 0x14151f290 multiplies it by max(0, 1 - hardness x `3/14` 0x04 / 10000), by the resistance, by the `3/46` rows of active status effects, by the
number at 0xB4 of the hit (charge bonus, normally 1), for machine guns by the charge (`3/51` 0x0C), and mostly by a random 0.9 to 1.1. 0x14151f610 takes it from the health: scratch damage is also added
to a second counter, and something dies only when health + counter is 0; direct damage clears the counter. Numbers are kept 0x1273 too high in memory.

`3/51`, 56 bytes, one row for each level. 0x04 experience: finds the weapon level. The floats are for the charge level on the target: 0x08 HP break (handguns), 0x0C damage (machine guns),
0x10 knockdown (thrown items). 0x14 9 x u32 rows in `3/63`: 3 weapon types (handgun, machine gun, thrown) for each of the 3 heroes. Heroes are 0 Zephyr, 1 Leanne, 2 Vashyron
(number at 0x6F0 of the object; the battle screen shows text 133110 + number: Z, L, V; the hero's row in `3/48` is number + 1). The charge level is the charge / 100 (0x141510c90).
`3/63`, charge bonuses, 16 bytes: 0x04 float factor, 0x08 row in `3/57` that is multiplied into the status effects, 0x0C u8 chance in percent, 0x0D u8 type (0 knockdown, 1 penetration,
2 damage, 3 stun, 4 full scratch, 5 ailment, 6 charge cancel, 7 hyper damage). The name of row N is N + 107902. 0x14150e210 rolls the chances and fills the multipliers of the hero (0xF98).
`3/35` 0x20 is the chance to knock down in percent.

`3/0`, status effects, 132 bytes, row = status + 1: 0x04 row in `3/14` (kind of damage), 0x08 row in `3/46` (factors for the damage taken), 0x0C time in 1/60 s, 0x10 u8 damage each second in percent of full health, 0x11 u8 1 direct, 0 scratch,
0x14 float speed, 0x18 float charge speed, 0x1C float that divides a time in 0x1414fb9c0, 0x20 float whose use was not found. Status 0 to 5: poison, burning, freezing, electrocution, stun, oil; 12 speed, 13 to 17 half damage.
`3/35` 0x34 is a row in `3/57` too: a chance for each status that the shot removes it.
The state object (0xB60 of a fighter) has 24 bits at 0xEC, the times left from 0x18 and the times since the last damage from 0x78. 0x1414f9da0 runs each frame and subtracts the frame time
(seconds x 60 x game speed, 0x1412f8da0). 0x14151ed50 rolls the chance: `3/57` float of the shot x bonus x target (`3/24` 0x54, row in `3/57`; for heroes the worn items). 0x14151f610 starts the time.

The flags of the bonuses are at 0xBC to 0xC0 of the hit (penetration, stun, full scratch, charge cancel, hyper damage); 0x14151f610 reads them. Parts are found by direction, 0 to 15 around the enemy.
Penetration adds direction + 8, hyper damage takes all 16. Stun is bit 4 at 0xEC of the state object, its time at 0x28; the 90 comes from `3/0` row 5, 0x0C. Charge cancel calls 0x141500560,
which clears the list of targets with their charge. `3/24` 0x40 float factor for knockdown, 0x4C float chance for full scratch, 0x2A u8 1: a hit on the body does not stun.

`3/13`, characters, 36 bytes: row number = character number, 0x14 alphabetical places. People get their model from scripts: command 0x32 has the model in argument 1 and the character in argument 16 (0 = none). Model files of maps: folder type 40000000 (2 to 190 and some test maps), and 20000 to 20999 (battle maps) if the file is not in a folder of type 20000000, where the same numbers are people; a few maps have more files with
0x20000 to 0x50000 + number. The place name is text 5287 + number. Items: `1/3` 0x10 -> `1/11` 0x08, or `1/3` 0x08 -> `1/9` 0x04 (if its byte 0x0C is not 1), give a row of `1/1`, where 0x04 is the model.
