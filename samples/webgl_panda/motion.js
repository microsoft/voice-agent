import * as T from 'three';
import { GLTFLoader } from '/three/examples/jsm/loaders/GLTFLoader.js';

const cues = [
  ['Comfort', /comfort|sorry|sad|upset|难过|伤心|安慰/i],
  ['Celebrate', /celebrate|amazing|congrat|happy|hooray|开心|庆祝|太棒/i],
  ['Bow', /\bbow\b|thank|谢谢|鞠躬/i],
  ['Wave', /\b(hi|wave|hello|bye|hey)\b|你好|挥手|再见/i],
  ['Curious', /curious|why|how come|好奇|为什么|[?？]/i],
];

export async function garden(canvas, playback, closeUp = false) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new T.Scene();
  const camera = new T.PerspectiveCamera(32, 1, 0.1, 50);
  const { scene: model } = await new GLTFLoader().loadAsync('/miso.glb');
  scene.add(model, new T.HemisphereLight(0xfff9ef, 0xe4d1c2, 1.7));
  function light(color, intensity, x, y, z) {
    const source = new T.DirectionalLight(color, intensity);
    source.position.set(x, y, z);
    scene.add(source);
  }
  light(0xffedcc, 1.9, -4, 5, 4);
  light(0xfff1b2, 3, 3, 4, -3);
  light(0xbbeaff, 0.65, 4, 1, 3);
  const nodes = {};
  model.traverse((obj) => {
    nodes[obj.name] = obj;
  });
  const { Head, Torso, Lip, Sprout, Tongue } = nodes;
  const teeth = new T.Mesh(
    new T.SphereGeometry(1, 24, 12),
    new T.MeshStandardMaterial({ color: 0xfffaf0, roughness: 0.4 }),
  );
  teeth.scale.set(0.13, 0.034, 0.02);
  teeth.position.set(0, 0.012, 0.055);
  teeth.visible = false;
  Lip.add(teeth);
  // Round out the lower face on a single surface so the cheeks don't intersect it.
  nodes.Cheeks.visible = false;
  const face = nodes.Face.geometry;
  const vertices = face.attributes.position;
  for (let i = 0; i < vertices.count; i++) {
    const fullness = 1 + 0.11 * T.MathUtils.smoothstep(-vertices.getY(i), 0, 0.65);
    vertices.setX(i, vertices.getX(i) * fullness);
  }
  face.computeVertexNormals();
  const pad = new T.Mesh(
    new T.CylinderGeometry(1.46, 1.36, 0.18, 80),
    new T.MeshStandardMaterial({ color: 0x25645b }),
  );
  pad.position.y = -0.29;
  scene.add(pad);
  const shadow = new T.Mesh(
    new T.CircleGeometry(1, 64),
    new T.MeshBasicMaterial({ color: 0x103935, transparent: true, opacity: 0.5 }),
  );
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = -0.196;
  shadow.scale.set(1, 0.72, 1);
  scene.add(shadow);
  new ResizeObserver(() => {
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    if (closeUp) camera.position.set(0, 2.1, Math.max(5.2, 4.6 / camera.aspect));
    else camera.position.set(0, 2.58, Math.max(8.6, 6.6 / camera.aspect));
    camera.lookAt(0, closeUp ? 2.02 : 1.56, 0);
    camera.updateProjectionMatrix();
  }).observe(canvas);
  let name = '',
    since = -10,
    x = 0,
    y = 0;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  canvas.onpointermove = (e) => {
    x = e.offsetX / canvas.clientWidth - 0.5;
    y = 0.5 - e.offsetY / canvas.clientHeight;
  };
  canvas.onpointerleave = () => {
    x = y = 0;
  };
  function trigger(gesture) {
    name = gesture;
    canvas.dataset.gesture = name;
    since = performance.now() / 1000;
  }
  function animate(ms) {
    const t = ms / 1000,
      age = Math.max(0, t - since);
    const ease = T.MathUtils.smoothstep(age, 0, 0.36) * (1 - T.MathUtils.smoothstep(age, 1.55, 2.25));
    const weight = (key) => (name === key ? ease : 0);
    const wave = weight('Wave'),
      joy = weight('Celebrate'),
      bow = weight('Bow');
    const tilt = weight('Curious'),
      soft = weight('Comfort');
    const pose = playback();
    const idle = reduced.matches ? 0 : 1;
    const bounce = joy * Math.abs(Math.sin(age * 6)) * idle;
    model.position.y = bounce * 0.15;
    Torso.scale.y = 1 + 0.012 * Math.sin(t * 2.35) * idle;
    Torso.rotation.x = bow * 0.36 + soft * 0.065;
    Head.rotation.x = 0.13 * bow - 0.09 * tilt + 0.042 * Math.sin(t * 7) * Boolean(pose) * idle;
    Head.rotation.y += (0.25 * x + 0.045 * Math.sin(t * 1.6) * idle - Head.rotation.y) * 0.09;
    Head.rotation.z = 0.24 * tilt - 0.14 * soft - wave * 0.1 + 0.028 * Math.sin(t * 1.9) * idle;
    Sprout.rotation.z = -0.6 * Head.rotation.z + 0.08 * Math.sin(t * 3) * idle + 0.4 * bounce;
    const blink = Math.max(0, 1 - Math.abs((t % 3.87) - 2) / 0.105);
    for (const side of ['L', 'R']) {
      const sign = side === 'R' ? 1 : -1;
      const arm = nodes['Arm' + side],
        brow = nodes['Brow' + side];
      arm.rotation.z = sign * (0.22 + 1.83 * joy + 0.25 * soft + 0.02 * Math.sin(t * 2) * idle);
      if (sign === 1) arm.rotation.z += wave * (1.96 + 0.32 * Math.sin(age * 12) * idle);
      arm.rotation.x = -0.22 - soft * 1.15 - 0.45 * wave - 0.36 * joy;
      nodes['Paw' + side].rotation.z = wave * sign * 0.22 * Math.sin(age * 12) * idle;
      nodes['Ear' + side].rotation.z = sign * (joy * 0.25 - soft * 0.25);
      nodes['Eye' + side].scale.y = Math.max(
        0.035,
        1 - blink - 0.86 * bow - 0.35 * joy - 0.17 * soft + 0.1 * tilt,
      );
      nodes['Gaze' + side].position.set(-sign * 0.023 + x * 0.064, y * 0.066, 0.081);
      brow.position.y = 0.497 + joy * 0.055 + soft * 0.025 + (sign === 1 ? 0.085 : -0.02) * tilt;
      brow.rotation.z = -sign * (0.16 + soft * 0.36 - joy * 0.28);
    }
    const open = pose?.open ?? joy * 0.7;
    const mouth = pose?.mouth;
    // Closed lips are short: easing into them would lose them.
    const follow = mouth?.closing ? 1 : 0.48;
    Lip.scale.y += ((mouth?.height ?? 0.055 + open * 1.28) - Lip.scale.y) * follow;
    Lip.scale.x = mouth ? Lip.scale.x + (mouth.width - Lip.scale.x) * follow : 1 - 0.22 * open;
    Tongue.visible = !mouth || mouth.tongue > 0.25;
    teeth.visible = mouth?.teeth > 0.45;
    renderer.render(scene, camera);
  }
  renderer.setAnimationLoop(animate);
  trigger('Wave');
  return {
    trigger,
    react(text) {
      const cue = cues.find(([, pattern]) => pattern.test(text));
      if (cue) trigger(cue[0]);
    },
  };
}
