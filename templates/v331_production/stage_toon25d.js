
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

const MODERN_ROLES = new Set(["investigator", "guard", "cleaner", "civilian_modern", "silhouette"]);

function drawModernProp(g, prop, hx, hy, isSilhouette) {
  if (!prop || prop === "none") return;
  const stroke = isSilhouette ? "#94A3B8" : "#18181B";
  g.save();
  g.lineWidth = 7;
  g.strokeStyle = stroke;
  if (prop === "tape") {
    g.fillStyle = "#1E293B";
    g.beginPath(); g.roundRect(hx - 34, hy - 22, 68, 44, 8); g.fill(); g.stroke();
    g.fillStyle = "#E2E8F0";
    g.beginPath(); g.arc(hx - 15, hy, 9, 0, TAU); g.arc(hx + 15, hy, 9, 0, TAU); g.fill(); g.stroke();
    g.fillStyle = "#D83D43";
    g.fillRect(hx - 20, hy - 15, 40, 6);
  } else if (prop === "key") {
    g.fillStyle = "#F59E0B";
    g.beginPath(); g.arc(hx, hy - 18, 16, 0, TAU); g.fill(); g.stroke();
    g.fillStyle = "#FEF3C7";
    g.beginPath(); g.arc(hx, hy - 18, 6, 0, TAU); g.fill();
    g.fillStyle = "#F59E0B";
    g.beginPath(); g.roundRect(hx - 6, hy - 4, 12, 42, 4); g.fill(); g.stroke();
    g.fillRect(hx + 6, hy + 18, 14, 7); g.fillRect(hx + 6, hy + 30, 10, 7);
  } else if (prop === "watch") {
    g.fillStyle = "#334155";
    g.beginPath(); g.roundRect(hx - 10, hy - 40, 20, 80, 6); g.fill(); g.stroke();
    g.fillStyle = "#F8FAFC";
    g.beginPath(); g.arc(hx, hy, 22, 0, TAU); g.fill(); g.stroke();
    g.strokeStyle = "#D83D43"; g.lineWidth = 4;
    g.beginPath(); g.moveTo(hx, hy); g.lineTo(hx, hy - 13); g.moveTo(hx, hy); g.lineTo(hx + 11, hy + 5); g.stroke();
  } else if (prop === "umbrella") {
    g.strokeStyle = "#0F172A"; g.lineWidth = 9;
    g.beginPath(); g.moveTo(hx, hy - 44); g.lineTo(hx, hy + 58); g.stroke();
    g.beginPath(); g.arc(hx + 10, hy + 58, 10, 0, Math.PI); g.stroke();
    g.fillStyle = "#2563EB"; g.strokeStyle = stroke; g.lineWidth = 7;
    g.beginPath(); g.moveTo(hx - 40, hy - 14); g.quadraticCurveTo(hx, hy - 56, hx + 40, hy - 14); g.closePath(); g.fill(); g.stroke();
  } else if (prop === "wallet") {
    g.fillStyle = "#78350F";
    g.beginPath(); g.roundRect(hx - 30, hy - 22, 60, 44, 10); g.fill(); g.stroke();
    g.fillStyle = "#D97706";
    g.beginPath(); g.roundRect(hx + 2, hy - 8, 28, 16, 5); g.fill(); g.stroke();
  } else if (prop === "ring") {
    g.strokeStyle = "#FACC15"; g.lineWidth = 10;
    g.beginPath(); g.arc(hx, hy, 20, 0, TAU); g.stroke();
    g.strokeStyle = stroke; g.lineWidth = 3;
    g.beginPath(); g.arc(hx, hy, 25, 0, TAU); g.stroke();
  } else if (prop === "badge") {
    g.fillStyle = "#F8FAFC";
    g.beginPath(); g.roundRect(hx - 24, hy - 30, 48, 60, 8); g.fill(); g.stroke();
    g.fillStyle = "#D83D43";
    g.fillRect(hx - 16, hy - 18, 32, 10);
    g.fillStyle = "#334155";
    g.fillRect(hx - 16, hy - 2, 32, 6);
    g.fillRect(hx - 16, hy + 10, 22, 6);
  } else if (prop === "flashlight") {
    g.fillStyle = "#FDE047"; g.globalAlpha = 0.28;
    g.beginPath(); g.moveTo(hx - 18, hy - 18); g.lineTo(hx - 62, hy - 58); g.lineTo(hx - 40, hy - 74); g.closePath(); g.fill();
    g.globalAlpha = 1;
    g.fillStyle = "#334155";
    g.beginPath(); g.roundRect(hx - 26, hy - 12, 52, 22, 6); g.fill(); g.stroke();
    g.fillStyle = "#FACC15";
    g.beginPath(); g.roundRect(hx - 30, hy - 15, 14, 28, 4); g.fill(); g.stroke();
  } else if (prop === "mop") {
    g.strokeStyle = "#92400E"; g.lineWidth = 8;
    g.beginPath(); g.moveTo(hx + 6, hy - 58); g.lineTo(hx - 8, hy + 64); g.stroke();
    g.fillStyle = "#E2E8F0"; g.strokeStyle = stroke; g.lineWidth = 6;
    g.beginPath(); g.roundRect(hx - 28, hy + 56, 42, 22, 8); g.fill(); g.stroke();
  }
  g.restore();
}

function makeChibiModern(opts) {
  const {
    role = "investigator",
    mood = "calm",
    hair,
    prop = "none",
    bubble = "",
    coatHex,
    shirtHex,
    accentHex,
  } = opts;
  const isSilhouette = role === "silhouette";
  const defaultHair = role === "guard" ? "cap" : role === "cleaner" ? "bob" : role === "civilian_modern" ? "short" : role === "silhouette" ? "none" : "short";
  const hairStyle = hair || defaultHair;

  const palette = {
    investigator: { coat: coatHex || "#334155", shirt: shirtHex || "#F8FAFC", accent: accentHex || "#D83D43", pants: "#1E293B", skin: "#FDE2C8" },
    guard: { coat: coatHex || "#1E3A8A", shirt: shirtHex || "#93C5FD", accent: accentHex || "#FACC15", pants: "#0F172A", skin: "#FDE2C8" },
    cleaner: { coat: coatHex || "#0F766E", shirt: shirtHex || "#E2E8F0", accent: accentHex || "#38BDF8", pants: "#1E293B", skin: "#FDE2C8" },
    civilian_modern: { coat: coatHex || "#475569", shirt: shirtHex || "#CBD5E1", accent: accentHex || "#F59E0B", pants: "#1E293B", skin: "#FDE2C8" },
    silhouette: { coat: coatHex || "#18181B", shirt: shirtHex || "#27272A", accent: accentHex || "#94A3B8", pants: "#09090B", skin: "#18181B" },
  }[role] || { coat: coatHex || "#334155", shirt: shirtHex || "#F8FAFC", accent: accentHex || "#D83D43", pants: "#1E293B", skin: "#FDE2C8" };

  const outline = isSilhouette ? "#94A3B8" : "#18181B";
  const cv = document.createElement("canvas");
  cv.width = 512; cv.height = 576;
  const g = cv.getContext("2d");
  g.lineCap = "round"; g.lineJoin = "round";
  const cx = 256, cy = 338;

  // Ground contact shadow
  g.fillStyle = "rgba(0,0,0,0.3)";
  g.beginPath(); g.ellipse(cx, 534, 88, 22, 0, 0, TAU); g.fill();

  // Legs + shoes
  g.strokeStyle = outline; g.lineWidth = isSilhouette ? 8 : 11;
  g.fillStyle = palette.pants;
  g.beginPath(); g.roundRect(cx - 46, cy + 92, 34, 90, 14); g.fill(); g.stroke();
  g.beginPath(); g.roundRect(cx + 12, cy + 92, 34, 90, 14); g.fill(); g.stroke();
  g.fillStyle = isSilhouette ? "#09090B" : "#111827";
  g.beginPath(); g.ellipse(cx - 34, 522, 26, 12, 0, 0, TAU); g.fill(); g.stroke();
  g.beginPath(); g.ellipse(cx + 34, 522, 26, 12, 0, 0, TAU); g.fill(); g.stroke();

  // Modern torso / coat / uniform
  g.fillStyle = palette.coat; g.strokeStyle = outline; g.lineWidth = isSilhouette ? 8 : 12;
  g.beginPath();
  g.roundRect(cx - 66, cy - 28, 132, 136, 36);
  g.fill(); g.stroke();

  if (role === "investigator") {
    // Shirt V-neck + crimson tie + coat lapels
    g.fillStyle = palette.shirt; g.lineWidth = 7;
    g.beginPath(); g.moveTo(cx - 24, cy - 26); g.lineTo(cx + 24, cy - 26); g.lineTo(cx, cy + 44); g.closePath(); g.fill(); g.stroke();
    g.fillStyle = palette.accent;
    g.beginPath(); g.moveTo(cx - 8, cy - 18); g.lineTo(cx + 8, cy - 18); g.lineTo(cx + 11, cy + 32); g.lineTo(cx, cy + 48); g.lineTo(cx - 11, cy + 32); g.closePath(); g.fill(); g.stroke();
  } else if (role === "guard") {
    // Chest security badge + utility belt
    g.fillStyle = palette.accent; g.lineWidth = 6;
    g.beginPath(); g.roundRect(cx + 18, cy + 4, 28, 22, 6); g.fill(); g.stroke();
    g.fillStyle = "#0F172A";
    g.fillRect(cx - 64, cy + 72, 128, 18);
    g.fillStyle = palette.accent;
    g.fillRect(cx - 14, cy + 70, 28, 22);
  } else if (role === "cleaner") {
    // Bib apron straps + front pocket
    g.fillStyle = palette.shirt; g.lineWidth = 7;
    g.beginPath(); g.roundRect(cx - 42, cy - 14, 84, 98, 16); g.fill(); g.stroke();
    g.fillStyle = palette.accent;
    g.beginPath(); g.roundRect(cx - 28, cy + 28, 56, 36, 10); g.fill(); g.stroke();
  } else if (role === "civilian_modern") {
    // Hoodie collar & pocket
    g.strokeStyle = palette.accent; g.lineWidth = 7;
    g.beginPath(); g.moveTo(cx - 14, cy - 12); g.lineTo(cx - 14, cy + 28); g.moveTo(cx + 14, cy - 12); g.lineTo(cx + 14, cy + 28); g.stroke();
    g.strokeStyle = outline; g.lineWidth = 8;
    g.beginPath(); g.roundRect(cx - 44, cy + 46, 88, 42, 14); g.stroke();
  }

  // Arms
  const propRight = prop !== "none";
  const lx = cx - 84, ly = mood === "shock" ? cy - 6 : cy + 32;
  const rx = propRight ? cx + 98 : cx + 84;
  const ry = propRight ? cy + 8 : (mood === "shock" ? cy - 6 : cy + 32);
  g.fillStyle = palette.coat; g.strokeStyle = outline; g.lineWidth = isSilhouette ? 8 : 11;
  g.beginPath(); g.ellipse(lx, ly, 24, 46, 0.25, 0, TAU); g.fill(); g.stroke();
  g.beginPath(); g.ellipse(rx, ry, 24, 46, propRight ? -0.55 : -0.25, 0, TAU); g.fill(); g.stroke();
  g.fillStyle = palette.skin; g.lineWidth = isSilhouette ? 6 : 9;
  g.beginPath(); g.arc(lx - 6, ly + 36, 16, 0, TAU); g.fill(); g.stroke();
  const handX = propRight ? rx + 18 : rx + 6;
  const handY = propRight ? ry + 18 : ry + 36;
  g.beginPath(); g.arc(handX, handY, 16, 0, TAU); g.fill(); g.stroke();

  if (propRight) {
    drawModernProp(g, prop, handX + 10, handY - 12, isSilhouette);
  }

  // Chibi head
  g.fillStyle = palette.skin; g.strokeStyle = outline; g.lineWidth = isSilhouette ? 8 : 12;
  g.beginPath(); g.ellipse(cx, cy - 112, 86, 78, 0, 0, TAU); g.fill(); g.stroke();

  if (!isSilhouette) {
    g.fillStyle = "rgba(244, 114, 114, 0.34)";
    g.beginPath(); g.ellipse(cx - 48, cy - 94, 15, 9, 0, 0, TAU); g.fill();
    g.beginPath(); g.ellipse(cx + 48, cy - 94, 15, 9, 0, 0, TAU); g.fill();
  }

  // Modern hair / cap / hood
  if (hairStyle === "cap") {
    g.fillStyle = "#0F172A"; g.strokeStyle = outline; g.lineWidth = 9;
    g.beginPath(); g.arc(cx, cy - 134, 84, Math.PI, TAU); g.closePath(); g.fill(); g.stroke();
    g.beginPath(); g.roundRect(cx - 24, cy - 146, 122, 22, 10); g.fill(); g.stroke();
    g.fillStyle = "#FACC15";
    g.beginPath(); g.arc(cx, cy - 172, 11, 0, TAU); g.fill();
  } else if (hairStyle === "bob") {
    g.fillStyle = isSilhouette ? "#09090B" : "#1F2937"; g.strokeStyle = outline; g.lineWidth = 9;
    g.beginPath(); g.arc(cx, cy - 128, 88, Math.PI * 0.95, Math.PI * 2.05); g.fill(); g.stroke();
    g.beginPath(); g.arc(cx + 82, cy - 142, 22, 0, TAU); g.fill(); g.stroke();
  } else if (hairStyle === "hood") {
    g.fillStyle = palette.coat; g.strokeStyle = outline; g.lineWidth = 10;
    g.beginPath(); g.arc(cx, cy - 118, 96, Math.PI * 0.92, Math.PI * 2.08); g.stroke();
  } else if (hairStyle === "short" && !isSilhouette) {
    g.fillStyle = "#1F2937"; g.strokeStyle = outline; g.lineWidth = 9;
    g.beginPath();
    g.arc(cx, cy - 128, 85, Math.PI * 1.02, Math.PI * 1.98);
    g.lineTo(cx + 56, cy - 150); g.lineTo(cx + 18, cy - 172); g.lineTo(cx - 22, cy - 146); g.lineTo(cx - 60, cy - 160);
    g.closePath(); g.fill(); g.stroke();
  }

  // Eyes & expressions (high-contrast bright eyes for silhouette!)
  const ink = isSilhouette ? "#F8FAFC" : "#141414";
  g.strokeStyle = ink; g.fillStyle = ink; g.lineWidth = 8;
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
  } else if (mood === "tense") {
    g.beginPath(); g.moveTo(cx - 46, cy - 134); g.lineTo(cx - 18, cy - 124); g.moveTo(cx + 46, cy - 134); g.lineTo(cx + 18, cy - 124); g.stroke();
    g.beginPath(); g.arc(cx - 30, cy - 112, 10, 0, TAU); g.arc(cx + 30, cy - 112, 10, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 20, cy - 78); g.quadraticCurveTo(cx - 6, cy - 86, cx + 6, cy - 76); g.quadraticCurveTo(cx + 16, cy - 70, cx + 24, cy - 78); g.stroke();
    g.fillStyle = "#38BDF8"; g.strokeStyle = "#0284C7"; g.lineWidth = 4;
    g.beginPath(); g.moveTo(cx + 66, cy - 156); g.quadraticCurveTo(cx + 80, cy - 130, cx + 66, cy - 122); g.quadraticCurveTo(cx + 52, cy - 130, cx + 66, cy - 156); g.fill(); g.stroke();
  } else if (mood === "stern") {
    g.beginPath(); g.moveTo(cx - 46, cy - 130); g.lineTo(cx - 16, cy - 120); g.moveTo(cx + 46, cy - 130); g.lineTo(cx + 16, cy - 120); g.stroke();
    g.beginPath(); g.arc(cx - 30, cy - 110, 9, 0, TAU); g.arc(cx + 30, cy - 110, 9, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 18, cy - 76); g.lineTo(cx + 18, cy - 76); g.stroke();
  } else {
    g.beginPath(); g.arc(cx - 30, cy - 114, 9, 0, TAU); g.arc(cx + 30, cy - 114, 9, 0, TAU); g.fill();
    g.beginPath(); g.moveTo(cx - 16, cy - 80); g.quadraticCurveTo(cx, cy - 72, cx + 16, cy - 80); g.stroke();
  }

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

function makeChibiActor(opts) {
  return (opts.style === "modern" || MODERN_ROLES.has(opts.role)) ? makeChibiModern(opts) : makeChibiHistorical(opts);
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
  scene.background = new THREE.Color(cfg.bgHex || "#B9E6F7");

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

  // Foreground 2D Chibi Characters placed in 3D space (z = +0.6..+1.4) so parallax naturally separates them from painted background!
  const actors = (cfg.actors || []).map((a) => {
    const tex = makeChibiActor(a);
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

    // Top-left Mute-Test badge pill (auto-sized width to avoid clipping Vietnamese labels)
    if (cfg.badge) {
      const fade = smoothstep(0, 0.16, p);
      ctx.save();
      ctx.font = "900 25px " + SANS;
      const pillW = clamp(Math.ceil(ctx.measureText(cfg.badge).width) + 72, 360, 944);
      ctx.globalAlpha = fade * 0.94;
      if (cfg.badgeTheme === "dossier") {
        ctx.fillStyle = "rgba(16, 18, 24, 0.92)";
        ctx.strokeStyle = "#D83D43";
        ctx.lineWidth = 4.5;
        ctx.beginPath(); ctx.roundRect(68, 126, pillW, 62, 14); ctx.fill(); ctx.stroke();
        ctx.fillStyle = "#D83D43";
        ctx.fillRect(80, 140, 8, 34);
      } else {
        ctx.fillStyle = "rgba(255, 248, 230, 0.94)";
        ctx.strokeStyle = "#1C1917";
        ctx.lineWidth = 4.5;
        ctx.beginPath(); ctx.roundRect(68, 126, pillW, 62, 16); ctx.fill(); ctx.stroke();
      }
      ctx.restore();
      const badgeColor = cfg.badgeTheme === "dossier" ? "#F8FAFC" : "#991B1B";
      stage.drawText(cfg.badge, 68 + pillW / 2, 157, { size: 25, weight: 900, family: SANS, color: badgeColor, align: "center", baseline: "middle", alpha: fade });
    }
  }

  return { render };
}
