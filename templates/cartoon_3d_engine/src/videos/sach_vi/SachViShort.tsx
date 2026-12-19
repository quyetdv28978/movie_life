// Channel Sample 3: "Một Ý Đổi Đời" — Warm Golden-Lit 3D Cozy Study / Bookshop + Minimalist Editorial Thinker
// 100% distinct visual DNA from both Nauru & Que Văn Phòng: warm walnut desk, brass banker's lamp, 3D 80/20 brass scale & glowing golden blocks.
import React, { useMemo } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { ThreeCanvas } from "@remotion/three";
import { useThree } from "@react-three/fiber";
import { EffectComposer, N8AO } from "@react-three/postprocessing";
import { BlendFunction, BloomEffect, ToneMappingEffect, ToneMappingMode, VignetteEffect } from "postprocessing";
import { LensBlur } from "../diorama/lensblur";
import TIMELINE from "./sach_timeline.json";

export const SACH_FPS = TIMELINE.fps; // 24 fps
export const SACH_FRAMES = TIMELINE.totalFrames; // 743 frames = 30.98s

const CUTS = [0, 156, 291, 396, 600, SACH_FRAMES];
const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t));
const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
const lerpV = (a: THREE.Vector3, b: THREE.Vector3, t: number) => a.clone().lerp(b, t);

function makePlaqueTex(top: string, sub: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 640;
  c.height = 220;
  const g = c.getContext("2d")!;
  g.fillStyle = "#2b1e16";
  g.fillRect(0, 0, 640, 220);
  g.strokeStyle = "#d4a238";
  g.lineWidth = 12;
  g.strokeRect(6, 6, 628, 208);
  g.textAlign = "center";
  g.fillStyle = "#fde68a";
  g.font = "900 64px 'Noto Sans', sans-serif";
  g.fillText(top, 320, 108);
  g.fillStyle = "#f5e6cc";
  g.font = "700 34px 'Noto Sans', sans-serif";
  g.fillText(sub, 320, 168);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

class BookThinker {
  mesh: THREE.Mesh;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private tex: THREE.CanvasTexture;

  constructor(parent: THREE.Object3D, h = 1.54) {
    this.canvas = document.createElement("canvas");
    this.canvas.width = 460;
    this.canvas.height = 680;
    this.ctx = this.canvas.getContext("2d")!;
    this.tex = new THREE.CanvasTexture(this.canvas);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.MeshStandardMaterial({
      map: this.tex,
      transparent: true,
      alphaTest: 0.42,
      roughness: 0.88,
      side: THREE.DoubleSide,
    });
    const geo = new THREE.PlaneGeometry(h * (460 / 680), h);
    geo.translate(0, h / 2, 0);
    this.mesh = new THREE.Mesh(geo, mat);
    this.mesh.castShadow = true;
    this.mesh.receiveShadow = false;
    parent.add(this.mesh);
  }

  place(x: number, y: number, z: number, cam: THREE.Camera, scale = 1) {
    this.mesh.position.set(x, y, z);
    this.mesh.scale.setScalar(scale);
    this.mesh.rotation.set(0, Math.atan2(cam.position.x - x, cam.position.z - z), 0);
  }

  draw(f: number, amp: number, gesture: "explain" | "open" | "think" | "hold") {
    const ctx = this.ctx;
    const t = f / 24;
    ctx.clearRect(0, 0, 460, 680);
    ctx.save();

    // Warm dark-espresso editorial ink (NOT harsh pure black!)
    const ink = "#2c1e16";
    const bob = Math.sin(t * 2.4) * 4 + amp * 8;
    ctx.translate(230, 650 - Math.abs(bob));
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    // Cream chinos + warm brown loafers
    ctx.strokeStyle = ink;
    ctx.lineWidth = 7;
    for (const lx of [-25, 25]) {
      ctx.fillStyle = "#dfd3be";
      ctx.beginPath(); ctx.roundRect(lx - 15, -182, 30, 158, 12); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#5c3a24";
      ctx.beginPath(); ctx.roundRect(lx - 18, -32, 44, 26, 10); ctx.fill(); ctx.stroke();
    }

    ctx.translate(0, -184);
    ctx.rotate(Math.sin(t * 1.8) * 0.025);

    // Cozy Burnt-Terracotta Knit Sweater (unique Một Ý Đổi Đời brand color!)
    const sweater = "#c0562b";
    const skin = "#f4d4b6";
    const drawArm = (sx: number, sy: number, a1: number, a2: number) => {
      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(a1);
      ctx.fillStyle = sweater;
      ctx.strokeStyle = ink;
      ctx.lineWidth = 7;
      ctx.beginPath(); ctx.roundRect(-16, -8, 32, 84, 14); ctx.fill(); ctx.stroke();
      ctx.translate(0, 72);
      ctx.rotate(a2);
      ctx.beginPath(); ctx.roundRect(-14, -6, 28, 72, 12); ctx.fill(); ctx.stroke();
      ctx.fillStyle = skin;
      ctx.beginPath(); ctx.arc(0, 70, 17, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.restore();
    };

    const w = Math.sin(t * 4.2) * 0.14 + amp * 0.2;
    if (gesture === "think") {
      drawArm(-64, -158, 0.35, -0.4);
      drawArm(64, -158, -1.1, -1.35);
    } else if (gesture === "open") {
      drawArm(-64, -158, 0.75 + w * 0.4, -0.5);
      drawArm(64, -158, -0.75 - w * 0.4, 0.5);
    } else {
      drawArm(-64, -158, 0.25, -0.25);
      drawArm(64, -158, -1.85 + w, -0.45);
    }

    // Sweater torso with subtle knit ribbing lines
    ctx.fillStyle = sweater;
    ctx.strokeStyle = ink;
    ctx.lineWidth = 7;
    ctx.beginPath(); ctx.roundRect(-66, -190, 132, 198, 48); ctx.fill(); ctx.stroke();
    ctx.strokeStyle = "rgba(44,30,22,0.16)";
    ctx.lineWidth = 4;
    for (let ry = -140; ry <= -30; ry += 28) {
      ctx.beginPath(); ctx.moveTo(-58, ry); ctx.lineTo(58, ry); ctx.stroke();
    }
    // Warm cream knit collar
    ctx.fillStyle = "#f7eedc";
    ctx.strokeStyle = ink;
    ctx.lineWidth = 6;
    ctx.beginPath(); ctx.ellipse(0, -186, 38, 16, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

    // Warm friendly head with soft wavy chestnut hair
    ctx.save();
    ctx.translate(0, -310);
    ctx.rotate(Math.sin(t * 1.9 - 0.3) * 0.045);

    ctx.fillStyle = skin;
    ctx.strokeStyle = ink;
    ctx.lineWidth = 7;
    ctx.beginPath(); ctx.ellipse(0, 0, 108, 106, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

    // Soft chestnut wavy hair
    ctx.fillStyle = "#4a3022";
    ctx.beginPath();
    ctx.moveTo(-108, -10);
    ctx.quadraticCurveTo(-116, -118, -14, -124);
    ctx.quadraticCurveTo(82, -134, 112, -52);
    ctx.quadraticCurveTo(118, -16, 104, -6);
    ctx.quadraticCurveTo(64, -56, 4, -52);
    ctx.quadraticCurveTo(-56, -46, -108, -10);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    // Calm expressive eyes + blink
    const blink = f % 76 > 72;
    ctx.strokeStyle = ink;
    ctx.fillStyle = ink;
    for (const ex of [-36, 36]) {
      if (blink) {
        ctx.lineWidth = 6;
        ctx.beginPath(); ctx.moveTo(ex - 14, 2); ctx.lineTo(ex + 14, 2); ctx.stroke();
      } else {
        ctx.beginPath(); ctx.arc(ex, 2, 10, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#fff7ed";
        ctx.beginPath(); ctx.arc(ex + 3, -2, 3.5, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = ink;
      }
      ctx.lineWidth = 6;
      ctx.beginPath(); ctx.moveTo(ex - 16, -22); ctx.quadraticCurveTo(ex, -30, ex + 16, -22); ctx.stroke();
    }

    // Warm speaking mouth
    const open = amp * 22;
    if (open > 5) {
      ctx.fillStyle = "#7a2c24";
      ctx.lineWidth = 6;
      ctx.beginPath(); ctx.ellipse(0, 48, 22, 5 + open * 0.65, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    } else {
      ctx.lineWidth = 6;
      ctx.beginPath(); ctx.moveTo(-22, 46); ctx.quadraticCurveTo(0, 62, 22, 46); ctx.stroke();
    }

    ctx.restore();
    ctx.restore();
    this.tex.needsUpdate = true;
  }
}

class StudyWorld {
  root = new THREE.Group();
  scaleBeam: THREE.Group;
  pillars: THREE.Mesh[] = [];
  queueCubes: THREE.Mesh[] = [];
  zones: THREE.Group[] = [];
  heroCube: THREE.Mesh;

  constructor() {
    // Cozy Warm Golden Bookshop / Study Lighting
    const hemi = new THREE.HemisphereLight(0xffedd5, 0x3b281c, 0.95);
    const lamp = new THREE.DirectionalLight(0xffcf87, 2.65);
    lamp.position.set(5, 10, 7);
    lamp.castShadow = true;
    lamp.shadow.mapSize.set(1024, 1024);
    lamp.shadow.camera.left = -8; lamp.shadow.camera.right = 8;
    lamp.shadow.camera.top = 8; lamp.shadow.camera.bottom = -8;
    lamp.shadow.bias = -0.0006;
    const warmPool = new THREE.PointLight(0xffa94d, 10, 14, 1.4);
    warmPool.position.set(1.4, 3.2, 0.4);
    this.root.add(hemi, lamp, warmPool);

    const matWalnut = new THREE.MeshStandardMaterial({ color: 0x5c3a24, roughness: 0.72 });
    const matCreamWall = new THREE.MeshStandardMaterial({ color: 0x2a211b, roughness: 0.92 });
    const matGold = new THREE.MeshStandardMaterial({ color: 0xf5b935, emissive: 0x996515, emissiveIntensity: 0.42, roughness: 0.28, metalness: 0.65 });
    const matMuted = new THREE.MeshStandardMaterial({ color: 0x78716c, roughness: 0.85 });
    const matGreen = new THREE.MeshStandardMaterial({ color: 0x15803d, emissive: 0x064e3b, emissiveIntensity: 0.25, roughness: 0.42 });

    // Rich Walnut Study Floor & Towering Bookshelf Backdrop (reusable across 100 book episodes!)
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(24, 24), matWalnut);
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    const wall = new THREE.Mesh(new THREE.BoxGeometry(18, 9, 0.4), matCreamWall);
    wall.position.set(0, 4.5, -3.8);
    this.root.add(floor, wall);

    // Bookshelf full of colorful bevelled book spines
    const bookColors = [0x991b1b, 0x1e3a5f, 0x166534, 0x92400e, 0x581c87, 0xb45309, 0x334155];
    for (let shelf = 0; shelf < 4; shelf++) {
      const plank = new THREE.Mesh(new RoundedBoxGeometry(7.2, 0.14, 0.7, 2, 0.02), matWalnut);
      plank.position.set(0, 0.8 + shelf * 1.15, -3.2);
      plank.castShadow = true;
      this.root.add(plank);
      for (let b = 0; b < 14; b++) {
        const bh = 0.68 + ((b * 7 + shelf * 3) % 4) * 0.08;
        const book = new THREE.Mesh(
          new RoundedBoxGeometry(0.36, bh, 0.52, 2, 0.03),
          new THREE.MeshStandardMaterial({ color: bookColors[(b + shelf * 2) % bookColors.length], roughness: 0.78 })
        );
        book.position.set(-3.1 + b * 0.47, 0.87 + shelf * 1.15 + bh / 2, -3.2);
        this.root.add(book);
      }
    }

    // Classic Green-Shade Brass Banker's Lamp on back-right!
    const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.38, 0.14, 16), matGold);
    lampBase.position.set(2.15, 0.07, -1.8);
    const lampStem = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.07, 1.45, 10), matGold);
    lampStem.position.set(2.15, 0.82, -1.8);
    const lampShade = new THREE.Mesh(new RoundedBoxGeometry(0.95, 0.42, 0.52, 2, 0.12), matGreen);
    lampShade.position.set(2.15, 1.58, -1.75);
    this.root.add(lampBase, lampStem, lampShade);

    // --- ZONE 0: 3D Brass 80/20 Balance Scale (Shot 0) ---
    const z0 = new THREE.Group();
    const stand = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.28, 1.45, 14), matGold);
    stand.position.set(0.65, 0.72, -0.65);
    stand.castShadow = true;
    this.scaleBeam = new THREE.Group();
    this.scaleBeam.position.set(0.65, 1.42, -0.65);
    const bar = new THREE.Mesh(new RoundedBoxGeometry(2.35, 0.12, 0.14, 2, 0.03), matGold);
    bar.castShadow = true;
    // Left pan: 2 glowing gold cubes (20% that outweighs!)
    const panL = new THREE.Mesh(new THREE.CylinderGeometry(0.48, 0.44, 0.08, 16), matGold);
    panL.position.set(-1.0, -0.18, 0);
    const gold20 = new THREE.Mesh(new RoundedBoxGeometry(0.56, 0.56, 0.56, 2, 0.06), matGold);
    gold20.position.set(-1.0, 0.16, 0);
    gold20.castShadow = true;
    // Right pan: 4 muted grey cubes (80% lighter!)
    const panR = panL.clone(); panR.position.x = 1.0;
    for (let k = 0; k < 4; k++) {
      const m = new THREE.Mesh(new RoundedBoxGeometry(0.28, 0.28, 0.28, 2, 0.04), matMuted);
      m.position.set(0.84 + (k % 2) * 0.32, 0.0 + Math.floor(k / 2) * 0.3, 0);
      this.scaleBeam.add(m);
    }
    this.scaleBeam.add(bar, panL, gold20, panR);
    const plaque = new THREE.Mesh(
      new RoundedBoxGeometry(1.7, 0.58, 0.1, 2, 0.03),
      [matWalnut, matWalnut, matWalnut, matWalnut, new THREE.MeshStandardMaterial({ map: makePlaqueTex("20% → 80%", "NGUYÊN LÝ PARETO") }), matWalnut]
    );
    plaque.position.set(0.65, 2.38, -1.3);
    z0.add(stand, this.scaleBeam, plaque);
    this.root.add(z0);
    this.zones.push(z0);

    // --- ZONE 1: 3D Revenue & Habit Pillars (Shots 1 & 2) ---
    const z1 = new THREE.Group();
    const heights = [2.45, 0.62, 0.48, 0.55, 0.42];
    for (let i = 0; i < 5; i++) {
      const m = new THREE.Mesh(new RoundedBoxGeometry(0.46, 1.0, 0.46, 2, 0.05), i === 0 ? matGold : matMuted);
      m.position.set(-0.2 + i * 0.56, heights[i] / 2, -0.75);
      m.scale.y = heights[i];
      m.castShadow = true;
      m.receiveShadow = true;
      z1.add(m);
      this.pillars.push(m);
    }
    this.root.add(z1);
    this.zones.push(z1);

    // --- ZONE 2: Priority Queue Cubes (Shots 3 & 4) ---
    const z2 = new THREE.Group();
    for (let i = 0; i < 6; i++) {
      const isTop = i < 2;
      const cube = new THREE.Mesh(new RoundedBoxGeometry(0.52, 0.52, 0.52, 2, 0.06), isTop ? matGold : matMuted);
      cube.position.set(-0.15 + i * 0.62, 0.28, -0.7);
      cube.castShadow = true;
      z2.add(cube);
      this.queueCubes.push(cube);
    }
    this.heroCube = new THREE.Mesh(new RoundedBoxGeometry(0.72, 0.72, 0.72, 3, 0.08), matGold);
    this.heroCube.position.set(0.68, 0.85, -0.35);
    this.heroCube.castShadow = true;
    z2.add(this.heroCube);
    this.root.add(z2);
    this.zones.push(z2);
  }

  update(f: number, shot: number) {
    this.zones[0].visible = shot === 0;
    this.zones[1].visible = shot === 1 || shot === 2;
    this.zones[2].visible = shot >= 3;

    if (shot === 0) {
      const u = ease(f / 75);
      this.scaleBeam.rotation.z = 0.05 + u * 0.24 + Math.sin(f * 0.12) * 0.02;
    }
    if (shot === 1 || shot === 2) {
      const u = ease((f - CUTS[shot]) / 36);
      const targets = shot === 1 ? [2.55, 0.58, 0.45, 0.52, 0.38] : [2.35, 2.05, 0.45, 0.4, 0.35];
      this.pillars.forEach((p, idx) => {
        const h = 0.25 + (targets[idx] - 0.25) * u;
        p.scale.y = h;
        p.position.y = h / 2;
      });
    }
    if (shot === 3) {
      const u = ease((f - CUTS[3]) / 55);
      this.heroCube.visible = false;
      this.queueCubes.forEach((c, idx) => {
        c.visible = true;
        if (idx < 2) {
          c.position.set(0.15 + idx * 0.72, 0.36 + u * 0.48, -0.45 + u * 0.65);
          c.rotation.y = f * 0.03;
        } else {
          c.position.set(-0.4 + (idx - 2) * 0.64, 0.26, -0.7 - u * 1.1);
        }
      });
    } else if (shot === 4) {
      this.queueCubes.forEach((c) => (c.visible = false));
      this.heroCube.visible = true;
      this.heroCube.rotation.y = f * 0.04;
      this.heroCube.position.y = 0.88 + Math.sin(f * 0.14) * 0.08;
    }
  }
}

const fwd = new THREE.Vector3();
const fp = new THREE.Vector3();

const StudyInner: React.FC = () => {
  const f = useCurrentFrame();
  const { camera, scene } = useThree();
  const world = useMemo(() => new StudyWorld(), []);
  const thinker = useMemo(() => new BookThinker(world.root, 1.54), [world]);

  const fx = useMemo(
    () => ({
      lens: new LensBlur({ maxCoC: 20, nearScale: 1.2 }),
      bloom: new BloomEffect({ blendFunction: BlendFunction.ADD, intensity: 0.62, luminanceThreshold: 0.95, mipmapBlur: true, levels: 4 }),
      tone: new ToneMappingEffect({ mode: ToneMappingMode.NEUTRAL }),
      vig: new VignetteEffect({ offset: 0.32, darkness: 0.46 }),
    }),
    []
  );

  const post = useMemo(
    () => (
      <EffectComposer multisampling={0} autoClear={false}>
        <>
          <N8AO aoRadius={0.8} distanceFalloff={0.6} intensity={1.8} aoSamples={8} denoiseSamples={4} denoiseRadius={5} halfRes={true} />
          <primitive object={fx.lens.pre} dispose={null} />
          <primitive object={fx.lens.main} dispose={null} />
          <primitive object={fx.bloom} dispose={null} />
          <primitive object={fx.tone} dispose={null} />
          <primitive object={fx.vig} dispose={null} />
        </>
      </EffectComposer>
    ),
    [fx]
  );

  let shot = 0;
  for (let i = 0; i < CUTS.length - 1; i++) {
    if (f >= CUTS[i] && f < CUTS[i + 1]) { shot = i; break; }
  }
  const u = ease((f - CUTS[shot]) / Math.max(1, CUTS[shot + 1] - CUTS[shot]));
  const amp = TIMELINE.voice_amp[Math.min(TIMELINE.voice_amp.length - 1, Math.max(0, f))] ?? 0;

  scene.background = new THREE.Color(0x211812);
  scene.fog = new THREE.FogExp2(0x261c15, 0.025);
  world.update(f, shot);

  const cam = camera as THREE.PerspectiveCamera;
  const cPos = shot === 4 ? lerpV(V(-0.15, 2.05, 4.45), V(0.0, 1.9, 3.65), u) : lerpV(V(-0.35 + shot * 0.12, 2.25, 5.15), V(0.15, 2.1, 4.45), u);
  const cLook = V(0.12, 1.1, -0.7);

  thinker.place(-0.68, 0, 0.55, cam, 0.94);
  const gestures: ("explain" | "open" | "think" | "hold")[] = ["explain", "open", "explain", "think", "open"];
  thinker.draw(f, amp, gestures[shot]);

  cam.position.copy(cPos);
  cam.lookAt(fp.copy(cLook));
  cam.fov = 52;
  cam.updateProjectionMatrix();

  cam.getWorldDirection(fwd);
  fx.lens.focus = Math.max(0.5, V(-0.2, 1.0, 0.2).sub(cam.position).dot(fwd));
  fx.lens.cInf = 13;

  return (
    <>
      <primitive object={world.root} dispose={null} />
      {post}
    </>
  );
};

export const SachViShort: React.FC = () => {
  const f = useCurrentFrame();
  const t = f / SACH_FPS;
  const cue = TIMELINE.cues.find((c) => t >= c.s && t < c.e);

  return (
    <AbsoluteFill style={{ background: "#211812" }}>
      <ThreeCanvas
        width={1080}
        height={1920}
        shadows="soft"
        gl={{ antialias: false, stencil: false, powerPreference: "high-performance", toneMappingExposure: 1.05 }}
        camera={{ fov: 52, near: 0.1, far: 120 }}
      >
        <StudyInner />
      </ThreeCanvas>

      {/* Warm Bookshop Minimalist Chapter Tag + Warm Gold Karaoke Subtitles */}
      <AbsoluteFill style={{ pointerEvents: "none", fontFamily: '"Noto Sans Display", "Noto Sans", sans-serif' }}>
        <div style={{ position: "absolute", top: 136, left: 0, width: "100%", display: "flex", justifyContent: "center" }}>
          <div
            style={{
              padding: "12px 32px",
              borderRadius: 999,
              background: "rgba(38, 25, 17, 0.86)",
              border: "3px solid #f5b935",
              color: "#fef3c7",
              fontWeight: 900,
              fontSize: 30,
              letterSpacing: "0.03em",
            }}
          >
            MỘT Ý ĐỔI ĐỜI · QUY TẮC 80/20
          </div>
        </div>

        {cue && (
          <div
            style={{
              position: "absolute",
              left: 52,
              right: 52,
              bottom: 272,
              minHeight: 145,
              display: "flex",
              flexWrap: "wrap",
              justifyContent: "center",
              alignContent: "center",
              gap: "12px 24px",
              textAlign: "center",
            }}
          >
            {cue.words.map((w, idx) => {
              const active = t >= w.s && t < w.e;
              const p = active ? Math.min(1, (t - w.s) / 0.1) : 0;
              return (
                <span
                  key={`${cue.s}-${idx}`}
                  style={{
                    display: "inline-block",
                    fontWeight: 900,
                    fontSize: 62,
                    lineHeight: 1.14,
                    color: active ? "#fbbf24" : "#fffbeb",
                    WebkitTextStroke: "14px #1f140d",
                    paintOrder: "stroke fill",
                    filter: "drop-shadow(0 6px 12px rgba(0,0,0,0.68))",
                    transform: `scale(${(active ? 1 + 0.12 * ease(p) : 1).toFixed(3)}) translateY(${active ? -4 : 0}px)`,
                  }}
                >
                  {w.w}
                </span>
              );
            })}
          </div>
        )}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
