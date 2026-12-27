// Pillen in 3D: die Schale auf der Heute-Seite, die Dosen im Vorrat, die Vorschau im
// Formular und die kleinen Bilder in den Listen.
//
// Alles hier ist Zugabe: Abhaken, Zahlen und Listen funktionieren auch ohne WebGL.
// Gezeichnet wird nur, solange sich etwas bewegt - liegt alles still, ruht auch der Akku.
import * as T from 'pillen-vendor';

const TAU = Math.PI * 2;
const ruhigQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
const ruhig = () => ruhigQuery.matches;
const klemme = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const misch = (a, b, k) => a + (b - a) * k;
const ausrollen = (x) => 1 - (1 - klemme(x)) ** 3;
const federn = (x) => { const k = klemme(x) - 1; return 1 + 2.7 * k ** 3 + 1.7 * k ** 2; };
const zufall = (a, b) => a + Math.random() * (b - a);
const cssFarbe = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---------------------------------------------------------------------------- Geometrie

const lathe = (punkte, segmente = 48) =>
  new T.LatheGeometry(punkte.map(([x, y]) => new T.Vector2(Math.max(x, 0), y)), segmente);

/** Halbkugelbogen als Profilpunkte, von Winkel a nach b (0 = Aequator, 90 Grad = Pol). */
function bogen(radius, mitteY, von, bis, schritte = 12) {
  const punkte = [];
  for (let i = 0; i <= schritte; i += 1) {
    const w = misch(von, bis, i / schritte);
    punkte.push([Math.cos(w) * radius, mitteY + Math.sin(w) * radius]);
  }
  return punkte;
}

const geoCache = new Map();
const geo = (name, bauen) => { if (!geoCache.has(name)) geoCache.set(name, bauen()); return geoCache.get(name); };

// Kapsel wie in echt: Unterteil und eine etwas weitere Kappe, die darueber steckt.
const kapselUnten = (halb) => geo(`ku${halb}`, () => lathe([
  ...bogen(0.355, -halb, -Math.PI / 2, 0), [0.355, halb * 0.7],
]));
const kapselKappe = (halb) => geo(`kk${halb}`, () => lathe([
  [0.35, -0.12], [0.385, -0.12], [0.395, -0.09], [0.395, halb], ...bogen(0.395, halb, 0, Math.PI / 2),
]));

/** Tablette: flacher Zylinder mit runder Kante und gewoelbter Oberseite. */
const tabletteRund = () => geo('rund', () => lathe([
  [0, -0.24], [0.3, -0.225], [0.52, -0.17], [0.585, -0.12], [0.6, -0.08], [0.6, 0.08],
  [0.585, 0.12], [0.52, 0.17], [0.3, 0.225], [0, 0.24],
], 56));

/** Laengliche Tablette mit Bruchkerbe in der Mitte. */
const tabletteLang = () => geo('lang', () => {
  const punkte = bogen(0.42, -0.5, -Math.PI / 2, 0, 14);
  for (let i = 1; i < 40; i += 1) punkte.push([0.42, -0.5 + i / 40]);
  punkte.push(...bogen(0.42, 0.5, 0, Math.PI / 2, 14));
  const g = lathe(punkte, 56);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i += 1) {
    const kerbe = Math.max(0, 1 - Math.abs(p.getY(i)) / 0.075);
    p.setZ(i, p.getZ(i) * 0.74 * (1 - 0.2 * kerbe));
  }
  g.computeVertexNormals();
  return g;
});

const tropfenForm = () => geo('tropfen', () => lathe([
  ...bogen(0.4, -0.12, -Math.PI / 2, 0.45, 16), [0.27, 0.27], [0.15, 0.5], [0.06, 0.7], [0, 0.82],
], 40));

const lack = (farbe, mehr = {}) => new T.MeshPhysicalMaterial({
  color: farbe, roughness: 0.34, clearcoat: 0.9, clearcoatRoughness: 0.16, ...mehr,
});

/**
 * Eine Pille als Group, Laengsachse = y. halb = halbe Laenge des geraden Kapselteils.
 * Materialien entstehen je Aufruf neu, damit eine Pille beim Schlucken einzeln verblassen kann.
 */
function pille({ shape, color, color2 }, { halb = 0.45, schatten = true } = {}) {
  const g = new T.Group();
  const teil = (geometrie, material) => {
    const m = new T.Mesh(geometrie, material);
    m.castShadow = schatten;
    m.receiveShadow = schatten;
    g.add(m);
    return m;
  };
  if (shape === 'softgel') {
    // Gel: leicht durchscheinende Huelle um einen helleren Kern, der von innen leuchtet
    const kern = teil(geo('kugel', () => new T.SphereGeometry(1, 40, 28)),
      new T.MeshStandardMaterial({ color: color2, emissive: color, emissiveIntensity: 0.55, roughness: 0.6 }));
    kern.scale.set(0.36, 0.72, 0.36);
    kern.castShadow = false;
    const huelle = teil(geo('kugel'), new T.MeshPhysicalMaterial({
      color, roughness: 0.06, clearcoat: 1, clearcoatRoughness: 0.03, transparent: true, opacity: 0.74,
    }));
    huelle.scale.set(0.47, 0.86, 0.47);
    huelle.renderOrder = 1;
  } else if (shape === 'tablette') {
    teil(tabletteRund(), lack(color, { roughness: 0.62, clearcoat: 0.25, clearcoatRoughness: 0.5 }));
    const kerbe = teil(geo('kerbe', () => new T.BoxGeometry(0.86, 0.03, 0.05)),
      new T.MeshStandardMaterial({ color: new T.Color(color).multiplyScalar(0.62), roughness: 0.9 }));
    kerbe.position.y = 0.222;
    kerbe.castShadow = false;
  } else if (shape === 'oblong') {
    teil(tabletteLang(), lack(color, { roughness: 0.55, clearcoat: 0.35, clearcoatRoughness: 0.4 }));
  } else if (shape === 'tropfen') {
    teil(tropfenForm(), new T.MeshPhysicalMaterial({
      color, roughness: 0.05, clearcoat: 1, transparent: true, opacity: 0.86, emissive: color, emissiveIntensity: 0.18,
    }));
  } else if (shape === 'pulver') {
    const becher = teil(geo('becher', () => lathe([
      [0, -0.34], [0.4, -0.34], [0.45, -0.3], [0.52, 0.3], [0.48, 0.3], [0.41, -0.26], [0, -0.26],
    ])), lack(color, { side: T.DoubleSide }));
    becher.name = 'becher';
    teil(geo('haufen', () => lathe([[0.49, 0.2], [0.4, 0.34], [0.22, 0.47], [0, 0.52]])),
      new T.MeshStandardMaterial({ color: color2, roughness: 1, side: T.DoubleSide }));
    const griff = teil(geo('griff', () => new T.CapsuleGeometry(0.085, 0.9, 6, 14)), becher.material);
    griff.rotation.z = Math.PI / 2 - 0.12;
    griff.position.set(0.98, 0.26, 0);
  } else {
    teil(kapselUnten(halb), lack(color2));
    teil(kapselKappe(halb), lack(color, { roughness: 0.28 }));
  }
  return g;
}

function wegwerfen(objekt) {
  objekt.traverse((o) => { if (o.material) for (const m of [].concat(o.material)) m.dispose(); });
  objekt.removeFromParent();
}

// ---------------------------------------------------------------------------- Licht & Renderer

/** Kleines Fotostudio als Spiegelumgebung: warme Waende, zwei Softboxen, ein Lichtband. */
function studio(renderer) {
  const raum = new T.Scene();
  const kasten = new T.BoxGeometry();
  const flaeche = (farbe, staerke, pos, groesse) => {
    const m = new T.Mesh(kasten, new T.MeshBasicMaterial({ color: new T.Color(farbe).multiplyScalar(staerke) }));
    m.position.set(...pos);
    m.scale.set(...groesse);
    raum.add(m);
  };
  const waende = new T.Mesh(kasten, new T.MeshBasicMaterial({ color: new T.Color('#b9aea0').multiplyScalar(0.62), side: T.BackSide }));
  waende.scale.set(20, 14, 20);
  raum.add(waende);
  flaeche('#fff6ea', 7, [-5.5, 5.6, 2.5], [4.5, 0.2, 3.2]);
  flaeche('#eef5ff', 4, [6, 4.6, -3], [0.2, 3, 5]);
  flaeche('#ffffff', 5, [2.5, 6.4, 5], [6, 0.2, 0.7]);
  flaeche('#6b5a48', 0.6, [0, -6.8, 0], [20, 0.2, 20]);
  const pmrem = new T.PMREMGenerator(renderer);
  const karte = pmrem.fromScene(raum, 0.035).texture;
  pmrem.dispose();
  return karte;
}

function neuerRenderer(canvas, breite, hoehe, { schatten = false, dpr = 1 } = {}) {
  const r = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
  r.setPixelRatio(dpr);
  r.setSize(breite, hoehe, false);
  r.toneMapping = T.NeutralToneMapping;
  r.toneMappingExposure = 1.02;
  if (schatten) { r.shadowMap.enabled = true; r.shadowMap.type = T.PCFShadowMap; }
  return r;
}

function buehne(renderer, { licht = 2.1, schatten = 0 } = {}) {
  const szene = new T.Scene();
  szene.environment = studio(renderer);
  szene.environmentIntensity = 0.85;
  const sonne = new T.DirectionalLight('#fff3e2', licht);
  sonne.position.set(-4.5, 9, 4.5);
  if (schatten) {
    sonne.castShadow = true;
    const feinheit = window.matchMedia('(pointer: coarse)').matches ? 1024 : 2048;
    sonne.shadow.mapSize.set(feinheit, feinheit);
    Object.assign(sonne.shadow.camera, { left: -schatten, right: schatten, top: schatten, bottom: -schatten, near: 1, far: 24 });
    sonne.shadow.bias = -0.002;
    sonne.shadow.normalBias = 0.07;
    sonne.shadow.radius = 7;
    sonne.shadow.intensity = 0.7;
  }
  szene.add(sonne);
  return szene;
}


// ---------------------------------------------------------------------------- Kleine Bilder

const BILD = 168;
// [x, y, Drehung] je Pille; bis zu drei liegen uebereinander
const LAGEN = {
  1: [[0, 0, -0.85]],
  2: [[-0.34, 0.2, -0.95], [0.36, -0.24, -0.6]],
  3: [[-0.52, 0.36, -1.05], [0.5, 0.26, -0.55], [-0.02, -0.52, -0.9]],
};

/** Zeichnet Pillen-Bilder als WebP-Adressen. auftraege: [{shape, color, color2, anzahl}] */
export function bilder(auftraege) {
  const r = neuerRenderer(document.createElement('canvas'), BILD, BILD);
  const szene = buehne(r, { licht: 2.4 });
  const kamera = new T.PerspectiveCamera(24, 1, 0.1, 40);
  const ergebnis = auftraege.map((auftrag) => {
    const gruppe = new T.Group();
    const lagen = LAGEN[klemme(auftrag.anzahl || 1, 1, 3)];
    lagen.forEach(([x, y, dreh], i) => {
      const p = pille(auftrag, { schatten: false });
      if (auftrag.shape === 'tablette') p.rotation.set(1.02, 0.25, dreh * 0.35);
      else if (auftrag.shape === 'pulver') { p.rotation.set(0.5, -0.45, 0.1); p.position.x = -0.35; }
      else if (auftrag.shape === 'tropfen') p.rotation.set(0.15, 0, dreh * 0.2);
      else p.rotation.set(0.35, 0.4, dreh);
      const halter = new T.Group();
      halter.add(p);
      halter.position.set(x, y, i * 0.42);
      gruppe.add(halter);
    });
    szene.add(gruppe);
    kamera.position.set(0, 0.5, { 1: 4.8, 2: 6, 3: 7.6 }[lagen.length] + (auftrag.shape === 'pulver' ? 0.9 : 0));
    kamera.lookAt(0, 0, 0);
    r.render(szene, kamera);
    const url = r.domElement.toDataURL('image/webp', 0.9);
    wegwerfen(gruppe);
    return url;
  });
  r.dispose();
  r.forceContextLoss();
  return ergebnis;
}

// ---------------------------------------------------------------------------- Die Schale

const BODEN = 0.12;
const RAND_R = 3.42;
const RAND_Y = 1.02;

class Rundweg extends T.Curve {
  // Beginnt hinten (12 Uhr) und laeuft von oben gesehen im Uhrzeigersinn
  getPoint(t, ziel = new T.Vector3()) {
    const w = t * TAU;
    return ziel.set(Math.sin(w) * RAND_R, RAND_Y, -Math.cos(w) * RAND_R);
  }
}

function koerper(shape) {
  const b = new T.Body({ mass: 1, linearDamping: 0.2, angularDamping: 0.55, allowSleep: true, sleepSpeedLimit: 0.45, sleepTimeLimit: 0.3 });
  const kugeln = (radius, stellen) => stellen.forEach((y) => b.addShape(new T.Sphere(radius), new T.Vec3(0, y, 0)));
  if (shape === 'tablette') b.addShape(new T.Cylinder(0.6, 0.6, 0.44, 14));
  else if (shape === 'pulver') { b.addShape(new T.Cylinder(0.52, 0.45, 0.66, 12)); b.angularDamping = 0.9; }
  else if (shape === 'softgel') kugeln(0.45, [-0.36, 0, 0.36]);
  else if (shape === 'tropfen') kugeln(0.4, [-0.12]);
  else kugeln(shape === 'oblong' ? 0.36 : 0.39, [-0.5, -0.17, 0.17, 0.5]);
  return b;
}

/**
 * Die Schale mit den Pillen des Tages. Der Rand ist der Fortschrittsring.
 * posten: [{id, name, text, shape, color, color2, anzahl, taken}]
 */
export function schale(canvas, posten, { anzeigen = () => {} } = {}) {
  let breite = canvas.clientWidth;
  let hoehe = canvas.clientHeight;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const renderer = neuerRenderer(canvas, breite, hoehe, { schatten: true, dpr });
  const szene = buehne(renderer, { schatten: 5.2 });
  const kamera = new T.PerspectiveCamera(27, breite / hoehe, 0.1, 60);
  const blick = { x: 0, y: 0, zx: 0, zy: 0 };

  // --- Geschirr
  const keramik = new T.MeshPhysicalMaterial({ roughness: 0.42, clearcoat: 0.55, clearcoatRoughness: 0.3, side: T.DoubleSide });
  const teller = new T.Mesh(lathe([
    [0, 0], [1.7, 0], [1.75, -0.12], [1.95, -0.12], [2.05, 0], [2.7, 0.14], [3.12, 0.45], [3.38, 0.86], [RAND_R + 0.12, RAND_Y - 0.03],
    [RAND_R + 0.1, RAND_Y + 0.05], [RAND_R, RAND_Y + 0.07], [RAND_R - 0.1, RAND_Y + 0.03], [3.16, 0.8], [2.9, 0.46], [2.5, 0.22], [1.9, BODEN], [0, BODEN],
  ], 96), keramik);
  teller.castShadow = true;
  teller.receiveShadow = true;
  szene.add(teller);
  const tisch = new T.Mesh(new T.PlaneGeometry(40, 40), new T.ShadowMaterial({ opacity: 0.2 }));
  tisch.rotation.x = -Math.PI / 2;
  tisch.position.y = -0.13;
  tisch.receiveShadow = true;
  szene.add(tisch);

  // --- Fortschritt auf dem Rand
  const SEGMENTE = 220;
  const weg = new Rundweg();
  const rohr = (radius, mat) => {
    const m = new T.Mesh(new T.TubeGeometry(weg, SEGMENTE, radius, 12, false), mat);
    szene.add(m);
    return m;
  };
  const spurMat = new T.MeshStandardMaterial({ roughness: 0.75 });
  const ringMat = new T.MeshPhysicalMaterial({ roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.12, emissiveIntensity: 0.28 });
  rohr(0.11, spurMat).receiveShadow = true;
  const ring = rohr(0.15, ringMat);
  const enden = [0, 1].map(() => { const m = new T.Mesh(new T.SphereGeometry(0.15, 20, 14), ringMat); szene.add(m); return m; });
  const indexJeSegment = 12 * 6;
  let ringIst = 0;
  let ringSoll = 0;
  const ringSetzen = (wert) => {
    ringIst = wert;
    const n = Math.round(wert * SEGMENTE);
    ring.geometry.setDrawRange(0, n * indexJeSegment);
    ring.visible = n > 0;
    enden.forEach((e, i) => { e.visible = n > 0 && n < SEGMENTE; weg.getPoint(i ? n / SEGMENTE : 0, e.position); });
  };
  ringSetzen(0);

  function farben() {
    const dunkel = getComputedStyle(document.documentElement).colorScheme.includes('dark');
    keramik.color.set(cssFarbe('--schale'));
    spurMat.color.set(cssFarbe('--ring-track'));
    ringMat.color.set(cssFarbe('--accent'));
    ringMat.emissive.set(cssFarbe('--accent'));
    tisch.material.opacity = dunkel ? 0.42 : 0.17;
    szene.environmentIntensity = dunkel ? 0.62 : 0.85;
    wecken();
  }

  // --- Physik: unendliche Ebenen bilden den Schalenrand, das ist billig und dicht
  const welt = new T.World({ gravity: new T.Vec3(0, -26, 0), allowSleep: true });
  welt.solver.iterations = 14;
  welt.defaultContactMaterial.friction = 0.32;
  welt.defaultContactMaterial.restitution = 0.3;
  const ebene = (pos, achse, winkel) => {
    const b = new T.Body({ mass: 0, shape: new T.GroundPlane() });
    b.position.set(...pos);
    b.quaternion.setFromAxisAngle(new T.Vec3(...achse), winkel);
    welt.addBody(b);
  };
  ebene([0, BODEN, 0], [1, 0, 0], -Math.PI / 2);
  for (let i = 0; i < 20; i += 1) {
    const w = (i / 20) * TAU;
    // Normale zeigt schraeg nach innen-oben
    const n = new T.Vector3(-Math.cos(w) * 0.86, 0.51, -Math.sin(w) * 0.86).normalize();
    const q = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 0, 1), n);
    const b = new T.Body({ mass: 0, shape: new T.GroundPlane() });
    b.position.set(Math.cos(w) * 2.62, BODEN + 0.1, Math.sin(w) * 2.62);
    b.quaternion.set(q.x, q.y, q.z, q.w);
    welt.addBody(b);
  }

  // --- Pillen
  const liegend = []; // {gruppe, koerper, posten}
  const ablaeufe = []; // laufende Animationen: (dt) => fertig?
  const spaeter = (sekunden, tun) => {
    let rest = sekunden;
    ablaeufe.push((dt) => { rest -= dt; if (rest > 0) return false; tun(); return true; });
  };

  function hineinwerfen(p, nummer) {
    const gruppe = pille(p);
    const b = koerper(p.shape);
    const w = zufall(0, TAU);
    const r = zufall(0, 1.3);
    b.position.set(Math.cos(w) * r, 5.4 + nummer * 0.25, Math.sin(w) * r);
    b.quaternion.setFromEuler(zufall(0, 3), zufall(0, 3), zufall(0, 3));
    if (p.shape === 'pulver') b.quaternion.setFromEuler(0, zufall(0, TAU), 0);
    else b.angularVelocity.set(zufall(-7, 7), zufall(-7, 7), zufall(-7, 7));
    b.velocity.set(-b.position.x, -4, -b.position.z);
    welt.addBody(b);
    szene.add(gruppe);
    gruppe.traverse((o) => { o.userData.id = p.id; });
    const stueck = { gruppe, koerper: b, posten: p };
    abgleich(stueck);
    liegend.push(stueck);
  }

  const abgleich = ({ gruppe, koerper: b }) => {
    gruppe.position.copy(b.position);
    gruppe.quaternion.copy(b.quaternion);
  };

  // Eine Pille verlaesst die Schale: hoch, kreiselnd, und zerstiebt in ihre Farbe
  const staubForm = new T.SphereGeometry(0.075, 10, 8);
  function schlucken(stueck, warten) {
    const { gruppe, koerper: b, posten: p } = stueck;
    liegend.splice(liegend.indexOf(stueck), 1);
    welt.removeBody(b);
    for (const rest of liegend) rest.koerper.wakeUp();
    const start = gruppe.position.clone();
    const drehachse = new T.Vector3(zufall(-1, 1), zufall(0.4, 1), zufall(-1, 1)).normalize();
    const ziel = new T.Vector3(start.x * 0.4, 2.7, start.z * 0.4 + 0.5);
    let t = -warten;
    ablaeufe.push((dt) => {
      t += dt / 0.62;
      if (t < 0) return false;
      const k = klemme(t);
      const hoch = ausrollen(k);
      gruppe.position.lerpVectors(start, ziel, hoch);
      gruppe.rotateOnAxis(drehachse, dt * 13);
      gruppe.scale.setScalar(k < 0.72 ? 1 + 0.16 * Math.sin(k / 0.72 * Math.PI) : Math.max(0.001, 1 - (k - 0.72) / 0.28));
      if (k < 1) return false;
      staub(ziel, p);
      wegwerfen(gruppe);
      return true;
    });
  }

  function staub(ort, p) {
    const teile = Array.from({ length: 12 }, (_, i) => {
      const m = new T.Mesh(staubForm, new T.MeshStandardMaterial({
        color: i % 3 ? p.color : p.color2, emissive: p.color, emissiveIntensity: 0.25, roughness: 0.4, transparent: true,
      }));
      m.position.copy(ort);
      m.userData.v = new T.Vector3(zufall(-1, 1), zufall(-0.3, 1), zufall(-1, 1)).normalize().multiplyScalar(zufall(2, 4.6));
      m.scale.setScalar(zufall(0.6, 1.5));
      szene.add(m);
      return m;
    });
    let alter = 0;
    ablaeufe.push((dt) => {
      alter += dt / 0.65;
      for (const m of teile) {
        m.userData.v.y -= 7 * dt;
        m.position.addScaledVector(m.userData.v, dt);
        m.material.opacity = klemme(1.4 - alter * 1.4);
      }
      if (alter < 1) return false;
      teile.forEach(wegwerfen);
      return true;
    });
  }

  // --- Alles genommen: zwei Kapseln legen sich zum Haken
  let haken = null;
  function hakenZeigen(sofort) {
    if (haken) return;
    haken = new T.Group();
    const gruen = cssFarbe('--good');
    const bein = (halb, x, y, dreh) => {
      const p = pille({ shape: 'kapsel', color: gruen, color2: '#fbf3e2' }, { halb });
      p.position.set(x, y, 0);
      p.rotation.z = dreh;
      haken.add(p);
    };
    bein(0.42, -0.86, -0.18, 0.78 + Math.PI);
    bein(1.12, 0.46, 0.26, -0.72);
    haken.position.set(-0.05, 1.42, 0.1);
    haken.rotation.x = -0.72;
    szene.add(haken);
    const h = haken;
    let t = sofort ? 1 : 0;
    ablaeufe.push((dt) => {
      if (haken !== h) return true;
      t = Math.min(1, t + dt / 0.95);
      h.scale.setScalar(Math.max(0.001, federn(t) * 1.12));
      h.rotation.y = (1 - ausrollen(t)) * -TAU;
      return t >= 1;
    });
    let zeit = 0; // danach ein paar Sekunden schweben, dann ist Ruhe
    ablaeufe.push((dt) => {
      if (haken !== h) return true;
      zeit += dt;
      const kraft = klemme((7 - zeit) / 2);
      h.position.y = 1.42 + Math.sin(zeit * 2.2) * 0.07 * kraft;
      h.rotation.z = Math.sin(zeit * 1.5) * 0.05 * kraft;
      return zeit > 7;
    });
  }
  function hakenWeg() {
    if (!haken) return;
    const h = haken;
    haken = null;
    let t = 1;
    ablaeufe.push((dt) => {
      t -= dt / 0.25;
      h.scale.setScalar(Math.max(0.001, t));
      if (t > 0) return false;
      wegwerfen(h);
      return true;
    });
  }

  // --- Stand von aussen
  function stand(erstes = false) {
    const gesamt = posten.length;
    const fertig = posten.filter((p) => p.taken).length;
    ringSoll = gesamt ? fertig / gesamt : 0;
    if (gesamt && fertig === gesamt) {
      if (erstes) hakenZeigen(ruhig());
      else spaeter(0.75, () => { if (posten.every((p) => p.taken)) hakenZeigen(false); });
    } else {
      hakenWeg();
    }
  }

  function setzen(id, taken, warten = 0) {
    const p = posten.find((x) => x.id === id);
    if (!p || p.taken === taken) return;
    p.taken = taken;
    if (taken) liegend.filter((s) => s.posten === p).forEach((s, i) => schlucken(s, warten + i * 0.16));
    else for (let i = 0; i < p.anzahl; i += 1) spaeter(0.12 * i, () => { if (!p.taken) hineinwerfen(p, 0); });
    stand();
    if (ruhig()) vorspulen();
    wecken();
  }

  // --- Schleife
  let laeuft = false;
  let vorher = 0;
  let sichtbar = true;
  const TAKT = 1 / 90;
  let konto = 0;

  function schritt(dt) {
    konto = Math.min(konto + dt, 0.08);
    while (konto >= TAKT) { welt.step(TAKT); konto -= TAKT; }
    for (const s of [...liegend]) {
      // Sicherheitsnetz: was doch einmal entkommt, faellt wieder hinein
      if (s.koerper.position.y < -1 || Math.hypot(s.koerper.position.x, s.koerper.position.z) > 3.6) {
        s.koerper.position.set(0, 3, 0);
        s.koerper.velocity.setZero();
      }
      abgleich(s);
    }
    for (const a of [...ablaeufe]) if (a(dt)) ablaeufe.splice(ablaeufe.indexOf(a), 1);
    ringSetzen(Math.abs(ringSoll - ringIst) < 0.002 ? ringSoll : misch(ringIst, ringSoll, 1 - Math.exp(-5.5 * dt)));
    blick.x = misch(blick.x, blick.zx, 1 - Math.exp(-6 * dt));
    blick.y = misch(blick.y, blick.zy, 1 - Math.exp(-6 * dt));
  }
  const unruhe = () => ablaeufe.length || ringIst !== ringSoll
    || liegend.some((s) => s.koerper.sleepState !== T.Body.SLEEPING)
    || Math.abs(blick.x - blick.zx) + Math.abs(blick.y - blick.zy) > 0.002;

  function malen() {
    const abstand = kamera.userData.abstand;
    const w = 0.92 + blick.y * 0.06;
    kamera.position.set(Math.sin(blick.x * 0.13) * abstand * Math.cos(w), Math.sin(w) * abstand, Math.cos(blick.x * 0.13) * abstand * Math.cos(w));
    kamera.lookAt(0, 0.42, 0);
    renderer.render(szene, kamera);
  }
  function bild(jetzt) {
    if (!sichtbar) { laeuft = false; return; }
    schritt(Math.min(0.05, (jetzt - vorher) / 1000));
    vorher = jetzt;
    malen();
    if (unruhe()) requestAnimationFrame(bild);
    else laeuft = false;
  }
  function wecken() {
    if (laeuft || !sichtbar) return;
    laeuft = true;
    vorher = performance.now();
    requestAnimationFrame(bild);
  }
  // Ohne Bewegung (Systemeinstellung): Ergebnis ausrechnen und einmal zeichnen
  function vorspulen() {
    for (let i = 0; i < 900 && unruhe(); i += 1) schritt(TAKT * 2);
    ringSetzen(ringSoll);
  }

  function messen() {
    breite = canvas.clientWidth;
    hoehe = canvas.clientHeight;
    if (!breite || !hoehe) return;
    renderer.setSize(breite, hoehe, false);
    kamera.aspect = breite / hoehe;
    // Schale (rund 7,4 breit, schraeg gesehen etwa 6,1 hoch) passt immer ganz ins Bild
    const halb = Math.tan((kamera.fov * Math.PI) / 360);
    kamera.userData.abstand = Math.max(3.75 / (halb * kamera.aspect), 3.05 / halb) + 0.8;
    kamera.updateProjectionMatrix();
    wecken();
  }
  new ResizeObserver(messen).observe(canvas);
  new IntersectionObserver(([e]) => { sichtbar = e.isIntersecting; if (sichtbar) wecken(); }).observe(canvas);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) wecken(); });

  // --- Finger und Maus: Pillen schubsen, antippen zeigt den Namen
  const strahl = new T.Raycaster();
  const zeiger = new T.Vector2();
  const hoehenEbene = new T.Plane(new T.Vector3(0, 1, 0), -0.5);
  let letzter = null;
  const zielen = (e) => {
    const r = canvas.getBoundingClientRect();
    zeiger.set(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2);
    strahl.setFromCamera(zeiger, kamera);
  };
  canvas.addEventListener('pointermove', (e) => {
    if (ruhig()) return;
    zielen(e);
    if (e.pointerType === 'mouse') { blick.zx = zeiger.x; blick.zy = zeiger.y; }
    const ort = strahl.ray.intersectPlane(hoehenEbene, new T.Vector3());
    if (ort && letzter) {
      const schub = ort.clone().sub(letzter);
      const tempo = Math.min(schub.length(), 0.5);
      if (tempo > 0.02) {
        for (const { koerper: b } of liegend) {
          const nah = 1 - Math.hypot(b.position.x - ort.x, b.position.z - ort.z) / 0.95;
          if (nah <= 0 || b.position.y > 2) continue;
          b.wakeUp();
          b.applyImpulse(new T.Vec3(schub.x * 7 * nah, tempo * 2.4 * nah, schub.z * 7 * nah), new T.Vec3(0, 0.15, 0));
        }
      }
    }
    letzter = ort;
    wecken();
  });
  const los = () => { letzter = null; blick.zx = 0; blick.zy = 0; wecken(); };
  canvas.addEventListener('pointerleave', los);
  canvas.addEventListener('pointercancel', los);
  canvas.addEventListener('pointerup', (e) => { if (e.pointerType !== 'mouse') los(); });
  canvas.addEventListener('click', (e) => {
    zielen(e);
    const treffer = strahl.intersectObjects(liegend.map((s) => s.gruppe), true)[0];
    if (!treffer) { anzeigen(null); return; }
    const { id } = treffer.object.userData;
    for (const s of liegend) {
      if (s.posten.id !== id || ruhig()) continue;
      s.koerper.wakeUp();
      s.koerper.velocity.set(zufall(-0.8, 0.8), zufall(6.5, 8), zufall(-0.8, 0.8));
      s.koerper.angularVelocity.set(zufall(-9, 9), zufall(-9, 9), zufall(-9, 9));
    }
    wecken();
    anzeigen(id);
  });

  new MutationObserver(farben).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', farben);

  farben();
  messen();
  const stuecke = posten.filter((p) => !p.taken).flatMap((p) => Array.from({ length: p.anzahl }, () => p));
  stuecke.sort(() => Math.random() - 0.5);
  if (ruhig()) {
    stuecke.forEach((p, i) => hineinwerfen(p, i * 3));
    stand(true);
    vorspulen();
  } else {
    stuecke.forEach((p, i) => spaeter(0.15 + i * 0.09, () => { if (!p.taken) hineinwerfen(p, 0); }));
    stand(true);
  }
  wecken();
  return { setzen, get ruht() { return !laeuft; } };
}

// ---------------------------------------------------------------------------- Dosen im Vorrat

/** Fester Zufall je Dose, damit sie bei jedem Besuch gleich aussieht. */
function wuerfel(saat) {
  let s = saat >>> 0;
  return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
}

/** Text auf hoechstens `zeilen` Zeilen umbrechen und so gross setzen, wie er passt. */
function setzeText(g, text, x, y, breite, { groesse, zeilen = 2, schnitt = '700', schrift = 'system-ui, sans-serif', abstand = 1.12 }) {
  let px = groesse;
  let teile = [];
  for (; px > groesse * 0.4; px *= 0.92) {
    g.font = `${schnitt} ${px}px ${schrift}`;
    teile = [''];
    for (const wort of text.split(/\s+/)) {
      const probe = teile[teile.length - 1] ? `${teile[teile.length - 1]} ${wort}` : wort;
      if (g.measureText(probe).width <= breite || !teile[teile.length - 1]) teile[teile.length - 1] = probe;
      else teile.push(wort);
    }
    if (teile.length <= zeilen && teile.every((t) => g.measureText(t).width <= breite)) break;
  }
  teile.slice(0, zeilen).forEach((t, k) => g.fillText(t, x, y + px + k * px * abstand));
  return y + px + (Math.min(teile.length, zeilen) - 1) * px * abstand;
}

/** Rueckseite: Naehrwerte pro Tagesdosis, wie auf einer echten Packung. */
function rueckseite(g, d, mitte, breite, H) {
  const c = d.container;
  const links = mitte - breite / 2;
  g.fillStyle = c.label_text_color;
  g.textAlign = 'left';
  let y = setzeText(g, [c.brand, c.name].filter(Boolean).join(' '), links, H * 0.08, breite, { groesse: H * 0.07 });
  if (c.dose) y = setzeText(g, c.dose, links, y + H * 0.02, breite, { groesse: H * 0.05, schnitt: '400', zeilen: 1 });
  if (c.facts.length) {
    const zeile = Math.min(H * 0.078, (H * 0.9 - y - H * 0.13) / c.facts.length);
    y += H * 0.05;
    g.fillRect(links, y, breite, H * 0.008);
    setzeText(g, 'Pro Tagesdosis', links, y + H * 0.018, breite, { groesse: H * 0.042, zeilen: 1 });
    y += H * 0.085;
    for (const f of c.facts) {
      g.globalAlpha = 0.35;
      g.fillRect(links, y, breite, 2);
      g.globalAlpha = 1;
      g.font = `400 ${zeile * 0.62}px system-ui, sans-serif`;
      g.textAlign = 'right';
      g.fillText(f.amount, links + breite, y + zeile * 0.74);
      const platz = breite - g.measureText(f.amount).width - 16;
      g.textAlign = 'left';
      g.fillText(f.name, links, y + zeile * 0.74, platz);
      y += zeile;
    }
  }
}

/** Etikett rundherum auf eine Leinwand malen; Mitte = Vorderseite. foto: abgewickeltes Produktfoto oder null. */
function etikettBild(leinwand, d, foto) {
  const g = leinwand.getContext('2d');
  const { width: W, height: H } = leinwand;
  g.clearRect(0, 0, W, H);
  g.textBaseline = 'alphabetic';
  if (foto) {
    const c = d.container;
    g.fillStyle = c.label_color;
    g.fillRect(0, 0, W, H);
    const w = (W * c.label_angle) / 360;
    if (c.label_angle >= 360) { g.drawImage(foto, 0, 0, W, H); return; }
    const frei = W - w;
    rueckseite(g, d, 0, frei * 0.62, H);
    rueckseite(g, d, W, frei * 0.62, H);
    // Foto mit weichen Seitenraendern, damit es in die Grundfarbe uebergeht
    const f = document.createElement('canvas');
    f.width = Math.round(w);
    f.height = H;
    const fg = f.getContext('2d');
    fg.drawImage(foto, 0, 0, f.width, H);
    fg.globalCompositeOperation = 'destination-in';
    const v = fg.createLinearGradient(0, 0, f.width, 0);
    v.addColorStop(0, 'rgba(0,0,0,0)');
    v.addColorStop(0.05, '#000');
    v.addColorStop(0.95, '#000');
    v.addColorStop(1, 'rgba(0,0,0,0)');
    fg.fillStyle = v;
    fg.fillRect(0, 0, f.width, H);
    g.drawImage(f, Math.round((W - w) / 2), 0);
    return;
  }
  // Ohne Produktfoto: schlichtes Papieretikett in den Farben der Pille
  const mitte = W / 2;
  const breite = W * 0.56;
  g.fillStyle = '#fffaf1';
  g.fillRect(0, 0, W, H);
  g.fillStyle = d.look.color;
  g.fillRect(0, 0, W, H * 0.1);
  g.fillRect(0, H * 0.955, W, H * 0.045);
  g.textAlign = 'center';
  g.fillStyle = '#7a6d5c';
  let y = H * 0.16;
  if (d.brand) y = setzeText(g, d.brand.toUpperCase(), mitte, y, breite, { groesse: H * 0.065, zeilen: 1, schnitt: '600' }) + H * 0.02;
  g.fillStyle = '#26211a';
  setzeText(g, d.name, mitte, y, breite, { groesse: H * 0.2, zeilen: 3, schrift: 'Georgia, serif', abstand: 1.02 });
  g.fillStyle = '#7a6d5c';
  if (d.packung) setzeText(g, d.packung, mitte, H * 0.82, breite, { groesse: H * 0.085, zeilen: 1, schnitt: '600' });
}

const DOSE_STANDARD = { height: 1.42, lid_width: 0.86, lid_height: 0.2, label_top: 0.36, label_bottom: 0.84 };
const DOSE_R = 1.2;

/** Deckel mit Riffelung. Unterkante bei y = 0. */
function deckelForm(radius, hoehe) {
  const f = Math.min(0.09, hoehe * 0.25);
  const form = lathe([[0, 0], [radius * 0.98, 0], [radius, 0.03], [radius, hoehe - f], [radius - f * 0.35, hoehe - f * 0.3], [radius - f, hoehe], [0, hoehe]], 216);
  const p = form.attributes.position;
  for (let i = 0; i < p.count; i += 1) {
    const y = p.getY(i);
    const spalte = Math.floor(i / 7);
    if (y > 0.02 && y < hoehe - f * 0.9 && spalte % 3 === 0) { p.setX(i, p.getX(i) * 0.972); p.setZ(i, p.getZ(i) * 0.972); }
  }
  form.computeVertexNormals();
  return form;
}

let schattenTextur = null;
function bodenSchatten() {
  if (!schattenTextur) {
    const c = document.createElement('canvas');
    c.width = c.height = 128;
    const g = c.getContext('2d');
    const v = g.createRadialGradient(64, 64, 8, 64, 64, 64);
    v.addColorStop(0, 'rgba(40,26,10,.42)');
    v.addColorStop(1, 'rgba(40,26,10,0)');
    g.fillStyle = v;
    g.fillRect(0, 0, 128, 128);
    schattenTextur = new T.CanvasTexture(c);
  }
  const m = new T.Mesh(new T.PlaneGeometry(3.4, 3.4), new T.MeshBasicMaterial({ map: schattenTextur, transparent: true, depthWrite: false }));
  m.rotation.x = -Math.PI / 2;
  return m;
}

/** Eine Dose bauen. d: Daten aus stock.html. pillenImmer: Inhalt auch bei blickdichter Dose anlegen. */
function dose(d, { pillenImmer = false, feinheit = 1024 } = {}) {
  const c = d.container;
  const echt = Boolean(c && c.label);
  const m = { ...DOSE_STANDARD, ...((c && c.shape) || {}) };
  const R = DOSE_R;
  const H = m.height * 2 * R;
  const deckelH = m.lid_height * 2 * R;
  const deckelR = m.lid_width * R;
  const koerperH = H - deckelH;
  const obenEtikett = Math.min(H * (1 - m.label_top), koerperH - 0.12);
  const untenEtikett = Math.min(Math.max(H * (1 - m.label_bottom), 0.1), obenEtikett - 0.4);
  const halsR = Math.min(deckelR * 0.93, R * 0.97);
  const schulter = Math.min(obenEtikett + 0.04, koerperH - 0.08);
  const form = lathe([[0, 0], [R * 0.86, 0], [R * 0.96, 0.05], [R, 0.16], [R, schulter],
    ...bogenZu(R, schulter, halsR, koerperH - 0.04), [halsR, koerperH + deckelH * 0.6]], 72);

  const gruppe = new T.Group();
  const klar = echt ? c.see_through : true;
  const farbe = echt ? c.body_color : '#f7e3c4';
  const grund = !klar ? 1 : echt ? 0.82 : 0.2;
  const koerper = new T.MeshPhysicalMaterial({ color: farbe, roughness: klar ? 0.06 : 0.24, clearcoat: 1, clearcoatRoughness: 0.1, transparent: grund < 1 || pillenImmer, opacity: grund, depthWrite: grund === 1 });
  const hinten = new T.MeshPhysicalMaterial({ color: echt ? farbe : '#d9b98c', roughness: 0.2, transparent: true, opacity: klar && !echt ? 0.22 : 0.9, side: T.BackSide, depthWrite: false });
  const vorn = new T.Mesh(form, koerper);
  vorn.renderOrder = 5;
  const deckel = new T.Mesh(deckelForm(deckelR, deckelH), lack(echt ? c.lid_color : d.look.color, { roughness: 0.42, clearcoat: 0.35 }));
  deckel.position.y = koerperH;
  gruppe.add(bodenSchatten(), new T.Mesh(form, hinten), vorn, deckel);

  // Etikett: eigener Mantel knapp vor der Dose. Papieretikett reicht nur vorn herum, ein echtes ganz.
  const hoehe = obenEtikett - untenEtikett;
  const winkel = echt ? TAU : TAU * 0.56;
  const leinwand = document.createElement('canvas');
  leinwand.width = feinheit * (echt ? 2 : 1);
  leinwand.height = Math.max(64, Math.round((leinwand.width * hoehe) / (winkel * R)));
  etikettBild(leinwand, d, null);
  const bild = new T.CanvasTexture(leinwand);
  bild.colorSpace = T.SRGBColorSpace;
  bild.anisotropy = 8;
  const papier = new T.MeshPhysicalMaterial({ map: bild, emissive: '#ffffff', emissiveMap: bild, emissiveIntensity: 0.3, roughness: 0.5, clearcoat: 0.25, clearcoatRoughness: 0.4, transparent: pillenImmer });
  const mantel = new T.LatheGeometry([new T.Vector2(R * 1.006, 0), new T.Vector2(R * 1.006, hoehe)], 96, -winkel / 2, winkel);
  const etikett = new T.Mesh(mantel, papier);
  etikett.position.y = untenEtikett;
  etikett.renderOrder = 6;
  gruppe.add(etikett);
  const bereit = !echt ? Promise.resolve() : new Promise((fertig) => {
    const foto = new Image();
    foto.onload = () => { etikettBild(leinwand, d, foto); bild.needsUpdate = true; fertig(); };
    foto.onerror = fertig;
    foto.src = c.label;
  });

  // Pillen in Lagen: aussen ein Kranz, innen ein paar; die Fuellhoehe folgt dem Bestand
  const inhalt = [];
  const fuellung = klemme(d.fill || 0);
  const r = wuerfel((d.id || 1) * 7919 + 13);
  if (fuellung > 0 && (klar || pillenImmer)) {
    const voll = (schulter - 0.1) * fuellung;
    if (d.look.shape === 'pulver' || d.look.shape === 'tropfen') {
      const saeule = new T.Mesh(lathe([[0, 0], [R * 0.85, 0], [R * 0.94, 0.12], [R * 0.94, 1], [0, 1.03]], 48),
        d.look.shape === 'pulver' ? new T.MeshStandardMaterial({ color: d.look.color2, roughness: 1 }) : lack(d.look.color, { transparent: true, opacity: 0.85 }));
      saeule.position.y = 0.05;
      gruppe.add(saeule);
      inhalt.push({ saeule, hoehe: voll });
    } else {
      const vorlage = pille(d.look, { schatten: false });
      const lagen = Math.max(1, Math.round(voll / 0.27));
      for (let l = 0; l < lagen; l += 1) {
        for (let i = 0; i < 11; i += 1) {
          if (l === lagen - 1 && r() < 0.3) continue;
          const kranz = i < 8;
          const w = ((i + r() * 0.5 + (l % 2) / 2) / (kranz ? 8 : 3)) * TAU;
          const radius = kranz ? 0.84 : 0.4;
          const p = vorlage.clone();
          p.scale.setScalar(0.42);
          p.position.set(Math.cos(w) * radius, 0.22 + l * 0.27 + r() * 0.07, Math.sin(w) * radius);
          // Kranz: liegt am Glas entlang und leicht gekippt, so stoesst nichts durch
          p.rotation.order = 'YXZ';
          p.rotation.set(Math.PI / 2 + (r() - 0.5) * 0.5, kranz ? -w : r() * TAU, (r() - 0.5) * 0.4);
          gruppe.add(p);
          inhalt.push({ p, y: p.position.y, start: l * 0.045 + r() * 0.12 });
        }
      }
    }
  }
  return { gruppe, deckel, koerper, hinten, papier, bild, inhalt, bereit, grund, H, koerperH, blickdicht: !klar };
}

/** Schulter: weicher Uebergang vom Koerper zum Hals. */
function bogenZu(r1, y1, r2, y2, schritte = 14) {
  return Array.from({ length: schritte }, (_, i) => {
    const w = ((i + 1) / schritte) * (Math.PI / 2);
    return [r2 + (r1 - r2) * Math.cos(w), y1 + (y2 - y1) * Math.sin(w)];
  });
}

/** Einzug: Pillen fallen, Deckel dreht sich zu. t in Sekunden, fertig nach DOSE_DAUER. */
const DOSE_DAUER = 1.35;
function doseStellen(x, t) {
  for (const i of x.inhalt) {
    if (i.saeule) { i.saeule.scale.set(1, Math.max(0.001, i.hoehe * ausrollen(t / 1.1)), 1); continue; }
    const k = klemme((t - i.start) / 0.42);
    const fall = k < 0.78 ? 1 - (k / 0.78) ** 2 : 0.09 * Math.sin(((k - 0.78) / 0.22) * Math.PI);
    i.p.position.y = i.y + fall * (x.koerperH - 0.3 - i.y);
    i.p.visible = k > 0;
  }
  const zu = ausrollen((t - 0.75) / 0.55);
  x.deckel.position.y = x.koerperH + (1 - zu) * 0.35;
  x.deckel.rotation.y = (1 - zu) * 2.4;
}

/** elemente: <canvas data-dose='{"id","name","brand","packung","look","fill","container"}'> aus stock.html */
export function dosen(elemente) {
  const B = 220;
  const H = 260;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const renderer = neuerRenderer(document.createElement('canvas'), B, H, { dpr });
  const kamera = new T.PerspectiveCamera(22, B / H, 0.1, 60);
  kamera.position.set(0, 1.9, 11);
  kamera.lookAt(0, 0, 0);
  const szene = buehne(renderer, { licht: 1.9 });

  function neu(d) {
    if (d.x) wegwerfen(d.x.gruppe);
    d.x = dose(JSON.parse(d.canvas.dataset.dose));
    const s = Math.min(3.5 / d.x.H, 1.06);
    d.x.gruppe.scale.setScalar(s);
    d.x.gruppe.position.y = (-d.x.H * s) / 2;
    d.x.gruppe.visible = false;
    szene.add(d.x.gruppe);
    d.t = 0;
    d.bereit = false;
    const mein = d.x;
    mein.bereit.then(() => { if (d.x === mein) { d.bereit = true; zeigen(d); } });
  }

  function malen(d) {
    doseStellen(d.x, d.t);
    d.x.gruppe.rotation.y = d.dreh + (1 - ausrollen(d.t / DOSE_DAUER)) * -1.5;
    d.x.gruppe.visible = true;
    renderer.render(szene, kamera);
    d.x.gruppe.visible = false;
    d.stift.clearRect(0, 0, d.canvas.width, d.canvas.height);
    d.stift.drawImage(renderer.domElement, 0, 0);
  }

  let laeuft = false;
  let vorher = 0;
  function bild(jetzt) {
    const dt = Math.min(0.05, (jetzt - vorher) / 1000);
    vorher = jetzt;
    let offen = false;
    for (const d of alle) {
      if (!d.gesehen || !d.bereit) continue;
      const dreht = Math.abs(d.soll - d.dreh) > 0.004;
      if (d.t >= DOSE_DAUER && !dreht) continue;
      d.t = Math.min(DOSE_DAUER, d.t + dt);
      d.dreh = misch(d.dreh, d.soll, 1 - Math.exp(-7 * dt));
      malen(d);
      offen = true;
    }
    if (offen) requestAnimationFrame(bild);
    else laeuft = false;
  }
  const wecken = () => { if (!laeuft) { laeuft = true; vorher = performance.now(); requestAnimationFrame(bild); } };
  const zeigen = (d) => {
    if (!d.gesehen || !d.bereit) return;
    if (ruhig()) { d.t = DOSE_DAUER; malen(d); }
    wecken();
  };
  const alle = elemente.map((canvas) => {
    canvas.width = B * dpr;
    canvas.height = H * dpr;
    const d = { canvas, stift: canvas.getContext('2d'), x: null, t: 0, dreh: 0, soll: 0, gesehen: false, bereit: false };
    neu(d);
    return d;
  });
  const waechter = new IntersectionObserver((eintraege) => {
    for (const e of eintraege) {
      const d = alle.find((x) => x.canvas === e.target);
      if (e.isIntersecting && !d.gesehen) { d.gesehen = true; zeigen(d); }
    }
  }, { threshold: 0.2 });
  for (const d of alle) {
    waechter.observe(d.canvas);
    d.canvas.addEventListener('pointermove', (e) => {
      if (e.pointerType !== 'mouse') return;
      const k = d.canvas.getBoundingClientRect();
      d.soll = ((e.clientX - k.left) / k.width - 0.5) * 2.2;
      wecken();
    });
    d.canvas.addEventListener('pointerleave', () => { d.soll = 0; wecken(); });
  }
  /** Nach einer neuen Suche: data-dose hat sich geaendert, Dose neu bauen. */
  return { erneuern: (canvas) => { const d = alle.find((x) => x.canvas === canvas); if (d) neu(d); } };
}

// ---------------------------------------------------------------------------- Grosse Ansicht

/** Eine Dose zum Drehen, Kippen, Zoomen und Aufmachen. Rueckgabe: { setzen, oeffnen, ende } */
export function ansicht(canvas, daten) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  let renderer = neuerRenderer(canvas, canvas.clientWidth, canvas.clientHeight, { dpr });
  const szene = buehne(renderer, { licht: 2 });
  const kamera = new T.PerspectiveCamera(24, canvas.clientWidth / canvas.clientHeight, 0.1, 80);
  const halter = new T.Group();
  szene.add(halter);
  let x = null;
  let t = 0;
  let dreh = -0.5;
  let schwung = 0;
  let kipp = 0.14;
  let zoom = 1;
  let offen = 0;
  let offenSoll = 0;
  let beruehrt = false;
  let laeuft = false;
  let vorher = 0;

  function setzen(d) {
    if (x) wegwerfen(x.gruppe);
    x = dose(d, { pillenImmer: true, feinheit: 2048 });
    x.gruppe.scale.setScalar(3.6 / x.H);
    x.gruppe.position.y = -1.8;
    halter.add(x.gruppe);
    x.gruppe.visible = false;
    t = ruhig() ? DOSE_DAUER : 0;
    dreh = ruhig() ? 0 : -1.6;
    beruehrt = false;
    const mein = x;
    mein.bereit.then(() => { if (x === mein) { mein.gruppe.visible = true; wecken(); } });
  }

  function malen() {
    doseStellen(x, t);
    // Aufmachen: Deckel dreht sich hoch und kippt zur Seite, die Dose wird glasig, die Kamera schaut von oben
    const auf = offen * offen * (3 - 2 * offen);
    if (auf > 0) {
      x.deckel.position.set(auf * auf * 1.05, x.koerperH + Math.sin(Math.min(1, auf * 1.2) * Math.PI * 0.62) * 1.1, 0);
      x.deckel.rotation.set(0, auf * 5, -auf * auf * 0.75);
    } else { x.deckel.position.x = 0; x.deckel.rotation.z = 0; }
    x.koerper.opacity = misch(x.grund, Math.min(x.grund, 0.24), auf);
    x.koerper.depthWrite = x.koerper.opacity > 0.99;
    x.hinten.opacity = misch(x.blickdicht ? 1 : 0.3, 0.3, auf);
    x.papier.opacity = misch(1, 0.16, auf);
    for (const i of x.inhalt) if (i.p) i.p.visible = i.p.visible && (auf > 0.02 || !x.blickdicht);
    halter.rotation.y = dreh;
    const w = misch(kipp, Math.max(kipp, 0.62), auf);
    const weit = (Math.max(1, 0.82 / kamera.aspect) * misch(11, 13.4, auf)) / zoom;
    kamera.position.set(0, Math.sin(w) * weit, Math.cos(w) * weit);
    kamera.lookAt(0, misch(-0.2, 0.15, auf), 0);
    renderer.render(szene, kamera);
  }
  function bild(jetzt) {
    if (!renderer) return;
    const dt = Math.min(0.05, (jetzt - vorher) / 1000);
    vorher = jetzt;
    t = Math.min(DOSE_DAUER, t + dt);
    // Bis zur ersten Beruehrung dreht sie sich nach vorn und pendelt dort sanft
    if (!beruehrt && !ruhig()) dreh = misch(dreh, Math.sin(jetzt / 2600) * 0.45, 1 - Math.exp(-2.2 * dt));
    else { dreh += schwung * dt; schwung *= Math.exp(-2.6 * dt); }
    offen = ruhig() ? offenSoll : klemme(offen + Math.sign(offenSoll - offen) * Math.min(Math.abs(offenSoll - offen), dt / 0.9));
    malen();
    const ruht = t >= DOSE_DAUER && offen === offenSoll && Math.abs(schwung) < 0.01 && (beruehrt || ruhig());
    if (ruht || document.hidden) laeuft = false;
    else requestAnimationFrame(bild);
  }
  function wecken() {
    if (laeuft || !renderer) return;
    laeuft = true;
    vorher = performance.now();
    requestAnimationFrame(bild);
  }

  const finger = new Map();
  let abstand = 0;
  let weg = 0;
  const oeffnen = (soll = offenSoll ? 0 : 1) => { offenSoll = soll; canvas.dispatchEvent(new CustomEvent('dose', { detail: Boolean(soll) })); wecken(); };
  const zoomen = (faktor) => { zoom = klemme(zoom * faktor, 0.8, 2.6); wecken(); };
  const lauscher = {
    pointerdown(e) { canvas.setPointerCapture(e.pointerId); finger.set(e.pointerId, [e.clientX, e.clientY]); abstand = 0; if (finger.size === 1) weg = 0; beruehrt = true; schwung = 0; },
    pointermove(e) {
      const alt = finger.get(e.pointerId);
      if (!alt) return;
      const dx = e.clientX - alt[0];
      const dy = e.clientY - alt[1];
      finger.set(e.pointerId, [e.clientX, e.clientY]);
      weg += Math.abs(dx) + Math.abs(dy);
      if (finger.size === 2) {
        const [a, b] = [...finger.values()];
        const neu = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (abstand) zoomen(neu / abstand);
        abstand = neu;
        return;
      }
      dreh += dx * 0.011;
      schwung = klemme(dx * 0.4, -5, 5);
      kipp = klemme(kipp + dy * 0.006, -0.12, 1.15);
      wecken();
    },
    pointerup(e) { if (finger.delete(e.pointerId) && !finger.size && weg < 7) oeffnen(); },
    pointercancel(e) { finger.delete(e.pointerId); },
    wheel(e) { e.preventDefault(); zoomen(Math.exp(-e.deltaY * 0.0012)); },
    keydown(e) {
      const schritt = { ArrowLeft: -0.3, ArrowRight: 0.3 }[e.key];
      if (schritt) { beruehrt = true; dreh += schritt; wecken(); e.preventDefault(); }
      if (e.key === 'Enter' || e.key === ' ') { oeffnen(); e.preventDefault(); }
    },
  };
  for (const [name, f] of Object.entries(lauscher)) canvas.addEventListener(name, f, { passive: false });
  const groesse = new ResizeObserver(() => {
    if (!renderer || !canvas.clientWidth) return;
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    kamera.aspect = canvas.clientWidth / canvas.clientHeight;
    kamera.updateProjectionMatrix();
    wecken();
  });
  groesse.observe(canvas);
  document.addEventListener('visibilitychange', wecken);
  setzen(daten);
  return {
    setzen,
    oeffnen,
    ende() {
      groesse.disconnect();
      document.removeEventListener('visibilitychange', wecken);
      for (const [name, f] of Object.entries(lauscher)) canvas.removeEventListener(name, f);
      wegwerfen(x.gruppe);
      renderer.dispose();
      renderer.forceContextLoss();
      renderer = null;
    },
  };
}

// ---------------------------------------------------------------------------- Vorschau im Formular

/** Eine grosse, langsam kreiselnde Pille. Rueckgabe: Funktion zum Aendern des Aussehens. */
export function vorschau(canvas, start) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const renderer = neuerRenderer(canvas, canvas.clientWidth, canvas.clientHeight, { dpr });
  const szene = buehne(renderer, { licht: 2.3 });
  const kamera = new T.PerspectiveCamera(24, canvas.clientWidth / canvas.clientHeight, 0.1, 40);
  kamera.position.set(0, 0.7, 5.4);
  kamera.lookAt(0, 0, 0);
  const halter = new T.Group();
  szene.add(halter);
  let modell = null;
  let schwung = 0.7;
  let sprung = 0;
  let sichtbar = true;
  let vorher = 0;
  let laeuft = false;

  const malen = () => {
    halter.scale.setScalar(sprung < 1 ? 0.55 + 0.45 * federn(sprung) : 1);
    renderer.render(szene, kamera);
  };
  function bild(jetzt) {
    const dt = Math.min(0.05, (jetzt - vorher) / 1000);
    vorher = jetzt;
    halter.rotation.y += schwung * dt;
    schwung = misch(schwung, 0.7, 1 - Math.exp(-1.6 * dt));
    sprung = Math.min(1, sprung + dt / 0.45);
    malen();
    if (sichtbar && !document.hidden) requestAnimationFrame(bild);
    else laeuft = false;
  }
  function wecken() {
    if (ruhig()) { sprung = 1; malen(); return; }
    if (laeuft) return;
    laeuft = true;
    vorher = performance.now();
    requestAnimationFrame(bild);
  }
  function zeigen(aussehen) {
    if (modell) wegwerfen(modell);
    modell = pille(aussehen, { schatten: false });
    if (aussehen.shape === 'tablette') modell.rotation.set(1.05, 0, 0.3);
    else if (aussehen.shape === 'pulver') { modell.rotation.set(0.35, 0, 0); modell.scale.setScalar(0.85); }
    else if (aussehen.shape !== 'tropfen') modell.rotation.set(0.2, 0, -0.75);
    halter.add(modell);
    schwung = 6;
    sprung = 0;
    wecken();
  }
  canvas.addEventListener('pointermove', (e) => { schwung = klemme(schwung + e.movementX * 0.12, -12, 12); });
  new IntersectionObserver(([e]) => { sichtbar = e.isIntersecting; if (sichtbar) wecken(); }).observe(canvas);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) wecken(); });
  zeigen(start);
  return zeigen;
}
