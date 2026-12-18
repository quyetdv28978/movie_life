
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OutlineEffect } from "three/addons/effects/OutlineEffect.js";
import { clamp, lerp, smoothstep, smootherstep, TAU } from "/core/runtime/motion.js";

const SANS = "DejaVu Sans, Liberation Sans, Arial, sans-serif";

function makeSignTexture(title, sub, bgHex, fgHex = "#FFFFFF") {
  const cv = document.createElement("canvas");
  cv.width = 512; cv.height = 176;
  const g = cv.getContext("2d");
  g.fillStyle = bgHex;
  g.strokeStyle = "#1E293B";
  g.lineWidth = 10;
  g.beginPath(); g.roundRect(8, 8, 496, 160, 28); g.fill(); g.stroke();
  g.fillStyle = fgHex;
  g.font = "900 58px " + SANS;
  g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(title, 256, sub ? 68 : 88, 456);
  if (sub) {
    g.font = "700 30px " + SANS;
    g.globalAlpha = 0.94;
    g.fillText(sub, 256, 126, 456);
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makePuppetTexture(opts) {
  const { mood = "happy", tieColor = "#3677F6", prop = "none", shirtColor = "#FFFFFF" } = opts;
  const cv = document.createElement("canvas");
  cv.width = 512; cv.height = 512;
  const g = cv.getContext("2d");
  g.clearRect(0, 0, 512, 512);
  g.lineCap = "round"; g.lineJoin = "round";

  const cx = 256, cy = 265;
  g.fillStyle = "rgba(0,0,0,0.22)";
  g.beginPath(); g.ellipse(cx, 468, 84, 18, 0, 0, TAU); g.fill();

  g.strokeStyle = "#111827"; g.lineWidth = 22;
  g.beginPath(); g.moveTo(cx - 28, cy + 92); g.lineTo(cx - 38, 455); g.stroke();
  g.beginPath(); g.moveTo(cx + 28, cy + 92); g.lineTo(cx + 38, 455); g.stroke();
  g.fillStyle = "#111827";
  g.beginPath(); g.ellipse(cx - 48, 458, 28, 13, 0, 0, TAU); g.fill();
  g.beginPath(); g.ellipse(cx + 48, 458, 28, 13, 0, 0, TAU); g.fill();

  g.fillStyle = shirtColor; g.strokeStyle = "#111827"; g.lineWidth = 12;
  g.beginPath(); g.roundRect(cx - 64, cy - 22, 128, 132, 48); g.fill(); g.stroke();

  g.fillStyle = tieColor;
  g.beginPath();
  g.moveTo(cx - 12, cy - 12); g.lineTo(cx + 12, cy - 12);
  g.lineTo(cx + 18, cy + 56); g.lineTo(cx, cy + 78); g.lineTo(cx - 18, cy + 56);
  g.closePath(); g.fill(); g.stroke();

  g.strokeStyle = "#111827"; g.lineWidth = 18;
  const lh = mood === "shock" ? [cx - 128, cy - 68] : (mood === "proud" || mood === "happy" ? [cx - 115, cy - 30] : [cx - 102, cy + 62]);
  const rh = mood === "shock" ? [cx + 128, cy - 68] : (mood === "proud" || mood === "happy" ? [cx + 122, cy - 42] : [cx + 105, cy + 54]);
  g.beginPath(); g.moveTo(cx - 62, cy + 10); g.lineTo(lh[0], lh[1]); g.stroke();
  g.beginPath(); g.moveTo(cx + 62, cy + 10); g.lineTo(rh[0], rh[1]); g.stroke();

  g.fillStyle = "#FFFFFF"; g.lineWidth = 9;
  g.beginPath(); g.arc(lh[0], lh[1], 18, 0, TAU); g.fill(); g.stroke();
  g.beginPath(); g.arc(rh[0], rh[1], 18, 0, TAU); g.fill(); g.stroke();

  g.fillStyle = "#FFFFFF"; g.lineWidth = 13;
  g.beginPath(); g.arc(cx, cy - 110, 92, 0, TAU); g.fill(); g.stroke();
  g.fillStyle = "rgba(180, 198, 220, 0.24)";
  g.beginPath(); g.arc(cx, cy - 102, 82, 0.2, Math.PI - 0.2); g.fill();

  g.strokeStyle = "#111827"; g.lineWidth = 11;
  g.beginPath();
  g.moveTo(cx - 12, cy - 200); g.quadraticCurveTo(cx + 8, cy - 242, cx + 28, cy - 216);
  g.moveTo(cx - 18, cy - 196); g.quadraticCurveTo(cx - 38, cy - 230, cx - 50, cy - 202);
  g.stroke();

  g.fillStyle = "rgba(255, 120, 72, 0.35)";
  g.beginPath(); g.ellipse(cx - 52, cy - 92, 16, 10, 0, 0, TAU); g.fill();
  g.beginPath(); g.ellipse(cx + 52, cy - 92, 16, 10, 0, 0, TAU); g.fill();

  g.strokeStyle = "#111827"; g.fillStyle = "#111827"; g.lineWidth = 9;
  if (mood === "happy" || mood === "proud") {
    g.beginPath(); g.arc(cx - 34, cy - 114, 16, Math.PI + 0.3, -0.3); g.stroke();
    g.beginPath(); g.arc(cx + 34, cy - 114, 16, Math.PI + 0.3, -0.3); g.stroke();
    g.fillStyle = "#FF7848";
    g.beginPath(); g.arc(cx, cy - 84, 24, 0, Math.PI); g.closePath(); g.fill(); g.stroke();
  } else if (mood === "shock") {
    g.beginPath();
    g.moveTo(cx - 48, cy - 128); g.lineTo(cx - 22, cy - 114); g.lineTo(cx - 48, cy - 100);
    g.moveTo(cx + 48, cy - 128); g.lineTo(cx + 22, cy - 114); g.lineTo(cx + 48, cy - 100);
    g.stroke();
    g.fillStyle = "#FF4D4F";
    g.beginPath(); g.ellipse(cx, cy - 72, 18, 24, 0, 0, TAU); g.fill(); g.stroke();
    g.fillStyle = "#49DEFF"; g.lineWidth = 6;
    g.beginPath(); g.moveTo(cx + 76, cy - 178); g.quadraticCurveTo(cx + 98, cy - 144, cx + 76, cy - 134); g.quadraticCurveTo(cx + 54, cy - 144, cx + 76, cy - 178); g.fill(); g.stroke();
  } else {
    g.beginPath(); g.arc(cx - 32, cy - 118, 9, 0, TAU); g.arc(cx + 32, cy - 118, 9, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 20, cy - 78); g.quadraticCurveTo(cx, cy - 86, cx + 22, cy - 76); g.stroke();
  }

  if (prop === "fat_wallet") {
    g.fillStyle = "#22C55E"; g.lineWidth = 7;
    g.beginPath(); g.roundRect(rh[0] - 28, rh[1] - 58, 72, 34, 8); g.fill(); g.stroke();
    g.fillStyle = "#B45309";
    g.beginPath(); g.roundRect(rh[0] - 34, rh[1] - 32, 84, 58, 12); g.fill(); g.stroke();
  } else if (prop === "envelope") {
    g.fillStyle = "#FACC15"; g.lineWidth = 7;
    g.beginPath(); g.roundRect(rh[0] - 42, rh[1] - 34, 96, 62, 10); g.fill(); g.stroke();
    g.beginPath(); g.moveTo(rh[0] - 42, rh[1] - 34); g.lineTo(rh[0] + 6, rh[1] + 2); g.lineTo(rh[0] + 54, rh[1] - 34); g.stroke();
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeBillSprite(title, amt, bgHex) {
  const cv = document.createElement("canvas");
  cv.width = 384; cv.height = 512;
  const g = cv.getContext("2d");
  g.lineCap = "round"; g.lineJoin = "round";
  g.fillStyle = "rgba(0,0,0,0.22)";
  g.beginPath(); g.ellipse(192, 472, 74, 18, 0, 0, TAU); g.fill();
  g.strokeStyle = "#111827"; g.lineWidth = 18;
  g.beginPath(); g.moveTo(158, 370); g.lineTo(148, 462); g.moveTo(226, 370); g.lineTo(236, 462); g.stroke();
  g.fillStyle = bgHex; g.lineWidth = 12;
  g.beginPath(); g.roundRect(56, 60, 272, 320, 24); g.fill(); g.stroke();
  g.beginPath(); g.moveTo(118, 128); g.lineTo(172, 152); g.moveTo(266, 128); g.lineTo(212, 152); g.stroke();
  g.fillStyle = "#111827";
  g.beginPath(); g.arc(146, 168, 13, 0, TAU); g.arc(238, 168, 13, 0, TAU); g.fill();
  g.font = "900 44px " + SANS; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(title, 192, 248, 240);
  g.fillStyle = "#DC2626";
  g.font = "900 48px " + SANS;
  g.fillText(amt, 192, 316, 240);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export async function createGlbStreetWorld() {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  // Soft anime/stylized silhouette OutlineEffect (ZERO sharp angular EdgesGeometry!)
  const effect = new OutlineEffect(renderer, {
    defaultThickness: 0.0022,
    defaultColor: [0.09, 0.12, 0.18],
    defaultAlpha: 0.72,
    defaultKeepAlive: true,
  });

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#B9E6F7");
  scene.fog = new THREE.FogExp2("#B9E6F7", 0.0095);

  const hemi = new THREE.HemisphereLight(0xfffdf8, 0x8ab8d8, 1.35);
  const sun = new THREE.DirectionalLight(0xfff5e0, 2.1);
  sun.position.set(18, 30, 22);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -42, right: 42, bottom: -42, top: 42, near: 1, far: 110 });
  sun.shadow.bias = -0.0004;
  scene.add(hemi, sun);

  // Smooth ground park + warm asphalt street + rounded sidewalk curbs
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(180, 180), new THREE.MeshStandardMaterial({ color: 0xbfe3b4, roughness: 0.92 }));
  ground.rotation.x = -Math.PI * 0.5; ground.receiveShadow = true; scene.add(ground);

  const road = new THREE.Mesh(new THREE.PlaneGeometry(100, 7.2), new THREE.MeshStandardMaterial({ color: 0x3b475a, roughness: 0.88 }));
  road.rotation.x = -Math.PI * 0.5; road.position.set(8, 0.02, 5.2); road.receiveShadow = true; scene.add(road);

  const sidewalk = new THREE.Mesh(new THREE.PlaneGeometry(100, 4.4), new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.85 }));
  sidewalk.rotation.x = -Math.PI * 0.5; sidewalk.position.set(8, 0.04, 0.0); sidewalk.receiveShadow = true; scene.add(sidewalk);

  const sidewalkFar = new THREE.Mesh(new THREE.PlaneGeometry(100, 3.6), new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.85 }));
  sidewalkFar.rotation.x = -Math.PI * 0.5; sidewalkFar.position.set(8, 0.04, 10.2); sidewalkFar.receiveShadow = true; scene.add(sidewalkFar);

  for (let x = -28; x <= 44; x += 4.2) {
    const dash = new THREE.Mesh(new THREE.PlaneGeometry(2.0, 0.22), new THREE.MeshBasicMaterial({ color: 0xfef08a }));
    dash.rotation.x = -Math.PI * 0.5; dash.position.set(x, 0.05, 5.2);
    scene.add(dash);
  }

  // Preload ALL real Kenney CC0 .glb models asynchronously BEFORE stage.start!
  const loader = new GLTFLoader();
  const modelNames = [
    "office.glb", "shop_boba.glb", "shop_food.glb", "shop_shoe.glb",
    "bg_tower1.glb", "bg_tower2.glb", "home.glb", "home_b.glb",
    "awning.glb", "parasol.glb", "tree_oak.glb", "tree_fat.glb", "bush.glb",
    "car_sedan.glb", "car_suv.glb", "car_delivery.glb",
  ];
  const loaded = {};
  await Promise.all(modelNames.map(async (name) => {
    const gltf = await loader.loadAsync("./models/" + name);
    loaded[name] = gltf.scene;
  }));

  function placeGlb(name, x, z, targetH, rotY = 0) {
    const obj = loaded[name].clone(true);
    obj.traverse(c => {
      if (c.isMesh) {
        c.castShadow = true;
        c.receiveShadow = true;
        if (c.material) {
          c.material = c.material.clone();
          c.material.roughness = 0.72;
          c.material.metalness = 0.05;
        }
      }
    });
    const box = new THREE.Box3().setFromObject(obj);
    const sz = new THREE.Vector3(); box.getSize(sz);
    const scale = targetH / Math.max(0.01, sz.y);
    obj.scale.setScalar(scale);
    // Recompute box to rest bottom cleanly at y = 0
    obj.updateMatrixWorld(true);
    const box2 = new THREE.Box3().setFromObject(obj);
    const ctr = new THREE.Vector3(); box2.getCenter(ctr);
    obj.position.set(x - ctr.x, -box2.min.y, z - ctr.z);
    const holder = new THREE.Group();
    holder.position.set(x, 0, z);
    obj.position.sub(new THREE.Vector3(x, 0, z));
    holder.add(obj);
    holder.rotation.y = rotY;
    scene.add(holder);
    return holder;
  }

  function addFloatingSign(title, sub, bgHex, fgHex, x, y, z) {
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: makeSignTexture(title, sub, bgHex, fgHex), transparent: true }));
    sp.scale.set(3.4, 1.18, 1);
    sp.position.set(x, y, z);
    scene.add(sp);
    return sp;
  }

  // === PLACE REAL SCULPTED KENNEY 3D CITY ROW (ZERO raw BoxGeometry buildings!) ===
  // 1. VĂN PHÒNG (x = -12)
  placeGlb("office.glb", -12, -5.2, 10.5, 0);
  addFloatingSign("VĂN PHÒNG", "NGÀY LƯƠNG VỀ", "#1E3A8A", "#FFFFFF", -12, 5.05, -1.6);

  // 2. TRÀ SỮA (x = -2.2) + Parasol café seating
  placeGlb("shop_boba.glb", -2.2, -5.0, 6.2, 0);
  placeGlb("parasol.glb", -4.2, -1.4, 2.2, 0.3);
  addFloatingSign("TRÀ SỮA", "-65.000đ", "#FB7185", "#FFFFFF", -2.2, 4.95, -1.8);

  // 3. MÓN NGON (x = 5.5)
  placeGlb("shop_food.glb", 5.5, -5.0, 6.0, 0);
  placeGlb("parasol.glb", 7.4, -1.3, 2.2, -0.4);
  addFloatingSign("MÓN NGON", "-180.000đ", "#F59E0B", "#162A45", 5.5, 4.95, -1.8);

  // 4. GIÀY MỚI (x = 13.2)
  placeGlb("shop_shoe.glb", 13.2, -5.0, 6.5, 0);
  addFloatingSign("GIÀY MỚI", "-1.900.000đ", "#9333EA", "#FFFFFF", 13.2, 5.00, -1.8);

  // 5. PHÒNG TRỌ (x = 23.0) — Cozy sculpted suburban house!
  placeGlb("home.glb", 23.0, -5.0, 6.4, 0);
  addFloatingSign("PHÒNG TRỌ", "HÓA ĐƠN CHỜ SẴN", "#DC2626", "#FFFFFF", 23.0, 5.05, -1.8);

  // Background skyline & neighborhood depth for rich Blender-city atmosphere!
  placeGlb("bg_tower1.glb", -20, -11.5, 12.0, 0);
  placeGlb("bg_tower2.glb", -6.5, -12.5, 9.0, Math.PI * 0.5);
  placeGlb("bg_tower1.glb", 9.0, -13.0, 11.0, 0);
  placeGlb("home_b.glb", 31.5, -5.5, 6.0, 0);
  placeGlb("home_b.glb", 18.0, 14.5, 5.8, Math.PI);
  placeGlb("shop_food.glb", 2.0, 14.5, 6.2, Math.PI);

  // Lush rounded Kenney oak/fat trees & bushes along both sidewalks
  [-17.2, -7.0, 1.5, 9.4, 17.6, 28.0].forEach((tx, i) => {
    placeGlb(i % 2 === 0 ? "tree_oak.glb" : "tree_fat.glb", tx, -1.6, 3.6 + (i % 2) * 0.6, i * 1.1);
    placeGlb("bush.glb", tx + 1.1, -1.1, 0.85, i * 0.7);
    placeGlb(i % 2 === 1 ? "tree_oak.glb" : "tree_fat.glb", tx + 2.2, 10.8, 3.8, i * 0.9);
  });

  // Animated driving Kenney 3D cars cruising smoothly along the street!
  const car1 = placeGlb("car_sedan.glb", -24, 3.6, 1.55, Math.PI * 0.5);
  const car2 = placeGlb("car_suv.glb", 34, 6.8, 1.75, -Math.PI * 0.5);
  const car3 = placeGlb("car_delivery.glb", 2, 3.6, 2.05, Math.PI * 0.5);

  // Golden floating savings envelope visible near office in Beat 5–6
  const envTex = makeSignTexture("ĐỂ DÀNH", "20% LƯƠNG", "#FACC15", "#162A45");
  const envSprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: envTex, transparent: true }));
  envSprite.scale.set(2.2, 0.85, 1);
  envSprite.position.set(-11.35, 3.65, 0.2);
  scene.add(envSprite);

  // === HERO 2D ROUND-HEAD PUPPET ===
  const moodTex = {
    happy: makePuppetTexture({ mood: "happy", prop: "fat_wallet" }),
    walk: makePuppetTexture({ mood: "happy", prop: "none" }),
    shock: makePuppetTexture({ mood: "shock", prop: "none" }),
    think: makePuppetTexture({ mood: "think", prop: "none" }),
    save: makePuppetTexture({ mood: "proud", prop: "envelope" }),
    proud: makePuppetTexture({ mood: "proud", prop: "fat_wallet" }),
  };
  const heroMat = new THREE.SpriteMaterial({ map: moodTex.happy, transparent: true });
  const hero = new THREE.Sprite(heroMat);
  hero.scale.set(3.2, 3.2, 1);
  hero.position.set(-12, 1.6, 0.8);
  scene.add(hero);

  // 3 angry bills outside home
  const billDefs = [
    { tex: makeBillSprite("TIỀN NHÀ", "5.5TR", "#FEF08A"), bx: 21.8, bz: 0.2 },
    { tex: makeBillSprite("TIỀN ĐIỆN", "1.2TR", "#FED7AA"), bx: 23.8, bz: 0.9 },
    { tex: makeBillSprite("TIỀN MẠNG", "350K", "#BAE6FD"), bx: 25.5, bz: 0.1 },
  ];
  const billSprites = billDefs.map(bd => {
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: bd.tex, transparent: true }));
    sp.scale.set(2.5, 3.3, 1);
    sp.position.set(bd.bx, 1.65, bd.bz);
    scene.add(sp);
    return { sp, bx: bd.bx, bz: bd.bz };
  });

  // Golden overview arcs in Beat 4
  const arcs = [];
  [[-12, -2.2], [-12, 13.2], [-12, 23.0]].forEach(([x0, x1], i) => {
    const curve = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(x0, 8.6, -4.0),
      new THREE.Vector3((x0 + x1) * 0.5, 13.5 + i * 2.2, -2.5),
      new THREE.Vector3(x1, 8.0, -4.0)
    );
    const tube = new THREE.Mesh(
      new THREE.TubeGeometry(curve, 36, 0.26, 12, false),
      new THREE.MeshBasicMaterial({ color: 0xfacc15, transparent: true, opacity: 0.0 })
    );
    scene.add(tube);
    arcs.push(tube);
  });

  const camera = new THREE.PerspectiveCamera(42, 1080 / 1920, 0.3, 240);

  const KEYFRAMES = [
    { t: 0.0,  cx: -13.4, cy: 3.5, cz: 8.6,   lx: -12.0, ly: 2.6, lz: -2.0 },
    { t: 4.1,  cx: -10.4, cy: 3.2, cz: 7.8,   lx: -11.5, ly: 2.5, lz: -2.0 },
    { t: 5.5,  cx: -2.2,  cy: 3.6, cz: 9.0,   lx: -2.2,  ly: 2.6, lz: -2.5 },
    { t: 7.4,  cx: 5.5,   cy: 3.6, cz: 9.0,   lx: 5.5,   ly: 2.6, lz: -2.5 },
    { t: 9.2,  cx: 13.2,  cy: 3.8, cz: 9.2,   lx: 13.2,  ly: 2.7, lz: -2.5 },
    { t: 10.6, cx: 20.5,  cy: 3.6, cz: 9.6,   lx: 22.4,  ly: 2.5, lz: -1.5 },
    { t: 14.5, cx: 21.6,  cy: 3.2, cz: 8.6,   lx: 22.8,  ly: 2.4, lz: -1.0 },
    { t: 16.0, cx: 5.5,   cy: 21.5, cz: 27.5, lx: 5.5,   ly: 2.5, lz: -2.5 },
    { t: 18.8, cx: 2.5,   cy: 20.0, cz: 26.5, lx: 4.0,   ly: 2.5, lz: -2.5 },
    { t: 20.2, cx: -11.2, cy: 3.8, cz: 8.2,   lx: -11.8, ly: 2.4, lz: -1.8 },
    { t: 24.6, cx: -10.2, cy: 3.3, cz: 7.4,   lx: -11.5, ly: 2.3, lz: -1.5 },
    { t: 27.2, cx: -12.6, cy: 3.6, cz: 8.6,   lx: -11.8, ly: 2.5, lz: -1.8 },
  ];

  function sampleCamera(gt) {
    let i = 0;
    while (i < KEYFRAMES.length - 2 && gt > KEYFRAMES[i + 1].t) i++;
    const a = KEYFRAMES[i], b = KEYFRAMES[i + 1];
    const u = smoothstep(0, 1, clamp((gt - a.t) / Math.max(0.01, b.t - a.t), 0, 1));
    return {
      cx: lerp(a.cx, b.cx, u), cy: lerp(a.cy, b.cy, u), cz: lerp(a.cz, b.cz, u),
      lx: lerp(a.lx, b.lx, u), ly: lerp(a.ly, b.ly, u), lz: lerp(a.lz, b.lz, u),
    };
  }

  const BANNERS = [
    { t0: 0.2,  t1: 3.9,  line1: "Sáng nay lương về!", line2: "Ví phồng căng · Tự tin 100%" },
    { t0: 4.4,  t1: 9.0,  line1: "Trà sữa · Món ngon · Giày mới", line2: "Ví xẹp dần sau mỗi món" },
    { t0: 9.6,  t1: 14.3, line1: "Ba hóa đơn xếp hàng gõ cửa", line2: "Tiền nhà · Tiền điện · Tiền mạng" },
    { t0: 15.0, t1: 18.6, line1: "Lương không tự biến mất", line2: "Trả cho khoản đã hứa từ trước" },
    { t0: 19.3, t1: 24.3, line1: "Tháng sau: Cất trước — Tiêu sau", line2: "Bỏ ngay vào phong bì ĐỂ DÀNH" },
    { t0: 24.9, t1: 27.1, line1: "Ngày 30 cuối tháng", line2: "Ví vẫn còn tiền sống khỏe!" },
  ];

  function renderAtGlobalTime(gt, W, H, ctx, stage) {
    if (renderer.domElement.width !== W || renderer.domElement.height !== H) {
      effect.setSize(W, H, false);
      camera.aspect = W / H;
      camera.updateProjectionMatrix();
    }

    const sky = new THREE.Color("#B9E6F7");
    if (gt >= 9.0 && gt < 14.8) sky.lerp(new THREE.Color("#FCD5B5"), smootherstep(9.0, 11.0, gt));
    else if (gt >= 14.8 && gt < 19.2) sky.set("#C7D2FE");
    scene.background = sky;
    scene.fog.color.copy(sky);

    // Smooth street traffic cruising continuously!
    car1.position.x = -26 + ((gt * 3.8) % 68);
    car2.position.x = 38 - ((gt * 3.2) % 68);
    car3.position.x = -12 + (((gt + 7) * 3.0) % 68);

    const bounce = (0.5 - 0.5 * Math.cos(gt * 4.5)) * 0.22;
    if (gt < 4.1) {
      heroMat.map = moodTex.happy;
      hero.position.set(-12.2, 1.7 + bounce * 0.65, 0.8);
    } else if (gt < 9.3) {
      heroMat.map = moodTex.walk;
      const walkScale = lerp(0.65, 1.0, smoothstep(4.1, 4.7, gt));
      hero.position.set(lerp(-12.2, 14.0, smootherstep(4.1, 9.2, gt)), 1.7 + bounce * walkScale, 1.3);
    } else if (gt < 14.7) {
      heroMat.map = moodTex.shock;
      hero.position.set(lerp(20.0, 18.2, smootherstep(9.5, 14.4, gt)), 1.7 + (0.5 - 0.5 * Math.cos(gt * 8.0)) * 0.10, 1.2);
    } else if (gt < 18.8) {
      heroMat.map = moodTex.think;
      hero.position.set(18.2, 1.7, 1.2);
    } else if (gt < 24.6) {
      heroMat.map = moodTex.save;
      hero.position.set(-12.1, 1.7 + bounce * 0.55, 0.8);
    } else {
      heroMat.map = moodTex.proud;
      hero.position.set(-12.1, 1.7 + bounce * 0.55, 0.8);
    }

    billSprites.forEach((b, idx) => {
      const step = gt >= 9.3 && gt <= 15.0 ? (0.5 - 0.5 * Math.cos(gt * 5.0 + idx * 1.4)) * 0.26 : 0;
      const advance = gt >= 9.3 ? smootherstep(9.3, 13.8, gt) * 1.3 : 0;
      b.sp.position.set(b.bx - advance, 1.68 + step, b.bz);
    });

    envSprite.visible = gt >= 19.2;
    envSprite.position.set(-11.35, 3.65 + Math.sin(gt * 3.2) * 0.12, 0.2);

    const arcAlpha = gt >= 14.9 && gt <= 19.0 ? smootherstep(14.9, 15.8, gt) * (1 - smootherstep(18.2, 19.0, gt)) : 0;
    arcs.forEach(a => { a.material.opacity = arcAlpha * 0.92; a.visible = arcAlpha > 0.02; });

    const c = sampleCamera(gt);
    const glideX = Math.sin(gt * 1.35) * 0.22;
    const glideY = Math.cos(gt * 1.15) * 0.06;
    camera.position.set(c.cx + glideX, c.cy + glideY, c.cz);
    camera.lookAt(c.lx, c.ly, c.lz);

    effect.render(scene, camera);
    ctx.drawImage(renderer.domElement, 0, 0, W, H);

    const activeBanner = BANNERS.find(b => gt >= b.t0 && gt <= b.t1);
    if (activeBanner) {
      const a = smoothstep(activeBanner.t0, activeBanner.t0 + 0.25, gt) * (1 - smoothstep(activeBanner.t1 - 0.25, activeBanner.t1, gt));
      if (a > 0.03) {
        ctx.save(); ctx.globalAlpha = a;
        ctx.fillStyle = "rgba(255, 248, 232, 0.95)";
        ctx.strokeStyle = "#162A45"; ctx.lineWidth = 5;
        ctx.shadowColor = "rgba(0,0,0,0.22)"; ctx.shadowBlur = 18;
        ctx.beginPath(); ctx.roundRect(W * 0.5 - 390, 128, 780, 134, 30); ctx.fill(); ctx.stroke();
        ctx.restore();
        stage.drawText(activeBanner.line1, W * 0.5, 174, { size: 38, weight: 900, family: SANS, color: "#162A45", align: "center", baseline: "middle", alpha: a, maxWidth: 720 });
        stage.drawText(activeBanner.line2, W * 0.5, 226, { size: 25, weight: 700, family: SANS, color: "#E11D48", align: "center", baseline: "middle", alpha: a * 0.92, maxWidth: 720 });
      }
    }

    if (arcAlpha > 0.05) {
      ctx.save(); ctx.globalAlpha = arcAlpha;
      ctx.fillStyle = "#162A45"; ctx.strokeStyle = "#FACC15"; ctx.lineWidth = 5;
      ctx.beginPath(); ctx.roundRect(W * 0.5 - 330, 1240, 660, 102, 22); ctx.fill(); ctx.stroke();
      ctx.restore();
      stage.drawText("BẢN ĐỒ DÒNG TIỀN NGÀY LƯƠNG VỀ", W * 0.5, 1272, { size: 22, weight: 800, family: SANS, color: "#FACC15", align: "center", baseline: "middle", alpha: arcAlpha });
      stage.drawText("VĂN PHÒNG → TRÀ SỮA · GIÀY · PHÒNG TRỌ", W * 0.5, 1312, { size: 25, weight: 800, family: SANS, color: "#FFFFFF", align: "center", baseline: "middle", alpha: arcAlpha });
    }
  }

  return { renderAtGlobalTime };
}
