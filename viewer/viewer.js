import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const $ = id => document.getElementById(id);
const ROWS = 400;                                   // rows shown at once; the search finds the rest
const LARGE = 100000;                               // entries from here on are the high-resolution versions

// ---- the 3D view ----
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
$('stage').append(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x2b2f36);
const sun = new THREE.DirectionalLight(0xffffff, 1.8);
scene.add(new THREE.HemisphereLight(0xffffff, 0x9a9fa8, 3), sun);
const camera = new THREE.PerspectiveCamera(40, 1, .1, 1000);
const controls = new OrbitControls(camera, renderer.domElement);
let grid = null, model = null, nodes = [], mixer = null, action = null, clip = null, rest = [];
let busy = 0;                                       // number of the last click; answers to older clicks are dropped

let placed = null, placedFor = 1;                   // where lookAtModel put the camera, and for which width / height (1 at most)
new ResizeObserver(() => {
  const w = $('stage').clientWidth, h = $('stage').clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h);
  if (model && !film && placed && camera.position.distanceTo(placed) < 1e-3 * camera.position.distanceTo(controls.target)) {     // not moved yet: keep the whole model in view
    camera.position.sub(controls.target).multiplyScalar(placedFor / Math.min(1, w / h)).add(controls.target);
    placed.copy(camera.position);
    placedFor = Math.min(1, w / h);
  }
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  if (model) draw();                                // setSize empties the picture
}).observe($('stage'));

const timer = new THREE.Timer();
renderer.setAnimationLoop(() => {
  timer.update();
  const step = Math.min(timer.getDelta(), .1);
  if (film) showFilm(step);
  else if (mixer && action) {
    if (!action.paused) mixer.update(step * Number($('speed').value));
    showTime();
  }
  follow();
  if (!film?.camera || !$('game').checked) controls.update();
  sun.position.copy(camera.position).sub(controls.target).normalize().add(new THREE.Vector3(.3, .6, 0));
  if (model) draw();
});

// The game camera has 16:9 pictures: black bars fill the rest
function draw() {
  const w = $('stage').clientWidth, h = $('stage').clientHeight, game = Boolean(film?.camera) && $('game').checked;
  const wide = game ? Math.min(w, h * 16 / 9) : w, high = game ? wide * 9 / 16 : h;
  if (game) { renderer.setScissorTest(false); renderer.setViewport(0, 0, w, h); renderer.setClearColor(0x000000, 1); renderer.clear(); }
  renderer.setViewport((w - wide) / 2, (h - high) / 2, wide, high);
  renderer.setScissor((w - wide) / 2, (h - high) / 2, wide, high);
  renderer.setScissorTest(game);
  if (Math.abs(camera.aspect - wide / high) > 1e-4) { camera.aspect = wide / high; camera.updateProjectionMatrix(); }
  renderer.render(scene, camera);
}

// Walking and running really move the model: the camera goes along with the middle of the bones
let bones = [], last = null;
function follow() {
  if (!model || !bones.length) return;
  model.updateMatrixWorld();
  const now = new THREE.Vector3(), p = new THREE.Vector3();
  for (const b of bones) now.add(p.setFromMatrixPosition(b.matrixWorld));
  now.divideScalar(bones.length).setY(0);
  if (last && $('follow').checked) { p.subVectors(now, last); camera.position.add(p); controls.target.add(p); }
  last = now;
}

// The box around the model. Maps have small signs far outside, which would make everything else tiny: they do not count.
// Neither do empty meshes: people have over a hundred for the shapes of the mouth.
function boxOfModel() {
  const parts = [], middle = new THREE.Vector3(), all = new THREE.Box3();
  model.traverse(o => { if (o.isMesh) { const b = new THREE.Box3().setFromObject(o, true); if (!b.isEmpty() && !b.min.equals(b.max)) parts.push(b); } });
  const median = list => list.sort((a, b) => a - b)[list.length >> 1] ?? 0;
  const centres = parts.map(b => b.getCenter(new THREE.Vector3()));
  for (const k of 'xyz') middle[k] = median(centres.map(c => c[k]));
  let skin = false;
  model.traverse(o => { skin ||= o.isSkinnedMesh; });
  const limit = !skin && parts.length > 20 ? 6 * median(centres.map(c => c.distanceTo(middle))) : Infinity;
  parts.forEach((b, i) => { if (centres[i].distanceTo(middle) <= limit) all.union(b); });
  return all;
}

function lookAtModel() {
  camera.fov = 40;
  const box = boxOfModel();
  if (box.isEmpty()) box.set(new THREE.Vector3(-1, -1, -1), new THREE.Vector3(1, 1, 1));
  const ball = box.getBoundingSphere(new THREE.Sphere()), r = Math.max(ball.radius, 1e-3);
  const far = r / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) / Math.min(1, camera.aspect);
  controls.target.copy(ball.center);
  camera.position.copy(ball.center).add(new THREE.Vector3(.35, .2, 1).normalize().multiplyScalar(far));
  placed = camera.position.clone();
  placedFor = Math.min(1, camera.aspect);
  camera.near = r / 500;
  camera.far = far + r * 20;
  camera.updateProjectionMatrix();
  if (grid) { scene.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
  const size = 10 ** Math.ceil(Math.log10(r * 2));
  grid = new THREE.GridHelper(size, 10, 0x707782, 0x4a505a);
  grid.position.set(ball.center.x, box.min.y, ball.center.z);
  grid.visible = $('grid').checked;
  scene.add(grid);
}

function clearModel() {
  closeGallery();
  endFilm();
  stopAnimation();
  if (model) {
    scene.remove(model);
    model.traverse(o => {
      o.geometry?.dispose();
      o.skeleton?.dispose();
      for (const m of [o.material ?? []].flat()) {
        for (const t of [...Object.values(m), shiny.get(m)?.specularColorMap, reliefs.get(m)]) if (t?.isTexture) { t.dispose(); t.source.data?.close?.(); }
        m.dispose();
      }
    });
  }
  model = null;
  renderer.clear();
}

async function get(path) {
  const r = await fetch('api/' + path);
  if (!r.ok) {
    const text = await r.text();
    let message = text;
    try { message = JSON.parse(text).error; } catch { /* plain text */ }
    throw new Error(message);
  }
  return r;
}

async function showModel(n) {
  const me = ++busy;
  $('sound').hidden = true;
  $('audio').pause();
  closeGallery();
  motion = listed = null;
  seen = n;
  say('Converting the model…');
  try {
    await askOutfits();
    const info = await putModel(n, me);
    if (!info) return;
    showClothes(n);
    if (outfits.why && !$('status').textContent && /^(Zephyr|Leanne|Vashyron)\b/.test(document.querySelector('h1').textContent)) say(outfits.why);
    const status = $('status').textContent;
    showAnimations(n, []);
    if (!status) say('Looking for animations…');
    const list = await (await get('animations/' + n)).json();
    if (me !== busy) return;
    say(status);
    showAnimations(n, list);
    listed = n;
  } catch (e) {
    if (me === busy) { clearModel(); fail(e); }
  }
}

// Load a model and show it. Returns nothing if something else was clicked meanwhile.
async function putModel(n, me, stay = false) {
    const wear = wearOf(n), data = await (await get('model/' + n + wear)).arrayBuffer();
    if (me !== busy) return;
    const gltf = await new GLTFLoader().parseAsync(data, '');
    const info = await (await get('info/' + n + wear)).json();
    if (me !== busy) return;
    clearModel();
    shown = n;
    model = gltf.scene;
    nodes = [];
    for (const [o, where] of gltf.parser.associations) if (where?.nodes !== undefined && o.isObject3D) nodes[where.nodes] ??= o;
    model.traverse(o => { o.frustumCulled = false; });
    rest = nodes.map(o => o && [o.position.clone(), o.quaternion.clone(), o.scale.clone(), weightsOf(o)]);
    scene.add(model);
    setWireframe();
    setShine();
    setRelief();
    bones = [];
    last = null;
    model.traverse(o => { if (o.isSkinnedMesh && o.skeleton.bones.length > bones.length) bones = o.skeleton.bones; });
    model.updateMatrixWorld(true);
    if (!stay) lookAtModel();
    $('about').textContent = `${info.triangles.toLocaleString('en')} triangles · ${info.file}`;
    $('view').hidden = false;
    blender = info.blender;
    $('save-blend').hidden = !blender || $('save-model').hidden;
    const heroes = info.missing.some(x => x.startsWith('ZS')) && !info.clothes;
    say(!info.missing.length ? '' : heroes ? 'The textures of the clothes are missing. Extract entry 61 too, then start the viewer again.'
      : `${info.missing.length} textures are not in the extracted files near this model`);
    return info;
}

const meshesOf = o => o.isMesh ? [o] : o.children.filter(c => c.isMesh && !nodes.includes(c));
const weightsOf = o => meshesOf(o).find(m => m.morphTargetInfluences)?.morphTargetInfluences.slice();

function setWireframe() {
  model?.traverse(o => { for (const m of [o.material ?? []].flat()) m.wireframe = $('wire').checked; });
}

const reliefs = new WeakMap();                      // material -> its relief map
function setRelief() {
  model?.traverse(o => {
    for (const m of [o.material ?? []].flat()) {
      if (m.normalMap && !reliefs.has(m)) reliefs.set(m, m.normalMap);
      const wanted = $('relief').checked ? reliefs.get(m) ?? null : null;
      if (reliefs.has(m) && m.normalMap !== wanted) { m.normalMap = wanted; m.needsUpdate = true; }
    }
  });
}

// Shine off: the surface that the exports without --shine have. Relief stays.
const DULL = { specularColorMap: null, ior: 1.5, roughness: .8 };
const shiny = new WeakMap();                        // material -> its own values
function setShine() {
  model?.traverse(o => {
    for (const m of [o.material ?? []].flat()) {
      if (m.specularColorMap && !shiny.has(m)) shiny.set(m, { specularColorMap: m.specularColorMap, ior: m.ior, roughness: m.roughness });
      const own = shiny.get(m), wanted = $('shine').checked ? own : DULL;
      if (own && m.specularColorMap !== wanted.specularColorMap) { Object.assign(m, wanted); m.needsUpdate = true; }
    }
  });
}

// ---- clothes ----
// The heroes' models hold all garments; an item only gives them other textures. Glasses and headwear are small models of their own.
let listed = null;                                 // number of the model whose animations are in the list
let shown = null;                                  // number of the model on the screen
let outfits = null, motion = null;                 // motion: number of the animation that plays
const dressed = new Map();                         // hero -> { outfit, large, items: kind of garment -> number }

async function askOutfits() {
  if (outfits) return;
  try { outfits = (await (await get('outfits')).json()).map((h, k) => ({ ...h, k })); } catch (e) { outfits = []; outfits.why = e.message; }
}
function heroOf(n) {
  for (const hero of outfits ?? []) for (const [k, o] of hero.outfits.entries()) if (o.models.includes(n)) return { hero, k, outfit: o, large: o.models.indexOf(n) };
}
const slotKey = (k, position) => position < 4 ? `${k}.${position}` : `${position}`;     // hair, eyes, glasses, headwear and belt stay when the outfit changes
function wearOf(n) {
  const h = heroOf(n), c = h && dressed.get(h.hero.k);
  if (!c || !Object.keys(c.items).length) return '';
  const code = Array(10).fill('00');
  for (const [, position, optional] of h.outfit.slots) code[position] = String(c.items[slotKey(h.k, position)] ?? (optional ? 0 : 1)).padStart(2, '0');
  return '?wear=' + code.join('');
}

// The item numbers of all chosen clothes, for cutscenes: 545_635, or '' if everyone wears the first clothes
function allWorn() {
  const out = [];
  for (const [k, c] of dressed) {
    if (!c.outfit && !Object.keys(c.items).length) continue;
    for (const [, position, optional, items] of outfits[k].outfits[c.outfit].slots) {
      const number = c.items[slotKey(c.outfit, position)] ?? (optional ? 0 : 1), item = items.find(x => x[0] === number);
      if (item) out.push(item[2]);
    }
  }
  return out.join('_');
}

function showClothes(n) {
  const h = heroOf(n), grid = $('slots');
  $('clothes').hidden = !h;
  if (!h) return;
  const c = dressed.get(h.hero.k) ?? { items: {} };
  dressed.set(h.hero.k, Object.assign(c, { outfit: h.k, large: h.large }));
  const add = (name, options, value, run) => {
    const label = document.createElement('label'), select = document.createElement('select');
    select.id = 'slot-' + name.replaceAll(' ', '-');
    label.htmlFor = select.id;
    label.textContent = name;
    select.append(...options);
    select.value = value;
    select.addEventListener('change', () => run(Number(select.value)));
    grid.append(label, select);
  };
  grid.replaceChildren();
  add('outfit', h.hero.outfits.map((o, k) => {
    const x = new Option(o.models[h.large] < 0 ? `${o.name} (not extracted)` : o.name, k);
    x.disabled = o.models[h.large] < 0;
    return x;
  }), h.k, k => dress(h.hero.outfits[k].models[h.large]));
  for (const [kind, position, optional, items] of h.outfit.slots) {
    const key = slotKey(h.k, position), first = optional ? 0 : 1;
    add(kind, [...(optional ? [new Option('none', 0)] : []), ...items.map(([number, name]) => new Option(name, number))], c.items[key] ?? first, value => {
      const old = { ...c.items };
      if (value === first) delete c.items[key]; else c.items[key] = value;
      dress(n, () => { c.items = old; });
    });
  }
}

// Show the model again with the chosen clothes. The view and the animation go on.
async function dress(n, undo) {
  const me = ++busy, other = n !== listed, ul = $('animations');
  say('Changing the clothes…');
  if (n !== seen) { seen = n; showClothes(n); }     // at once, so that the next choice is for the new outfit
  try {
    const eye = camera.position.clone(), target = controls.target.clone();
    closeGallery();
    const time = action?.time ?? 0, paused = action?.paused ?? false;
    if (!await putModel(n, me, true)) return;
    camera.position.copy(eye);
    controls.target.copy(target);
    const status = $('status').textContent;
    if (other) {
      showAnimations(n, []);
      const list = await (await get('animations/' + n)).json();
      if (me !== busy) return;
      showAnimations(n, list);
      listed = n;
      const b = ul.querySelector(`[data-motion="${motion}"]`);
      if (b) mark(ul, b); else motion = null;
    }
    if (motion !== null) await playAnimation(n, motion, { time, paused });
    else say(status);
  } catch (e) {
    if (me !== busy) return;
    undo?.();                                      // or the hero could not be opened again
    if (shown !== null) showClothes(seen = shown);
    fail(e);
  }
}
let blender = false;                               // whether the server found Blender
async function saveModel(button, what, ending) {
  const n = shown, m = action && motion !== null ? motion : null, me = busy;
  if (n === null) return;
  say(what === 'blend' ? 'Blender is making the file…' : 'Making the file…');
  button.disabled = true;
  try {
    const data = await (await get(`${what}/${n}${m === null ? '' : '/' + m}${wearOf(n)}`)).blob(), a = document.createElement('a');
    a.href = URL.createObjectURL(data);
    a.download = `${document.querySelector('h1').textContent.trim().replace(/[^\w-]+/g, '_') || 'model'}${ending}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    if (me === busy) say('');
  } catch (e) {
    if (me === busy) fail(e);
  } finally {
    button.disabled = false;
  }
}
$('save-model').addEventListener('click', e => saveModel(e.currentTarget, 'save', '.glb'));
$('save-blend').addEventListener('click', e => saveModel(e.currentTarget, 'blend', '.blend'));
$('undress').addEventListener('click', () => {
  const h = heroOf(seen);
  if (!h) return;
  dressed.get(h.hero.k).items = {};
  showClothes(seen);
  dress(seen);
});

// ---- animations ----
// The server sends the movement alone, as a .glb whose node numbers are those of the model.
function readClip(data) {
  const v = new DataView(data), size = v.getUint32(12, true);
  const j = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 20, size))), bin = 28 + size;
  const width = { SCALAR: 1, VEC3: 3, VEC4: 4 };
  const numbers = i => {
    const a = j.accessors[i], b = j.bufferViews[a.bufferView];
    return new Float32Array(data, bin + (b.byteOffset ?? 0) + (a.byteOffset ?? 0), a.count * width[a.type]);
  };
  const tracks = [], anim = j.animations[0];
  for (const c of anim.channels) {
    const o = nodes[c.target.node], s = anim.samplers[c.sampler], t = numbers(s.input), x = numbers(s.output);
    if (!o) continue;
    if (c.target.path === 'weights') {
      for (const m of meshesOf(o)) if (m.morphTargetInfluences) tracks.push(new THREE.NumberKeyframeTrack(m.uuid + '.morphTargetInfluences', t, x));
    } else if (c.target.path === 'rotation') tracks.push(new THREE.QuaternionKeyframeTrack(o.uuid + '.quaternion', t, x));
    else tracks.push(new THREE.VectorKeyframeTrack(o.uuid + (c.target.path === 'scale' ? '.scale' : '.position'), t, x));
  }
  return new THREE.AnimationClip('', -1, tracks);
}

function stopAnimation() {
  if (mixer) { mixer.stopAllAction(); mixer.uncacheRoot(model); }
  mixer = action = clip = null;
  $('player').hidden = true;
  if (!model) return;
  nodes.forEach((o, i) => {
    const r = rest[i];
    if (!o || !r) return;
    o.position.copy(r[0]); o.quaternion.copy(r[1]); o.scale.copy(r[2]);
    if (r[3]) for (const m of meshesOf(o)) m.morphTargetInfluences?.splice(0, r[3].length, ...r[3]);
  });
}

async function playAnimation(n, m, at) {
  const me = ++busy;
  closeGallery();
  say('Converting the animation…');
  try {
    const answer = await get(`animation/${n}/${m}`), data = await answer.arrayBuffer();
    if (me !== busy) return;
    stopAnimation();
    clip = readClip(data);
    mixer = new THREE.AnimationMixer(model);
    action = mixer.clipAction(clip);
    action.play();
    motion = m;
    if (at) { action.time = Math.min(at.time, clip.duration); action.paused = at.paused; mixer.update(0); }
    $('time').max = clip.duration || 1;
    $('play').textContent = at?.paused ? 'Play' : 'Pause';
    $('player').hidden = false;
    say(answer.headers.get('X-Other-Bones') === '1' ? 'This movement was made for other bones; it may look wrong.' : '');
  } catch (e) {
    if (me === busy) { stopAnimation(); fail(e); }
  }
}

function showAnimations(n, list) {
  const ul = $('animations'), rows = [];
  const pick = (b, run) => b.addEventListener('click', () => { mark(ul, b); run(); });
  const still = row('No animation');
  pick(still.firstChild, () => { ++busy; motion = null; say(''); stopAnimation(); });
  still.firstChild.setAttribute('aria-current', true);
  rows.push(still);
  let last = '';
  const often = new Map();
  for (const [, set, motion, own] of list) { const k = `${own} ${set} ${motion}`; often.set(k, (often.get(k) ?? 0) + 1); }
  for (const [m, set, motion, own, entry] of list) {
    const head = own ? 'Its own' : `Set ${set} (fits the bones)`;
    if (head !== last) { const li = document.createElement('li'); li.className = 'head'; li.textContent = last = head; rows.push(li); }
    const li = row(`Movement ${motion}`, often.get(`${own} ${set} ${motion}`) > 1 ? `entry ${entry}` : '');
    li.firstChild.dataset.motion = m;
    pick(li.firstChild, () => playAnimation(n, m));
    rows.push(li);
  }
  ul.replaceChildren(...rows);
  $('moves').hidden = ul.hidden = !list.length;
  document.querySelector('aside').hidden = !list.length && $('clothes').hidden;
}

function showTime() {
  $('time').value = action.time;
  $('clock').textContent = `${action.time.toFixed(2)} / ${clip.duration.toFixed(2)} s`;
}

$('play').addEventListener('click', () => {
  if (film) return playFilm(film.paused);
  action.paused = !action.paused;
  $('play').textContent = action.paused ? 'Play' : 'Pause';
});
$('time').addEventListener('input', () => {
  if (film) return seekFilm(Number($('time').value));
  action.paused = true;
  $('play').textContent = 'Play';
  action.time = Number($('time').value);
  mixer.update(0);
});
// Double-click: turn around this point
renderer.domElement.addEventListener('dblclick', e => {
  if (!model) return;
  const r = renderer.domElement.getBoundingClientRect(), ray = new THREE.Raycaster();
  ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), camera);
  const hit = ray.intersectObject(model, true)[0];
  if (hit) controls.target.copy(hit.point);
});
$('reset').addEventListener('click', () => { if (model) { $('game').checked = false; lookAtModel(); } });
$('grid').addEventListener('change', () => { if (grid) grid.visible = $('grid').checked; });
$('wire').addEventListener('change', setWireframe);
$('shine').addEventListener('change', setShine);
$('relief').addEventListener('change', setRelief);

// ---- cutscenes ----
// The sound is the clock: pictures and subtitles follow it. A scene without sound runs by itself.
let film = null, sceneShown = -1, gridBefore = null;

// at: the subtitle to start with, as { language, time, text }
async function showScene(n, at = null) {
  const me = ++busy, japanese = $('speech').value, worn = allWorn(), wear = `?wear=${$('dressed').checked ? worn : ''}&high=${Number($('fine').checked)}`;
  clearModel();
  sceneShown = n;
  if (at && wanted) wanted = at.language;
  $('view').hidden = document.querySelector('aside').hidden = $('sound').hidden = true;
  $('audio').pause();
  $('about').textContent = '';
  try {
    let state;
    while (!(state = await (await get(`scene/${n}/${japanese}${wear}`)).json()).ready) {
      if (me !== busy) return;
      say(state.seconds === null ? 'Waiting until another scene is converted…' : `Converting the scene${{ wear: ' with the chosen clothes', high: ' with the heroes in high resolution' }[state.dressed] ?? ''}… ${state.seconds} s (this happens once and can take a minute or more)`);
      await new Promise(r => setTimeout(r, 1000));
      if (me !== busy) return;
    }
    say('Loading the scene…');
    const file = i => get(`film/${n}/${japanese}/${i}${wear}`);
    const [data, sound] = await Promise.all([file(0).then(r => r.arrayBuffer()), state.sound ? file(1).then(r => r.blob()) : null]);
    if (me !== busy) return;
    const gltf = await new GLTFLoader().parseAsync(data, '');
    if (me !== busy) return;
    const j = gltf.parser.json;
    model = gltf.scene;
    nodes = [];
    rest = [];
    bones = [];
    for (const [o, where] of gltf.parser.associations) if (where?.nodes !== undefined && o.isObject3D) nodes[where.nodes] ??= o;
    j.nodes.forEach((x, i) => {                     // lines and arrows that rof_scene.py adds for Blender
      const name = j.meshes?.[x.mesh]?.name;
      if (nodes[i] && (name === 'object' || name?.endsWith(' path') && x.name === name)) nodes[i].visible = false;
    });
    model.traverse(o => { o.frustumCulled = false; });
    scene.add(model);
    setWireframe();
    setShine();
    setRelief();
    mixer = new THREE.AnimationMixer(model);
    if (gltf.animations[0]) { clip = gltf.animations[0]; action = mixer.clipAction(clip); action.play(); mixer.update(0); }
    lookAtModel();
    gridBefore = $('grid').checked;
    grid.visible = $('grid').checked = false;
    const eye = nodes[j.nodes.findIndex(x => x.name === 'camera on screen')] ?? null;
    const audio = sound ? new Audio(URL.createObjectURL(sound)) : null;
    if (audio) await new Promise(r => { audio.onloadedmetadata = audio.onerror = r; });
    if (me !== busy) { if (audio) URL.revokeObjectURL(audio.src); return; }
    film = { n, japanese, wear, audio, camera: eye, time: 0, paused: true, length: Math.max(clip?.duration ?? 0, audio?.duration || 0), lines: [] };
    $('time').max = film.length || 1;
    $('language').replaceChildren(new Option('off', ''), ...state.languages.map(l => new Option(l)));
    $('language').value = state.languages.includes(wanted) ? wanted : '';
    $('view').hidden = $('player').hidden = $('film').hidden = $('game-label').hidden = false;
    $('game-label').hidden = !eye;
    $('textures').hidden = $('save-model').hidden = $('save-blend').hidden = true;
    $('dressed-label').hidden = !worn;
    $('fine-label').hidden = !state.high;
    $('follow-label').hidden = true;
    $('game').checked = Boolean(eye);
    say('');
    await readSubtitles();
    if (me !== busy) return;
    if (at) seekFilm(Math.min(film.lines.find(l => plain(l[2]) === plain(at.text))?.[0] ?? at.time, film.length));
    const here = items.find(i => i.kind === 'scene' && i.n === n);
    $('about').textContent = `${here.file} · scene ${here.number} of the script ${here.path}`;
    playFilm(true);
  } catch (e) {
    if (me === busy) { clearModel(); fail(e); }
  }
}

function endFilm() {
  if (film?.audio) { film.audio.pause(); URL.revokeObjectURL(film.audio.src); }
  film = null;
  if (gridBefore !== null) $('grid').checked = gridBefore;
  gridBefore = null;
  $('textures').hidden = $('save-model').hidden = false;
  $('save-blend').hidden = !blender;
  $('face-label').hidden = $('dressed-label').hidden = $('fine-label').hidden = true;
  for (const x of document.querySelectorAll('.scene-only')) x.hidden = false;
  $('film').hidden = $('subtitle').hidden = $('game-label').hidden = true;
  $('follow-label').hidden = false;
}

async function playFilm(on) {
  const f = film;
  if (on && f.time >= f.length - .02) seekFilm(0);
  f.paused = !on;
  $('play').textContent = on ? 'Pause' : 'Play';
  if (!f.audio) return;
  f.audio.playbackRate = Number($('speed').value);
  if (!on) return f.audio.pause();
  if (f.time >= f.audio.duration) return;
  try { await f.audio.play(); } catch (e) { if (f === film && e.name === 'NotAllowedError') playFilm(false); }   // the browser wants a click first
}

function seekFilm(t) {
  film.time = t;
  if (film.audio) film.audio.currentTime = Math.min(t, film.audio.duration);
}

function showFilm(step) {
  const f = film, a = f.audio;
  if (!f.paused) {
    f.time += step * Number($('speed').value);
    // the clock of the sound moves in small steps: only correct a real difference
    if (a && !a.ended && !a.paused && Math.abs(a.currentTime - f.time) > .06) f.time = a.currentTime;
    if (f.time >= f.length) { f.time = f.length; playFilm(false); }
  }
  if (f.idle) {                                    // Sullivan's first two frames are in another place: leave out the start
    const d = f.idle.getClip().duration, skip = d > 1 ? .1 : 0;
    f.idle.time = skip + f.time % (d - skip || 1);
  }
  if (action) { action.time = Math.min(f.time, clip.duration - 1e-4); mixer.update(0); }
  if (f.camera && $('game').checked) {
    f.camera.updateWorldMatrix(true, false);
    f.camera.matrixWorld.decompose(camera.position, camera.quaternion, new THREE.Vector3());
    const { view_frames: k, view_degrees: v } = f.camera.userData, now = f.time * 60;
    let i = k.findLastIndex(x => x <= now), wide = v[Math.max(i, 0)];
    if (i >= 0 && i + 1 < k.length) wide += (v[i + 1] - v[i]) * (now - k[i]) / (k[i + 1] - k[i]);
    camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(wide) / 2) * 9 / 16));
    camera.near = 1;
    camera.far = 100000;
    camera.updateProjectionMatrix();
  }
  const text = f.lines.filter(l => l[0] <= f.time && f.time < l[1]).map(l => l[2]).join('\n');
  if ($('subtitle').textContent !== text) $('subtitle').textContent = text;
  $('subtitle').hidden = !text;
  $('time').value = f.time;
  $('clock').textContent = `${f.time.toFixed(1)} / ${f.length.toFixed(1)} s`;
}

const LANGUAGES = ['ja', 'en', 'fr', 'de', 'es', 'it', 'ko', 'zh-Hans', 'zh-Hant'];
let wanted = 'en';
async function readSubtitles() {
  const f = film, l = $('language').value;
  f.lines = [];
  if (!l) return;
  const text = await (await get(`film/${f.n}/${f.japanese}/${2 + LANGUAGES.indexOf(l)}${f.wear}`)).text();
  if (f !== film || l !== $('language').value) return;
  const seconds = t => { const [h, m, s] = t.replace(',', '.').split(':').map(Number); return h * 3600 + m * 60 + s; };
  f.lines = text.trim().split(/\n\n+/).filter(Boolean).map(b => { const [, t, ...rows] = b.split('\n'); return [...t.split(' --> ').map(seconds), rows.join('\n')]; });
}
$('language').addEventListener('change', () => { wanted = $('language').value; readSubtitles().catch(fail); });
$('speech').addEventListener('change', () => showScene(sceneShown));
for (const x of ['dressed', 'fine']) $(x).addEventListener('change', () => showScene(sceneShown));
$('speed').addEventListener('change', () => { if (film?.audio) film.audio.playbackRate = Number($('speed').value); });
$('full').addEventListener('click', () => document.fullscreenElement ? document.exitFullscreen() : document.querySelector('main').requestFullscreen().catch(() => say('The browser does not allow full screen here')));
$('game').addEventListener('change', () => {          // the free camera starts where the game camera is, and turns around what is in front of it
  if ($('game').checked) return;
  camera.fov = 40;
  camera.updateProjectionMatrix();
  controls.target.copy(camera.position).add(camera.getWorldDirection(new THREE.Vector3()).multiplyScalar(300));
});

// ---- voices with a face ----
let voiceNow = null, voiceModel = { n: -1, model: null, idle: null };

async function showVoice(i) {
  const choice = $('face').value || 'auto', h = heroOf(choice === 'auto' ? i.face : -1), c = h && dressed.get(h.hero.k), worn = c?.outfit < 2 ? h.hero.outfits[c.outfit].models[0] : -1;
  const m = worn >= 0 ? worn : choice === 'auto' ? i.face : Number(choice);     // heroes speak in the clothes that were chosen for them
  voiceNow = i;
  if (m < 0) return showSound(i.n, 0, choice === '-1' ? '' : i.speaker ? `The model of ${i.speaker} is not in these folders: sound only` : 'The game files do not say who speaks this line');
  const me = ++busy;
  $('sound').hidden = document.querySelector('aside').hidden = true;
  $('audio').pause();
  closeGallery();
  try {
    let note = '';
    const fresh = voiceModel.n !== m || !model || voiceModel.model !== model;
    endFilm();
    if (fresh) {
      say('Converting the model…');
      if (!await putModel(m, me)) return;
      note = $('status').textContent;
      say('Converting the voice…');
      seen = m;
      const mine = voiceModel = { n: m, model, idle: null };
      const list = await (await get('animations/' + m)).json();        // movement 1 is standing
      const stand = list.find(x => x[2] === 1);
      if (stand) mine.idle = await get(`animation/${m}/${stand[0]}`).then(r => r.arrayBuffer()).catch(() => null);
      if (me !== busy) return;
    }
    say('Converting the voice…');
    const [face, sound] = await Promise.all([get(`voice/${i.n}/${m}`).then(r => r.arrayBuffer()), get(`sound/${i.n}/0`).then(r => r.blob())]);
    if (me !== busy) return;
    const audio = new Audio(URL.createObjectURL(sound));
    await new Promise(r => { audio.onloadedmetadata = audio.onerror = r; });
    if (me !== busy) { URL.revokeObjectURL(audio.src); return; }
    stopAnimation();
    clip = readClip(face);
    mixer = new THREE.AnimationMixer(model);
    action = mixer.clipAction(clip);
    action.play();
    let idle = null;
    if (voiceModel.idle) {
      const stand = readClip(voiceModel.idle), used = new Set(clip.tracks.map(t => t.name));
      stand.tracks = stand.tracks.filter(t => !used.has(t.name));      // the voice moves the face
      idle = mixer.clipAction(stand);
      idle.play();
    }
    film = { audio, idle, camera: null, time: 0, paused: true, length: audio.duration || clip.duration, lines: [] };
    $('time').max = film.length || 1;
    showFilm(0);
    if (fresh) lookAtFace();
    $('about').textContent = i.small;
    $('player').hidden = $('film').hidden = $('face-label').hidden = false;
    for (const x of document.querySelectorAll('.scene-only')) x.hidden = true;
    $('save-model').hidden = $('save-blend').hidden = true;
    say(note);
    playFilm(true);
  } catch (e) {
    if (me === busy) showSound(i.n, 0, e.message.includes('no mouth shapes') ? 'This model has no mouth shapes: sound only' : 'No face: ' + e.message);
  }
}

// Look at the points that the shapes of the face move: from the mouth to the eyes
function lookAtFace() {
  const box = new THREE.Box3(), p = new THREE.Vector3();
  model.updateMatrixWorld(true);
  model.traverse(o => {
    const shapes = o.isMesh && o.geometry.morphAttributes.position;
    if (!(shapes?.length >= 6)) return;                                // fewer: something else, like Sullivan's belt
    const size = Math.max(...shapes.map(x => x.array.reduce((m, v) => Math.max(m, Math.abs(v)), 0)));
    for (let i = 0; i < o.geometry.attributes.position.count; i++)
      if (shapes.some(x => Math.hypot(x.getX(i), x.getY(i), x.getZ(i)) > size * .1)) box.expandByPoint(o.getVertexPosition(i, p).applyMatrix4(o.matrixWorld));
  });
  if (box.isEmpty()) return;
  const ball = box.getBoundingSphere(new THREE.Sphere());
  controls.target.copy(ball.center);
  camera.position.copy(ball.center).add(new THREE.Vector3(.25, .05, 1).normalize().multiplyScalar(ball.radius * 2.6 / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) / Math.min(1, camera.aspect)));
  last = null;
}
$('face').addEventListener('change', () => { if (voiceNow) showVoice(voiceNow); });
$('with-face').addEventListener('click', () => { $('face').value = 'auto'; showVoice(voiceNow); });

// ---- pictures ----
const started = Date.now();                         // makes the addresses of this visit different, so that the browser may keep the pictures
let seen = null;

async function showPictures(n, ofModel = false) {
  const me = ++busy;
  if (!ofModel) {
    clearModel();
    $('view').hidden = document.querySelector('aside').hidden = $('sound').hidden = true;
    $('audio').pause();
    $('about').textContent = '';
  }
  say('Reading the pictures…');
  const wear = ofModel ? wearOf(n) : '';
  try {
    const { file, pictures, sprites } = await (await get('pictures/' + n + wear)).json();
    if (me !== busy) return;
    if (!ofModel) $('about').textContent = file;
    const stem = file.split(/[\\/]/).slice(-2).join('_').replace(/\.bin$/, '');
    $('tiles').className = pictures.length === 1 ? 'single' : '';
    $('tiles').replaceChildren(...pictures.map(([name, w, h, relief], k) => {
      const f = document.createElement('figure'), box = document.createElement('div'), im = new Image(), text = document.createElement('figcaption'), save = document.createElement('a');
      im.loading = 'lazy';
      im.width = w;                                 // the space is there before the picture
      im.height = h;
      im.style.width = im.style.height = 'auto';
      im.style.aspectRatio = `${w} / ${h}`;
      im.alt = name;
      im.addEventListener('error', () => { text.textContent += ' · cannot be shown'; });
      im.src = save.href = `api/picture/${n}/${k}${wear || '?'}&${started}`;
      save.download = `${stem}_${name}.png`;
      save.textContent = 'save';
      text.append(`${name} · ${w} × ${h}${relief ? ' · relief (normal map)' : ''} · `, save);
      box.append(im);
      // the largest first, so that a small one inside another can be clicked
      if (!k) sprites.map((s, i) => [...s, i]).sort((a, b) => (b[2] - b[0]) * (b[3] - b[1]) - (a[2] - a[0]) * (a[3] - a[1])).forEach(([l, t, r, b, i]) => {
        const mark = document.createElement('a');
        mark.className = 'icon';
        mark.href = `api/icon/${n}/${i}?${started}`;
        mark.download = `${stem}_icon_${String(i).padStart(3, '0')}.png`;
        mark.addEventListener('click', e => e.stopPropagation());
        Object.assign(mark.style, { left: l * 100 + '%', top: t * 100 + '%', width: (r - l) * 100 + '%', height: (b - t) * 100 + '%' });
        mark.title = `${i}: ${Math.round((r - l) * w)} × ${Math.round((b - t) * h)}, click to save`;
        mark.hidden = !$('boxes').checked;
        box.append(mark);
      });
      box.addEventListener('click', () => f.classList.toggle('big'));
      f.append(box, text);
      return f;
    }));
    $('boxes-label').hidden = $('icons').hidden = !sprites.length;
    $('icons').href = `api/icons/${n}?${started}`;
    $('icons').download = `${stem}_icons.zip`;
    $('icons').textContent = `save all ${sprites.length} as ZIP`;
    $('back').hidden = !ofModel;
    $('gallery').hidden = false;
    $('gallery').scrollTo(0, 0);
    say(pictures.length ? '' : 'This model has no textures of its own');
  } catch (e) {
    if (me === busy) fail(e);
  }
}
function closeGallery() { $('gallery').hidden = true; $('tiles').replaceChildren(); }
$('back').addEventListener('click', () => { closeGallery(); say(''); });
$('textures').addEventListener('click', () => showPictures(seen, true));
$('boxes').addEventListener('change', () => { for (const i of $('tiles').querySelectorAll('.icon')) i.hidden = !$('boxes').checked; });

// ---- sounds ----
let heard = 0;
async function showSound(n, pair = 0, note = '') {
  const me = ++busy;
  heard = n;
  clearModel();
  $('view').hidden = document.querySelector('aside').hidden = true;
  $('about').textContent = '';
  $('audio').pause();
  $('sound').hidden = true;
  say('Converting the sound…');
  try {
    const r = await get(`sound/${n}/${pair}`), blob = await r.blob();
    if (me !== busy) return;
    URL.revokeObjectURL($('audio').src);
    $('audio').src = URL.createObjectURL(blob);
    $('pairs').hidden = r.headers.get('X-Channels') !== '4';
    for (const b of $('pairs').children) b.setAttribute('aria-pressed', Number(b.dataset.pair) === pair);
    $('sound').hidden = false;
    $('with-face').hidden = kind !== 'voice' || $('face').value !== '-1';
    say(note);
    $('audio').play().catch(() => {});             // the browser may want a click first
  } catch (e) {
    if (me === busy) fail(e);
  }
}
for (const b of $('pairs').children) b.addEventListener('click', () => showSound(heard, Number(b.dataset.pair)));

// ---- the list ----
let items = [], kind = 'model', chosen = null;
const say = text => { $('status').className = ''; $('status').textContent = text; };
const fail = e => { $('status').className = 'error'; $('status').textContent = 'Not shown: ' + e.message; };
const mark = (ul, b) => { ul.querySelector('[aria-current]')?.removeAttribute('aria-current'); b.setAttribute('aria-current', true); };
const amount = n => n < 1e6 ? Math.ceil(n / 1e3) + ' kB' : (n / 1e6).toFixed(1) + ' MB';

function row(text, small) {
  const li = document.createElement('li'), b = document.createElement('button');
  b.textContent = text;
  if (small) { const s = document.createElement('small'); s.textContent = small; b.append(s); }
  li.append(b);
  return li;
}
const titleOf = i => i.kind === 'scene' ? `${i.name} · scene ${i.number}` : i.name || `${i.kind[0].toUpperCase()}${i.kind.slice(1)} ${i.kind === 'model' ? i.number : i.id}`;

let voicesAsked = false, voicesHere = false;
async function askVoices() {
  voicesAsked = true;
  const { voices, faces } = await (await get('voices')).json(), of = new Map(items.filter(i => i.kind === 'voice').map(i => [i.n, i]));
  for (const [n, speaker, where, language, face] of voices) {
    const i = of.get(n);
    Object.assign(i, { speaker, where, language, face, name: speaker || 'Unknown speaker', small: [language, where, i.id].filter(Boolean).join(' · ') });
    i.text = `${i.name} ${i.small} ${i.text}`.toLowerCase();
  }
  const order = i => (i.speaker ? '0' : '1') + i.name, mine = items.filter(i => i.kind === 'voice');
  mine.sort((a, b) => order(a).localeCompare(order(b)) || a.id.localeCompare(b.id) || a.language.localeCompare(b.language));
  items = [...items.filter(i => i.kind !== 'voice'), ...mine];
  $('face').replaceChildren(new Option('of the speaker', 'auto'), new Option('none, sound only', '-1'), ...faces.map(([n, name]) => new Option(name, n)));
  voicesHere = true;
  showList();
}

let scenesAsked = false, scenesHere = false;
async function askScenes() {
  scenesAsked = true;
  const { scenes, scripts } = await (await get('scenes')).json();
  if (!scripts) $('list').dataset.hint = 'No scripts in these folders. Extract them too: rof_pack.py --type script';
  scenes.forEach(([script, number, name, seconds, who, path, entry], n) => {
    const file = `${script.toString(16).padStart(8, '0')}_scene${String(number).padStart(2, '0')}`;      // as rof_scene.py --all names it
    items.push({ n, kind: 'scene', number, name, seconds, who, path, entry, file, lines: [], large: false, text: `${name} · scene ${number} ${file} ${entry || ''} ${who}`.toLowerCase() });
  });
  scenesHere = true;
  showList();
  if (scenes.length) askSubtitles();
}

// All subtitles in all languages, to search in them
let subtitlesState = 'reading the subtitles…';
async function askSubtitles() {
  try {
    const of = new Map(await (await get('subtitles')).json());
    for (const i of items) if (i.kind === 'scene') i.lines = (of.get(i.n) ?? []).map(([language, time, text]) => ({ language, time, text, plain: plain(text) }));
    subtitlesState = '';
  } catch (e) { subtitlesState = 'the subtitles cannot be searched: ' + e.message; }
  if (kind === 'scene') showList();
}
// For comparing: small letters, no apostrophes, simple quotation marks, one line
function plain(text) {
  const t = text.toLowerCase().replace(/['‘’´`]/g, '').replace(/[“”„«»]/g, '"').replace(/…/g, '...');
  return t.replace(/\s+/g, /[\u3040-\u30ff\u4e00-\u9fff]/.test(t) ? '' : ' ').trim();       // Japanese and Chinese have no spaces between words
}
// The subtitles of a scene that have all words, or the phrase if it is in quotation marks; in the chosen language if possible
function linesWith(i, query) {
  const q = plain(query), phrase = q.length > 2 && q.startsWith('"') && q.endsWith('"') ? q.slice(1, -1).trim() : null, words = phrase ? [phrase] : q.split(' ').filter(Boolean);
  if (!words.length) return [];
  const hits = i.lines.filter(l => words.every(w => l.plain.includes(w))), best = [wanted, 'en', ...LANGUAGES].find(x => hits.some(l => l.language === x));
  return hits.filter(l => l.language === best);
}
const minutes = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

function showList() {
  if (kind === 'voice' && !voicesHere) {
    $('list').replaceChildren();
    $('count').textContent = 'Reading who speaks…';
    if (!voicesAsked) askVoices().catch(e => { voicesAsked = false; fail(e); });
    return;
  }
  if (kind === 'scene' && !scenesHere) {
    $('list').replaceChildren();
    $('count').textContent = 'Reading the scenes…';
    if (!scenesAsked) askScenes().catch(e => { scenesAsked = false; fail(e); });
    return;
  }
  const words = $('search').value.toLowerCase().split(/\s+/).filter(Boolean), large = $('large').checked;
  const found = new Map(), all = items.filter(i => i.kind === kind && (kind === 'scene' || i.large === large)), hits = all.filter(i => words.every(w => i.text.includes(w)));
  if (kind === 'scene' && words.length) {
    for (const i of all) if (!hits.includes(i)) { const l = linesWith(i, $('search').value); if (l.length) found.set(i, l); }
    hits.push(...found.keys());                    // after those with the words in their name
  }
  $('count').textContent = kind === 'scene' && $('list').dataset.hint || `${hits.length.toLocaleString('en')} ${kind === 'scene' ? 'scene' : 'file'}${hits.length === 1 ? '' : 's'}` + (hits.length > ROWS ? `, the first ${ROWS} are shown` : '') + (kind === 'scene' && words.length && subtitlesState ? ' · ' + subtitlesState : '');
  $('list').replaceChildren(...hits.slice(0, ROWS).map(i => {
    const where = i.entries?.slice(0, 3).join(', ') + (i.copies > 3 ? '…' : '');
    const li = row(titleOf(i), kind === 'voice' ? i.small : kind === 'scene' ? `${minutes(i.seconds)}${i.who && ' · ' + i.who}` : `${i.kind === 'model' && i.name ? i.number + ' · ' : ''}${amount(i.size)}${kind === 'picture' ? '' : ' · entry ' + where}`), b = li.firstChild;
    if (kind === 'picture') { const im = new Image(); im.loading = 'lazy'; im.alt = ''; im.src = `api/thumb/${i.n}?${started}`; b.prepend(im); }
    const lines = found.get(i);
    if (kind === 'scene') {
      for (const text of [`${i.file}${i.entry ? ' · entry ' + i.entry : ''}`, lines && `${minutes(lines[0].time)} “${lines[0].text.replace(/\s*\n\s*/g, ' ')}”${lines.length > 1 ? ` and ${lines.length - 1} more` : ''}`]) if (text) {
        const s = document.createElement('small');
        s.textContent = text;
        b.append(s);
      }
      if (lines) b.lastChild.className = 'line';
    }
    if (i === chosen) b.setAttribute('aria-current', true);
    b.addEventListener('click', () => {
      chosen = i;
      mark($('list'), b);
      document.querySelector('h1').textContent = titleOf(i);
      ({ model: showModel, scene: n => showScene(n, lines?.[0]), picture: n => showPictures(n), voice: () => showVoice(i) }[i.kind] ?? (n => showSound(n)))(i.n);
    });
    return li;
  }));
}
$('search').addEventListener('input', showList);
$('large').addEventListener('change', showList);
for (const b of $('kinds').children) b.addEventListener('click', () => {
  kind = b.dataset.kind;
  $('search').placeholder = kind === 'scene' ? 'Name, file or words from the subtitles' : 'Name, number or entry';
  for (const o of $('kinds').children) o.setAttribute('aria-pressed', o === b);
  showList();
});

try {
  items = (await (await get('list')).json()).map(([kind, number, name, size, entries, copies], n) => {
    const id = number.toString(16).padStart(8, '0');
    return { n, kind, number, name, size, entries, copies, id, large: entries[0] >= LARGE, text: `${name} ${kind === 'picture' ? '' : number} ${kind === 'model' || kind === 'picture' ? '' : id} ${entries.join(' ')}`.toLowerCase() };
  });
  if (!items.some(i => i.large)) $('large-label').hidden = true;
  if (!items.some(i => !i.large)) $('large').checked = true;
  showList();
} catch (e) { fail(e); }
