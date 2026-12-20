// 100% original "Địa Kinh Tế" house-style paper-cutout diorama characters (zero default repo faces).
// Crisp matte editorial illustration with warm ivory die-cut paper margin, thin cut edge,
// voice-amplitude lip-sync, eye blinks, head-tilt lag, and real 3D castShadow.
import * as THREE from "three";

export type RoleKind = "narrator" | "miner" | "tycoon";
export type MoodKind = "explain" | "proud" | "shock" | "sad" | "reflect";

export interface ActorPose {
  f: number;
  amp: number;
  mood: MoodKind;
  gesture?: "point" | "open" | "hands_up" | "shake" | "cheer" | "work";
  facing?: 1 | -1;
}

export class PaperActor {
  mesh: THREE.Mesh;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private tex: THREE.CanvasTexture;
  private role: RoleKind;

  constructor(parent: THREE.Object3D, role: RoleKind, heightM = 1.62) {
    this.role = role;
    this.canvas = document.createElement("canvas");
    this.canvas.width = 512;
    this.canvas.height = 768;
    this.ctx = this.canvas.getContext("2d")!;
    this.tex = new THREE.CanvasTexture(this.canvas);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.tex.anisotropy = 4;

    const mat = new THREE.MeshStandardMaterial({
      map: this.tex,
      transparent: true,
      alphaTest: 0.42,
      roughness: 0.86,
      metalness: 0.0,
      side: THREE.DoubleSide,
    });
    const w = heightM * (512 / 768);
    const geo = new THREE.PlaneGeometry(w, heightM);
    geo.translate(0, heightM / 2, 0);
    this.mesh = new THREE.Mesh(geo, mat);
    this.mesh.castShadow = true;
    this.mesh.receiveShadow = false; // prevents WebGL shadow-acne on cutout cards
    parent.add(this.mesh);
  }

  place(x: number, y: number, z: number, cam: THREE.Camera, scale = 1) {
    this.mesh.position.set(x, y, z);
    this.mesh.scale.setScalar(scale);
    // Cylindrical billboard facing camera horizontally so it stays upright in the 3D maquette
    const dx = cam.position.x - x;
    const dz = cam.position.z - z;
    this.mesh.rotation.set(0, Math.atan2(dx, dz), 0);
  }

  draw(p: ActorPose) {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, 512, 768);

    // Render character onto an inner buffer first, then stroke a clean warm-ivory die-cut paper border around it!
    const tmp = document.createElement("canvas");
    tmp.width = 512;
    tmp.height = 768;
    const g = tmp.getContext("2d")!;
    this.paintCharacter(g, p);

    // 1. Warm grey cut-edge drop (2px offset) + crisp ivory paper cutout margin (9px)
    ctx.save();
    const offsets = 14;
    const r = 10;
    // Outer warm-grey cut bevel
    ctx.filter = "brightness(0) invert(0.84)";
    for (let i = 0; i < offsets; i++) {
      const a = (i / offsets) * Math.PI * 2;
      ctx.drawImage(tmp, Math.cos(a) * (r + 2.5) + 2, Math.sin(a) * (r + 2.5) + 3);
    }
    // Warm-ivory paper border
    ctx.filter = "brightness(0) invert(0.98) sepia(0.08)";
    for (let i = 0; i < offsets; i++) {
      const a = (i / offsets) * Math.PI * 2;
      ctx.drawImage(tmp, Math.cos(a) * r, Math.sin(a) * r);
    }
    ctx.filter = "none";
    ctx.drawImage(tmp, 0, 0);
    ctx.restore();

    this.tex.needsUpdate = true;
  }

  private paintCharacter(ctx: CanvasRenderingContext2D, p: ActorPose) {
    const t = p.f / 30;
    const amp = p.amp;
    const facing = p.facing ?? 1;
    const ink = "#1e1a18";
    const ol = 7;

    ctx.save();
    const idleBob = Math.sin(t * 3.2 + (this.role === "miner" ? 1.4 : 0)) * 5;
    const talkBounce = amp * 10;
    const shakeX = p.gesture === "shake" ? Math.sin(t * 14) * 7 : 0;
    const sway = Math.sin(t * 2.1) * 0.032 + (p.mood === "sad" ? 0.05 : 0);

    ctx.translate(256 + shakeX, 728 - Math.abs(idleBob) - talkBounce);
    ctx.scale(facing, 1);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    // --- LEGS & BOOTS ---
    const pants = this.role === "tycoon" ? "#e7e2d5" : this.role === "miner" ? "#2e4057" : "#3a3632";
    const shoe = this.role === "tycoon" ? "#452c1e" : "#26211e";
    ctx.strokeStyle = ink;
    ctx.lineWidth = ol;
    for (const lx of [-28, 28]) {
      ctx.fillStyle = pants;
      ctx.beginPath();
      ctx.roundRect(lx - 15, -182, 30, 158, 12);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = shoe;
      ctx.beginPath();
      ctx.roundRect(lx - 20, -34, 48, 28, 11);
      ctx.fill();
      ctx.stroke();
    }

    // Pivot upper body from waist
    ctx.translate(0, -185);
    ctx.rotate(sway);

    // Outfit palette
    const coat =
      this.role === "narrator" ? "#4b5d44" // warm olive safari/field jacket (unique Địa Kinh Tế DNA!)
      : this.role === "miner" ? "#2c6e7f"  // teal work shirt
      : "#f3efe4";                          // cream linen tycoon suit
    const shirt = this.role === "miner" ? "#f4e8c1" : "#faf7f0";
    const tie = this.role === "narrator" ? "#c25934" : this.role === "tycoon" ? "#d49b1a" : null;
    const skin = "#f3d4b8";

    // Articulated arm helper
    const drawArm = (sx: number, sy: number, a1: number, a2: number) => {
      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(a1);
      ctx.fillStyle = coat;
      ctx.strokeStyle = ink;
      ctx.lineWidth = ol;
      ctx.beginPath();
      ctx.roundRect(-15, -8, 30, 88, 14);
      ctx.fill();
      ctx.stroke();

      ctx.translate(0, 74);
      ctx.rotate(a2);
      ctx.fillStyle = this.role === "miner" ? skin : coat;
      ctx.beginPath();
      ctx.roundRect(-13, -6, 26, 78, 12);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = skin;
      ctx.beginPath();
      ctx.arc(0, 76, 19, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    };

    const gWave = Math.sin(t * 5.2) * 0.16 + amp * 0.22;
    const gMode = p.gesture ?? "point";
    if (gMode === "hands_up") {
      drawArm(-66, -162, 2.35 + Math.sin(t * 16) * 0.12, 0.42);
      drawArm(66, -162, -2.35 - Math.sin(t * 16) * 0.12, -0.42);
    } else if (gMode === "cheer") {
      drawArm(-66, -162, 2.55 + Math.sin(t * 8) * 0.16, 0.2);
      drawArm(66, -162, -2.55 - Math.sin(t * 8) * 0.16, -0.2);
    } else if (gMode === "work") {
      const sw = Math.sin(t * 7.5) * 0.38;
      drawArm(-66, -162, 0.55, -0.75);
      drawArm(66, -162, -1.65 + sw, -0.65);
    } else if (gMode === "open") {
      drawArm(-66, -162, 0.72 + gWave * 0.5, -0.55);
      drawArm(66, -162, -0.78 - gWave * 0.5, 0.55);
    } else {
      // Editorial pointing / explaining
      drawArm(-66, -162, 0.28, -0.32);
      drawArm(66, -162, -1.95 + gWave, -0.48);
    }

    // --- TORSO ---
    ctx.fillStyle = coat;
    ctx.strokeStyle = ink;
    ctx.lineWidth = ol;
    ctx.beginPath();
    ctx.roundRect(-68, -196, 136, 204, 46);
    ctx.fill();
    ctx.stroke();

    // Subtle matte shading on left edge of coat
    ctx.fillStyle = "rgba(0,0,0,0.09)";
    ctx.beginPath();
    ctx.roundRect(-64, -190, 34, 192, 24);
    ctx.fill();

    // Collar + Tie + Pocket Details
    ctx.fillStyle = shirt;
    ctx.beginPath();
    ctx.moveTo(-28, -194);
    ctx.lineTo(0, -134);
    ctx.lineTo(28, -194);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    if (tie) {
      ctx.fillStyle = tie;
      ctx.beginPath();
      ctx.moveTo(-9, -158);
      ctx.lineTo(9, -158);
      ctx.lineTo(14, -76);
      ctx.lineTo(0, -58);
      ctx.lineTo(-14, -76);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
    if (this.role === "narrator") {
      // Signature brass compass lapel pin (Địa Kinh Tế emblem!)
      ctx.fillStyle = "#f2c14e";
      ctx.beginPath();
      ctx.arc(34, -124, 14, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#c25934";
      ctx.beginPath();
      ctx.arc(34, -124, 5, 0, Math.PI * 2);
      ctx.fill();
    } else if (this.role === "miner") {
      // Tool belt
      ctx.fillStyle = "#5c3d28";
      ctx.beginPath();
      ctx.roundRect(-68, -32, 136, 26, 8);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#eab308";
      ctx.fillRect(-14, -29, 28, 20);
    }

    // --- HEAD (Distinctive warm editorial proportions — slightly oval, neat hair, expressive eyes) ---
    ctx.save();
    const headTilt =
      Math.sin(t * 2.4 - 0.35) * 0.055 +
      (p.mood === "sad" ? 0.08 : 0) +
      (p.gesture === "shake" ? Math.sin(t * 14) * 0.1 : 0);
    ctx.translate(0, -326);
    ctx.rotate(headTilt);

    // Ears (warm editorial detail)
    ctx.fillStyle = skin;
    ctx.strokeStyle = ink;
    ctx.lineWidth = ol;
    ctx.beginPath();
    ctx.arc(-118, 10, 20, 0, Math.PI * 2);
    ctx.arc(118, 10, 20, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    // Head base
    ctx.beginPath();
    ctx.ellipse(0, 0, 122, 118, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    // Hair / Hat per role
    if (this.role === "narrator") {
      // Neat dark-espresso modern side-part editorial hair
      ctx.fillStyle = "#261f1c";
      ctx.beginPath();
      ctx.moveTo(-120, -14);
      ctx.quadraticCurveTo(-124, -128, -22, -134);
      ctx.quadraticCurveTo(64, -146, 116, -86);
      ctx.quadraticCurveTo(132, -46, 120, -10);
      ctx.quadraticCurveTo(72, -62, 12, -56);
      ctx.quadraticCurveTo(-62, -50, -120, -14);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      // Subtle hair sheen line
      ctx.strokeStyle = "#4d4039";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(-48, -102);
      ctx.quadraticCurveTo(10, -114, 62, -88);
      ctx.stroke();
    } else if (this.role === "miner") {
      // Sunlit yellow miner hard hat with headlamp
      ctx.fillStyle = "#f2b705";
      ctx.beginPath();
      ctx.arc(0, -36, 122, Math.PI * 1.03, Math.PI * 1.97);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#d99b04";
      ctx.beginPath();
      ctx.roundRect(-136, -46, 272, 26, 12);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#fff7cc";
      ctx.beginPath();
      ctx.roundRect(-24, -104, 48, 34, 10);
      ctx.fill();
      ctx.stroke();
    } else {
      // Tycoon sleek white-rimmed Panama fedora hat
      ctx.fillStyle = "#e8dec8";
      ctx.beginPath();
      ctx.roundRect(-84, -146, 168, 86, 28);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#8c2f2f";
      ctx.fillRect(-82, -84, 164, 18);
      ctx.fillStyle = "#e8dec8";
      ctx.beginPath();
      ctx.ellipse(0, -64, 144, 24, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    // --- EYES, BROWS & GLASSES ---
    const blinking = p.f % 92 > 87;
    const glanceX = Math.sin(t * 1.3) * 4;
    ctx.strokeStyle = ink;
    ctx.fillStyle = ink;

    if (this.role === "tycoon") {
      // Stylish dark shades + bold mustache
      ctx.fillStyle = "#18181b";
      ctx.lineWidth = 6;
      ctx.beginPath();
      ctx.roundRect(-84, -22, 72, 42, 12);
      ctx.roundRect(12, -22, 72, 42, 12);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-12, -4);
      ctx.lineTo(12, -4);
      ctx.stroke();
      ctx.fillStyle = "#3a2e28";
      ctx.beginPath();
      ctx.roundRect(-44, 30, 88, 22, 10);
      ctx.fill();
      ctx.stroke();
    } else {
      for (const side of [-1, 1]) {
        const ex = side * 42;
        if (blinking) {
          ctx.lineWidth = 7;
          ctx.beginPath();
          ctx.moveTo(ex - 18, 4);
          ctx.lineTo(ex + 18, 4);
          ctx.stroke();
        } else if (p.mood === "shock") {
          ctx.fillStyle = "#ffffff";
          ctx.lineWidth = 6;
          ctx.beginPath();
          ctx.arc(ex, 2, 22, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = ink;
          ctx.beginPath();
          ctx.arc(ex + glanceX * 0.4, 2, 7, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillStyle = "#ffffff";
          ctx.lineWidth = 5;
          ctx.beginPath();
          ctx.ellipse(ex, 2, 18, 20, 0, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = ink;
          ctx.beginPath();
          ctx.arc(ex + glanceX, 3, 9.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = "#ffffff";
          ctx.beginPath();
          ctx.arc(ex + glanceX + 3, -2, 3.5, 0, Math.PI * 2);
          ctx.fill();
        }

        // Expressive eyebrows
        ctx.strokeStyle = ink;
        ctx.lineWidth = 7;
        ctx.beginPath();
        if (p.mood === "shock") {
          ctx.moveTo(ex - 20, -28);
          ctx.quadraticCurveTo(ex, -42, ex + 20, -28);
        } else if (p.mood === "sad" || p.mood === "reflect") {
          ctx.moveTo(ex - 18, -22 + side * 6);
          ctx.lineTo(ex + 18, -28 - side * 6);
        } else {
          ctx.moveTo(ex - 18, -26);
          ctx.quadraticCurveTo(ex, -34, ex + 18, -24);
        }
        ctx.stroke();
      }

      if (this.role === "narrator") {
        // Sleek gold-rim round editorial glasses
        ctx.strokeStyle = "#c99a2e";
        ctx.lineWidth = 6;
        ctx.beginPath();
        ctx.arc(-42, 4, 30, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(42, 4, 30, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(-12, 4);
        ctx.lineTo(12, 4);
        ctx.stroke();
      }
    }

    // --- VOICE-SYNCED MOUTH ---
    const open = amp * 26;
    ctx.strokeStyle = ink;
    ctx.lineWidth = 6;
    if (p.mood === "shock") {
      ctx.fillStyle = "#6b1d20";
      ctx.beginPath();
      ctx.ellipse(0, 62, 22, 16 + open * 0.6, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    } else if (p.mood === "sad" || p.mood === "reflect") {
      if (open > 7) {
        ctx.fillStyle = "#6b1d20";
        ctx.beginPath();
        ctx.ellipse(0, 62, 20, open * 0.55, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      } else {
        ctx.beginPath();
        ctx.moveTo(-22, 66);
        ctx.quadraticCurveTo(0, 56, 22, 66);
        ctx.stroke();
      }
    } else {
      // Confident speaking smile
      if (open > 6) {
        ctx.fillStyle = "#7a2328";
        ctx.beginPath();
        ctx.ellipse(0, 58, 24, 6 + open * 0.65, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(-14, 52 - open * 0.15, 28, 7);
      } else {
        ctx.beginPath();
        ctx.moveTo(-24, 54);
        ctx.quadraticCurveTo(0, 72, 24, 54);
        ctx.stroke();
      }
    }

    ctx.restore();
    ctx.restore();
  }
}
