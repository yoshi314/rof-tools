"""Turn a .glb of rof_faa.py or the viewer into a Blender file (.blend) with everything inside.

usage: blender --background --factory-startup --python rof_blend.py -- MODEL.glb OUT.blend

This script runs inside Blender, not with python3. The viewer uses it for "Save as .blend". Tried with Blender 5.0.
OUT.blend has the textures packed, 60 frames per second, the frame range of the animation, and centimetres as unit, because
the game's people are about 170 units tall. Points without a mesh (places for effects, weapons and so on) are there but hidden:
Alt+H shows them.
"""
import os, sys


def find():
    """The path of Blender on this computer, or None"""
    import glob, shutil
    places = [os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'Blender Foundation', 'Blender *', 'blender.exe')] if os.name == 'nt' \
        else ['/Applications/Blender.app/Contents/MacOS/Blender']
    version = lambda p: [int(x) for x in __import__('re').findall(r'\d+', os.path.basename(os.path.dirname(p)))]
    return shutil.which('blender') or next(iter(sorted((p for x in places for p in glob.glob(x)), key=version, reverse=True)), None)


def convert(source, target):
    import bpy
    if os.path.exists(target): raise SystemExit('rof_blend: %s already exists' % target)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 60                                     # before the import, which turns seconds into frames
    bpy.ops.import_scene.gltf(filepath=source)
    scene.unit_settings.system, scene.unit_settings.scale_length, scene.unit_settings.length_unit = 'METRIC', .01, 'CENTIMETERS'
    for o in scene.objects:
        if o.type == 'EMPTY': o.hide_set(True)
        if o.type == 'ARMATURE': o.show_in_front = True; o.data.display_type = 'STICK'
    ends = [a.frame_range[1] for a in bpy.data.actions]
    scene.frame_start, scene.frame_end = 0, max(1, round(max(ends))) if ends else 1
    scene.frame_set(0)
    for screen in bpy.data.screens:                           # show the textures, and the whole model, when the file is opened
        for area in screen.areas:
            if area.type != 'VIEW_3D': continue
            view = area.spaces.active; view.shading.type = 'MATERIAL'; view.clip_start, view.clip_end = 1, 100000
            view.region_3d.view_location = (0, 0, 85); view.region_3d.view_distance = 400
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(target), compress=True)


if __name__ == '__main__':
    files = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(files) != 2: raise SystemExit(__doc__)
    convert(*files)
