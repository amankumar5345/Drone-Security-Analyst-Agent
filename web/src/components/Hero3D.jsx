import { useMemo, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";

/* Night survey of the property. The ground is a contour map rendered in a shader;
   the drone's sensor footprint and the heat of a loiterer at the gate are computed
   in the same shader, so the whole scene costs one draw call for the terrain. */

const S = 0.022; // plan units -> world units (1000 x 640 plan = 22 x 14 world)
const P = (x, y) => [x * S - 11, y * S - 7];

const groundVert = /* glsl */ `
  varying vec3 vPos;
  void main() { vPos = (modelMatrix * vec4(position, 1.0)).xyz; gl_Position = projectionMatrix * viewMatrix * vec4(vPos, 1.0); }
`;
const groundFrag = /* glsl */ `
  varying vec3 vPos;
  uniform float uTime;
  uniform vec3 uDrone;
  uniform vec4 uHeat;
  float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p){ vec2 i=floor(p), f=fract(p); vec2 u=f*f*(3.0-2.0*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),u.x), mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),u.x), u.y); }
  float fbm(vec2 p){ float v=0.0, a=0.5; for(int i=0;i<4;i++){ v+=a*noise(p); p*=2.03; a*=0.5; } return v; }
  float contour(float k){ float w=fwidth(k); return 1.0 - smoothstep(0.0, w*1.3, abs(fract(k-0.5)-0.5)); }
  vec3 ironbow(float t){
    vec3 a=vec3(0.82,0.08,0.35), b=vec3(0.94,0.33,0.16), c=vec3(0.94,0.57,0.16), d=vec3(1.0,0.86,0.55);
    return t<0.33 ? mix(a,b,t/0.33) : t<0.66 ? mix(b,c,(t-0.33)/0.33) : mix(c,d,(t-0.66)/0.34);
  }
  void main(){
    vec2 p = vPos.xz;
    float h = fbm(p*0.085)*7.0 + p.x*0.05 - p.y*0.03;
    float minor = contour(h*2.0);
    float major = contour(h*0.4);
    vec3 bg = vec3(0.059,0.102,0.118);
    vec3 col = bg;
    col = mix(col, vec3(0.16,0.25,0.26), minor*0.75);
    col = mix(col, vec3(0.25,0.36,0.36), major);

    // sensor footprint + radar sweep under the drone
    vec2 dp = p - uDrone.xz;
    float d = length(dp*vec2(1.0,1.25));
    float foot = smoothstep(2.6, 0.2, d);
    float ang = atan(dp.y, dp.x);
    float sweep = pow(fract(ang/6.28318 - uTime*0.35), 6.0) * foot;
    col += vec3(0.42,0.76,0.71) * (foot*0.10 + sweep*0.28 + minor*foot*0.35);
    float ring = smoothstep(0.05, 0.0, abs(d-2.6)) * 0.5;
    col += vec3(0.42,0.76,0.71) * ring * 0.4;

    // heat where attention is needed
    float hd = length(p - uHeat.xy);
    float pulse = 0.82 + 0.18*sin(uTime*2.6);
    float heat = exp(-hd*hd/(0.9*0.9)) * uHeat.w * pulse;
    float halo = smoothstep(0.08, 0.0, abs(hd - mod(uTime*0.9, 2.2))) * smoothstep(2.2, 0.4, hd) * uHeat.w;
    col = mix(col, ironbow(clamp(heat,0.0,1.0)), clamp(heat*1.2,0.0,0.92));
    col += vec3(0.82,0.08,0.35) * halo * 0.6;

    // fade to the night at the edges
    float vig = smoothstep(30.0, 9.0, length(p*vec2(0.8,1.0)));
    gl_FragColor = vec4(mix(bg*0.7, col, vig), 1.0);
  }
`;

function Ground({ droneRef }) {
  const mat = useRef();
  const uniforms = useMemo(() => {
    const [gx, gz] = P(500, 588);
    return { uTime: { value: 0 }, uDrone: { value: new THREE.Vector3() }, uHeat: { value: new THREE.Vector4(gx, gz + 0.5, 0, 1) } };
  }, []);
  useFrame((s) => {
    uniforms.uTime.value = s.clock.elapsedTime;
    if (droneRef.current) uniforms.uDrone.value.copy(droneRef.current.position);
  });
  return (
    <mesh rotation-x={-Math.PI / 2} position={[0, 0, 0]}>
      <planeGeometry args={[90, 90, 1, 1]} />
      <shaderMaterial ref={mat} vertexShader={groundVert} fragmentShader={groundFrag} uniforms={uniforms} />
    </mesh>
  );
}

function Block({ points, height, color = "#2a4148" }) {
  const geo = useMemo(() => {
    const shape = new THREE.Shape(points.map(([x, y]) => { const [a, b] = P(x, y); return new THREE.Vector2(a, -b); }));
    const g = new THREE.ExtrudeGeometry(shape, { depth: height, bevelEnabled: false });
    g.rotateX(-Math.PI / 2);
    return g;
  }, [points, height]);
  const edges = useMemo(() => new THREE.EdgesGeometry(geo), [geo]);
  return (
    <group>
      <mesh geometry={geo}><meshStandardMaterial color={color} roughness={0.85} metalness={0.05} emissive="#0f1a1e" /></mesh>
      <lineSegments geometry={edges}><lineBasicMaterial color="#9fe0d0" transparent opacity={0.7} /></lineSegments>
    </group>
  );
}

function Wall() {
  const segs = [[[440, 600], [60, 600]], [[60, 600], [60, 40]], [[60, 40], [960, 40]], [[960, 40], [960, 600]], [[960, 600], [560, 600]]];
  return segs.map(([a, b], i) => {
    const [x1, z1] = P(...a), [x2, z2] = P(...b);
    const len = Math.hypot(x2 - x1, z2 - z1);
    return (
      <mesh key={i} position={[(x1 + x2) / 2, 0.22, (z1 + z2) / 2]} rotation-y={-Math.atan2(z2 - z1, x2 - x1)}>
        <boxGeometry args={[len, 0.44, 0.1]} />
        <meshStandardMaterial color="#2c444a" />
      </mesh>
    );
  });
}

function Person({ x, y }) {
  const [px, pz] = P(x, y);
  const g = useRef();
  useFrame((s) => { if (g.current) g.current.rotation.y = Math.sin(s.clock.elapsedTime * 0.6) * 0.6; });
  return (
    <group ref={g} position={[px, 0, pz + 0.5]}>
      <mesh position={[0, 0.33, 0]}><capsuleGeometry args={[0.1, 0.42, 4, 10]} /><meshStandardMaterial color="#0b1316" emissive="#d1145a" emissiveIntensity={0.25} /></mesh>
      <mesh position={[0, 0.72, 0]}><sphereGeometry args={[0.1, 12, 12]} /><meshStandardMaterial color="#0b1316" emissive="#f0912a" emissiveIntensity={0.3} /></mesh>
    </group>
  );
}

function Car({ x, y, rot = 0 }) {
  const [px, pz] = P(x, y);
  return (
    <group position={[px, 0, pz]} rotation-y={rot}>
      <mesh position={[0, 0.2, 0]}><boxGeometry args={[0.95, 0.3, 0.46]} /><meshStandardMaterial color="#1f3a44" roughness={0.5} metalness={0.4} /></mesh>
      <mesh position={[-0.05, 0.42, 0]}><boxGeometry args={[0.5, 0.2, 0.42]} /><meshStandardMaterial color="#284a55" roughness={0.3} metalness={0.5} /></mesh>
    </group>
  );
}

function Drone({ droneRef, reduced }) {
  const rotors = useRef([]);
  const navR = useRef(), navG = useRef();
  const curve = useMemo(() => {
    const pts = [[500, 520], [780, 520], [880, 300], [850, 120], [470, 110], [140, 220], [120, 430], [270, 470], [500, 560]]
      .map(([x, y]) => { const [a, b] = P(x, y); return new THREE.Vector3(a, 3.1, b); });
    return new THREE.CatmullRomCurve3(pts, true, "catmullrom", 0.4);
  }, []);
  const tmp = useMemo(() => new THREE.Vector3(), []);
  useFrame((s, dt) => {
    const t = reduced ? 0.02 : (s.clock.elapsedTime * 0.018) % 1;
    const pos = curve.getPointAt(t);
    const ahead = curve.getPointAt((t + 0.004) % 1);
    const d = droneRef.current;
    if (!d) return;
    d.position.copy(pos);
    d.position.y += Math.sin(s.clock.elapsedTime * 1.7) * 0.06;
    tmp.subVectors(ahead, pos);
    d.rotation.y = Math.atan2(-tmp.z, tmp.x);
    d.rotation.z = -0.12;
    rotors.current.forEach((r) => r && (r.rotation.y += dt * 40));
    const blink = Math.sin(s.clock.elapsedTime * 6) > 0.6 ? 2.5 : 0.2;
    if (navR.current) navR.current.emissiveIntensity = blink;
    if (navG.current) navG.current.emissiveIntensity = 2.7 - blink;
  });
  const arms = [[0.5, 0.5], [0.5, -0.5], [-0.5, 0.5], [-0.5, -0.5]];
  return (
    <group ref={droneRef}>
      <mesh><boxGeometry args={[0.42, 0.12, 0.3]} /><meshStandardMaterial color="#dce5dd" roughness={0.4} metalness={0.3} /></mesh>
      <mesh position={[0.24, -0.1, 0]}><sphereGeometry args={[0.07, 12, 12]} /><meshStandardMaterial color="#0b1316" /></mesh>
      {arms.map(([x, z], i) => (
        <group key={i}>
          <mesh position={[x / 2, 0, z / 2]} rotation-y={Math.atan2(-z, x)}><boxGeometry args={[0.72, 0.04, 0.05]} /><meshStandardMaterial color="#b4c2b9" /></mesh>
          <mesh position={[x, 0.05, z]}><cylinderGeometry args={[0.05, 0.05, 0.08, 10]} /><meshStandardMaterial color="#33444a" /></mesh>
          <mesh ref={(el) => (rotors.current[i] = el)} position={[x, 0.1, z]}><boxGeometry args={[0.5, 0.008, 0.05]} /><meshBasicMaterial color="#dce5dd" transparent opacity={0.55} /></mesh>
        </group>
      ))}
      <mesh position={[-0.21, 0, 0.12]}><sphereGeometry args={[0.03, 8, 8]} /><meshStandardMaterial ref={navR} color="#ff4d4d" emissive="#ff3b3b" /></mesh>
      <mesh position={[-0.21, 0, -0.12]}><sphereGeometry args={[0.03, 8, 8]} /><meshStandardMaterial ref={navG} color="#5dffb0" emissive="#5dffb0" /></mesh>
      {/* sensor cone */}
      <mesh position={[0, -1.55, 0]}>
        <coneGeometry args={[2.1, 3.1, 48, 1, true]} />
        <meshBasicMaterial color="#9fe0d0" transparent opacity={0.045} side={THREE.DoubleSide} depthWrite={false} blending={THREE.AdditiveBlending} />
      </mesh>
    </group>
  );
}

function Rig({ reduced }) {
  const { camera, pointer } = useThree();
  useFrame((s) => {
    const a = (reduced ? 0 : s.clock.elapsedTime * 0.025) + 0.55;
    const r = 19;
    camera.position.x += (Math.sin(a) * r + pointer.x * 1.6 - camera.position.x) * 0.04;
    camera.position.z += (Math.cos(a) * r - camera.position.z) * 0.04;
    camera.position.y += (10.5 + pointer.y * 1.0 - camera.position.y) * 0.04;
    camera.lookAt(1.5, 0, 0.5);
  });
  return null;
}

export default function Hero3D({ reduced = false }) {
  const droneRef = useRef();
  return (
    <Canvas dpr={[1, 1.75]} camera={{ position: [12, 10.5, 15], fov: 36, near: 0.1, far: 200 }}
      gl={{ antialias: true, powerPreference: "high-performance" }} onCreated={({ gl }) => gl.setClearColor("#0f1a1e")}>
      <fog attach="fog" args={["#0f1a1e", 22, 48]} />
      <hemisphereLight args={["#9fb9bb", "#0f1a1e", 1.4]} />
      <directionalLight position={[-8, 14, 6]} intensity={2.2} color="#cfe0e6" />
      <directionalLight position={[10, 6, -8]} intensity={0.6} color="#6cc2b4" />
      <pointLight position={[P(500, 588)[0], 1.2, P(500, 588)[1] + 0.6]} color="#f0582a" intensity={4} distance={4} />
      <Ground droneRef={droneRef} />
      <Wall />
      <Block points={[[390, 232], [700, 232], [700, 300], [742, 300], [742, 372], [390, 372]]} height={1.5} />
      <Block points={[[188, 350], [340, 350], [340, 450], [188, 450]]} height={0.95} color="#24393f" />
      <Block points={[[800, 78], [900, 78], [900, 158], [800, 158]]} height={0.7} color="#24393f" />
      <Car x={470} y={500} rot={Math.PI / 2} />
      <Car x={820} y={540} />
      <Person x={500} y={588} />
      <Drone droneRef={droneRef} reduced={reduced} />
      <Rig reduced={reduced} />
    </Canvas>
  );
}
