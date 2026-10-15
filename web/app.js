import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); }

const API = async (path, body) => {
  const r = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)} : undefined);
  if (!r.ok) throw new Error(path + ' ' + r.status);
  return r.json();
};

const canvas = document.getElementById('gl');
let currentAssembly = 'ASM-ENGINE-BAY-01';
let lastDiff = null;
let lastProposedPlacements = null;
const renderer = new THREE.WebGLRenderer({canvas, antialias:true});
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0f17);
const camera = new THREE.PerspectiveCamera(45, 2, 0.1, 10000);
camera.position.set(260, 170, 320);
const controls = new OrbitControls(camera, canvas);
scene.add(new THREE.AmbientLight(0xffffff, 0.6));
const dl = new THREE.DirectionalLight(0xffffff, 1.2); dl.position.set(1,2,1.5); scene.add(dl);
scene.add(new THREE.GridHelper(1200,60,0x223047,0x182236));
const group = new THREE.Group(); scene.add(group);
const raycaster = new THREE.Raycaster();
const mouse = new THREE.Vector2();
let parts = []; // {id,mesh,assembly,removed}
const gltfLoader = new GLTFLoader();
const glbTemplates = new Map(); // component id -> THREE.Object3D template, or null if unavailable

function partAt(obj){
  // Returns the component id string. Never read Object3D .id directly:
  // that is a Three.js internal numeric handle and shadows userData.id.
  let o=obj;
  while(o){ if(o.userData && o.userData.id) return o.userData.id; o=o.parent; }
  return null;
}

function resize(){const w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();}
new ResizeObserver(resize).observe(canvas); resize();
(function loop(){ requestAnimationFrame(loop); controls.update(); renderer.render(scene,camera);})();

document.getElementById('overlay').textContent = 'rotate / zoom / pan - hover or click - read-only viewer';
const statusEl = document.getElementById('overlay');
canvas.addEventListener('mousemove', (e)=>{
  const r=canvas.getBoundingClientRect();
  mouse.x=((e.clientX-r.left)/r.width)*2-1;
  mouse.y=-((e.clientY-r.top)/r.height)*2+1;
  raycaster.setFromCamera(mouse,camera);
  const hits=raycaster.intersectObjects(parts.map(p=>p.mesh), true);
  if(hits.length){
    const pid=partAt(hits[0].object);
    if(pid) document.getElementById('hoverinfo').textContent = `${componentMap[pid]?.entry?.label || pid} - click for details`;
  } else document.getElementById('hoverinfo').textContent = 'hover a component';
});
canvas.addEventListener('click', (e)=>{
  const r=canvas.getBoundingClientRect();
  mouse.x=((e.clientX-r.left)/r.width)*2-1;
  mouse.y=-((e.clientY-r.top)/r.height)*2+1;
  raycaster.setFromCamera(mouse,camera);
  const hits=raycaster.intersectObjects(parts.map(p=>p.mesh), true);
  if(hits.length){
    const pid=partAt(hits[0].object);
    if(pid) inspect(pid);
  }
});

function colorFor(kind){
  return {added:0x4ade80, removed:0xef4444, modified:0xf59e0b, base:0x7fd4ff, proxy:0x94a3b8}[kind] || 0x7fd4ff;
}
function clearParts(){ parts.forEach(p=>group.remove(p.mesh)); parts=[]; group.children.filter(c=>c.isLine).forEach(c=>group.remove(c)); }

function makeBox(id,w,h,d){
  const g=new THREE.BoxGeometry(Math.max(w,1),Math.max(h,1),Math.max(d,1));
  const m=new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:colorFor('base'),metalness:0.2,roughness:0.6}));
  m.userData={id}; m.name=id;
  return m;
}

async function loadComponents(){
  const kb=await API('/api/kb');
  const out={}; for(const e of kb.entries){ if(e.kind==='component'){
    const full=await API('/api/entry?id='+encodeURIComponent(e.id));
    out[e.id]={entry:full.entry, preview:full.preview||null};
  }}
  return out;
}
let componentMap={};

function frameScene(){
  const box=new THREE.Box3().setFromObject(group);
  if(box.isEmpty()) return;
  const c=box.getCenter(new THREE.Vector3());
  const s=Math.max(box.getSize(new THREE.Vector3()).length(),1);
  camera.near=Math.max(s/1000,0.01);
  camera.far=s*20;
  camera.position.set(c.x+s*0.7, c.y+s*0.5, c.z+s*1.1);
  camera.updateProjectionMatrix();
  controls.target.copy(c);
  controls.update();
}

function tintObject(obj, hex){
  obj.traverse(o=>{
    if(o.isMesh){
      if(o.material) o.material=o.material.clone();
      if(o.material) o.material.color.setHex(hex);
    }
  });
}

async function partGeometry(part, entry, state){
  // Real geometry when the bundled preview GLB exists and loads; labelled
  // proxy box (sized from the declared bbox_mm) as an honest fallback.
  const info=componentMap[part];
  const url=info?.preview;
  if(url){
    if(!glbTemplates.has(part)){
      const tpl=await new Promise(res=>{
        gltfLoader.load(url, g=>res(g.scene), undefined, ()=>res(null));
      });
      glbTemplates.set(part, tpl);
    }
    const tpl=glbTemplates.get(part);
    if(tpl){
      const g=tpl.clone(true);
      g.traverse(o=>{
        if(o.isMesh && o.material){
          o.material=o.material.clone();
          // glTF defaults to metallicFactor=1.0; fully metallic materials with no
          // environment map render black. Clamp so bundled geometry stays visible.
          if(o.material.metalness!=null) o.material.metalness=Math.min(o.material.metalness,0.25);
        }
      });
      if(state) tintObject(g, colorFor(state));
      return g;
    }
  }
  const size=info?.entry?.geometry?.bbox_mm||[30,30,30];
  const [w,h,d]=size;
  const mesh=makeBox(part,w,h,d);
  if(state) mesh.material.color.setHex(colorFor(state));
  else if(info?.entry?.provenance?.source?.includes('proxy')) mesh.material.color.setHex(colorFor('proxy'));
  return mesh;
}

async function renderAssembly(asmId, diff, placementsOverride){
  clearParts();
  const full=await API('/api/assembly?id='+encodeURIComponent(asmId));
  const asm=full.assembly;
  const placements=placementsOverride || asm.placements||{};
  const diffMap=new Map();
  if(diff){
    for(const id of diff.added||[]) diffMap.set(id,'added');
    for(const id of diff.removed||[]) diffMap.set(id,'removed');
    for(const m of diff.modified||[]) diffMap.set(m.part,'modified');
  }
  let n=0;
  for(const [part,placement] of Object.entries(placements)){
    const list=Array.isArray(placement)?placement:[placement];
    for(const pl of list){
      const st=diffMap.get(part);
      const mesh=await partGeometry(part, null, st);
      const pos=pl.pos||[0,0,0];
      mesh.position.set(pos[0]||0,pos[2]||0,pos[1]||0);
      const rot=pl.rot||[0,0,0];
      mesh.rotation.set((rot[0]||0)*Math.PI/180,(rot[2]||0)*Math.PI/180,(rot[1]||0)*Math.PI/180);
      mesh.userData.id=part; mesh.name=part;
      group.add(mesh);
      parts.push({id:part,mesh,assembly:asmId});
      n++;
    }
  }
  // edges -> lines
  for(const edge of asm.graph?.edges||[]){
    const a=placements[edge.from], b=placements[edge.to];
    if(!a||!b) continue;
    const pa=Array.isArray(a)?a[0].pos:a.pos, pb=Array.isArray(b)?b[0].pos:b.pos;
    const geom=new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(pa[0],pa[2]||0,pa[1]||0),new THREE.Vector3(pb[0],pb[2]||0,pb[1]||0)]);
    const line=new THREE.Line(geom,new THREE.LineBasicMaterial({color:0x557799}));
    line.userData={edge};
    group.add(line);
  }
  // ghosted removed parts, drawn from the ORIGINAL placement graph
  if(diff && diff.removed && placementsOverride){
    const orig=asm.placements||{};
    for(const part of diff.removed){
      const pl=orig[part]; if(!pl) continue;
      const entry0=componentMap[part]?.entry;
      const [w,h,d]=entry0?.geometry?.bbox_mm||[30,30,30];
      const list=Array.isArray(pl)?pl:[pl];
      for(const p of list){
        const ghost=makeBox(part,w,h,d);
        ghost.material.transparent=true; ghost.material.opacity=0.28;
        ghost.material.color.setHex(colorFor('removed'));
        const pos=p.pos||[0,0,0];
        ghost.position.set(pos[0]||0,pos[2]||0,pos[1]||0);
        group.add(ghost);
        parts.push({id:part,mesh:ghost,assembly:asmId,removed:true});
      }
    }
  }
  frameScene();
  document.getElementById('overlay').textContent = `${asmId} - ${n} parts - read-only`;
  return asm;
}

function inspect(id){
  const entry=componentMap[id]?.entry;
  const box=document.getElementById('inspector');
  if(entry){
    box.innerHTML=`<h3>${esc(entry.label||id)}</h3>
      <p class="tag">${esc(entry.summary||'')}</p>
      <pre class="kb">bbox: ${esc(JSON.stringify(entry.geometry?.bbox_mm))}\nsource: ${esc(entry.provenance?.source)}\nlicense: ${esc(entry.provenance?.license)}\nparams: ${esc(JSON.stringify(entry.parameters||{}))}</pre>`;
  } else {
    box.innerHTML=`<h3>${esc(id)}</h3><pre class="kb">no KB entry available</pre>`;
  }
}

async function listKB(){
  const data=await API('/api/kb');
  document.getElementById('kbstats').textContent=`${data.counts.components} components - ${data.counts.principles} principles - ${data.counts.assemblies} assemblies`;
  const list=document.getElementById('blist'); list.innerHTML='';
  for(const item of data.entries){
    const div=document.createElement('div');
    div.className='item';
    div.innerHTML=`<div>${esc(item.label)}</div><div class="kind">${esc(item.kind)} - ${esc(item.id)}</div>`;
    div.onclick=()=>{ document.querySelectorAll('.item').forEach(e=>e.classList.remove('active')); div.classList.add('active'); select(item); };
    list.appendChild(div);
  }
}

async function select(item){
  const full=await API('/api/entry?id='+encodeURIComponent(item.id));
  if(full.entry?.type==='assembly'){
    await renderAssembly(item.id, null);
    document.getElementById('inspector').innerHTML=`<h3>${esc(full.entry.label||item.id)}</h3><pre class="kb">${esc(full.entry.summary||'')}\ninstall: ${esc((full.entry.graph?.install_order||[]).join(' -> '))}\nchecks: ${esc((full.entry.checks||[]).map(c=>c.id+' ('+c.status+')').join(', '))}</pre>`;
  } else if(full.entry?.type==='component'){
    document.getElementById('inspector').innerHTML=`<h3>${esc(full.entry.label||item.id)}</h3><pre class="kb">${esc(full.entry.summary||'')}\nbbox: ${esc(JSON.stringify(full.entry.geometry?.bbox_mm))}</pre>`;
    if(full.preview) showSingle(full.preview);
  } else {
    document.getElementById('inspector').innerHTML=`<h3>${esc(full.entry?.label||item.id)}</h3><pre class="kb">${esc(full.entry?.summary||'')}</pre>`;
  }
}

function showSingle(url){
  // present single preview as before, but main scene keeps last assembly
}

let playing=false, angle=0;
function animate(){
  if(!playing) return;
  angle=(angle+2)%360;
  for(const p of parts){
    if(p.removed) continue;
    if(/propeller|shaft|gear|pulley/i.test(p.id)){
      p.mesh.rotation.z=angle*Math.PI/180;
      p.mesh.rotation.y=angle*Math.PI/180;
    } else if(/link|lever|coupler/i.test(p.id)){
      p.mesh.rotation.z=Math.sin(angle*Math.PI/180)*0.35;
    }
  }
  requestAnimationFrame(animate);
}
document.getElementById('play').onclick=()=>{ playing=true; animate(); };
document.getElementById('pause').onclick=()=>{ playing=false; };
document.getElementById('reset').onclick=()=>{ playing=false; angle=0; parts.forEach(p=>p.mesh.rotation.z=0); };

function tempColor(t){
  const min=20, max=120;
  const f=Math.max(0,Math.min(1,(t-min)/(max-min)));
  if(f<0.5) return new THREE.Color(0x3b82f6).lerp(new THREE.Color(0x22c55e),f*2).getHex();
  return new THREE.Color(0x22c55e).lerp(new THREE.Color(0xef4444),(f-0.5)*2).getHex();
}
async function runThermal(scenario){
  const res=await API('/api/sim',{assembly:currentAssembly, rated_power_kw:60});
  const s=res.scenarios[scenario];
  const comps=res.components?.[scenario]||{};
  for(const p of parts){
    if(p.removed) continue;
    const c=comps[p.id];
    const hex=c ? tempColor(c.temperature_c) : 0x64748b;
    if(p.mesh.isMesh) p.mesh.material.color.setHex(hex);
    else tintObject(p.mesh, hex);
  }
  document.getElementById('legend').innerHTML=`<b>Thermal ${esc(scenario)}</b> (estimate, lumped-capacitance) 20°C → 120°C<br>${Object.entries(comps).map(([k,v])=>`${esc(k)}: ${v.temperature_c}°C`).join(' · ')}`;
  document.getElementById('reply').innerHTML=`<pre class="kb">[${s.label}] ${scenario}: steady-state ${s.steady_state_c}°C, rise ${s.temperature_rise_c}°C, tau ${s.time_constant_s}s, loss ${s.power_loss_kw} kW\nwarnings: ${esc((s.warnings||[]).join('; '))}\n${esc(s.model)}</pre>`;
}

async function runPrompt(){
  const q=document.getElementById('prompt').value.trim();
  if(!q) return;
  const reply=document.getElementById('reply'); reply.innerHTML='<span class="tag">thinking...</span>';
  const res=await API('/api/agent',{prompt:q});
  let html=`<div><b>answer</b> [${esc(res.label)}]</div><div style="margin:6px 0">${esc(res.answer)}</div>`;
  if(res.citations) html+=`<div class="tag">cites: ${esc(res.citations.join(', '))}</div>`;
  if(res.open_items) html+=`<div class="label-open" style="font-size:12px">human must verify: ${esc(res.open_items.join('; '))}</div>`;
  if(res.validation?.results) html+=`<pre class="kb">${res.validation.results.map(r=>`[${r.pass===true?'PASS':(r.pass===null?'OPEN':'FAIL')}] ${r.check||r.rule}: ${r.detail}`).join('\n')}</pre>`;
  reply.innerHTML=html;
  if(res.assembly){ await configureAndShow(res.assembly); }
}
async function configureAndShow(asmId, answers){
  currentAssembly=asmId;
  await renderAssembly(asmId,null);
  if(!answers){
    const iv=await API('/api/interview?assembly='+encodeURIComponent(asmId));
    const r=document.getElementById('reply');
    let html='<div class="tag">Missing inputs — answer up to five focused questions:</div>';
    for(const s of iv.slots){
      html+=`<div class="field"><label>${esc(s.name)} (${esc(s.unit||'')}) — ${esc(s.why)}</label>`;
      if(s.type==='enum') html+=`<select data-slot="${esc(s.name)}">`+s.options.map(o=>`<option${o===s.default?' selected':''}>${esc(o)}</option>`).join('')+`</select>`;
      else html+=`<input data-slot="${esc(s.name)}" type="number" value="${esc(s.default!=null?s.default:'')}">`;
      html+='</div>';
    }
    html+='<button class="btn" id="applyAnswers">Apply answers</button>';
    r.innerHTML=html;
    document.getElementById('applyAnswers').onclick=()=>{
      const a={};
      document.querySelectorAll('[data-slot]').forEach(el=>{a[el.dataset.slot]=el.value;});
      configureAndShow(asmId,a);
    };
    return;
  }
  const cfg=await API('/api/configure',{assembly:asmId,answers});
  lastDiff=cfg.diff;
  lastProposedPlacements=cfg.proposed_placements;
  await renderAssembly(asmId,lastDiff,lastProposedPlacements);
  const r=document.getElementById('reply');
  const d=cfg.diff;
  r.innerHTML+=`<pre class="kb">label: ${cfg.label}\ndiff: added [${d.added.join(',')||'none'}] removed [${d.removed.join(',')||'none'}] modified [${d.modified.map(m=>m.part).join(',')||'none'}]\naccepted swaps: ${cfg.accepted_swaps.join('; ')||'none'}\nrefused swaps: ${cfg.refused_swaps.map(x=>x.reason).join('; ')||'none'}</pre>`;
}

componentMap=await loadComponents();
listKB();
await renderAssembly(currentAssembly,null);

async function uploadImage(){
  const f=document.getElementById('imgfile').files[0]; if(!f) return;
  const rd=new FileReader();
  rd.onload=async ()=>{
    const b64=rd.result.split(',')[1];
    const r=await API('/api/upload',{filename:f.name,data_base64:b64});
    document.getElementById('reply').innerHTML=`<pre class="kb">image stored: sha256=${r.sha256}, size=${r.size}. ${r.notes}</pre>`;
  };
  rd.readAsDataURL(f);
}
document.getElementById('imgfile').addEventListener('change', uploadImage);

document.getElementById('send').onclick=runPrompt;
document.getElementById('demobtn').onclick=()=>{ document.getElementById('prompt').value='Design an affordable engine installation for this yacht.'; runPrompt(); };
document.getElementById('thermalNom').onclick=()=>runThermal('nominal');
document.getElementById('thermalBest').onclick=()=>runThermal('best');
document.getElementById('thermalAdv').onclick=()=>runThermal('adverse');
document.getElementById('showOriginal').onclick=async()=>{ await renderAssembly(currentAssembly,null); document.getElementById('legend').textContent='ORIGINAL assembly (baseline)'; };
document.getElementById('showProposed').onclick=async()=>{ await renderAssembly(currentAssembly,lastDiff,lastProposedPlacements); document.getElementById('legend').textContent='PROPOSED assembly — green added, red removed, amber modified'; };
