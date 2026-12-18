
import * as THREE from "three";
import { clamp, createRng, lerp, smoothstep, smootherstep, TAU } from "/core/runtime/motion.js";

const SANS = "DejaVu Sans, Liberation Sans, Arial, sans-serif";

function makeChibiHistorical(opts) {
  const { role = "general", mood = "calm", robeHex = "#1E3A8A", trimHex = "#F59E0B", hat = "mandarin", bubble = "" } = opts;
  const cv = document.createElement("canvas");
  cv.width = 512; cv.height = 576;
  const g = cv.getContext("2d");
  g.lineCap = "round"; g.lineJoin = "round";
  const cx = 256, cy = 338;

  // Ground contact shadow
  g.fillStyle = "rgba(0,0,0,0.28)";
  g.beginPath(); g.ellipse(cx, 534, 92, 22, 0, 0, TAU); g.fill();

  // Flowing pill-shaped traditional robe
  g.fillStyle = robeHex; g.strokeStyle = "#18181B"; g.lineWidth = 12;
  g.beginPath();
  g.moveTo(cx - 58, cy - 26); g.lineTo(cx + 58, cy - 26);
  g.lineTo(cx + 88, 518); g.quadraticCurveTo(cx, 536, cx - 88, 518);
  g.closePath(); g.fill(); g.stroke();

  g.fillStyle = trimHex; g.lineWidth = 8;
  g.fillRect(cx - 74, cy + 44, 148, 26); g.strokeRect(cx - 74, cy + 44, 148, 26);
  if (role === "general") {
    g.fillStyle = "#DC2626";
    g.fillRect(cx - 32, cy - 4, 64, 46); g.strokeRect(cx - 32, cy - 4, 64, 46);
  }

  g.fillStyle = robeHex; g.lineWidth = 11;
  g.beginPath(); g.ellipse(cx - 90, cy + 28, 32, 56, 0.35, 0, TAU); g.fill(); g.stroke();
  g.beginPath(); g.ellipse(cx + 90, cy + 28, 32, 56, -0.35, 0, TAU); g.fill(); g.stroke();

  // Warm peach oval chibi head
  g.fillStyle = "#FDE2C8"; g.lineWidth = 12;
  g.beginPath(); g.ellipse(cx, cy - 112, 86, 78, 0, 0, TAU); g.fill(); g.stroke();

  g.fillStyle = "rgba(244, 114, 114, 0.38)";
  g.beginPath(); g.ellipse(cx - 48, cy - 94, 15, 9, 0, 0, TAU); g.fill();
  g.beginPath(); g.ellipse(cx + 48, cy - 94, 15, 9, 0, 0, TAU); g.fill();

  if (hat === "mandarin") {
    g.fillStyle = "#18181B"; g.lineWidth = 10;
    g.beginPath(); g.roundRect(cx - 64, cy - 222, 128, 56, 20); g.fill(); g.stroke();
    g.beginPath(); g.ellipse(cx - 98, cy - 186, 42, 14, -0.15, 0, TAU); g.fill(); g.stroke();
    g.beginPath(); g.ellipse(cx + 98, cy - 186, 42, 14, 0.15, 0, TAU); g.fill(); g.stroke();
    g.fillStyle = "#F59E0B";
    g.beginPath(); g.arc(cx, cy - 184, 14, 0, TAU); g.fill(); g.stroke();
  } else if (hat === "soldier") {
    g.fillStyle = "#991B1B"; g.lineWidth = 10;
    g.beginPath(); g.moveTo(cx - 102, cy - 166); g.lineTo(cx, cy - 234); g.lineTo(cx + 102, cy - 166); g.closePath(); g.fill(); g.stroke();
    g.fillStyle = "#F59E0B";
    g.beginPath(); g.arc(cx, cy - 236, 12, 0, TAU); g.fill(); g.stroke();
  } else {
    g.fillStyle = "#1F2937"; g.lineWidth = 10;
    g.beginPath(); g.arc(cx, cy - 122, 84, Math.PI * 1.05, Math.PI * 1.95); g.fill(); g.stroke();
    g.beginPath(); g.arc(cx, cy - 204, 24, 0, TAU); g.fill(); g.stroke();
  }

  g.strokeStyle = "#141414"; g.fillStyle = "#141414"; g.lineWidth = 8;
  if (mood === "happy") {
    g.beginPath(); g.arc(cx - 32, cy - 114, 14, Math.PI + 0.3, -0.3); g.stroke();
    g.beginPath(); g.arc(cx + 32, cy - 114, 14, Math.PI + 0.3, -0.3); g.stroke();
    g.beginPath(); g.arc(cx, cy - 86, 18, 0.2, Math.PI - 0.2); g.stroke();
  } else if (mood === "shock") {
    g.beginPath();
    g.moveTo(cx - 46, cy - 126); g.lineTo(cx - 22, cy - 114); g.lineTo(cx - 46, cy - 102);
    g.moveTo(cx + 46, cy - 126); g.lineTo(cx + 22, cy - 114); g.lineTo(cx + 46, cy - 102);
    g.stroke();
    g.beginPath(); g.arc(cx, cy - 78, 14, 0, TAU); g.stroke();
  } else if (mood === "stern") {
    g.beginPath(); g.moveTo(cx - 46, cy - 130); g.lineTo(cx - 16, cy - 120); g.moveTo(cx + 46, cy - 130); g.lineTo(cx + 16, cy - 120); g.stroke();
    g.beginPath(); g.arc(cx - 30, cy - 110, 9, 0, TAU); g.arc(cx + 30, cy - 110, 9, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 18, cy - 76); g.lineTo(cx + 18, cy - 76); g.stroke();
  } else {
    g.beginPath(); g.arc(cx - 30, cy - 114, 9, 0, TAU); g.arc(cx + 30, cy - 114, 9, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 16, cy - 80); g.quadraticCurveTo(cx, cy - 72, cx + 16, cy - 80); g.stroke();
  }

  if (role === "general") {
    g.fillStyle = "#1F2937";
    g.beginPath(); g.moveTo(cx - 16, cy - 62); g.lineTo(cx, cy - 30); g.lineTo(cx + 16, cy - 62); g.closePath(); g.fill();
  }

  // Optional comic speech/thought icon bubble above chibi head!
  if (bubble) {
    g.fillStyle = "#FFFFFF"; g.strokeStyle = "#18181B"; g.lineWidth = 8;
    g.beginPath(); g.roundRect(cx + 30, 18, 140, 74, 24); g.fill(); g.stroke();
    g.fillStyle = "#DC2626";
    g.font = "900 44px " + SANS; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(bubble, cx + 100, 56);
  }

  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export async function createToon25DStage(cfg) {
  const texLoader = new THREE.TextureLoader();
  const bgTex = await new Promise((resolve, reject) => {
    texLoader.load(cfg.img, (t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      t.minFilter = THREE.LinearFilter;
      t.magFilter = THREE.LinearFilter;
      resolve(t);
    }, undefined, reject);
  });

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.03;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#B9E6F7");

  // Full 9:16 painted cel-shaded background plane mounted in 3D space (slight concave depth for natural camera parallax!)
  const bgH = 13.6;
  const bgW = bgH * (9 / 16);
  const bgGeo = new THREE.PlaneGeometry(bgW, bgH, 16, 24);
  const pa = bgGeo.attributes.position;
  for (let i = 0; i < pa.count; i++) {
    const x = pa.getX(i);
    pa.setZ(i, -2.2 - 0.28 * (1 - (x * x) / (bgW * bgW * 0.35)));
  }
  const bgMesh = new THREE.Mesh(bgGeo, new THREE.MeshBasicMaterial({ map: bgTex }));
  scene.add(bgMesh);

  // Foreground 2D Chibi Robed Characters placed in 3D space (z = +0.6..+1.4) so parallax naturally separates them from painted background!
  const actors = cfg.actors.map((a) => {
    const tex = makeChibiHistorical(a);
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true }));
    sp.scale.set(a.scale, a.scale * (576 / 512), 1);
    sp.position.set(a.x0, a.y, a.z);
    scene.add(sp);
    return { sp, a };
  });

  // Gentle drifting atmospheric petals / ash / incense motes in foreground depth
  const pCount = 90;
  const pPos = new Float32Array(pCount * 3);
  const pVel = new Float32Array(pCount * 3);
  const rng = createRng(9900 + cfg.idx * 131);
  for (let i = 0; i < pCount; i++) {
    pPos[i * 3] = (rng() - 0.5) * 9.0;
    pPos[i * 3 + 1] = (rng() - 0.5) * 14.0;
    pPos[i * 3 + 2] = 0.2 + rng() * 3.0;
    pVel[i * 3] = (rng() - 0.5) * 0.25;
    pVel[i * 3 + 1] = cfg.particleRise ? (0.2 + rng() * 0.4) : -(0.15 + rng() * 0.3);
    pVel[i * 3 + 2] = 0;
  }
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
  const pts = new THREE.Points(pGeo, new THREE.PointsMaterial({ color: cfg.particleColor, size: 0.11, transparent: true, opacity: 0.65 }));
  scene.add(pts);

  const camera = new THREE.PerspectiveCamera(44, 1080 / 1920, 0.2, 100);

  function render(t, dur, W, H, ctx, stage) {
    if (renderer.domElement.width !== W || renderer.domElement.height !== H) {
      renderer.setSize(W, H, false); camera.aspect = W / H; camera.updateProjectionMatrix();
    }
    const p = clamp(t / dur, 0, 1);
    const e = smootherstep(0, 1, p);

    // Animate foreground chibi characters (walking/bouncing smoothly!)
    actors.forEach(({ sp, a }, idx) => {
      const move = smootherstep(0.05, 0.9, p);
      const bob = Math.abs(Math.sin(t * (a.bobSpeed || 5.0) + idx * 1.3)) * (a.bobAmp || 0.14);
      sp.position.set(lerp(a.x0, a.x1, move), a.y + bob, a.z);
    });

    // Animate foreground depth particles
    const arr = pGeo.attributes.position.array;
    for (let i = 0; i < pCount; i++) {
      arr[i * 3] = pPos[i * 3] + pVel[i * 3] * t;
      arr[i * 3 + 1] = ((pPos[i * 3 + 1] + pVel[i * 3 + 1] * t + 7.0) % 14.0 + 14.0) % 14.0 - 7.0;
    }
    pGeo.attributes.position.needsUpdate = true;

    // Smooth 2.5D parallax camera dolly/pan (background shifts slower than foreground chibi characters!)
    const c = cfg.cam;
    camera.position.set(lerp(c.x0, c.x1, e), lerp(c.y0, c.y1, e), lerp(c.z0, c.z1, e));
    camera.lookAt(lerp(c.lx0, c.lx1, e), lerp(c.ly0, c.ly1, e), 0);

    renderer.render(scene, camera);
    ctx.drawImage(renderer.domElement, 0, 0, W, H);

    // Clean Muoi Ngan Nam top-left year pill (minimal, zero clutter!)
    const fade = smoothstep(0, 0.16, p);
    ctx.save();
    ctx.globalAlpha = fade * 0.94;
    ctx.fillStyle = "rgba(255, 248, 230, 0.94)";
    ctx.strokeStyle = "#1C1917";
    ctx.lineWidth = 4.5;
    ctx.beginPath(); ctx.roundRect(68, 126, 440, 62, 16); ctx.fill(); ctx.stroke();
    ctx.restore();
    stage.drawText(cfg.badge, 288, 157, { size: 25, weight: 900, family: SANS, color: "#991B1B", align: "center", baseline: "middle", alpha: fade });
  }

  return { render };
}
