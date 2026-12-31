#!/usr/bin/env python3
"""Read Resonance of Fate scenario scripts (SNC): the compiled programs that run events, cutscenes and maps.

usage: rof_script.py FILE...             print the script as readable steps
       rof_script.py FILE --uses         list the models, animations, sounds and voices it names
Files must be unpacked (rof_pack.py --unpack does that). Most command names are the developers' own. Names that end in ?
are guesses, and cmd_ with a number is unknown. {480 to 600} gives the frames of a scene in which an action runs. FORMATS.md
explains the variables and the main actions.
"""
import argparse, collections, struct, sys

class ScriptError(Exception): pass

# the developers' own names: command -> (class name in the program[, argument with the start frame[, argument with the length]])
ACTIONS = {
    0x36: ('chara_foot_land_correct', 3, 1), 0x37: ('chara_status', 5, 3), 0x38: ('chara_program_lod',), 0x39: ('chara_course_move',),
    0x3C: ('chara_head', 8, 6), 0x3D: ('chara_rand_move',), 0x3E: ('chara_expression_normal',), 0x3F: ('chara_region_show', 4, 2),
    0x46: ('camera_lens', 2, 1), 0x47: ('camera_clipping_plane', 8, 6), 0x48: ('camera_rotate',), 0x49: ('camera_grain', 3, 2),
    0x4A: ('camera_vignetting', 3, 2), 0x4B: ('camera_ols', 23, 22), 0x4C: ('camera_bloom', 16, 12), 0x4D: ('camera_mb_move', 30, 32),
    0x4E: ('camera_mb_view', 5, 7), 0x4F: ('camera_mb_roll', 5, 7), 0x50: ('camera_motion_blur', 12, 11), 0x51: ('camera_iris', 2, 1),
    0x52: ('camera_dof', 4, 3), 0x55: ('camera_fog', 13, 9), 0x56: ('camera_ecm', 2, 1), 0x57: ('camera_zoom', 6, 4), 0x58: ('camera_switch', 2, 1),
    0x59: ('camera_roll', 6, 4), 0x5A: ('camera_view', 6, 4), 0x5B: ('camera_f_stop', 6, 4), 0x5C: ('camera_depth', 6, 4),
    0x5D: ('camera_shutter', 6, 4), 0x5E: ('camera_exposure', 6, 4), 0x5F: ('camera_mode',), 0x60: ('camera_position',),
    0x61: ('camera_course_move', 26), 0x62: ('camera_quake',), 0x63: ('camera_metering',), 0x64: ('camera_light_shafts', 2, 1),
    0x65: ('camera_exposure_offset',), 0x6E: ('object_wait_frame',), 0x71: ('object_position',), 0x72: ('object_posture', 14, 8),
    0x73: ('object_animation', 10, 6), 0x75: ('object_course_move', 17), 0x77: ('object_multipass_id', 6, 5), 0x78: ('object_link', 6, 5),
    0x79: ('object_shadow_bias', 3, 2), 0x7A: ('object_light_id', 3, 2), 0x7B: ('object_self_shadow',), 0x7C: ('object_show', 2, 3),
    0x7D: ('object_scale', 10, 6), 0x7E: ('object_color', 10, 6), 0x7F: ('object_alpha', 7, 3), 0x80: ('object_parts_alpha_to_coverage',),
    0x81: ('object_dynamics', 7, 5), 0x82: ('object_parts_show', 2, 3), 0x84: ('object_fly', 2, 1), 0x85: ('object_motion_blur', 7, 3),
    0x86: ('object_parts_alpha_test',), 0x87: ('object_parts_color', 11, 7), 0x88: ('object_direction',), 0x89: ('object_remove',),
    0x8A: ('object_alpha_to_coverage', 2, 1), 0x8B: ('object_alpha_test',), 0x8C: ('object_execute_modifiers_once', 1, 2),
    0xA3: ('map_animation', 6, 4), 0xA5: ('map_ex_animation', 6, 4), 0xA6: ('map_status', 2, 1), 0xA8: ('map_shadow_param', 18, 17),
    0xC9: ('wnd_select',), 0xCA: ('wnd_caption', 10, 8), 0xCB: ('wnd_chapter', 1, 2), 0xCC: ('wnd_image',), 0xCD: ('wnd_map_name',),
    0xCE: ('wnd_request_contents',), 0xCF: ('wnd_yes_no',), 0xD0: ('wnd_script', 10, 8), 0xD3: ('wnd_default_message',), 0xD6: ('wnd_modify_select',),
    0xD7: ('wnd_arena_ranking',), 0xD8: ('wnd_end_chapter',), 0x12C: ('media_play_bgm', 4, 5), 0x12D: ('media_foot_se', 3, 1),
    0x130: ('media_volume_bgm', 3, 2), 0x133: ('media_direct_se', 6, 7), 0x134: ('media_wait_stop_se',), 0x143: ('media_replay_se', 2, 1),
    0x144: ('media_stop_se', 2, 1), 0x147: ('media_volume_se', 3, 2), 0x148: ('media_pitch_se',), 0x149: ('media_pan_se',), 0x15E: ('game_shop',),
    0x15F: ('game_item',), 0x162: ('game_slow_motion', 2, 1), 0x163: ('game_money',), 0x165: ('game_fade_foot',), 0x166: ('game_analyze',),
    0x167: ('game_compose',), 0x168: ('game_guild',), 0x16C: ('game_boutique',), 0x16D: ('game_clothes',), 0x16E: ('game_save_load',),
    0x170: ('game_tutorial',), 0x172: ('game_monster_book',), 0x173: ('game_achievement',), 0x174: ('game_arena',), 0x175: ('game_tutorial_menu',),
    0x186: ('wind_accel', 6, 4), 0x187: ('wind_range', 6, 4), 0x188: ('wind_radius',), 0x189: ('wind_attenuation',),
    0x190: ('effect_cross_fade', 2, 1), 0x191: ('effect_monotone', 8, 4), 0x192: ('effect_brightness_contrast', 9, 5), 0x193: ('effect_fade', 9, 5),
    0x194: ('effect_film_sim_filter', 13, 11), 0x195: ('effect_color_temperature',), 0x196: ('effect_tone_curve', 4, 1),
    0x197: ('effect_rgb_tone_curve', 8, 1), 0x198: ('effect_zoom_blur', 11, 7), 0x199: ('effect_transition',), 0x19A: ('effect_qcb',),
    0x1A4: ('light_intensity', 6, 4), 0x1A5: ('light_range', 6, 4), 0x1A6: ('light_id', 3, 2), 0x1A7: ('light_status',), 0x1A8: ('light_core', 6, 4),
    0x1A9: ('light_penumbra', 6, 4), 0x1AA: ('light_ground_color', 10, 6), 0x1BB: ('special_actuater',), 0x1BC: ('special_elevator',),
    0x1BD: ('special_self_shadow',), 0x1C2: ('special_mission_conversation',)}
# commands without a class; named after what their code does, ? = a guess
COMMANDS = {0x04: 'wait_for', 0x0A: 'wait_frames', 0x0B: 'group', 0x0C: 'wait_group', 0x0D: 'select', 0x0E: 'scene_begin', 0x0F: 'skip_to_here',
    0x10: 'scene_end', 0x13: 'prepare', 0x14: 'event_begin', 0x15: 'event_end', 0x32: 'create_object', 0x33: 'on_event?', 0x53: 'camera_save?',
    0x54: 'camera_restore?', 0x74: 'delete_object?', 0x83: 'object_switches?', 0x96: 'create_touch_box', 0x97: 'create_touch_cylinder',
    0x98: 'create_touch_sphere', 0x99: 'create_trigger_box', 0x9A: 'create_trigger_cylinder', 0x9B: 'create_trigger_sphere', 0x9D: 'go_to_map',
    0x9E: 'create_light', 0x9F: 'create_map_part', 0xA0: 'create_wind', 0xC8: 'message_0xc8', 0x131: 'save_music', 0x132: 'restore_music',
    0x140: 'create_sound', 0x161: 'set_locks', 0x1B9: 'create_locator', 0x1BA: 'create_light_0x1ba', 0x1BE: 'create_wind_0x1be',
    0x1BF: 'create_atr', 0x1C0: 'create_dynamics', 0x1C4: 'special_before_event', 0x1C5: 'special_after_event'}
COMMANDS.update((n, 'no_effect_0x%x' % n) for n in (0x8F, 0xA2, 0x169, 0x1C6, 0x1CF))      # empty in this version of the game
COMMANDS.update((n, a[0]) for n, a in ACTIONS.items())
# (command, argument number): kind of file whose id it is
FILES = {(0x32, 1): 'model', (0x73, 11): 'animation', (0x73, 12): 'animation', (0xA5, 8): 'animation', (0xD0, 3): 'voice',
    (0xC8, 3): 'audio', (0x133, 0): 'sound', (0x140, 1): 'sound'}
OPERATORS = [None] + '+ - * / % > < >= <= == != & | ^ && || ! ~ ='.split()
CALL, JUMP, JUMP_IF, RETURN, PUSH, POP, OPERATOR = 1, 2, 3, 5, 7, 8, 9
Step = collections.namedtuple('Step', 'at op args')         # at: position in the code, in words; args: Arg list
Arg = collections.namedtuple('Arg', 'kind field value')     # kind: one letter, see FORMATS.md; value: int or float

def _arg(tag, v):
    if tag >> 8 & 255: v = struct.unpack('<f', struct.pack('<I', v))[0]
    elif v >> 31: v -= 1 << 32
    return Arg(chr(tag >> 24), tag & 255, v)

class Script:
    def __init__(self, b):
        if b[:4] != b'SNC-': raise ScriptError('not a script file')
        if b[4:8] != b'3.00': raise ScriptError('unknown script version')
        try: self._read(b)
        except (struct.error, IndexError, ValueError): raise ScriptError('the file is damaged or cut short')

    def _read(self, b):
        self.start, _, code, ncode, data, ndata, text, ntext = struct.unpack_from('<8I', b, 8)      # all in 4-byte words
        if 4 * max(code + ncode, data + ndata, text + ntext) > len(b): raise ValueError
        words = lambda o, n: struct.unpack_from('<%dI' % n, b, 4 * o)
        w = words(code, ncode); self.steps = []; p = 0
        while p < ncode:
            n = w[p] >> 16
            if n % 2 or p + 1 + n > ncode: raise ValueError
            self.steps.append(Step(p, w[p] & 0xFFFF, [_arg(w[k], w[k + 1]) for k in range(p + 1, p + 1 + n, 2)])); p += 1 + n
        w = words(data, ndata); self.lists = {}; p = 0
        while p < ndata:
            n = w[p]
            if n % 2 or p + 1 + n > ndata: raise ValueError
            self.lists[p] = [_arg(w[k], w[k + 1]) for k in range(p + 1, p + 1 + n, 2)]; p += 1 + n
        self._text = b[4 * text:4 * (text + ntext)]; places = {s.at for s in self.steps}
        if self.start not in places: raise ValueError
        for s in self.steps:
            for a in s.args:
                if a.kind == '@' and a.value not in self.lists or a.kind == '&' and self.target(s, a) not in places | {ncode}: raise ValueError
                if a.kind == '$': self.string(a.value)
            if s.op == OPERATOR and not 0 < s.args[0].value < len(OPERATORS): raise ValueError

    def string(self, o):
        if not 0 <= o < len(self._text): raise ValueError
        return self._text[o:self._text.index(b'\0', o)].decode('latin-1')

    def target(self, step, a):
        """Where an & argument leads. Jumps count from their own place, everything else from the start of the code."""
        return a.value + (step.at if step.op in (JUMP, JUMP_IF) else 0)

    def files(self):
        """(kind, file id) of every file the script names itself, in order of first use."""
        found = {}
        for s in self.steps:
            for i, a in enumerate(s.args):
                kind = FILES.get((s.op, i))
                if kind and a.kind == 'e' and a.value not in (0, -1): found[kind, a.value & 0xFFFFFFFF] = 1
        return list(found)

    def show(self, a, step=None):
        if a.kind == '&': return 'L%d' % self.target(step, a)
        if a.kind == '$': return '"%s"' % self.string(a.value)
        if a.kind == '@': return '[%s]' % ', '.join(self.show(x) for x in self.lists[a.value])
        v = '%.6g' % a.value if isinstance(a.value, float) else str(a.value)
        if a.kind in 'ne': return v
        if a.kind in 'abdopt' and v == '0': v = ''              # there is only one of each
        return a.kind + v + ('.%d' % a.field if a.field else '')

    def frames(self, step):
        """When an action runs, in frames from the start of its scene."""
        v = [step.args[i] for i in ACTIONS.get(step.op, ())[1:] if i < len(step.args)]
        if not v or any(a.kind != 'n' for a in v): return ''
        if len(v) == 1:                                         # a path: its first list holds the key frames
            keys = self.lists[step.args[4].value]
            if not keys: return ''
            v.append(keys[-1])
        return '   {%g to %g}' % (v[0].value, v[0].value + v[1].value)

    def lines(self):
        """(position, text) of every step; position is None for a label line. Calculations are put back together."""
        labels = {self.start: 'start'}
        for s in self.steps:
            for a in s.args:
                if a.kind == '&' : labels.setdefault(self.target(s, a), None)
        stack = []; out = []
        def flush():
            for at, t in stack: out.append((at, 'push ' + t))
            stack.clear()
        for s in self.steps:
            if s.at in labels:
                flush(); out.append((None, 'L%d:%s' % (s.at, '  (start)' if labels[s.at] else '')))
            args = [self.show(a, s) for a in s.args]
            if s.op == PUSH: stack.append((s.at, args[0])); continue
            if s.op == OPERATOR:
                name = OPERATORS[s.args[0].value]; need = 1 if name in '!~' else 2
                if len(stack) >= need:
                    x = stack[-need:]; del stack[-need:]
                    if name == '=':
                        flush(); t = x[1][1]; out.append((x[0][0], '%s = %s' % (x[0][1], t[1:-1] if t[0] == '(' else t)))
                    else: stack.append((x[0][0], '(%s %s %s)' % (x[0][1], name, x[1][1]) if need == 2 else name + x[0][1]))
                    continue
                flush(); out.append((s.at, 'operator ' + name)); continue
            flush()
            if s.op == 0: t = 'stop'
            elif s.op == CALL: t = 'call ' + args[0]
            elif s.op == JUMP: t = 'goto ' + args[0]
            elif s.op == JUMP_IF: t = 'if a goto ' + args[0]
            elif s.op == RETURN: t = 'return'
            elif s.op == POP: t = 'pop ' + args[0]
            else:
                for i, a in enumerate(s.args):
                    if (s.op, i) in FILES and a.kind == 'e' and a.value not in (0, -1): args[i] = '%s:%08x' % (FILES[s.op, i], a.value & 0xFFFFFFFF)
                t = '%s(%s)' % (COMMANDS.get(s.op, 'cmd_%03x' % s.op), ', '.join(args))
                t += self.frames(s)
            out.append((s.at, t))
        flush(); end = self.steps[-1]; end = end.at + 1 + 2 * len(end.args)
        if end in labels: out.append((None, 'L%d:' % end))
        return out

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+')
    p.add_argument('--uses', action='store_true'); a = p.parse_args()
    for name in a.files:
        with open(name, 'rb') as h: f = Script(h.read())
        print('%s: %d steps, %d lists' % (name, len(f.steps), len(f.lists)))
        if a.uses:
            for kind, n in sorted(f.files()): print('  %-10s %08x' % (kind, n))
            continue
        for at, t in f.lines(): print(t if at is None else '%8d  %s' % (at, t))

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    try: main()
    except (ScriptError, OSError) as e: sys.exit('rof_script: %s' % e)
    except BrokenPipeError: sys.stderr.close()
