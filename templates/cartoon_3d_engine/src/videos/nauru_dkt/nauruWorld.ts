// 100% original PBR miniature diorama world for "Địa Kinh Tế — Đảo Nauru" (6 distinct story zones).
// Uses HDRI IBL + warm directional sun shadows + RoundedBoxGeometry + procedural PBR textures (zero castle assets).
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { RGBELoader } from "three/examples/jsm/loaders/RGBELoader.js";
import { staticFile } from "remotion";
import { rng, stoneTex, woodTex } from "../diorama/tex";

export type NauruKit = { sky: THREE.Texture; env: THREE.DataTexture };
export const loadNauruKit = async (): Promise<NauruKit> => {
  const [sky, env] = await Promise.all([
    new THREE.TextureLoader().loadAsync(staticFile("court/sky8k.jpg")),
    new RGBELoader().loadAsync(staticFile("court/src/kloofendal_48d_partly_cloudy_puresky_2k.hdr")),
  ]);
  sky.colorSpace = THREE.SRGBColorSpace;
  sky.anisotropy = 8;
  env.mapping = THREE.EquirectangularReflectionMapping;
  return { sky, env };
};

function makeSandTex(baseHex: string, seed: number): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 512;
  const g = c.getContext("2d")!;
  g.fillStyle = baseHex;
  g.fillRect(0, 0, 512, 512);
  const r = rng(seed);
  for (let i = 0; i < 6000; i++) {
    const x = r() * 512;
    const y = r() * 512;
    const s = 1 + r() * 3;
    const alpha = 0.06 + r() * 0.14;
    g.fillStyle = r() > 0.5 ? `rgba(255,248,232,${alpha})` : `rgba(85,62,38,${alpha})`;
    g.fillRect(x, y, s, s);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(8, 8);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeBoardTex(top: string, sub: string, bgHex = "#8c572c", fgHex = "#fffbeb"): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 768;
  c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = bgHex;
  g.fillRect(0, 0, 768, 256);
  g.strokeStyle = "#331b0b";
  g.lineWidth = 16;
  g.strokeRect(8, 8, 752, 240);
  g.textAlign = "center";
  g.font = "900 56px 'Noto Sans', 'DejaVu Sans', sans-serif";
  g.fillStyle = "#261206";
  g.fillText(top, 388, 118);
  g.fillStyle = fgHex;
  g.fillText(top, 384, 114);
  g.font = "800 36px 'Noto Sans', 'DejaVu Sans', sans-serif";
  g.fillStyle = "#fde047";
  g.fillText(sub, 384, 192);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeBillTex(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 128;
  const g = c.getContext("2d")!;
  g.fillStyle = "#4f9a44";
  g.fillRect(0, 0, 256, 128);
  g.strokeStyle = "#1e471a";
  g.lineWidth = 12;
  g.strokeRect(6, 6, 244, 116);
  g.fillStyle = "#dff5d8";
  g.beginPath();
  g.ellipse(128, 64, 42, 32, 0, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#1e471a";
  g.beginPath();
  g.arc(128, 64, 15, 0, Math.PI * 2);
  g.fill();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function buildPalmTree(seed: number): THREE.Group {
  const r = rng(seed);
  const g = new THREE.Group();
  const trunkMat = new THREE.MeshStandardMaterial({ color: 0x8c6239, roughness: 0.9 });
  let cy = 0;
  let cx = 0;
  for (let i = 0; i < 6; i++) {
    const seg = new THREE.Mesh(new THREE.CylinderGeometry(0.14 - i * 0.012, 0.17 - i * 0.012, 0.52, 7), trunkMat);
    cx += 0.06 * i * (r() > 0.5 ? 1 : 0.7);
    cy += 0.48;
    seg.position.set(cx, cy - 0.24, 0);
    seg.rotation.z = -0.07 * i;
    seg.castShadow = true;
    seg.receiveShadow = true;
    g.add(seg);
  }
  const frondMat = new THREE.MeshStandardMaterial({ color: 0x3f8f3b, roughness: 0.72, side: THREE.DoubleSide });
  for (let k = 0; k < 7; k++) {
    const ang = (k / 7) * Math.PI * 2 + r() * 0.3;
    const leaf = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.05, 1.55), frondMat);
    leaf.position.set(cx + Math.sin(ang) * 0.72, cy + 0.08, Math.cos(ang) * 0.72);
    leaf.rotation.set(0.38, ang, 0);
    leaf.castShadow = true;
    g.add(leaf);
  }
  return g;
}

function buildSportsCar(bodyHex: number): THREE.Group {
  const car = new THREE.Group();
  const paint = new THREE.MeshStandardMaterial({ color: bodyHex, roughness: 0.24, metalness: 0.35 });
  const glass = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.12, metalness: 0.6 });
  const wheelMat = new THREE.MeshStandardMaterial({ color: 0x18181b, roughness: 0.75 });
  const rimMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.3, metalness: 0.7 });

  const body = new THREE.Mesh(new RoundedBoxGeometry(1.18, 0.38, 2.38, 3, 0.11), paint);
  body.position.y = 0.36;
  body.castShadow = true;
  body.receiveShadow = true;
  const cabin = new THREE.Mesh(new RoundedBoxGeometry(0.96, 0.34, 1.12, 3, 0.1), glass);
  cabin.position.set(0, 0.64, -0.1);
  cabin.castShadow = true;
  const roof = new THREE.Mesh(new RoundedBoxGeometry(0.92, 0.09, 0.78, 2, 0.04), paint);
  roof.position.set(0, 0.81, -0.14);
  const hlMat = new THREE.MeshStandardMaterial({ color: 0xfffbeb, emissive: 0xfef08a, emissiveIntensity: 1.6 });
  for (const hx of [-0.42, 0.42]) {
    const hl = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.1, 0.08), hlMat);
    hl.position.set(hx, 0.4, 1.18);
    car.add(hl);
  }
  for (const [wx, wz] of [[-0.58, 0.72], [0.58, 0.72], [-0.58, -0.72], [0.58, -0.72]]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.16, 14), wheelMat);
    w.rotation.z = Math.PI / 2;
    w.position.set(wx, 0.22, wz);
    w.castShadow = true;
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.17, 10), rimMat);
    rim.rotation.z = Math.PI / 2;
    rim.position.set(wx, 0.22, wz);
    car.add(w, rim);
  }
  car.add(body, cabin, roof);
  return car;
}

function buildExcavator(): THREE.Group {
  const ex = new THREE.Group();
  const yellow = new THREE.MeshStandardMaterial({ color: 0xd99b18, roughness: 0.58, metalness: 0.25 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x262626, roughness: 0.8 });
  const glass = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.25, metalness: 0.4 });
  for (const tx of [-0.62, 0.62]) {
    const tr = new THREE.Mesh(new RoundedBoxGeometry(0.36, 0.42, 2.05, 2, 0.12), dark);
    tr.position.set(tx, 0.21, 0);
    tr.castShadow = true;
    ex.add(tr);
  }
  const deck = new THREE.Mesh(new RoundedBoxGeometry(1.45, 0.56, 1.65, 2, 0.08), yellow);
  deck.position.set(0, 0.72, -0.1);
  deck.castShadow = true;
  const cab = new THREE.Mesh(new RoundedBoxGeometry(0.74, 0.84, 0.92, 2, 0.06), glass);
  cab.position.set(-0.28, 1.32, 0.1);
  cab.castShadow = true;
  const boom1 = new THREE.Mesh(new RoundedBoxGeometry(0.24, 1.85, 0.28, 2, 0.05), yellow);
  boom1.position.set(0.35, 1.62, 0.85);
  boom1.rotation.x = 0.58;
  boom1.castShadow = true;
  const boom2 = new THREE.Mesh(new RoundedBoxGeometry(0.2, 1.35, 0.24, 2, 0.05), yellow);
  boom2.position.set(0.35, 1.56, 1.85);
  boom2.rotation.x = -0.68;
  boom2.castShadow = true;
  const bucket = new THREE.Mesh(new RoundedBoxGeometry(0.68, 0.46, 0.52, 2, 0.06), dark);
  bucket.position.set(0.35, 0.82, 2.25);
  bucket.castShadow = true;
  ex.add(deck, cab, boom1, boom2, bucket);
  return ex;
}

export class NauruWorld {
  root = new THREE.Group();
  sun: THREE.DirectionalLight;
  fill: THREE.DirectionalLight;
  skyMesh: THREE.Mesh;
  zones: THREE.Group[] = [];
  birds: THREE.Group[] = [];
  bills: { mesh: THREE.Mesh; vx: number; vy: number; vz: number; phase: number }[] = [];
  palms: THREE.Group[] = [];
  finalCrystal: THREE.Mesh;

  constructor(kit: NauruKit, gl: THREE.WebGLRenderer, scene: THREE.Scene) {
    // HDRI Image-Based Lighting (real warm miniature look!)
    const pmrem = new THREE.PMREMGenerator(gl);
    const envTex = pmrem.fromEquirectangular(kit.env).texture;
    scene.environment = envTex;
    scene.environmentIntensity = 0.85;
    pmrem.dispose();

    // Sky dome
    const skyGeo = new THREE.SphereGeometry(90, 32, 16, 0, Math.PI * 2, 0, Math.PI * 0.55);
    this.skyMesh = new THREE.Mesh(skyGeo, new THREE.MeshBasicMaterial({ map: kit.sky, side: THREE.BackSide, fog: false }));
    this.root.add(this.skyMesh);

    // Warm miniature sun + soft front bounce fill
    this.sun = new THREE.DirectionalLight(0xffdfb0, 3.2);
    this.sun.position.set(9, 14, 10);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    this.sun.shadow.camera.near = 1;
    this.sun.shadow.camera.far = 48;
    this.sun.shadow.camera.left = -12;
    this.sun.shadow.camera.right = 12;
    this.sun.shadow.camera.top = 12;
    this.sun.shadow.camera.bottom = -12;
    this.sun.shadow.bias = -0.0005;
    this.root.add(this.sun);

    this.fill = new THREE.DirectionalLight(0xcde7ff, 0.8);
    this.fill.position.set(-8, 6, 8);
    this.root.add(this.fill);

    const texWood = woodTex([152, 98, 56], 5, 7);
    const texStone = stoneTex();
    const matWood = new THREE.MeshStandardMaterial({ map: texWood, roughness: 0.86 });
    const matStone = new THREE.MeshStandardMaterial({ map: texStone, color: 0xded3be, roughness: 0.9 });
    const matSand = new THREE.MeshStandardMaterial({ map: makeSandTex("#dfbe8a", 101), roughness: 0.94 });
    const matDust = new THREE.MeshStandardMaterial({ map: makeSandTex("#bfa17a", 202), roughness: 0.96 });
    const matOre = new THREE.MeshStandardMaterial({ color: 0xf7df8b, emissive: 0x805e10, emissiveIntensity: 0.32, roughness: 0.38, metalness: 0.35, flatShading: true });
    const matGold = new THREE.MeshStandardMaterial({ color: 0xfacc15, emissive: 0x8c5c00, emissiveIntensity: 0.38, roughness: 0.25, metalness: 0.72 });
    const matSteel = new THREE.MeshStandardMaterial({ color: 0x4b5c6e, roughness: 0.45, metalness: 0.65 });

    // ==================== ZONE 0: PACIFIC ISLAND COAST (0-4.08s) ====================
    const z0 = new THREE.Group();
    const beach = new THREE.Mesh(new THREE.CylinderGeometry(7.2, 8.5, 0.5, 28), matSand);
    beach.position.set(0, -0.25, -1.5);
    beach.receiveShadow = true;
    const ocean = new THREE.Mesh(
      new THREE.PlaneGeometry(140, 140),
      new THREE.MeshStandardMaterial({ color: 0x1da2b8, roughness: 0.24, metalness: 0.22 })
    );
    ocean.rotation.x = -Math.PI / 2;
    ocean.position.y = -0.18;
    // Wooden Island Signpost "ĐẢO NAURU · 21 KM²" (framed 100% inside portrait width)
    const post = new THREE.Mesh(new RoundedBoxGeometry(0.15, 2.25, 0.15, 2, 0.03), matWood);
    post.position.set(0.45, 1.1, -1.75);
    post.castShadow = true;
    const sign = new THREE.Mesh(
      new RoundedBoxGeometry(1.75, 0.62, 0.12, 2, 0.03),
      [matWood, matWood, matWood, matWood, new THREE.MeshStandardMaterial({ map: makeBoardTex("ĐẢO NAURU", "21 KM² · THÁI BÌNH DƯƠNG") }), matWood]
    );
    sign.position.set(0.45, 2.02, -1.7);
    sign.rotation.y = -0.14;
    sign.castShadow = true;
    // Coral & Guano Rock Mounds
    const r0 = rng(17);
    for (let i = 0; i < 12; i++) {
      const rock = new THREE.Mesh(
        new THREE.DodecahedronGeometry(0.32 + r0() * 0.42, 0),
        i % 3 === 0 ? matOre : matStone
      );
      rock.position.set(-2.6 + r0() * 5.6, 0.2 + r0() * 0.35, -3.8 + r0() * 2.2);
      rock.scale.set(1.2, 0.75 + r0() * 0.5, 1.0);
      rock.castShadow = true;
      rock.receiveShadow = true;
      z0.add(rock);
    }
    // Swaying Tropical Palm Trees
    for (const [px, pz, sc, sd] of [[-2.4, -2.5, 0.95, 1], [2.6, -2.9, 1.08, 2], [-3.8, -0.6, 0.85, 3]]) {
      const palm = buildPalmTree(sd);
      palm.position.set(px, 0, pz);
      palm.scale.setScalar(sc);
      z0.add(palm);
      this.palms.push(palm);
    }
    // Gliding White Seabirds Overhead
    const birdMat = new THREE.MeshStandardMaterial({ color: 0xfefefe, roughness: 0.7 });
    for (let b = 0; b < 5; b++) {
      const bird = new THREE.Group();
      const wL = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.04, 0.14), birdMat);
      wL.position.x = -0.2;
      wL.rotation.z = 0.25;
      const wR = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.04, 0.14), birdMat);
      wR.position.x = 0.2;
      wR.rotation.z = -0.25;
      bird.add(wL, wR);
      bird.position.set(-2.5 + b * 1.3, 3.6 + (b % 2) * 0.5, -2.4 - b * 0.5);
      z0.add(bird);
      this.birds.push(bird);
    }
    z0.add(beach, ocean, post, sign);
    this.root.add(z0);
    this.zones.push(z0);

    // ==================== ZONE 1: PHOSPHATE QUARRY (4.08-7.38s) ====================
    const z1 = new THREE.Group();
    const qGround = new THREE.Mesh(new THREE.PlaneGeometry(36, 36), matDust);
    qGround.rotation.x = -Math.PI / 2;
    qGround.receiveShadow = true;
    // Terraced bevelled limestone quarry wall
    const r1 = rng(31);
    for (let row = 0; row < 4; row++) {
      for (let col = -4; col <= 4; col++) {
        const blk = new THREE.Mesh(new RoundedBoxGeometry(1.45, 0.82, 1.25, 2, 0.1), matStone);
        blk.position.set(col * 1.42 + (row % 2) * 0.4, 0.4 + row * 0.78, -3.4 - row * 0.82);
        blk.rotation.y = (r1() - 0.5) * 0.08;
        blk.castShadow = true;
        blk.receiveShadow = true;
        z1.add(blk);
      }
    }
    // Steel Rails + Wooden Ties
    for (const rx of [-0.52, 0.52]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 12), matSteel);
      rail.position.set(rx, 0.08, -0.5);
      z1.add(rail);
    }
    for (let tz = -4.5; tz <= 3.5; tz += 0.65) {
      const tie = new THREE.Mesh(new RoundedBoxGeometry(1.55, 0.08, 0.2, 2, 0.02), matWood);
      tie.position.set(0, 0.04, tz);
      tie.receiveShadow = true;
      z1.add(tie);
    }
    // Loaded Steel Minecart Overflowing with Golden Phosphate Ore
    const cart = new THREE.Group();
    const cartTub = new THREE.Mesh(new RoundedBoxGeometry(1.25, 0.72, 1.65, 2, 0.06), matSteel);
    cartTub.position.y = 0.58;
    cartTub.castShadow = true;
    cart.add(cartTub);
    for (let k = 0; k < 10; k++) {
      const chunk = new THREE.Mesh(new THREE.DodecahedronGeometry(0.22 + (k % 3) * 0.09, 0), matOre);
      chunk.position.set(((k % 3) - 1) * 0.3, 0.96 + (k % 2) * 0.18, ((k % 4) - 1.5) * 0.32);
      chunk.castShadow = true;
      cart.add(chunk);
    }
    cart.position.set(0, 0.06, -1.6);
    // Export Crates stamped "PHOSPHATE · XUẤT KHẨU"
    const crateTex = makeBoardTex("PHOSPHATE", "XUẤT KHẨU · NAURU", "#9c6631", "#fffbeb");
    for (const [cx, cy, cz, ry] of [[1.32, 0.44, -1.25, -0.22], [1.48, 1.28, -1.35, 0.12]]) {
      const cr = new THREE.Mesh(
        new RoundedBoxGeometry(0.84, 0.84, 0.84, 2, 0.05),
        [matWood, matWood, matWood, matWood, new THREE.MeshStandardMaterial({ map: crateTex }), matWood]
      );
      cr.position.set(cx, cy, cz);
      cr.rotation.y = ry;
      cr.castShadow = true;
      cr.receiveShadow = true;
      z1.add(cr);
    }
    z1.add(qGround, cart);
    this.root.add(z1);
    this.zones.push(z1);

    // ==================== ZONE 2: 1970s WEALTH BOULEVARD (7.38-11.50s) ====================
    const z2 = new THREE.Group();
    const roadBase = new THREE.Mesh(new THREE.PlaneGeometry(42, 42), matSand);
    roadBase.rotation.x = -Math.PI / 2;
    roadBase.receiveShadow = true;
    const asphalt = new THREE.Mesh(
      new RoundedBoxGeometry(4.8, 0.08, 18, 2, 0.02),
      new THREE.MeshStandardMaterial({ color: 0x3b4252, roughness: 0.82 })
    );
    asphalt.position.set(0, 0.02, -2);
    asphalt.receiveShadow = true;
    const dashMat = new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.7 });
    for (let dz = -8; dz <= 4; dz += 1.6) {
      const d = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.02, 0.75), dashMat);
      d.position.set(0, 0.07, dz);
      z2.add(d);
    }
    const redCar = buildSportsCar(0xdc2626);
    redCar.position.set(1.05, 0.06, -1.75);
    redCar.rotation.y = -0.32;
    redCar.scale.setScalar(0.88);
    const yellowCar = buildSportsCar(0xeab308);
    yellowCar.position.set(-1.12, 0.06, -2.95);
    yellowCar.rotation.y = 0.25;
    yellowCar.scale.setScalar(0.88);
    // Gleaming Gold Bullion Stack placed cleanly behind-right (zero subtitle/leg collision)
    for (let row = 0; row < 3; row++) {
      for (let k = 0; k < 3 - row; k++) {
        const bar = new THREE.Mesh(new RoundedBoxGeometry(0.56, 0.22, 0.34, 2, 0.03), matGold);
        bar.position.set(1.12 + (k - (2 - row) / 2) * 0.6, 0.14 + row * 0.23, -0.35);
        bar.castShadow = true;
        z2.add(bar);
      }
    }
    for (const [px, pz, sc, sd] of [[-2.9, -1.8, 1.05, 5], [2.9, -2.6, 1.0, 6], [-2.9, -5.2, 0.95, 7], [2.9, -5.6, 1.0, 8]]) {
      const p = buildPalmTree(sd);
      p.position.set(px, 0, pz);
      p.scale.setScalar(sc);
      z2.add(p);
      this.palms.push(p);
    }
    // 28 Fluttering 3D Green Banknotes
    const billMat = new THREE.MeshStandardMaterial({ map: makeBillTex(), roughness: 0.65, side: THREE.DoubleSide });
    const billGeo = new THREE.PlaneGeometry(0.46, 0.24);
    const rb = rng(88);
    for (let i = 0; i < 28; i++) {
      const bm = new THREE.Mesh(billGeo, billMat);
      z2.add(bm);
      this.bills.push({
        mesh: bm,
        vx: (rb() - 0.5) * 3.6,
        vy: 0.9 + rb() * 1.4,
        vz: -2.4 + rb() * 3.2,
        phase: rb() * 4,
      });
    }
    z2.add(roadBase, asphalt, redCar, yellowCar);
    this.root.add(z2);
    this.zones.push(z2);

    // ==================== ZONE 3: EMPTY FAILED VAULT (11.50-15.42s) ====================
    const z3 = new THREE.Group();
    const vFloor = new THREE.Mesh(new THREE.PlaneGeometry(36, 36), matDust);
    vFloor.rotation.x = -Math.PI / 2;
    vFloor.receiveShadow = true;
    // Bevelled Stone Reserve Bank Facade + Wide-Open EMPTY Steel Vault!
    const bankWall = new THREE.Mesh(new RoundedBoxGeometry(6.2, 4.2, 1.6, 3, 0.12), matStone);
    bankWall.position.set(0.3, 2.1, -3.2);
    bankWall.castShadow = true;
    bankWall.receiveShadow = true;
    const hollow = new THREE.Mesh(
      new THREE.CylinderGeometry(1.05, 1.05, 1.4, 24, 1, false),
      new THREE.MeshStandardMaterial({ color: 0x1e2530, roughness: 0.92, side: THREE.BackSide })
    );
    hollow.rotation.x = Math.PI / 2;
    hollow.position.set(0.35, 1.48, -2.55);
    const vaultInnerLight = new THREE.PointLight(0xffb86c, 4.5, 5, 1.6);
    vaultInnerLight.position.set(0.35, 1.55, -2.25);
    const vaultFrame = new THREE.Mesh(new THREE.TorusGeometry(1.12, 0.14, 12, 28), matSteel);
    vaultFrame.position.set(0.35, 1.48, -2.36);
    vaultFrame.castShadow = true;
    // Swung-open Heavy Steel Vault Door with Spoke Wheel (unclipped inside portrait frame!)
    const vaultDoor = new THREE.Group();
    const doorDisc = new THREE.Mesh(new THREE.CylinderGeometry(1.04, 1.04, 0.22, 24), matSteel);
    doorDisc.rotation.x = Math.PI / 2;
    doorDisc.castShadow = true;
    const wheel = new THREE.Mesh(new THREE.TorusGeometry(0.4, 0.055, 8, 20), matGold);
    wheel.position.z = 0.16;
    vaultDoor.add(doorDisc, wheel);
    vaultDoor.position.set(1.35, 1.48, -1.75);
    vaultDoor.rotation.y = -1.25;
    // Sign cleanly BELOW top HTML pill with proper Vietnamese diacritics
    const vSign = new THREE.Mesh(
      new RoundedBoxGeometry(2.35, 0.62, 0.12, 2, 0.03),
      [matSteel, matSteel, matSteel, matSteel, new THREE.MeshStandardMaterial({ map: makeBoardTex("QUỸ DỰ TRỮ", "CẠN SẠCH · THẤT BẠI", "#7f1d1d", "#ffffff") }), matSteel]
    );
    vSign.position.set(0.35, 2.95, -2.32);
    z3.add(vaultInnerLight);
    // Overturned broken crates in foreground
    for (const [cx, cy, cz, rx, rz] of [[-1.65, 0.42, -0.6, 0.3, 0.65], [1.95, 0.36, 0.2, -0.4, -0.5]]) {
      const cr = new THREE.Mesh(new RoundedBoxGeometry(0.8, 0.8, 0.8, 2, 0.04), matWood);
      cr.position.set(cx, cy, cz);
      cr.rotation.set(rx, 0.4, rz);
      cr.castShadow = true;
      z3.add(cr);
    }
    z3.add(vFloor, bankWall, hollow, vaultFrame, vaultDoor, vSign);
    this.root.add(z3);
    this.zones.push(z3);

    // ==================== ZONE 4 & 5: BARREN CORAL LIMESTONE PINNACLES MOONSCAPE (15.42-24.20s) ====================
    const z4 = new THREE.Group();
    const bFloor = new THREE.Mesh(new THREE.PlaneGeometry(50, 50), matDust);
    bFloor.rotation.x = -Math.PI / 2;
    bFloor.receiveShadow = true;
    const pinnacleMat = new THREE.MeshStandardMaterial({ map: texStone, color: 0xebe4d4, roughness: 0.92, flatShading: true });
    const rp = rng(404);
    for (let i = 0; i < 46; i++) {
      const angle = (i / 46) * Math.PI * 2 + rp() * 0.3;
      const dist = 2.1 + rp() * 7.5;
      const px = Math.cos(angle) * dist;
      const pz = -1.8 + Math.sin(angle) * dist * 0.85;
      // Keep clean foreground pocket around (0, 0.5) for the Narrator
      if (Math.hypot(px, pz - 0.4) < 1.65) continue;
      const h = 0.85 + rp() * 2.45;
      const w = 0.36 + rp() * 0.48;
      const spire = new THREE.Mesh(new THREE.ConeGeometry(w, h, 6), pinnacleMat);
      spire.position.set(px, h * 0.46, pz);
      spire.rotation.set((rp() - 0.5) * 0.14, rp() * Math.PI, (rp() - 0.5) * 0.14);
      spire.castShadow = true;
      spire.receiveShadow = true;
      z4.add(spire);
    }
    const exc = buildExcavator();
    exc.position.set(1.22, 0.02, -2.65);
    exc.rotation.y = -0.68;
    exc.scale.setScalar(0.76);
    // Single remaining glowing golden phosphate crystal on a lone stone plinth (hero symbol for Shot 6!)
    const plinth = new THREE.Mesh(new RoundedBoxGeometry(0.68, 0.42, 0.68, 2, 0.07), matStone);
    plinth.position.set(0.72, 0.21, 0.35);
    plinth.castShadow = true;
    plinth.receiveShadow = true;
    this.finalCrystal = new THREE.Mesh(new THREE.OctahedronGeometry(0.28, 0), matOre);
    this.finalCrystal.position.set(0.72, 0.76, 0.35);
    this.finalCrystal.castShadow = true;
    z4.add(bFloor, exc, plinth, this.finalCrystal);
    this.root.add(z4);
    this.zones.push(z4);
  }

  update(f: number, zoneIdx: number, scene: THREE.Scene) {
    const t = f / 30;
    const zShow = zoneIdx === 5 ? 4 : zoneIdx;
    this.zones.forEach((z, idx) => {
      z.visible = idx === zShow;
    });

    // Gentle breeze sway on palm trees
    this.palms.forEach((p, idx) => {
      p.rotation.z = Math.sin(t * 1.6 + idx) * 0.035;
    });
    // Gliding seabirds in Zone 0
    this.birds.forEach((b, idx) => {
      b.position.x = -3.0 + ((t * 0.75 + idx * 1.4) % 7.2);
      b.position.y = 3.5 + Math.sin(t * 4.5 + idx) * 0.18;
    });
    // Rising 3D banknotes in Zone 2
    this.bills.forEach((b) => {
      const cyc = (t * b.vy + b.phase) % 4.6;
      b.mesh.position.set(b.vx + Math.sin(t * 2.5 + b.phase) * 0.25, 0.35 + cyc, b.vz);
      b.mesh.rotation.set(t * 2.8 + b.phase, t * 3.4, Math.sin(t * 4 + b.phase) * 0.6);
    });
    // Slow rotation on final golden crystal in Shot 6
    this.finalCrystal.visible = zoneIdx === 5;
    this.finalCrystal.rotation.y = t * 1.1;
    this.finalCrystal.position.y = 0.82 + Math.sin(t * 2.8) * 0.06;

    // Color-script lighting & sky dome tint shift across the emotional arc!
    const skyMat = this.skyMesh.material as THREE.MeshBasicMaterial;
    if (zoneIdx <= 2) {
      skyMat.color.setHex(0xffffff);
      this.sun.color.setHex(0xffe2b3);
      this.sun.intensity = 3.3;
      this.sun.position.set(9, 14, 10);
      this.fill.color.setHex(0xcbe8ff);
      this.fill.intensity = 0.85;
      scene.environmentIntensity = 0.88;
      scene.fog = new THREE.FogExp2(0xcde7f5, 0.012);
    } else if (zoneIdx === 3) {
      skyMat.color.setHex(0x7c8aa3);
      this.sun.color.setHex(0xffb578);
      this.sun.intensity = 2.2;
      this.sun.position.set(-8, 7, 9);
      this.fill.color.setHex(0x7c98ba);
      this.fill.intensity = 0.75;
      scene.environmentIntensity = 0.56;
      scene.fog = new THREE.FogExp2(0x7c8694, 0.022);
    } else if (zoneIdx === 4) {
      skyMat.color.setHex(0xe8d5bf);
      this.sun.color.setHex(0xffcfa0);
      this.sun.intensity = 2.75;
      this.sun.position.set(10, 9, 8);
      this.fill.color.setHex(0xd4b698);
      this.fill.intensity = 0.75;
      scene.environmentIntensity = 0.68;
      scene.fog = new THREE.FogExp2(0xd6bfa2, 0.02);
    } else {
      // Unmistakable warm amber-orange sunset finale!
      skyMat.color.setHex(0xff924c);
      this.sun.color.setHex(0xff8e3c);
      this.sun.intensity = 3.4;
      this.sun.position.set(-11, 4.8, 6);
      this.fill.color.setHex(0x8899c4);
      this.fill.intensity = 0.65;
      scene.environmentIntensity = 0.58;
      scene.fog = new THREE.FogExp2(0xd98a5b, 0.026);
    }
  }
}
