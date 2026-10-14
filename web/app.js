import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); }

const API = async (path, body) => {
  const r = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)} : undefined);
  if (!r.ok) throw new Error(path + ' ' + r.status);
  return r.json();
};

const canvas = document.getElementById('gl');
let currentAssembly = 'ASM-ENGINE-BAY-01';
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
let parts = []; // {id,mesh,assembly}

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
  const hits=raycaster.intersectObjects(parts.map(p=>p.mesh));
  if(hits.length){
    const p=parts.find(x=>x.mesh===hits[0].object);
    document.getElementById('hoverinfo').textContent = `${p.id} - click for details`;
  } else document.getElementById('hoverinfo').textContent = 'hover a component';
});
canvas.addEventListener('click', (e)=>{
  const r=canvas.getBoundingClientRect();
  mouse.x=((e.clientX-r.left)/r.width)*2-1;
  mouse.y=-((e.clientY-r.top)/r.height)*2+1;
  raycaster.setFromCamera(mouse,camera);
  const hits=raycaster.intersectObjects(parts.map(p=>p.mesh));
  if(hits.length){
    const p=parts.find(x=>x.mesh===hits[0].object);
    inspect(p.id);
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
    out[e.id]=full.entry;
  }}
  return out;
}
let componentMap={};

async function renderAssembly(asmId, diff){
  clearParts();
  const full=await API('/api/assembly?id='+encodeURIComponent(asmId));
  const asm=full.assembly;
  const placements=asm.placements||{};
  const diffMap=new Map();
  if(diff){
    for(const id of diff.added||[]) diffMap.set(id,'added');
    for(const id of diff.removed||[]) diffMap.set(id,'removed');
    for(const m of diff.modified||[]) diffMap.set(m.part,'modified');
  }
  let n=0;
  for(const [part,placement] of Object.entries(placements)){
    const entry=componentMap[part];
    const list=Array.isArray(placement)?placement:[placement];
    const size=entry?.geometry?.bbox_mm||[30,30,30];
    const [w,h,d]=size;
    for(const pl of list){
      const mesh=makeBox(part,w,h,d);
      const pos=pl.pos||[0,0,0];
      mesh.position.set(pos[0]||0,pos[2]||0,pos[1]||0);
      const rot=pl.rot||[0,0,0];
      mesh.rotation.set((rot[0]||0)*Math.PI/180,(rot[2]||0)*Math.PI/180,(rot[1]||0)*Math.PI/180);
      const st=diffMap.get(part);
      if(st) mesh.material.color.setHex(colorFor(st));
      else if(entry?.provenance?.source?.includes('proxy')) mesh.material.color.setHex(colorFor('proxy'));
      mesh.userData.id=part;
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
  document.getElementById('overlay').textContent = `${asmId} - ${n} parts - read-only`;
  return asm;
}

function inspect(id){
  const entry=componentMap[id];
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

function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); }

// wrap esc defined before use? function hoisting yes.

let playing=false, angle=0;
function animate(){ if(!playing) return; angle=(angle+2)%360; const meshes=parts.filter(p=>p.id.includes('propeller')); for(const p of meshes) p.mesh.rotation.z=angle*Math.PI/180; requestAnimationFrame(animate);}
document.getElementById('play').onclick=()=>{ playing=true; animate(); };
document.getElementById('pause').onclick=()=>{ playing=false; };
document.getElementById('reset').onclick=()=>{ playing=false; angle=0; parts.forEach(p=>p.mesh.rotation.z=0); };

async function runThermal(scenario){
  const res=await API('/api/sim',{assembly:currentAssembly, rated_power_kw:60});
  const s=res.scenarios[scenario];
  const avg=s.steady_state_c;
  for(const p of parts) p.mesh.material.color.setHex(avg>=100?0xef4444:avg>=85?0xf59e0b:0x7fd4ff);
  document.getElementById('reply').innerHTML=`<pre class="kb">[${s.label}] ${scenario}: steady-state ${s.steady_state_c} C, rise ${s.temperature_rise_c} C, tau ${s.time_constant_s} s, loss ${s.power_loss_kw} kW\nwarnings: ${esc((s.warnings||[]).join('; '))}\n${esc(s.model)}</pre>`;
}

async function runPrompt(){
  const q=document.getElementById('prompt').value.trim();
  if(!q) return;
  const reply=document.getElementById('reply'); reply.innerHTML='<span class="tag">thinking...</span>';
  const res=await API('/api/agent',{prompt:q});
  let html=`<div><b>answer</b> [${esc(res.label)}]</div><div style="margin:6px 0">${esc(res.answer)}</div>`;
  if(res.citations) html+=`<div class="tag">cites: ${esc(res.citations.join(', '))}</div>`;
  if(res.open_items) html+=`<div class="label-open" style="font-size:12px">human must verify: ${esc(res.open_items.join('; '))}</div>`;
  if(res.validation?.results) html+=`<pre class="kb">${res.validation.results.map(r=>`[${r.pass===true?'PASS':(r.pass===null?'OPEN':'FAIL')}] ${r.check}: ${r.detail}`).join('\n')}</pre>`;
  reply.innerHTML=html;
  if(res.assembly){ await configureAndShow(res.assembly); }
}
async function configureAndShow(asmId){
  currentAssembly=asmId;
  await renderAssembly(asmId,null);
  const cfg=await API('/api/configure',{assembly:asmId,answers:{required_power_kw:60,cooling_mode:'sea water',shaft_angle_deg:8,ambient_water_temp_c:25,budget_band:'standard'}});
  await renderAssembly(asmId,cfg.diff);
  const r=document.getElementById('reply');
  const d=cfg.diff;
  r.innerHTML+=`<pre class="kb">diff: added ${d.added.join(',')||'none'}; removed ${d.removed.join(',')||'none'}; modified ${d.modified.map(m=>m.part).join(',')||'none'}\nlabel: ${cfg.label}</pre>`;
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
EOF