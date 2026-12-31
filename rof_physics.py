#!/usr/bin/env python3
"""Read Resonance of Fate physics files: the solid bodies and joints of falling characters (ragdolls) and loose objects.

usage: rof_physics.py FILE...                              list the bodies and joints
       rof_physics.py FILE --model M.fsa --obj OUT.obj     write the bodies as meshes, placed on the model
Bodies are attached to bones of a model. That model is normally the FSA file in the same folder. Load OUT.obj together with
the model's own .obj (rof_fsa.py --obj) to see both. OUT must not exist yet. Files must be unpacked
(rof_pack.py --unpack does that). Needs numpy for --model.
"""
import argparse, collections, math, struct, sys

class PhysicsError(Exception): pass

SHAPE = {0: 'box', 1: 'sphere', 2: 'capsule'}
JOINT = {0: 'pin', 1: 'cone', 2: 'hinge'}
# material: 0 = the default; centre and angles (radians, about x, then y, then z): in the bone's axes
# size: box (full x, y, z), sphere (radius,), capsule (length between the two end centres, radius), lying along its y axis
Body = collections.namedtuple('Body', 'bone kind material centre angles size')
# a, b: numbers of the two bodies; position: in the model's axes; axis: cone a direction, hinge 'x', 'y' or 'z';
# limits in degrees: cone (swing, twist), hinge (lowest, highest)
Joint = collections.namedtuple('Joint', 'name kind a b position axis limits')

def _name(b): return b.split(b'\0')[0].decode('latin-1')

class Physics:
    def __init__(self, b):
        if b[4:8] != b'DRHC': raise PhysicsError('not a physics file')
        try: self._read(b)
        except (struct.error, KeyError, IndexError, ValueError, OverflowError): raise PhysicsError('the file is damaged or cut short')

    def _read(self, b):
        nbodies, njoints = struct.unpack_from('<2I', b, 8); bodies, joints = struct.unpack_from('>2I', b, 16)    # yes, big-endian
        if bodies + 76 * nbodies > len(b) or njoints and joints + 128 * njoints > len(b): raise ValueError
        self.bodies = []; self.joints = []
        for o in range(bodies, bodies + 76 * nbodies, 76):
            f = struct.unpack_from('<10f', b, o); kind = SHAPE[struct.unpack_from('<I', b, o + 40)[0]]
            size = {'box': f[7:10], 'sphere': f[8:9], 'capsule': f[7:9]}[kind]
            self.bodies.append(Body(_name(b[o + 44:o + 76]), kind, max(0, -int(f[0])), f[1:4], f[4:7], size))
        for o in range(joints, joints + 128 * njoints, 128):
            f = struct.unpack_from('<10f', b, o); a, c, kind = struct.unpack_from('<3I', b, o + 0x54); kind = JOINT[kind]
            if max(a, c) >= nbodies: raise ValueError
            axis, limits = {'pin': (None, ()), 'cone': (f[3:6], f[6:8]), 'hinge': (None, (f[6], f[9]))}[kind]
            if kind == 'hinge': axis = 'xyz'[int(f[3])]
            self.joints.append(Joint(_name(b[o + 0x60:o + 0x80]), kind, a, c, f[:3], axis, limits))

def mesh(s):
    """-> points in the bone's axes, faces (counted from 0)"""
    import numpy as np, rof_fca
    size = tuple(v / 2 for v in s.size) if s.kind == 'box' else s.size
    p, faces = rof_fca.mesh(rof_fca.Shape('', '', s.kind, 0, (0, 0, 0), 0, size)); p = np.array(p, float)
    if s.kind == 'capsule': p = np.c_[-p[:, 1], p[:, 0], p[:, 2]]                  # from the x axis to the y axis
    (cx, cy, cz), (sx, sy, sz) = np.cos(s.angles), np.sin(s.angles)
    turn = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]] @ [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    return p @ turn.T + s.centre, faces

def write_obj(f, model, out):
    """-> (bodies written, names of bones the model does not have)"""
    import numpy as np
    world = {}; base = 1; done = 0; missing = set()
    for n in model.nodes(): world.setdefault(n['name'], n['world'])
    for s in f.bodies:
        if s.bone not in world: missing.add(s.bone); continue
        p, faces = mesh(s); p = np.c_[p, np.ones(len(p))] @ world[s.bone].T
        out.write('o %s_%s\n' % (s.bone.replace(' ', '_'), s.kind))
        for v in p: out.write('v %.6g %.6g %.6g\n' % tuple(v[:3]))
        for q in faces: out.write('f %s\n' % ' '.join(str(base + i) for i in q))
        base += len(p); done += 1
    return done, sorted(missing)

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+')
    p.add_argument('--model'); p.add_argument('--obj'); a = p.parse_args()
    if bool(a.model) != bool(a.obj): p.error('--model and --obj go together')
    if a.obj and len(a.files) > 1: p.error('--obj takes one physics file')
    num = lambda v: ' '.join('%.6g' % (round(x, 4) + 0.) for x in v)
    for name in a.files:
        with open(name, 'rb') as h: f = Physics(h.read())
        print('%s: %d bodies, %d joints' % (name, len(f.bodies), len(f.joints)))
        if a.obj:
            import rof_fsa
            try:
                with open(a.model, 'rb') as h: model = rof_fsa.Fsa(h.read())
            except rof_fsa.FsaError as e: raise PhysicsError('%s: %s' % (a.model, e))
            if not {s.bone for s in f.bodies} & {n['name'] for n in model.nodes()}: raise PhysicsError('the model has none of the bones; try another model')
            with open(a.obj, 'x') as h: done, missing = write_obj(f, model, h)
            print('%s: %d bodies' % (a.obj, done))
            if missing: print('left out, the model does not have these bones: ' + ' '.join(missing))
            continue
        for s in f.bodies:
            size = {'box': 'size %s', 'sphere': 'radius %s', 'capsule': 'length and radius %s'}[s.kind] % num(s.size)
            print('  body  %-24s %-8s material %d  centre %s  angles %s  %s' % (s.bone, s.kind, s.material, num(s.centre), num(map(math.degrees, s.angles)), size))
        for j in f.joints:
            how = {'pin': '', 'cone': 'swing %.6g twist %.6g around %s', 'hinge': 'from %.6g to %.6g around %s'}[j.kind]
            if how: how %= (*j.limits, j.axis if j.kind == 'hinge' else num(j.axis))
            print('  joint %-24s %-8s %s - %s  at %s  %s' % (j.name, j.kind, f.bodies[j.a].bone, f.bodies[j.b].bone, num(j.position), how))

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    try: main()
    except (PhysicsError, OSError) as e: sys.exit('rof_physics: %s' % e)
    except BrokenPipeError: sys.stderr.close()
