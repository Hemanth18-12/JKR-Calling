import { CapsuleGeometry, Group, Mesh, OrthographicCamera, Scene, ShaderMaterial, WebGLRenderer } from "three";

// Stylized glass: a Fresnel rim and reflected studio strips, no texture downloads
// or full-scene transmission passes. Each rib shares one shader program.
const vertexShader = `
varying vec3 n;
varying vec3 point;
void main() {
  n = normalize(normalMatrix * normal);
  vec4 eye = modelViewMatrix * vec4(position,1.);
  point = eye.xyz;
  gl_Position = projectionMatrix * eye;
}`;
const fragmentShader = `
varying vec3 n;
varying vec3 point;
void main() {
  vec3 norm = normalize(n);
  vec3 r = reflect(vec3(0.,0.,-1.),norm);
  float rim = pow(1.-abs(norm.z),2.);
  float key = pow(max(dot(r,normalize(vec3(-1.,1.,0.6))),0.),10.);
  float strip = pow(clamp(1.-abs(r.x+.54*r.y+.35*r.z),0.,1.),10.);
  float band = smoothstep(-1.,1.,point.x*.22-point.y*.5);
  vec3 tone = mix(vec3(1.,.86,.12),vec3(1.,.54,.035),band);
  vec3 c = tone*(.44+rim*1.45+.23*r.y)+vec3(1.,.94,.71)*(key+.65*strip);
  gl_FragColor = vec4(c,clamp(.54+rim+.46*key+.23*strip,.3,1.));
}`;

export function mountWave(box: HTMLElement, wave: number[]) {
  const renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
  const scene = new Scene();
  const group = new Group();
  scene.add(group);
  const camera = new OrthographicCamera(-6,6,3,-3,.1,50);
  camera.position.z = 12;
  const material = new ShaderMaterial({ vertexShader, fragmentShader, transparent: true, depthWrite: false });
  const ribs = wave.map((height, index) => {
    const rib = new Mesh(new CapsuleGeometry(.42, Math.max(.04,height*.038-.84), 8, 32), material);
    rib.position.x = (index-(wave.length-1)/2)*.62;
    group.add(rib);
    return rib;
  });
  function resize() {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio,1.5));
    renderer.setSize(box.clientWidth,box.clientHeight,false);
  }
  resize();
  const observer = new ResizeObserver(resize);
  observer.observe(box);
  let previous = -100;
  let frame = 0;
  function draw(time: number) {
    frame = requestAnimationFrame(draw);
    if (time-previous < 33) return;
    previous = time;
    const t = time/1000;
    const active = box.dataset.speaking === "true";
    group.rotation.set(.08*Math.sin(t), -.26+.13*Math.sin(t*.6), .12+.04*Math.cos(t*.5));
    group.position.y = Math.sin(t*.75)*.1;
    ribs.forEach((rib,i) => {
      rib.scale.y = 1 + (active ? .17 : .05)*Math.sin(t*(active ? 9 : 1.6)+i*.76);
      rib.position.z = .32*Math.sin(i*.62+t*.65);
      rib.rotation.x = .24*Math.cos(t*.47+i*.48);
    });
    renderer.render(scene,camera);
  }
  function dispose() {
    cancelAnimationFrame(frame);
    observer.disconnect();
    ribs.forEach(rib => rib.geometry.dispose());
    material.dispose();
    renderer.domElement.remove();
    renderer.dispose();
  }
  renderer.domElement.addEventListener("webglcontextlost",dispose,{ once:true });
  box.appendChild(renderer.domElement);
  draw(performance.now());
  return dispose;
}
