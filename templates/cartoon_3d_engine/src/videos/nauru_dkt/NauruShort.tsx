// Full 24.2s Vietnamese Short: "Địa Kinh Tế — Đảo Nauru" built on cartoon-3d-short core (Three.js + Remotion + N8AO + LensBlur)
// 100% custom characters, 100% custom 6-zone Pacific Nauru PBR diorama world, real ZeroTTS lip-sync + Karaoke subtitles.
import React, { useEffect, useMemo, useState } from "react";
import * as THREE from "three";
import { AbsoluteFill, continueRender, delayRender, useCurrentFrame } from "remotion";
import { ThreeCanvas } from "@remotion/three";
import { useThree } from "@react-three/fiber";
import { EffectComposer, N8AO } from "@react-three/postprocessing";
import {
  BlendFunction,
  BloomEffect,
  BrightnessContrastEffect,
  HueSaturationEffect,
  ToneMappingEffect,
  ToneMappingMode,
  VignetteEffect,
} from "postprocessing";
import { LensBlur } from "../diorama/lensblur";
import { loadNauruKit, NauruKit, NauruWorld } from "./nauruWorld";
import { MoodKind, PaperActor } from "./nauruChars";
import TIMELINE from "./nauru_timeline.json";

export const NAURU_FRAMES = TIMELINE.totalFrames; // 726 frames = 24.2s @ 30fps

// 6 story shots locked directly to Quang Minh's ZeroTTS voiceover beats
const SHOT_CUTS = [0, 122, 221, 345, 463, 580, NAURU_FRAMES];
const XF = 8; // smooth 8-frame cross-dissolve between locations

const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t));
const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
const lerpV = (a: THREE.Vector3, b: THREE.Vector3, t: number) => a.clone().lerp(b, t);

function layersAt(f: number): { shot: number; alpha: number }[] {
  let s = 0;
  for (let i = 0; i < SHOT_CUTS.length - 1; i++) {
    if (f >= SHOT_CUTS[i] && f < SHOT_CUTS[i + 1]) {
      s = i;
      break;
    }
  }
  // Check dissolve window around next cut
  const nextCut = SHOT_CUTS[s + 1];
  if (s < 5 && f >= nextCut - XF / 2 && f < nextCut) {
    const alpha = (f - (nextCut - XF / 2) + 1) / (XF + 1);
    return [
      { shot: s, alpha: 1 },
      { shot: s + 1, alpha },
    ];
  }
  const prevCut = SHOT_CUTS[s];
  if (s > 0 && f >= prevCut && f < prevCut + XF / 2) {
    const alpha = (f - (prevCut - XF / 2) + 1) / (XF + 1);
    return [
      { shot: s - 1, alpha: 1 },
      { shot: s, alpha },
    ];
  }
  return [{ shot: s, alpha: 1 }];
}

const CHAPTERS: { title: string; border: string }[] = [
  { title: "ĐẢO NAURU · THÁI BÌNH DƯƠNG", border: "#38bdf8" },
  { title: "MỎ PHOSPHATE KHỔNG LỒ", border: "#eab308" },
  { title: "THU NHẬP HÀNG ĐẦU THẾ GIỚI", border: "#facc15" },
  { title: "QUỸ DỰ TRỮ SỤP ĐỔ", border: "#ef4444" },
  { title: "ĐẤT ĐẢO BỊ ĐÀO XỚI TRẮNG", border: "#f97316" },
  { title: "BÀI HỌC TÀI NGUYÊN", border: "#fde047" },
];

type CamPlan = { pos: THREE.Vector3; look: THREE.Vector3; fov: number; focus: THREE.Vector3; cInf: number; sat: number };

function camAt(shot: number, f: number): CamPlan {
  const f0 = SHOT_CUTS[shot];
  const f1 = SHOT_CUTS[shot + 1];
  const u = ease((f - f0) / Math.max(1, f1 - f0));

  if (shot === 0) {
    return {
      pos: lerpV(V(-0.45, 2.75, 5.45), V(-0.15, 2.55, 4.75), u),
      look: lerpV(V(0.05, 0.92, -1.2), V(0.05, 0.96, -1.2), u),
      fov: 52,
      focus: V(-0.35, 0.95, 0.35),
      cInf: 13,
      sat: 0.24,
    };
  }
  if (shot === 1) {
    return {
      pos: lerpV(V(0.45, 2.85, 5.55), V(0.05, 2.55, 4.75), u),
      look: lerpV(V(0.08, 0.9, -1.1), V(0.05, 0.92, -1.0), u),
      fov: 53,
      focus: V(-0.45, 0.95, 0.55),
      cInf: 13,
      sat: 0.18,
    };
  }
  if (shot === 2) {
    return {
      pos: lerpV(V(-0.55, 2.75, 6.05), V(0.25, 2.85, 5.25), u),
      look: lerpV(V(0.0, 0.95, -1.1), V(0.05, 0.95, -1.0), u),
      fov: 54,
      focus: V(-0.3, 0.95, 0.5),
      cInf: 13,
      sat: 0.3,
    };
  }
  if (shot === 3) {
    return {
      pos: lerpV(V(-0.25, 2.45, 5.85), V(-0.05, 2.3, 5.05), u),
      look: lerpV(V(0.15, 1.25, -2.2), V(0.18, 1.2, -2.2), u),
      fov: 53,
      focus: V(-0.52, 0.95, 0.45),
      cInf: 12,
      sat: -0.16,
    };
  }
  if (shot === 4) {
    return {
      pos: lerpV(V(-0.95, 3.05, 5.95), V(0.35, 2.75, 5.15), u),
      look: lerpV(V(0.15, 0.88, -1.2), V(0.12, 0.9, -1.1), u),
      fov: 53,
      focus: V(-0.28, 0.92, 0.45),
      cInf: 14,
      sat: -0.1,
    };
  }
  return {
    pos: lerpV(V(-0.2, 2.35, 5.15), V(-0.05, 2.15, 4.25), u),
    look: lerpV(V(0.12, 0.95, 0.05), V(0.12, 0.95, 0.05), u),
    fov: 51,
    focus: V(-0.1, 0.95, 0.45),
    cInf: 15,
    sat: 0.16,
  };
}

const makeBloom = () => {
  const b = new BloomEffect({
    blendFunction: BlendFunction.ADD,
    intensity: 0.65,
    luminanceThreshold: 1.05,
    luminanceSmoothing: 0.25,
    mipmapBlur: true,
    levels: 5,
    radius: 0.68,
  });
  const mip = b.mipmapBlurPass;
  const setSize = mip.setSize.bind(mip);
  mip.setSize = (w: number, h: number) => setSize(Math.round((1920 * w) / Math.max(h, 1)), 1920);
  return b;
};

const useNauruKit = () => {
  const [kit, setKit] = useState<NauruKit | null>(null);
  const [handle] = useState(() => delayRender("nauru kit", { timeoutInMilliseconds: 120000 }));
  useEffect(() => {
    loadNauruKit().then((k) => {
      setKit(k);
      continueRender(handle);
    });
  }, [handle]);
  return kit;
};

const fwd = new THREE.Vector3();
const fp = new THREE.Vector3();

const InnerScene: React.FC<{ kit: NauruKit; shot: number }> = ({ kit, shot }) => {
  const f = useCurrentFrame();
  const { camera, scene, gl } = useThree();
  const world = useMemo(() => new NauruWorld(kit, gl, scene), [kit, gl, scene]);
  const cast = useMemo(
    () => ({
      narrator: new PaperActor(world.root, "narrator", 1.56),
      miner: new PaperActor(world.root, "miner", 1.48),
      tycoon: new PaperActor(world.root, "tycoon", 1.52),
    }),
    [world]
  );

  const fx = useMemo(
    () => ({
      lens: new LensBlur({ maxCoC: 24, nearScale: 1.3 }),
      bloom: makeBloom(),
      tone: new ToneMappingEffect({ mode: ToneMappingMode.NEUTRAL }),
      sat: new HueSaturationEffect({ saturation: 0.18 }),
      con: new BrightnessContrastEffect({ contrast: 0.02 }),
      vig: new VignetteEffect({ offset: 0.34, darkness: 0.42 }),
    }),
    []
  );

  const post = useMemo(
    () => (
      <EffectComposer multisampling={4} autoClear={false}>
        <>
          <N8AO aoRadius={0.85} distanceFalloff={0.6} intensity={2.0} aoSamples={12} denoiseSamples={6} denoiseRadius={6} halfRes={true} />
          <primitive object={fx.lens.pre} dispose={null} />
          <primitive object={fx.lens.main} dispose={null} />
          <primitive object={fx.bloom} dispose={null} />
          <primitive object={fx.tone} dispose={null} />
          <primitive object={fx.sat} dispose={null} />
          <primitive object={fx.con} dispose={null} />
          <primitive object={fx.vig} dispose={null} />
        </>
      </EffectComposer>
    ),
    [fx]
  );

  const cam = camera as THREE.PerspectiveCamera;
  const c = camAt(shot, f);
  cam.position.copy(c.pos);
  cam.lookAt(fp.copy(c.look));
  if (cam.fov !== c.fov) {
    cam.fov = c.fov;
    cam.updateProjectionMatrix();
  }

  world.update(f, shot, scene);
  fx.sat.saturation = c.sat;

  // Voice amplitude synced to exact real WAV frame!
  const amp = TIMELINE.voice_amp[Math.min(TIMELINE.voice_amp.length - 1, Math.max(0, f))] ?? 0;

  // Stage characters for this shot
  cast.miner.mesh.visible = shot === 1;
  cast.tycoon.mesh.visible = shot === 2;

  const moods: MoodKind[] = ["explain", "explain", "proud", "shock", "sad", "reflect"];
  const gestures: ("point" | "open" | "cheer" | "hands_up" | "shake")[] = [
    "point",
    "open",
    "cheer",
    "hands_up",
    "shake",
    "open",
  ];

  if (shot === 0) {
    cast.narrator.place(-0.38, 0, 0.35, cam, 0.94);
  } else if (shot === 1) {
    cast.narrator.place(-0.48, 0, 0.55, cam, 0.92);
    cast.miner.place(0.68, 0, -0.25, cam, 0.92);
    cast.miner.draw({ f, amp: amp * 0.2, mood: "explain", gesture: "work", facing: -1 });
  } else if (shot === 2) {
    cast.narrator.place(-0.52, 0, 0.55, cam, 0.92);
    cast.tycoon.place(0.46, 0, 0.42, cam, 0.94);
    cast.tycoon.draw({ f, amp: amp * 0.35, mood: "proud", gesture: "cheer", facing: -1 });
  } else if (shot === 3) {
    cast.narrator.place(-0.52, 0, 0.45, cam, 0.94);
  } else if (shot === 4) {
    cast.narrator.place(-0.28, 0, 0.45, cam, 0.9);
  } else {
    cast.narrator.place(-0.28, 0, 0.45, cam, 0.94);
  }

  cast.narrator.draw({ f, amp, mood: moods[shot], gesture: gestures[shot], facing: 1 });

  // Macro thin-lens focus tracking Narrator!
  cam.getWorldDirection(fwd);
  fx.lens.focus = Math.max(0.4, c.focus.clone().sub(cam.position).dot(fwd));
  fx.lens.cInf = c.cInf;

  return (
    <>
      <primitive object={world.root} dispose={null} />
      {post}
    </>
  );
};

const KaraokeOverlay: React.FC<{ f: number; shot: number }> = ({ f, shot }) => {
  const t = f / 30;
  const cue = TIMELINE.cues.find((c) => t >= c.s && t < c.e);
  const chap = CHAPTERS[shot] ?? CHAPTERS[0];

  return (
    <AbsoluteFill style={{ pointerEvents: "none", fontFamily: '"Noto Sans Display", "Noto Sans", sans-serif' }}>
      {/* Clean Top Chapter Pill inside Shorts safe zone */}
      <div style={{ position: "absolute", top: 138, left: 0, width: "100%", display: "flex", justifyContent: "center" }}>
        <div
          style={{
            padding: "13px 34px",
            borderRadius: 999,
            background: "rgba(12, 20, 34, 0.82)",
            border: `3px solid ${chap.border}`,
            color: "#f8fafc",
            fontWeight: 900,
            fontSize: 30,
            letterSpacing: "0.03em",
            boxShadow: "0 10px 24px rgba(0,0,0,0.42)",
          }}
        >
          {chap.title}
        </div>
      </div>

      {/* Crisp Vietnamese Karaoke Subtitles (#FFD800 active word, inside Shorts safe zone) */}
      {cue && (
        <div
          style={{
            position: "absolute",
            left: 52,
            right: 52,
            bottom: 268,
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
            const sc = active ? 1 + 0.13 * ease(p) : 1;
            return (
              <span
                key={`${cue.s}-${idx}`}
                style={{
                  display: "inline-block",
                  fontWeight: 900,
                  fontSize: 64,
                  lineHeight: 1.14,
                  color: active ? "#ffd800" : "#ffffff",
                  WebkitTextStroke: "14px #090d14",
                  paintOrder: "stroke fill",
                  filter: "drop-shadow(0 7px 14px rgba(0,0,0,0.68))",
                  transform: `scale(${sc.toFixed(3)}) translateY(${active ? -4 : 0}px)`,
                }}
              >
                {w.w}
              </span>
            );
          })}
        </div>
      )}
    </AbsoluteFill>
  );
};

export const NauruShort: React.FC = () => {
  const kit = useNauruKit();
  const f = useCurrentFrame();
  if (!kit) return null;
  const layers = layersAt(f);
  const topShot = layers[layers.length - 1].shot;

  return (
    <AbsoluteFill style={{ background: "#8ecae6" }}>
      {layers.map((l) => (
        <AbsoluteFill key={l.shot} style={{ opacity: l.alpha }}>
          <ThreeCanvas
            width={1080}
            height={1920}
            shadows="soft"
            gl={{ antialias: false, stencil: false, powerPreference: "high-performance", toneMappingExposure: 1.0 }}
            camera={{ fov: 46, near: 0.1, far: 1500 }}
          >
            <InnerScene kit={kit} shot={l.shot} />
          </ThreeCanvas>
        </AbsoluteFill>
      ))}
      <KaraokeOverlay f={f} shot={topShot} />
    </AbsoluteFill>
  );
};
