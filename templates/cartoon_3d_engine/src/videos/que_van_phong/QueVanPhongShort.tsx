// Channel Sample 2: "Que Văn Phòng" — 3D PBR Modern Office (reusable 100-ep map) + Comedy Thick-Ink Office Stickmen
// 100% distinct visual DNA from Nauru (indoor cool-daylight office, lanyard stickmen without paper border, 2-word lowercase captions).
import React, { useMemo } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { ThreeCanvas } from "@remotion/three";
import { useThree } from "@react-three/fiber";
import { EffectComposer, N8AO } from "@react-three/postprocessing";
import { BlendFunction, BloomEffect, ToneMappingEffect, ToneMappingMode, VignetteEffect } from "postprocessing";
import { LensBlur } from "../diorama/lensblur";
import TIMELINE from "./qvp_timeline.json";

export const QVP_FPS = TIMELINE.fps; // 24 fps
export const QVP_FRAMES = TIMELINE.totalFrames; // 636 frames = 26.52s

const CUTS = [0, 119, 203, 359, 518, QVP_FRAMES];
const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t));
const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
const lerpV = (a: THREE.Vector3, b: THREE.Vector3, t: number) => a.clone().lerp(b, t);

function makeScreenTex(title: string, sub: string, bg: string, fg: string, accent: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 768;
  c.height = 448;
  const g = c.getContext("2d")!;
  g.fillStyle = bg;
  g.fillRect(0, 0, 768, 448);
  g.strokeStyle = "#1e293b";
  g.lineWidth = 14;
  g.strokeRect(7, 7, 754, 434);
  g.fillStyle = accent;
  g.fillRect(24, 24, 720, 62);
  g.fillStyle = "#ffffff";
  g.font = "900 32px 'Noto Sans', sans-serif";
  g.textAlign = "center";
  g.fillText(title, 384, 66);

  g.fillStyle = fg;
  g.font = "900 54px 'Noto Sans', sans-serif";
  const lines = sub.split("\n");
  lines.forEach((ln, idx) => g.fillText(ln, 384, 198 + idx * 74));

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

type OfficeRole = "emp" | "boss" | "coworkerA" | "coworkerB";
type OfficeExpr = "deadpan" | "smug" | "tired" | "panic" | "happy";

class OfficeStickman {
  mesh: THREE.Mesh;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private tex: THREE.CanvasTexture;
  private role: OfficeRole;

  constructor(parent: THREE.Object3D, role: OfficeRole, h = 1.62) {
    this.role = role;
    this.canvas = document.createElement("canvas");
    this.canvas.width = 440;
    this.canvas.height = 660;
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
    const geo = new THREE.PlaneGeometry(h * (440 / 660), h);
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

  draw(f: number, amp: number, expr: OfficeExpr, pose: "idle" | "point" | "slump" | "thumbs" | "panic") {
    const ctx = this.ctx;
    const t = f / 24;
    ctx.clearRect(0, 0, 440, 660);
    ctx.save();

    const hop = amp * 10 + Math.abs(Math.sin(t * 5.2 + (this.role === "boss" ? 1 : 0))) * (pose === "slump" ? 2 : 6);
    const lean = pose === "slump" ? 0.14 : Math.sin(t * 2.6) * 0.035 + (pose === "panic" ? Math.sin(t * 22) * 0.06 : 0);

    ctx.translate(220, 635 - hop);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    // Thin pure-black comedy stick legs (NO oval shoes — pure Que Văn Phòng DNA!)
    ctx.strokeStyle = "#0b0f17";
    ctx.lineWidth = 14;
    ctx.beginPath();
    ctx.moveTo(-22, -180);
    ctx.quadraticCurveTo(-36, -90, -40, -6);
    ctx.lineTo(-56, -6);
    ctx.moveTo(22, -180);
    ctx.quadraticCurveTo(36, -90, 40, -6);
    ctx.lineTo(56, -6);
    ctx.stroke();

    ctx.translate(0, -182);
    ctx.rotate(lean);

    // Back noodle arm
    ctx.lineWidth = 13;
    ctx.beginPath();
    if (pose === "panic") {
      ctx.moveTo(-54, -124);
      ctx.quadraticCurveTo(-116, -152, -124, -228 + Math.sin(t * 20) * 20);
    } else if (pose === "slump") {
      ctx.moveTo(-54, -120);
      ctx.quadraticCurveTo(-84, -68, -68, -20);
    } else {
      ctx.moveTo(-54, -120);
      ctx.quadraticCurveTo(-104, -76, -96, -24 + Math.sin(t * 4) * 10);
    }
    ctx.stroke();

    // Office Shirt / Suit Pill Torso + Lanyard ID Badge!
    const shirt =
      this.role === "boss" ? "#1e293b"
      : this.role === "emp" ? "#3b82f6"
      : this.role === "coworkerA" ? "#10b981"
      : "#f59e0b";
    ctx.fillStyle = shirt;
    ctx.strokeStyle = "#0b0f17";
    ctx.lineWidth = 11;
    ctx.beginPath();
    ctx.roundRect(-60, -176, 120, 182, 54);
    ctx.fill();
    ctx.stroke();

    if (this.role === "boss") {
      // Suit lapel + crimson tie
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.moveTo(-22, -174); ctx.lineTo(0, -118); ctx.lineTo(22, -174); ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#dc2626";
      ctx.beginPath();
      ctx.moveTo(-7, -148); ctx.lineTo(7, -148); ctx.lineTo(10, -70); ctx.lineTo(0, -56); ctx.lineTo(-10, -70); ctx.closePath();
      ctx.fill();
    } else {
      // Signature Office Lanyard + Employee ID Card!
      ctx.strokeStyle = "#0f172a";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(-22, -172); ctx.lineTo(0, -108); ctx.lineTo(22, -172);
      ctx.stroke();
      ctx.fillStyle = "#f8fafc";
      ctx.strokeStyle = "#0b0f17";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.roundRect(-18, -110, 36, 48, 5);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#ef4444";
      ctx.fillRect(-12, -102, 24, 10);
    }

    // Front noodle arm
    ctx.strokeStyle = "#0b0f17";
    ctx.lineWidth = 13;
    let hx = 122;
    let hy = -132;
    ctx.beginPath();
    if (pose === "point") {
      hx = 136; hy = -182 + Math.sin(t * 7) * 14;
      ctx.moveTo(54, -124); ctx.quadraticCurveTo(108, -138, hx, hy);
    } else if (pose === "panic") {
      hx = 124; hy = -228 - Math.sin(t * 20) * 20;
      ctx.moveTo(54, -124); ctx.quadraticCurveTo(116, -152, hx, hy);
    } else if (pose === "thumbs") {
      hx = 126; hy = -168 - Math.sin(t * 8) * 10;
      ctx.moveTo(54, -124); ctx.quadraticCurveTo(104, -116, hx, hy);
    } else if (pose === "slump") {
      hx = 68; hy = -20;
      ctx.moveTo(54, -120); ctx.quadraticCurveTo(84, -68, hx, hy);
    } else {
      hx = 104; hy = -68 - amp * 26;
      ctx.moveTo(54, -120); ctx.quadraticCurveTo(96, -90, hx, hy);
    }
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.strokeStyle = "#0b0f17";
    ctx.lineWidth = 8;
    ctx.beginPath(); ctx.arc(hx, hy, 12, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

    // Pure Chalk-White Hand-Drawn Stickman Head (thick 11px ink outline, ZERO paper margin!)
    ctx.save();
    ctx.translate(0, -264);
    ctx.rotate(Math.sin(t * 2.6 - 0.3) * 0.06 + (pose === "slump" ? 0.16 : 0));

    ctx.fillStyle = "#fcfcfd";
    ctx.strokeStyle = "#0b0f17";
    ctx.lineWidth = 11;
    ctx.beginPath();
    ctx.ellipse(0, 0, 92, 84, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    // Boss hair tufts / Coworker glasses
    if (this.role === "boss") {
      ctx.fillStyle = "#1e293b";
      ctx.beginPath();
      ctx.arc(-52, -72, 24, Math.PI, 0);
      ctx.arc(0, -82, 28, Math.PI, 0);
      ctx.arc(52, -72, 24, Math.PI, 0);
      ctx.fill();
      ctx.stroke();
    }

    // Comedy Office Expressions
    ctx.fillStyle = "#0b0f17";
    ctx.strokeStyle = "#0b0f17";
    if (expr === "deadpan" || expr === "tired") {
      // Heavy flat half-lidded office-drone eyes + eye bags!
      ctx.beginPath(); ctx.arc(-30, -8, 9, 0, Math.PI * 2); ctx.arc(30, -8, 9, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#fcfcfd";
      ctx.fillRect(-46, -24, 32, 16);
      ctx.fillRect(14, -24, 32, 16);
      ctx.lineWidth = 7;
      ctx.beginPath();
      ctx.moveTo(-48, -10); ctx.lineTo(-12, -10);
      ctx.moveTo(12, -10); ctx.lineTo(48, -10);
      ctx.stroke();
      if (expr === "tired") {
        ctx.strokeStyle = "#64748b";
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.arc(-30, 6, 13, 0.2, Math.PI - 0.2);
        ctx.arc(30, 6, 13, 0.2, Math.PI - 0.2);
        ctx.stroke();
      }
      // Flat annoyed line or tiny talking mouth
      ctx.strokeStyle = "#0b0f17";
      ctx.lineWidth = 7;
      if (amp > 0.22) {
        ctx.fillStyle = "#0b0f17";
        ctx.beginPath(); ctx.ellipse(0, 34, 18, 6 + amp * 16, 0, 0, Math.PI * 2); ctx.fill();
      } else {
        ctx.beginPath(); ctx.moveTo(-24, 34); ctx.lineTo(24, 34); ctx.stroke();
      }
    } else if (expr === "smug") {
      // Boss talking smugly with wide toothy grin
      ctx.beginPath(); ctx.arc(-28, -10, 9, 0, Math.PI * 2); ctx.arc(32, -10, 9, 0, Math.PI * 2); ctx.fill();
      ctx.lineWidth = 7;
      ctx.beginPath(); ctx.moveTo(-46, -26); ctx.lineTo(-12, -20); ctx.moveTo(14, -20); ctx.lineTo(48, -26); ctx.stroke();
      const mh = 16 + amp * 28;
      ctx.fillStyle = "#0b0f17";
      ctx.beginPath();
      ctx.roundRect(-36, 18, 72, mh, 12);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(-30, 20, 60, 9);
    } else if (expr === "panic") {
      ctx.fillStyle = "#ffffff";
      ctx.lineWidth = 8;
      ctx.beginPath(); ctx.arc(-30, -10, 20, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.arc(30, -10, 20, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#0b0f17";
      ctx.beginPath(); ctx.arc(-30, -10, 5, 0, Math.PI * 2); ctx.arc(30, -10, 5, 0, Math.PI * 2); ctx.fill();
      ctx.beginPath(); ctx.ellipse(0, 38, 28, 24 + amp * 12, 0, 0, Math.PI * 2); ctx.fill();
      // Blue sweat drop
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath(); ctx.arc(68, -24 + ((f * 2) % 24), 10, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    } else {
      // Happy relief grin
      ctx.lineWidth = 8;
      ctx.beginPath();
      ctx.moveTo(-44, -8); ctx.quadraticCurveTo(-28, -26, -12, -8);
      ctx.moveTo(12, -8); ctx.quadraticCurveTo(28, -26, 44, -8);
      ctx.stroke();
      ctx.fillStyle = "#0b0f17";
      ctx.beginPath(); ctx.arc(0, 22, 30, 0, Math.PI); ctx.closePath(); ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(-24, 22, 48, 8);
    }

    if (this.role === "coworkerA") {
      ctx.strokeStyle = "#0b0f17";
      ctx.lineWidth = 5;
      ctx.beginPath(); ctx.rect(-46, -24, 34, 24); ctx.rect(12, -24, 34, 24); ctx.moveTo(-12, -12); ctx.lineTo(12, -12); ctx.stroke();
    }

    ctx.restore();
    ctx.restore();
    this.tex.needsUpdate = true;
  }
}

class OfficeWorld {
  root = new THREE.Group();
  clockMinHand: THREE.Mesh;
  clockHourHand: THREE.Mesh;
  chatBubble3D: THREE.Mesh;
  zones: THREE.Group[] = [];

  constructor() {
    // Clean modern indoor office lighting (cool bright daylight LEDs + soft sun from window!)
    const hemi = new THREE.HemisphereLight(0xf1f7ff, 0x94a3b8, 1.35);
    const key = new THREE.DirectionalLight(0xfffaf0, 2.2);
    key.position.set(6, 11, 8);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024); // Fast 1024 shadow map!
    key.shadow.camera.left = -9; key.shadow.camera.right = 9;
    key.shadow.camera.top = 9; key.shadow.camera.bottom = -9;
    key.shadow.bias = -0.0006;
    this.root.add(hemi, key);

    const matFloor = new THREE.MeshStandardMaterial({ color: 0xe2dcd2, roughness: 0.85 });
    const matWall = new THREE.MeshStandardMaterial({ color: 0xf4f6fa, roughness: 0.9 });
    const matAccentWall = new THREE.MeshStandardMaterial({ color: 0xdbeafe, roughness: 0.88 });
    const matOak = new THREE.MeshStandardMaterial({ color: 0xc49562, roughness: 0.65 });
    const matDark = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.5, metalness: 0.35 });
    const matGlass = new THREE.MeshStandardMaterial({ color: 0xbae6fd, transparent: true, opacity: 0.35, roughness: 0.15 });

    // Shared Office Room Shell
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(26, 26), matFloor);
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    const backWall = new THREE.Mesh(new THREE.BoxGeometry(20, 8, 0.4), matWall);
    backWall.position.set(0, 4, -4.2);
    backWall.receiveShadow = true;
    const sideWall = new THREE.Mesh(new THREE.BoxGeometry(0.4, 8, 18), matAccentWall);
    sideWall.position.set(-5.2, 4, 0);
    sideWall.receiveShadow = true;
    this.root.add(floor, backWall, sideWall);

    // 3D Wall Clock (animated hands for 9:00 -> 11:30 spin!)
    const clockGroup = new THREE.Group();
    const cRim = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.62, 0.1, 24), matDark);
    cRim.rotation.x = Math.PI / 2;
    const cFace = new THREE.Mesh(new THREE.CylinderGeometry(0.54, 0.54, 0.12, 24), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.6 }));
    cFace.rotation.x = Math.PI / 2;
    this.clockHourHand = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.32, 0.04), matDark);
    this.clockHourHand.geometry.translate(0, 0.14, 0);
    this.clockHourHand.position.z = 0.08;
    this.clockMinHand = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.44, 0.04), new THREE.MeshStandardMaterial({ color: 0xdc2626 }));
    this.clockMinHand.geometry.translate(0, 0.2, 0);
    this.clockMinHand.position.z = 0.1;
    clockGroup.add(cRim, cFace, this.clockHourHand, this.clockMinHand);
    clockGroup.position.set(-1.35, 3.05, -3.9);
    this.root.add(clockGroup);

    // --- ZONE A: Conference Room (Shots 0, 1, 2) ---
    const zConf = new THREE.Group();
    // Glass partition on right
    const glassPane = new THREE.Mesh(new THREE.BoxGeometry(0.08, 4.2, 7.5), matGlass);
    glassPane.position.set(3.2, 2.1, -0.5);
    // Conference Table
    const confTable = new THREE.Mesh(new RoundedBoxGeometry(3.4, 0.14, 1.55, 2, 0.04), matOak);
    confTable.position.set(0.1, 0.82, -0.8);
    confTable.castShadow = true; confTable.receiveShadow = true;
    for (const [lx, lz] of [[-1.3, -1.3], [1.5, -1.3], [-1.3, -0.3], [1.5, -0.3]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.82, 0.1), matDark);
      leg.position.set(lx, 0.41, lz);
      zConf.add(leg);
    }
    // Coffee mugs on table
    for (const mx of [-0.7, 0.2, 0.95]) {
      const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.07, 0.15, 12), new THREE.MeshStandardMaterial({ color: 0xfef08a }));
      mug.position.set(mx, 0.96, -0.75);
      mug.castShadow = true;
      zConf.add(mug);
    }
    // Sleek Conference Whiteboard with the 1-line meeting message!
    const wbMat = new THREE.MeshStandardMaterial({
      map: makeScreenTex("HỌP GẤP · 09:00 SÁNG", "MAI GỬI BẢN CUỐI\nTRƯỚC GIỜ TRƯA!", "#ffffff", "#0f172a", "#0284c7"),
      roughness: 0.4,
    });
    const wb = new THREE.Mesh(new RoundedBoxGeometry(3.1, 1.75, 0.1, 2, 0.03), [matDark, matDark, matDark, matDark, wbMat, matDark]);
    wb.position.set(0.35, 2.28, -3.9);
    wb.castShadow = true;
    zConf.add(glassPane, confTable, wb);
    this.root.add(zConf);
    this.zones.push(zConf);

    // --- ZONE B: Work Desk + Unfinished Laptop Report + Floating Chat Bubble (Shots 3, 4) ---
    const zDesk = new THREE.Group();
    const desk = new THREE.Mesh(new RoundedBoxGeometry(3.2, 0.14, 1.5, 2, 0.04), matOak);
    desk.position.set(0, 0.84, -0.45);
    desk.castShadow = true; desk.receiveShadow = true;
    for (const lx of [-1.4, 1.4]) {
      const l = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.84, 1.3), matDark);
      l.position.set(lx, 0.42, -0.45);
      zDesk.add(l);
    }
    // Monitor flashing "BÁO CÁO ĐANG DỞ · 42%"
    const monStand = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.35, 0.14), matDark);
    monStand.position.set(0.55, 1.05, -0.72);
    const monTex = makeScreenTex("BÁO CÁO QUÝ 4", "ĐANG LÀM DỞ...\n42%", "#0f172a", "#fca5a5", "#dc2626");
    const mon = new THREE.Mesh(new RoundedBoxGeometry(1.45, 0.92, 0.08, 2, 0.03), [matDark, matDark, matDark, matDark, new THREE.MeshStandardMaterial({ map: monTex, emissive: 0x331111, emissiveIntensity: 0.35 }), matDark]);
    mon.position.set(0.55, 1.52, -0.7);
    mon.rotation.y = -0.18;
    mon.castShadow = true;
    // Stack of unfinished papers
    const papers = new THREE.Mesh(new RoundedBoxGeometry(0.55, 0.32, 0.7, 2, 0.02), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.9 }));
    papers.position.set(-0.9, 1.06, -0.4);
    papers.rotation.y = 0.2;
    papers.castShadow = true;
    // Potted office plant
    const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.17, 0.34, 12), new THREE.MeshStandardMaterial({ color: 0xd97706 }));
    pot.position.set(-1.3, 1.08, -0.9);
    const bush = new THREE.Mesh(new THREE.DodecahedronGeometry(0.32, 0), new THREE.MeshStandardMaterial({ color: 0x22c55e, roughness: 0.75 }));
    bush.position.set(-1.3, 1.48, -0.9);
    // Floating 3D Chat Message Card for Shot 4 punchline!
    const chatTex = makeScreenTex("TIN NHẮN · 10 GIÂY", "Mai gửi bản cuối\ntrước 12h nhé! ✓", "#ecfdf5", "#065f46", "#10b981");
    this.chatBubble3D = new THREE.Mesh(
      new RoundedBoxGeometry(2.35, 1.32, 0.12, 2, 0.05),
      [matDark, matDark, matDark, matDark, new THREE.MeshStandardMaterial({ map: chatTex, emissive: 0x10b981, emissiveIntensity: 0.16 }), matDark]
    );
    this.chatBubble3D.position.set(0.45, 2.35, -0.6);
    this.chatBubble3D.castShadow = true;
    zDesk.add(desk, monStand, mon, papers, pot, bush, this.chatBubble3D);
    this.root.add(zDesk);
    this.zones.push(zDesk);
  }

  update(f: number, shot: number) {
    this.zones[0].visible = shot <= 2;
    this.zones[1].visible = shot >= 3;
    this.chatBubble3D.visible = shot === 4;
    if (shot === 4) {
      this.chatBubble3D.position.y = 2.32 + Math.sin(f * 0.18) * 0.07;
      this.chatBubble3D.rotation.y = Math.sin(f * 0.12) * 0.08;
    }
    // Wall clock: 9:00 in shots 0-2, spins rapidly 9:00 -> 11:30 in shot 3!
    if (shot === 3) {
      const u = ease((f - CUTS[3]) / (CUTS[4] - CUTS[3]));
      const hrs = 9 + u * 2.5;
      this.clockHourHand.rotation.z = -(hrs / 12) * Math.PI * 2;
      this.clockMinHand.rotation.z = -(hrs * Math.PI * 2);
    } else {
      this.clockHourHand.rotation.z = -(9 / 12) * Math.PI * 2;
      this.clockMinHand.rotation.z = 0;
    }
  }
}

const fwd = new THREE.Vector3();
const fp = new THREE.Vector3();

const OfficeInner: React.FC = () => {
  const f = useCurrentFrame();
  const { camera, scene } = useThree();
  const world = useMemo(() => new OfficeWorld(), []);
  const cast = useMemo(
    () => ({
      emp: new OfficeStickman(world.root, "emp", 1.56),
      boss: new OfficeStickman(world.root, "boss", 1.62),
      cwA: new OfficeStickman(world.root, "coworkerA", 1.48),
      cwB: new OfficeStickman(world.root, "coworkerB", 1.5),
    }),
    [world]
  );

  const fx = useMemo(
    () => ({
      lens: new LensBlur({ maxCoC: 18, nearScale: 1.2 }),
      bloom: new BloomEffect({ blendFunction: BlendFunction.ADD, intensity: 0.45, luminanceThreshold: 1.05, mipmapBlur: true, levels: 4 }),
      tone: new ToneMappingEffect({ mode: ToneMappingMode.NEUTRAL }),
      vig: new VignetteEffect({ offset: 0.36, darkness: 0.34 }),
    }),
    []
  );

  // FAST OPTIMIZED POST CHAIN: multisampling=0 + N8AO halfRes + aoSamples=8 (~2x faster render!)
  const post = useMemo(
    () => (
      <EffectComposer multisampling={0} autoClear={false}>
        <>
          <N8AO aoRadius={0.75} distanceFalloff={0.6} intensity={1.7} aoSamples={8} denoiseSamples={4} denoiseRadius={5} halfRes={true} />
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

  scene.background = new THREE.Color(0xe6eef8);
  world.update(f, shot);

  const cam = camera as THREE.PerspectiveCamera;
  let cPos = V(0, 2.2, 5.2);
  let cLook = V(0, 1.35, -1.2);
  let focusPt = V(0, 1.1, 0.5);

  cast.boss.mesh.visible = shot <= 2;
  cast.cwA.mesh.visible = shot === 2;
  cast.cwB.mesh.visible = shot === 2;

  if (shot === 0) {
    cPos = lerpV(V(-0.3, 2.25, 5.5), V(0.1, 2.15, 4.7), u);
    cLook = V(0.05, 1.35, -1.5);
    focusPt = V(-0.5, 1.0, 0.5);
    cast.emp.place(-0.68, 0, 0.7, cam, 0.94);
    cast.boss.place(0.75, 0, -0.05, cam, 0.96);
    cast.emp.draw(f, amp * 0.25, "deadpan", "idle");
    cast.boss.draw(f, amp, "smug", "point");
  } else if (shot === 1) {
    cPos = lerpV(V(0.35, 2.15, 4.4), V(0.15, 2.05, 3.65), u);
    cLook = V(0.25, 1.65, -3.5);
    focusPt = V(0.3, 1.8, -2.5);
    cast.emp.place(-1.05, 0, 0.4, cam, 0.9);
    cast.boss.place(-0.25, 0, -1.9, cam, 0.94);
    cast.emp.draw(f, 0.1, "deadpan", "idle");
    cast.boss.draw(f, amp, "smug", "point");
  } else if (shot === 2) {
    // 3 exhausted coworkers staring blankly across conference table!
    cPos = lerpV(V(-0.4, 2.35, 5.2), V(0.35, 2.2, 4.55), u);
    cLook = V(0, 1.15, -0.4);
    focusPt = V(0, 1.05, 0.4);
    cast.emp.place(-0.92, 0, 0.55, cam, 0.9);
    cast.cwA.place(0.02, 0, 0.72, cam, 0.92);
    cast.cwB.place(0.92, 0, 0.55, cam, 0.9);
    cast.boss.place(0.3, 0, -2.1, cam, 0.85);
    cast.emp.draw(f, amp * 0.2, "tired", "slump");
    cast.cwA.draw(f, 0.05, "deadpan", "slump");
    cast.cwB.draw(f, 0.05, "tired", "idle");
    cast.boss.draw(f, amp, "smug", "point");
  } else if (shot === 3) {
    // Desk panic + spinning wall clock
    cPos = lerpV(V(0.15, 2.25, 4.85), V(-0.15, 2.15, 4.1), u);
    cLook = V(0.05, 1.45, -1.2);
    focusPt = V(-0.45, 1.05, 0.55);
    cast.emp.place(-0.55, 0, 0.65, cam, 0.96);
    cast.emp.draw(f, amp, "panic", "panic");
  } else {
    // Happy punchline with floating 3D chat card!
    cPos = lerpV(V(-0.2, 2.15, 4.8), V(0.05, 2.05, 4.05), u);
    cLook = V(0.1, 1.5, -0.6);
    focusPt = V(-0.45, 1.1, 0.55);
    cast.emp.place(-0.62, 0, 0.65, cam, 0.98);
    cast.emp.draw(f, amp, "happy", "thumbs");
  }

  cam.position.copy(cPos);
  cam.lookAt(fp.copy(cLook));
  cam.fov = 52;
  cam.updateProjectionMatrix();

  cam.getWorldDirection(fwd);
  fx.lens.focus = Math.max(0.5, focusPt.clone().sub(cam.position).dot(fwd));
  fx.lens.cInf = 12;

  return (
    <>
      <primitive object={world.root} dispose={null} />
      {post}
    </>
  );
};

export const QueVanPhongShort: React.FC = () => {
  const f = useCurrentFrame();
  const t = f / QVP_FPS;
  const cue = TIMELINE.cues.find((c) => t >= c.s && t < c.e);
  const pop = cue ? Math.min(1, (t - cue.s) / 0.1) : 0;

  return (
    <AbsoluteFill style={{ background: "#e6eef8" }}>
      <ThreeCanvas
        width={1080}
        height={1920}
        shadows="soft"
        gl={{ antialias: false, stencil: false, powerPreference: "high-performance", toneMappingExposure: 1.0 }}
        camera={{ fov: 52, near: 0.1, far: 120 }}
      >
        <OfficeInner />
      </ThreeCanvas>

      {/* ZERO top banners — pure Chuyện Lạ 60s / Que Văn Phòng thick-outlined lowercase 2-word captions */}
      {cue && (
        <AbsoluteFill style={{ pointerEvents: "none", justifyContent: "flex-end", alignItems: "center", paddingBottom: 290 }}>
          <div
            style={{
              fontFamily: '"Noto Sans Display", "Noto Sans", sans-serif',
              fontWeight: 900,
              fontSize: 78,
              lineHeight: 1.1,
              color: "#ffffff",
              textAlign: "center",
              padding: "0 48px",
              WebkitTextStroke: "17px #090d14",
              paintOrder: "stroke fill",
              filter: "drop-shadow(0 8px 14px rgba(0,0,0,0.62))",
              transform: `scale(${(0.86 + 0.14 * ease(pop)).toFixed(3)})`,
            }}
          >
            {cue.text}
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
