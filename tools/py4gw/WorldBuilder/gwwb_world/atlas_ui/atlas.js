"use strict";
const $ = id => document.getElementById(id);
const db = JSON.parse($("data").textContent);
const visits = db.visits, findings = db.analysis;
const annotations = new Map();
const reviewBook = makeReviewBook();
const replay = makeRichReplay();
const kinds = {
  npc: ["PNJ et miniatures", "●", "#80efcf"],
  enemy: ["Ennemis", "◆", "#ff947a"],
  gadget: ["Objets", "■", "#ffce7e"],
  dialogue: ["Dialogues", "✦", "#d0b8ff"]
};
const states = {active:"active", completed:"terminée", absent:"absente", unknown:"inconnue"};
const canvas = $("surface"), ctx = canvas.getContext("2d");
const terrain = document.createElement("canvas");
let id, visit, mesh, tab = "movement", frame = 0, at = 0, running = false, previous;
let width, height, dpr, bounds, scale, zoom = 1, angle = 0, pitch = 0, px = 0, py = 0;
let cache = false, drag, dots = [], track = null, plane = "all", meshLabel = "";
let drawing=false, stroke=null, raster=null, pointer=null;
const sketches=[];
const currentMap=()=>Number($("map").value);
const maps = Array.from(new Set([...visits.map(v=>v.map_id), ...db.missing.map(j=>j[0])]));
const number = n => n == null ? "Inconnu" : String(n);
const fmt = ms => String(Math.floor(ms / 60000)).padStart(2,"0") + ":" +
    (Math.floor(ms / 1000) % 60).toString().padStart(2,"0") + "." + Math.floor(ms%1000/100);
const ref = (v,i) => "C" + v.context + " · Visite " + v.slot + " · " + fmt(v.samples[i].t_ms);

function add(parent,tag,text,cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  parent.append(el);
  return el;
}
function action(parent,text,fn,cls) {
  const b = add(parent,"button",text,cls);
  b.onclick = fn;
  return b;
}
function options(select,items) {
  select.replaceChildren(...items.map(([value,name])=>new Option(name,String(value))));
}
function press(b,on){ b.setAttribute("aria-pressed",String(on)); }
function matches(o) { return plane === "all" || plane === String(o.plane); }
function mapItems(key) { return findings[key].filter(row=>row.map_id===Number($("map").value)); }

$("source").textContent = db.source === "synthetic" ? "Simulation" : "Archive locale";
$("progress").max = db.planned || 1;
$("progress").value = visits.length;
$("percent").textContent = visits.length+" / "+db.planned;
$("unseen").textContent = db.missing.length ? db.missing.length + " à déposer" : "Aucune visite en attente";
options($("map"),maps.length ? maps.map(m=>[m,"Carte "+m]) : [["","Plan vide"]]);
$("map").disabled = !maps.length;

function list() {
  const nav = $("visits");
  nav.replaceChildren();
  let count=0;
  visits.forEach((v,i)=>{
    if(v.map_id!==Number($("map").value)) return;
    count++;
    const [label,symbol,color]=kinds[v.category];
    const b=action(nav,"",()=>{
      openVisit(i,0,null,tab==="coverage");
      nav.querySelector('[aria-pressed=true]').focus();
    });
    press(b,i===id);
    add(b,"span",symbol,"shape").style.setProperty("--c",color);
    const block=add(b,"span");
    add(block,"strong",label);
    add(block,"small","Contexte "+v.context+" · N° "+v.slot);
  });
  for (const [m,k,c,s] of db.missing) if (m===Number($("map").value)){
    const b=action(nav,"",()=>{});
    b.disabled=true;
    add(b,"span","○","shape").style.setProperty("--c","#bdccd2");
    const text=add(b,"span");
    add(text,"strong",kinds[k][0]);
    add(text,"small","À visiter · C"+c+" · N° "+s);
  }
  $("count").textContent=String(count);
}

function openVisit(index, sample=0, focus=null, keepTab=false) {
  pause();
  id=index; visit=visits[id]; frame=sample; track=focus; plane="all";
  if(visit) $("map").value=String(visit.map_id);
  drawing=false;stroke=null;raster=null;pointer=null;
  mesh=db.meshes[currentMap()] || {vertices:[],faces:[]};
  if(mesh.png){
    const img=new Image();
    raster=img;
    img.onload=img.onerror=()=>{if(raster===img){cache=false;paint();}};
    img.src=mesh.png;
  }
  const empty=!visit&&!mesh.filehash;
  $("empty").hidden=!empty;
  document.querySelector(".legend").hidden=empty;
  $("tip").hidden=true;
  for(const key of ["plus","minus","center","flat","draw"]) $(key).disabled=empty;
  $("undo").disabled=true;
  $("relief").disabled=!visit&&!mesh.vertices.length;
  for(const key of ["plane","speed","trails","track"]) $(key).disabled=!visit;
  list();
  const planes=new Set(), tracks=new Map();
  let xmin=Infinity, xmax=-Infinity, ymin=Infinity, ymax=-Infinity, zmin=Infinity, zmax=-Infinity;
  function extend(x,y,z,p) {
    xmin=Math.min(xmin,x); xmax=Math.max(xmax,x);
    ymin=Math.min(ymin,y); ymax=Math.max(ymax,y);
    if(z!=null){zmin=Math.min(zmin,z);zmax=Math.max(zmax,z);}
    if(p!==undefined)planes.add(p);
  }
  for(const [x,y,z] of mesh.vertices) extend(x,y,z);
  for(const box of [mesh.bounds,mesh.png&&mesh.raster_bounds])if(box){
    extend(box[0],box[1],null);extend(box[2],box[3],null);
  }
  for(const s of visit?.samples||[]) for(const o of s.observations) {
    extend(o.x,o.y,o.z==null?null:o.z*(mesh.z_sign??1),o.plane);
    tracks.set(o.local_id,o.model_id);
  }
  if(!isFinite(zmin)) zmax=zmin=0;
  // Tiny synthetic encounters otherwise put several tracks on the same pixel.
  const span=Math.max(visit?.rich?.length&&!mesh.filehash?1:200,xmax-xmin,ymax-ymin);
  bounds={x:xmin/2+xmax/2,y:ymin/2+ymax/2,w:Math.max(span*.4,xmax-xmin),
    h:Math.max(span*.4,ymax-ymin),zmin,zmax};
  options($("plane"),[["all","Tous les plans"],...Array.from(planes,p=>[String(p),"Plan "+number(p)])]);
  options($("track"),[["all","Tous · "+tracks.size],...Array.from(tracks,([k,m])=>[k,"N° "+k+" · "+number(m)])]);
  $("track").value=track==null ? "all":String(track);
  $("rich-tab").hidden=!visit?.rich?.length;
  replay.reset();
  if(!keepTab || (tab==="rich" && $("rich-tab").hidden))
    tab=visit?.rich?.length?"rich":visit?.category==="dialogue"?"dialogues":"movement";
  $("scrub").max=String(visit?.duration_ms||0);
  home();
  seek(visit?.samples[sample].t_ms||0,sample);
}

function card(label,title,body,observed=false) {
  const el=add($("analysis"),"article",undefined,observed?"observed":"");
  add(el,"small",label);
  add(el,"h3",title);
  if(body) add(el,"p",body);
  return el;
}
function jump(e,local=null) {
  openVisit(e.visit,e.sample,local,true);
  canvas.focus({preventScroll:true});
  if(innerWidth<=930) canvas.scrollIntoView({block:"center"});
}
function evidence(el,item) {
  const seen=new Set();
  for(const e of item.evidence) {
    if(seen.has(e.visit))continue;
    seen.add(e.visit);
    const v=visits[e.visit];
    action(el,ref(v,e.sample),()=>jump(e,e.local_id??e.members?.[0]??item.local_id??null));
  }
}
function annotate(el, item, event) {
  const {origin,following,target,context_known}=event;
  const key=origin.visit+"-"+origin.sample;
  const line=add(el,"div",undefined,"manual");
  add(line,"p","Choix non confirmé"+(context_known?"":" · contexte de quête inconnu"));
  action(line,fmt(origin.t_ms)+" → dialogue "+target,()=>jump(following,following.local_id));
  const label=add(line,"label","Hypothèse manuelle");
  const menu=add(label,"select");
  options(menu,[["","Choix inconnu"],...item.choices.map(c=>[c.id,c.text??"Choix "+c.id])]);
  menu.value=String(annotations.get(key)?.choice??"");
  menu.onchange=()=>{
    const choice=item.choices.find(c=>String(c.id)===menu.value);
    if(choice) annotations.set(key,{...event,dialogue:item.id,choice:choice.id,sha256:db.digests[origin.visit]});
    else annotations.delete(key);
    status.textContent=message();
  };
  const message=()=>annotations.has(key)?"À vérifier · exporter l’analyse pour conserver ce choix.":"";
  const status=add(line,"p",message());
}
function inspect() {
  const pane=$("analysis");
  document.querySelectorAll("[data-tab]").forEach(b=>press(b,tab===b.dataset.tab));
  $("scope").textContent=visit?"Carte "+visit.map_id:"";
  $("rich-strip").hidden=tab!=="rich";
  if(tab==="rich")return replay.show(pane);
  pane.replaceChildren();
  const sample=seek.before?null:visit?.samples[frame];
  const rows=sample?.observations.filter(o=>matches(o))||[];
  if(tab==="movement" && visit) {
    const o=track==null?rows[0]:rows.find(o=>o.local_id===track);
    if(o) {
      const el=card("Observation · "+fmt(sample.t_ms),"Repère "+o.local_id+" · Modèle "+number(o.model_id),"",true);
      const dl=add(el,"dl");
      for(const [k,v] of [["X",o.x],["Y",o.y],["Altitude",o.z],["Plan",o.plane]]) {
        add(dl,"dt",k); add(dl,"dd",number(v));
      }
      add(el,"p","Visite "+visit.slot+" · Échantillon "+(frame+1));
      const info=add(el,"details");
      add(info,"summary","Provenance");
      add(info,"p","Unités source · SHA-256 "+db.digests[id]);
    } else card("Observation","Repère non observé","La visibilité ou la sélection peut avoir changé.",true);
    for(const item of mapItems("patrols")){
      const el=card("Hypothèse · "+item.loops+" boucles",item.title,item.detail);
      evidence(el,item);
      action(el,"Fin du parcours",()=>jump(item.evidence.at(-1),item.local_id));
      reviewBook.cardButton(el,item);
    }
    for(const item of mapItems("groups")){
      const el=card("Première vue · V"+visits[item.visit].slot,item.title,item.detail);
      add(el,"p","Modèles "+item.models.join(" · "));
      reviewBook.cardButton(el,item);
      evidence(el,item);
    }
  } else if(tab==="dialogues"){
    for(const item of mapItems("dialogues")){
      const el=card("Contexte "+item.context,item.title,"",true);
      add(el,"blockquote",item.text??"Texte non documenté");
      for(const c of item.choices){
        add(el,"p",c.text??("Choix "+c.id));
        if(!c.targets.length) add(el,"p",c.selected?"Choisi · suite inconnue":"Suite non observée");
        for(const target of c.targets){
          const next=c.evidence.find(e=>visits[e.visit].samples[e.sample].dialogue?.id===target);
          if(next) action(el,"Puis dialogue "+target+" →",()=>jump(next,next.local_id));
        }
      }
      for(const event of item.unassigned) annotate(el,item,event);
      add(el,"p",item.detail); evidence(el,item);
      reviewBook.cardButton(el,item);
    }
  } else if(tab==="conditions"){
    if(visit){
      const el=card("Échantillon courant","Quêtes suivies","",true);
      const quests=sample?.quests;
      if(!quests?.length) add(el,"p",quests?"Aucune quête suivie":"État inconnu");
      for(const q of quests||[]) add(el,"p","N° "+q.id+" · "+states[q.state]);
    }
    for(const item of mapItems("conditions")){
      const el=card("Condition candidate",item.title,item.detail);
      evidence(el,item);
      for(const e of item.counterexamples) action(el,"Contre-exemple · "+fmt(e.t_ms),()=>jump(e));
      reviewBook.cardButton(el,item);
    }
  } else if(tab==="coverage"){
    inspectCoverage();
  } else if(tab==="gaps"){
    for(const item of mapItems("gaps")){
      const el=card("À documenter",item.title,item.detail);
      evidence(el,item);
    }
    for(const [m,k,c,s] of db.missing) if(m===Number($("map").value))
      card("À visiter",kinds[k][0],"Contexte "+c+" · Visite "+s);
  }
  if(!pane.children.length) card("Carte","Aucune preuve disponible","Choisissez une autre carte ou documentez une visite.");
}

function pause(){
  cancelAnimationFrame(animate.request);
  running=false;
  $("play").textContent="▶"; $("play").setAttribute("aria-label","Lire");
}
function seek(time, exact) {
  const samples=visit?.samples||[];
  at=Math.min(Number(visit?.duration_ms||0),Math.max(0,time));
  let lo=0,hi=samples.length;
  while(lo<hi){
    const mid=(lo+hi)>>1;
    if(samples[mid].t_ms<=at)lo=mid+1; else hi=mid;
  }
  const next=exact??Math.max(0,lo-1);
  const changed=next!==frame;
  frame=next;
  const current=samples[frame], after=samples[frame+1];
  const before=!!current&&at<current.t_ms;
  const gap=current && at>current.t_ms && (after?.t_ms??visit.duration_ms)-current.t_ms>findings.thresholds.gap_ms;
  const refresh=changed||gap!==seek.gap||before!==seek.before||exact!==undefined;
  seek.before=before;
  seek.gap=gap;
  $("gap").textContent=before?"Avant la première mesure":gap?"Lacune · dernière mesure":(!current?"":current.t_ms===at?"":"Dernière mesure");
  $("sample").textContent=visit?(before?0:frame+1)+" / "+samples.length:"";
  $("scrub").value=String(at);
  $("time").textContent=fmt(at)+" / "+fmt(visit?.duration_ms||0);
  $("prev").disabled=!frame;
  $("next").disabled=!before&&!after;
  $("play").disabled=$("scrub").disabled=!Number(visit?.duration_ms);
  if(refresh){
    if(exact!==undefined||tab==="movement"||tab==="conditions")inspect();
    paint();
  }
  if(tab==="rich")replay.sync();
}
function animate(now) {
  if(!running)return;
  const delta=(now-previous)*Number($("speed").value);
  previous=now;
  seek(at+delta);
  if(at>=visit.duration_ms)pause();
  else animate.request=requestAnimationFrame(animate);
}
$("play").onclick=()=>{
  if(running){pause();return;}
  if(at>=visit.duration_ms)seek(0,0);
  running=true;previous=performance.now();$("play").textContent="Ⅱ";
  $("play").setAttribute("aria-label","Pause");
  animate.request=requestAnimationFrame(animate);
};
function step(diff){
  const n=seek.before?0:frame+diff;
  if(!visit?.samples[n])return;
  pause();seek(visit.samples[n].t_ms,n);
}
$("prev").onclick=()=>step(-1);
$("next").onclick=()=>step(1);
$("scrub").oninput=()=>{pause();seek(Number($("scrub").value));};
$("map").onchange=()=>openVisit(visits.findIndex(v=>v.map_id===currentMap()),0,null,tab==="coverage");
$("track").onchange=()=>{
  const value=$("track").value;
  track=value==="all"?null:Number.isSafeInteger(Number(value))?Number(value):value;
  inspect();paint();
};
$("plane").onchange=()=>{plane=$("plane").value;stroke=null;inspect();paint();};
$("trails").onchange=paint;
document.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>{
  tab=b.dataset.tab;
  inspect();
  $("analysis").scrollTop=0;
  paint();
});

// Each 5 x 5 window is an explicit inspection area, independent of map
// extents, camera zoom and route interpolation. Positions come from all
// samples of a single map/context/category/plane, not the current frame.
const side=5, radius=(side-1)/2;
let survey=null;
function inspectCoverage(){
  const map=currentMap();
  const layers=db.coverage.layers.filter(row=>row.map_id===map);
  const scope=layers.filter(row=>row.category===visit?.category&&row.context===visit?.context);
  const layer=plane==="all"?scope[0]:scope.find(row=>String(row.plane)===plane);
  if(!layer){
    survey=null;
    card("Couverture","Aucun relevé disponible","Déposez une première visite pour situer les observations.");
  }else{
    const el=card("Couverture · carte "+map,"Secteurs d’observation","",true);
    el.classList.add("survey");
    const label=add(el,"label","Contexte, domaine et plan");
    const filter=add(label,"select");
    filter.id="coverageScope";
    options(filter,layers.map((row,i)=>[i,"C"+row.context+" · "+kinds[row.category][0]+
      " · "+(row.plane==null?"Plan inconnu":"P"+row.plane)]));
    filter.value=String(layers.indexOf(layer));
    filter.onchange=()=>{
      const selected=layers[Number(filter.value)];
      const first=selected.cells[0].evidence[0];
      openVisit(first.visit,first.sample,null,true);
      plane=String(selected.plane);
      $("plane").value=plane;
      inspect();paint();$("coverageScope").focus({preventScroll:true});
    };
    const unknown=scope.find(row=>row.plane==null);
    if(unknown) {
      const warning=add(el,"p","Secteurs avec plan inconnu · "+unknown.cells.length+
        ". Points exclus des plans identifiés.","surveyWarning");
      action(warning,"Vérifier le plan",()=>showWitness(unknown.cells[0].evidence[0]));
    }
    if(layer.plane==null) {
      survey=null;
      add(el,"p","Aucun secteur attribué à cette couche. Le périmètre reste à définir sur un plan connu.");
    }else{
      if(survey?.layer!==layer){
        const {i,j}=layer.cells[0];
        survey={layer,i,j,selected:{i,j},index:new Map(layer.cells.map(cell=>[[cell.i,cell.j].join(),cell]))};
      }
      coverageWindow(el);
    }
  }
  for(const [m,k,c,s] of db.missing)if(m===map)
    card("Visite prévue · aucun dépôt",kinds[k][0],"Contexte "+c+" · Visite "+s+". Secteurs à préciser.");
}
function showWitness(ref){
  tab="movement";
  jump(ref,ref.local_id);
}
function coverageWindow(el){
  const size=db.coverage.cell_size;
  const {layer}=survey;
  const panel=add(el,"div");
  const move=(i,j)=>{
    if(![i,j].every(n=>Number.isSafeInteger((Math.abs(n)+radius+1)*size)))return;
    survey.i=i;survey.j=j;
    survey.selected={i,j};
    refresh();
    paint();
  };
  function refresh(){
    const {i,j,index}=survey;
    panel.replaceChildren();
    const cells=[];
    for(let row=0;row<side;row++)for(let col=0;col<side;col++){
      const x=i+col-radius, y=j+radius-row;
      cells.push(index.get([x,y].join())??{i:x,j:y,evidence:[]});
    }
    survey.cells=cells;
    const found=cells.filter(c=>c.evidence.length>0).length;
    const tally=add(panel,"div",undefined,"surveyCounts");
    tally.id="sectorCounts";
    tally.setAttribute("role","status");
    add(tally,"strong","● "+found+" avec point");
    add(tally,"strong","· "+(cells.length-found)+" à vérifier");
    const grid=add(panel,"div",undefined,"sectorGrid");
    const detail=document.createElement("div");
    detail.className="sectorDetail";
    function select(cell){
      survey.selected=cell;
      [...grid.children].forEach((b,n)=>{
        press(b,cells[n]===cell);
        b.tabIndex=cells[n]===cell?0:-1;
      });
      detail.replaceChildren();
      const x=cell.i*size, y=cell.j*size;
      add(detail,"strong","Secteur ("+cell.i+", "+cell.j+")");
      add(detail,"p","X ["+x+", "+(x+size)+"[   Y ["+y+", "+(y+size)+"[");
      if(!cell.evidence.length)add(detail,"p","Aucun point. Vérifier l’accès avant de prévoir un passage.");
      for(const e of cell.evidence)
        action(detail,"Voir la preuve · "+ref(visits[e.visit],e.sample),()=>showWitness(e));
      action(detail,"Centrer la carte",()=>{
        set3d(false);
        const [u,v]=project(x+size/2,y+size/2,0);
        px=width/2-u;py=height/2-v;cache=false;paint();
        canvas.focus({preventScroll:true});
        if(innerWidth<=930)canvas.scrollIntoView({block:"center"});
      });
    }
    for(const cell of cells){
      const seen=cell.evidence.length>0;
      const b=action(grid,seen?"●":"·",()=>{select(cell);paint();},seen?"withPoint":"");
      b.title="Secteur ("+cell.i+", "+cell.j+") · "+(seen?"avec point":"à vérifier");
      b.setAttribute("aria-label",b.title);
      b.onkeydown=e=>{
        const offset={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
        if(!offset)return;
        e.preventDefault();
        const next=cells.find(c=>c.i===cell.i+offset[0]&&c.j===cell.j+offset[1]);
        if(next){
          select(next);
          grid.querySelector('[aria-pressed=true]').focus();
          paint();
        }
      };
    }
    const controls=add(panel,"div",undefined,"sectorMove");
    for(const [symbol,label,dx,dy] of [["←","Ouest",-1,0],["↑","Nord",0,1],["↓","Sud",0,-1],["→","Est",1,0]]){
      const b=action(controls,symbol,()=>{
        move(i+dx,j+dy);
        panel.querySelector('[aria-label="'+label+'"]').focus({preventScroll:true});
      });
      b.title=label;b.setAttribute("aria-label",label);
    }
    action(controls,"Vue 2D",()=>{
      if(pitch)set3d(false);
      const xy=sourcePoint(width/2,height/2);
      if(!xy)return;
      const [x,y]=xy;
      move(Math.floor(x/size),Math.floor(y/size));
      panel.querySelector(".sectorMove button:last-child").focus({preventScroll:true});
    }).title="Centrer la grille sur la vue 2D";
    panel.append(detail);
    select(cells.find(c=>c.i===survey.selected.i&&c.j===survey.selected.j));
    add(panel,"p",side+" × "+side+" secteurs de "+size+" unités de côté. Un seul décompte par secteur, toutes visites de ce filtre confondues.");
    add(panel,"p","Visibilité et surface accessible inconnues.");
    const outside=layer.cells.find(c=>Math.abs(c.i-i)>radius||Math.abs(c.j-j)>radius);
    if(outside){
      action(panel,"Voir un secteur hors grille · "+(layer.cells.length-found),()=>{
        move(outside.i,outside.j);
        panel.querySelector(".sectorGrid [aria-pressed=true]").focus();
      });
    }
    action(panel,"Exporter ces secteurs",()=>{
      const {map_id,context,category,plane}=layer;
      download("secteurs.json",JSON.stringify({
        version:1,source:db.source,map_id,context,category,plane,cell_size:size,
        bounds:[(i-radius)*size,(j-radius)*size,(i+radius+1)*size,(j+radius+1)*size],
        reachable_cells:null,cells:cells.map(c=>({i:c.i,j:c.j,
          status:c.evidence.length?"observed_point":"to_check",
          evidence:c.evidence.map(e=>({...e,sha256:db.digests[e.visit]}))}))
      },null,2));
    },"primary");
  }
  refresh();
}
function drawCoverage(){
  if(tab!=="coverage"||!survey||pitch)return;
  const size=db.coverage.cell_size;
  ctx.save();
  for(const cell of survey.cells){
    const [x,y]=project(cell.i*size,(cell.j+1)*size,0);
    const sidePx=size*scale;
    if(cell.evidence.length){
      ctx.fillStyle="#69efd438";
      ctx.fillRect(x,y,sidePx,sidePx);
    }
    const active=survey.selected.i===cell.i&&survey.selected.j===cell.j;
    ctx.setLineDash(active||cell.evidence.length?[]:[4,3]);
    ctx.strokeStyle=active?"#ffcd70":cell.evidence.length?"#afffe6bd":"#ecfffe75";
    ctx.lineWidth=active?3:1;
    ctx.strokeRect(x,y,sidePx,sidePx);
    if(cell.evidence.length&&sidePx>32){
      ctx.fillStyle="#97ffe3";
      ctx.beginPath();ctx.moveTo(x+2,y+2);ctx.lineTo(x+13,y+2);ctx.lineTo(x+2,y+13);ctx.fill();
    }
  }
  ctx.restore();
}

// Orthographic projection. Only measured elevations may be placed in 3D.
function project(x,y,z) {
  const u=x-bounds.x,v=y-bounds.y,c=Math.cos(angle),s=Math.sin(angle);
  const a=u*c-v*s, b=u*s+v*c;
  const dz=pitch ? z-(bounds.zmin+bounds.zmax)/2 : 0;
  return [width/2+px+a*scale,height/2+py-(b*Math.cos(pitch)+dz*Math.sin(pitch))*scale,
          dz*Math.cos(pitch)-b*Math.sin(pitch)];
}
// In 3D the inverse would require a known height or a ray/mesh intersection.
function sourcePoint(x,y){
  if(pitch||!scale||(!visit&&!mesh.filehash))return null;
  return [bounds.x+(x-width/2-px)/scale,bounds.y-(y-height/2-py)/scale];
}
const coordinateFormat=new Intl.NumberFormat("fr-FR",{useGrouping:false,maximumFractionDigits:2});
function readCoordinates(){
  const output=$("coordinates");
  const xy=sourcePoint(...(pointer||[width/2,height/2]));
  const label=pointer?"Pointeur":"Centre";
  const text=xy?label+" · X "+coordinateFormat.format(xy[0])+" · Y "+coordinateFormat.format(xy[1]):"";
  if(output.textContent!==text)output.textContent=text;
}
function resize(){
  pointer=null;
  dpr=window.devicePixelRatio||1;
  width=canvas.clientWidth; height=canvas.clientHeight;
  for(const surface of [canvas,terrain]){
    surface.width=Math.round(width*dpr);surface.height=Math.round(height*dpr);
    surface.getContext("2d").setTransform(dpr,0,0,dpr,0,0);
  }
  cache=false;paint();
}
function home(){
  px=py=angle=pitch=0;zoom=1;cache=false;
}
function set3d(on){
  pointer=null;
  if(on){drawing=false;stroke=null;}
  angle=on?-.42:0;pitch=on?.88:0;px=py=0;zoom=1;cache=false;paint();
}
function zoomBy(f){
  zoom=Math.max(.15,Math.min(15,zoom*f));cache=false;paint();
}
$("flat").onclick=()=>set3d(false);
$("relief").onclick=()=>set3d(true);
$("center").onclick=()=>set3d(!!pitch);
$("plus").onclick=()=>zoomBy(1.25);
$("minus").onclick=()=>zoomBy(.8);
function surface(){
  const g=terrain.getContext("2d");
  const surveyed=!!mesh.filehash;
  const fit=Math.min(width/bounds.w,height/bounds.h);
  const fill=Math.max(width/bounds.w,height/bounds.h);
  scale=zoom*(pitch ? fit*.81 : surveyed ? (db.source==="synthetic"&&!mesh.png ? Math.min(fit*1.28,fill*1.01) : fit*.96) : fit*.68);
  g.fillStyle="#0c1e28";g.fillRect(0,0,width,height);
  const units=10**Math.floor(Math.log10(130/scale));
  const size=units*scale;
  if(size>0 && isFinite(size)){
    for(let i=width/2+px-Math.floor((width/2+px)/size)*size;i<width;i+=size){
      g.fillStyle="#b9e8f610";g.fillRect(i,0,1,height);
    }
    for(let j=height/2+py-Math.floor((height/2+py)/size)*size;j<height;j+=size)g.fillRect(0,j,width,1);
  }
  const photo=!pitch&&raster?.naturalWidth;
  if(photo){
    const [left,bottom,right,top]=mesh.raster_bounds;
    const [x,y]=project(left,top,0);
    g.drawImage(raster,x,y,(right-left)*scale,(top-bottom)*scale);
  }
  const pts=photo?[]:mesh.vertices.map(([x,y,z])=>project(x,y,z));
  const faces=photo?[]:pitch?mesh.faces.slice():mesh.faces;
  if(pitch) faces.sort((a,b)=>a.reduce((s,i)=>s+pts[i][2],0)-b.reduce((s,i)=>s+pts[i][2],0));
  const isolines = new Path2D();
  for(const f of faces){
    const [a,b,c]=f.map(n=>pts[n]);
    if([a,b,c].every(p=>p[0]<0)||[a,b,c].every(p=>p[0]>width)||
       [a,b,c].every(p=>p[1]<0)||[a,b,c].every(p=>p[1]>height))continue;
    const [za,zb,zc]=f.map(i=>mesh.vertices[i][2]);
    const avg=(za+zb+zc)/3;
    const t=(avg-bounds.zmin)/Math.max(1,bounds.zmax-bounds.zmin);
    const d=f.map(i=>mesh.vertices[i]);
    const ux=d[1][0]-d[0][0],uy=d[1][1]-d[0][1],vx=d[2][0]-d[0][0],vy=d[2][1]-d[0][1];
    const nx=uy*(zc-za)-vy*(zb-za),ny=(zb-za)*vx-(zc-za)*ux,nz=ux*vy-uy*vx;
    const shade=(ny-nx)*.58/Math.max(1,Math.hypot(nx,ny,nz));
    const water=db.source==="synthetic" && surveyed && avg<0;
    const color=water?'hsl(199 55% '+(16+t*30+shade*3)+'%)':
      'hsl('+(180-t*132)+' '+(36-20*t)+'% '+(17+t*28+shade*13)+'%)';
    g.beginPath();g.moveTo(a[0],a[1]);g.lineTo(b[0],b[1]);g.lineTo(c[0],c[1]);g.closePath();
    g.fillStyle=g.strokeStyle=color;g.lineWidth=.85;g.stroke();g.fill();
    const dz=Math.max(24,(bounds.zmax-bounds.zmin)/32);
    const initial=Math.ceil(Math.min(za,zb,zc)/dz)*dz;
    if(!water) for(let n=0;n<33;n++){
      const h=initial+n*dz;
      if(h>=Math.max(za,zb,zc))break;
      let first=true;
      for(let j=0;j<3;j++){
        const k=(j+1)%3, z0=d[j][2], z1=d[k][2];
        if((h<z0)===(h<z1))continue;
        const t=(h-z0)/(z1-z0),p=pts[f[j]],q=pts[f[k]];
        const x=p[0]+(q[0]-p[0])*t,y=p[1]+(q[1]-p[1])*t;
        if(first)isolines.moveTo(x,y);else isolines.lineTo(x,y);
        first=false;
      }
    }
  }
  g.lineWidth=.8;g.strokeStyle="#d1efca55";g.stroke(isolines);
  if(!pitch && faces.length) {
    g.strokeStyle="#e1fff515";g.lineWidth=1;
    const spacing=Math.max(1,Math.round(100/scale/10))*10*scale;
    const [x,y]=project(0,0,0);
    g.beginPath();
    for(let i=x%spacing;i<width;i+=spacing){g.moveTo(i,0);g.lineTo(i,height);}
    for(let j=y%spacing;j<height;j+=spacing){g.moveTo(0,j);g.lineTo(width,j);}
    g.stroke();
  }
  meshLabel=photo?"GWMB · Vue du dessus · 0x"+mesh.filehash.toString(16).toUpperCase():
    faces.length?"GWMB · "+faces.length+" triangles":"Points seuls · sans fond "+(pitch?"3D":"2D");
  if(!pitch&&raster?.complete&&!photo)meshLabel+=" · PNG illisible";
  const multiplier=size<26?5:size<60?2:1;
  const scaleLength=units*multiplier;
  $("scale").textContent=scaleLength+(scaleLength<2?" unité source":" unités source");
  $("scale").style.setProperty("--distance",size*multiplier+"px");
  document.querySelector(".compass").style.transform="rotate("+(-angle)+"rad)";
  cache=true;
}

function locate(o){return project(o.x,o.y,o.z==null?null:o.z*(mesh.z_sign??1));}
function trails(){
  const samples=visit.samples;
  const active=new Map();
  ctx.lineWidth=2;ctx.strokeStyle=kinds[visit.category][2];
  ctx.lineCap="round";
  for(let i=0;i<samples.length;i++){
    const s=samples[i],last=samples[i-1];
    if(!last||s.t_ms<=last.t_ms||s.t_ms-last.t_ms>findings.thresholds.gap_ms||
       JSON.stringify(last.quests)!==JSON.stringify(s.quests))active.clear();
    const seen=new Set();
    ctx.setLineDash(i>frame?[4,6]:[]);
    ctx.globalAlpha=i>frame?.72:1;
    ctx.beginPath();
    for(const o of s.observations){
      const k=o.local_id;
      if(track!=null&&k!==track||!matches(o)||o.plane==null||o.model_id==null||pitch&&o.z==null)continue;
      const p=active.get(k);
      if(p&&o.model_id===p.model_id&&o.plane===p.plane&&Math.hypot(o.x-p.x,o.y-p.y)<=findings.thresholds.step) {
        const [x,y]=locate(p),[u,v]=locate(o);
        ctx.moveTo(x,y);ctx.lineTo(u,v);
      }
      active.set(k,o);seen.add(k);
    }
    ctx.stroke();
    for(const k of active.keys())if(!seen.has(k))active.delete(k);
  }
  ctx.globalAlpha=1;ctx.setLineDash([]);
}
function paint(){
  dots=[];
  ctx.clearRect(0,0,width,height);
  if((!visit&&!mesh.filehash)||!width||!height){
    $("coordinates").textContent="";
    return;
  }
  press($("flat"),!pitch);press($("relief"),!!pitch);
  if(!cache)surface();
  readCoordinates();
  $("mesh").textContent=meshLabel;
  if(tab==="coverage"&&survey)
    $("mesh").textContent+=pitch?" · Secteurs visibles en 2D":" · Grille P"+survey.layer.plane+" · C"+survey.layer.context;
  $("trailKey").hidden=!$("trails").checked||!visit||visit.samples.length<2;
  ctx.drawImage(terrain,0,0,width,height);
  drawCoverage();
  drawSketches();
  if(!visit||seek.before)return;
  if($("trails").checked)trails();
  const color=kinds[visit.category][2];
  const rows=visit.samples[frame].observations.filter(matches);
  const visible=rows.filter(o=>!pitch||o.z!=null);
  if(pitch&&visible.length<rows.length)$("mesh").textContent="Altitude inconnue · "+(rows.length-visible.length)+" masqué(s)";
  if(seek.gap)ctx.globalAlpha=.42;
  for(const o of visible){
    const [x,y]=locate(o);
    const selected=track==null?o===rows[0]:o.local_id===track;
    dots.push({x,y,o});
    ctx.fillStyle="#0a1a22";ctx.strokeStyle=color;
    ctx.beginPath();ctx.arc(x,y,selected?9:6,0,Math.PI*2);ctx.lineWidth=2;ctx.fill();ctx.stroke();
    ctx.fillStyle=color;ctx.beginPath();ctx.arc(x,y,selected?5:3,0,Math.PI*2);ctx.fill();
    if(selected){
      ctx.beginPath();ctx.arc(x,y,16,0,Math.PI*2);ctx.lineWidth=1;ctx.stroke();
      ctx.font="600 12px Segoe UI, sans-serif";ctx.textAlign="center";
      const text="N° "+o.local_id;
      const w=ctx.measureText(text).width+18;
      ctx.fillStyle="#0c1922ee";ctx.beginPath();ctx.roundRect(x-w/2,y-46,w,23,5);ctx.fill();
      ctx.fillStyle=color;ctx.fillText(text,x,y-30);
    }
  }
  ctx.globalAlpha=1;
}
function currentLines(){
  return sketches.filter(line=>line.map_id===currentMap() && (line.plane==="all"||plane==="all"||line.plane===plane));
}
function drawSketches(){
  const lines=currentLines();
  canvas.classList.toggle("tracing",drawing);
  press($("draw"),drawing);
  $("draw").textContent=drawing?"Terminer":"Tracer";
  $("undo").disabled=!!pitch||!lines.length;
  $("drawHint").textContent=drawing?"Clic au pointeur · Entrée au centre · Échap pour finir":
    lines.length?(pitch?"Tracés disponibles en 2D":"Tracés manuels · pensez à exporter"):"";
  if(pitch)return;
  ctx.save();
  ctx.strokeStyle="#ffcc72";ctx.lineWidth=3;ctx.fillStyle="#151c24";
  ctx.shadowColor="#000";ctx.shadowBlur=3;
  for(const line of lines){
    const points=line.points.map(([x,y])=>project(x,y,0));
    ctx.beginPath();
    for(const [x,y] of points)ctx.lineTo(x,y);
    ctx.stroke();
    for(const [x,y] of points){
      ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.stroke();
    }
  }
  if(drawing||(!pointer&&canvas.matches(":focus-visible"))){
    ctx.beginPath();ctx.moveTo(width/2-7,height/2);ctx.lineTo(width/2+7,height/2);
    ctx.moveTo(width/2,height/2-7);ctx.lineTo(width/2,height/2+7);ctx.stroke();
  }
  ctx.restore();
}
function calibration(layer){
  // Use the effective values consumed by project() and drawImage(), never the camera.
  const frame=layer.calibration??{
    version:1,origin:[0,0],terrain_axes:null,raster_origin:null,raster_bounds_source:null
  };
  return {...frame,bounds:layer.bounds??null,raster_bounds:layer.png?layer.raster_bounds:null,
          z_sign:layer.z_sign??1};
}
function addPoint(x,y){
  const point=sourcePoint(x,y);
  if(!drawing||!point)return;
  if(!stroke){
    stroke={map_id:currentMap(),plane,points:[],filehash:mesh.filehash??null,
            terrain_sha256:mesh.sha256??null,png_sha256:mesh.png_sha256??null,
            calibration:calibration(mesh)};
    sketches.push(stroke);
  }
  stroke.points.push(point);
  paint();
}
$("draw").onclick=()=>{
  pause();
  if(pitch)set3d(false);
  drawing=!drawing;stroke=null;paint();
  canvas.focus({preventScroll:true});
};
$("undo").onclick=()=>{
  const line=currentLines().at(-1);
  if(!line)return;
  line.points.pop();
  if(!line.points.length){sketches.splice(sketches.indexOf(line),1);stroke=null;}
  paint();
};
function nearest(e) {
  return dots.find(p=>Math.hypot(p.x-e.offsetX,p.y-e.offsetY)<14);
}
canvas.onpointerdown=e=>{
  canvas.setPointerCapture(e.pointerId);
  drag={x:e.clientX,y:e.clientY,angle,pitch,px,py,pan:e.shiftKey};
};
canvas.onpointerup=e=>{
  pointer=[e.offsetX,e.offsetY];readCoordinates();
  if(drag&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<5){
    if(drawing){drag=null;addPoint(e.offsetX,e.offsetY);return;}
    const hit=nearest(e);
    if(hit){track=hit.o.local_id;$("track").value=String(track);inspect();paint();}
  }
  drag=null;
};
canvas.onpointercancel=()=>{drag=null;};
canvas.onpointerleave=()=>{$("tip").hidden=true;pointer=null;readCoordinates();};
canvas.onfocus=canvas.onblur=()=>{pointer=null;paint();};
canvas.onpointermove=e=>{
  pointer=[e.offsetX,e.offsetY];
  $("coordinates").setAttribute("aria-live","off");
  readCoordinates();
  const hit=nearest(e),tip=$("tip");
  tip.hidden=!hit||!!drag;
  if(drag) {
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(pitch&&!drag.pan){angle=drag.angle+dx*.009;pitch=Math.max(.12,Math.min(1.4,drag.pitch+dy*.005));}
    else {px=drag.px+dx;py=drag.py+dy;}
    cache=false;paint();
  } else if(hit) {
    tip.style.left=Math.max(0,Math.min(width-190,e.offsetX+12))+"px";
    tip.style.top=Math.max(0,e.offsetY-74)+"px";
    tip.textContent="N° "+hit.o.local_id+" · X "+hit.o.x+" · Y "+hit.o.y+" · Z "+number(hit.o.z);
  }
};
canvas.onwheel=e=>{e.preventDefault();zoomBy(e.deltaY<0?1.12:.9);};
canvas.onkeydown=e=>{
  const distance=e.shiftKey?1:25;
  pointer=null;
  $("coordinates").setAttribute("aria-live","polite");
  $("tip").hidden=true;
  if(e.key==="Enter"&&drawing)addPoint(width/2,height/2);
  else if(e.key==="Escape"&&drawing){drawing=false;stroke=null;}
  else if(e.key==="ArrowLeft")px-=distance;
  else if(e.key==="ArrowRight")px+=distance;
  else if(e.key==="ArrowUp")py-=distance;
  else if(e.key==="ArrowDown")py+=distance;
  else if(e.key==="r")set3d(!!pitch);
  else if(e.key==="+")zoomBy(1.25);
  else if(e.key==="-")zoomBy(.8);
  else return;
  e.preventDefault();cache=false;paint();
};
function download(name,data) {
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([data],{type:"application/json"}));
  link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000);
}
const legacyDrawing="Format v1 sans calage complet. Import refusé. Vérifiez le fond avant de redessiner.";
const changedFrame="Calage incompatible. Aucun tracé ajouté. Vérifiez les bornes, les axes, l’origine, le signe Z et les fonds.";
function parseLines(raw){
  const data=JSON.parse(raw);
  if(data.version===1)throw Error(legacyDrawing);
  if(data.version!==2||data.source!==db.source||!Array.isArray(data.lines)||!data.lines.length)throw Error();
  if(JSON.stringify(data.axes)!=='["x","y"]')throw Error(changedFrame);
  return data.lines.map(line=>{
    const {map_id,plane,points,filehash,terrain_sha256,png_sha256}=line;
    if(!maps.includes(map_id)||typeof plane!=="string"||!/^(all|null|[0-9]{1,20})$/.test(plane)||
       !Array.isArray(points)||!points.length||
       !points.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>Number.isFinite(v)&&Math.abs(v)<2**53)))throw Error();
    const layer=db.meshes[map_id]||{}, expected=calibration(layer);
    const saved=line.calibration;
    if(filehash!==(layer.filehash??null)||terrain_sha256!==(layer.sha256??null)||
       png_sha256!==(layer.png_sha256??null)||!saved||
       Object.keys(saved).length!==Object.keys(expected).length||
       Object.keys(expected).some(k=>JSON.stringify(saved[k])!==JSON.stringify(expected[k])))throw Error(changedFrame);
    return {map_id,plane,points,filehash,terrain_sha256,png_sha256,calibration:expected};
  });
}
$("export").onclick=()=>{
  pause();
  const el=$("downloads");
  el.replaceChildren();
  add(el,"p","Les analyses gardent les hypothèses, les références de visite et les lacunes à vérifier. Les textes locaux restent dans l’atlas.");
  const clean={...findings,dialogues:findings.dialogues.map(d=>({...d,text:null,choices:d.choices.map(c=>({...c,text:null}))}))};
  if(annotations.size)add(el,"p",annotations.size+" hypothèse(s) manuelle(s) incluse(s) dans l’analyse. Les visites restent intactes.");
  action(el,"Analyse et preuves · JSON",()=>download("analyse.json",JSON.stringify({
    digests:db.digests,analysis:clean,manual_branches:[...annotations.values()]
  },null,2)));
  if(db.quality?.visits.length)action(el,"Qualité des visites · JSON",()=>
    download("qualite.json",JSON.stringify(db.quality,null,2)));
  action(el,"Visites manquantes · JSON",()=>download("visites.json",JSON.stringify({version:1,jobs:db.missing.map(([map_id,category,context,slot])=>({map_id,category,context,slot}))},null,2)));
  const input=add(el,"input");
  input.type="file";input.accept=".json";input.hidden=true;
  action(el,"Recharger des tracés…",()=>input.click());
  const notice=add(el,"p","");
  notice.setAttribute("role","status");
  input.onchange=async()=>{
    const file=input.files[0];
    if(!file)return;
    notice.textContent="";
    try{
      if(file.size>16*1024*1024)throw Error();
      const lines=parseLines(await file.text());
      const known=new Set(sketches.map(line=>JSON.stringify(line)));
      for(const line of lines){
        const key=JSON.stringify(line);
        if(!known.has(key)){sketches.push(line);known.add(key);}
      }
      $("drawer").close();
      $("map").value=String(lines[0].map_id);
      $("map").onchange();
    }catch(error){
      notice.textContent=[legacyDrawing,changedFrame].includes(error.message)?error.message:
        "Tracés incompatibles. Vérifiez le fichier, sa version, sa source et les cartes.";
    }
    input.value="";
  };
  if(sketches.length)action(el,"Tracés manuels · JSON",()=>download("traces.json",JSON.stringify({
    version:2,source:db.source,axes:["x","y"],lines:sketches
  },null,2)));
  if(mesh.filehash)add(el,"p","Fond local · GuildWarsMapBrowser de Jonathan Bjørn Greve · fichier "+mesh.filehash+
    (mesh.sha256?" · SHA-256 "+mesh.sha256:"")+(mesh.png_sha256?" · PNG SHA-256 "+mesh.png_sha256:""));
  const pack=db.export;
  reviewBook.transfer(el);
  if(pack){
    add(el,"p","Kryta · Carte "+pack.map_id+" · "+pack.report.included.length+" placement(s) retenu(s). Décision synthétique, sans déploiement.");
    const diff=pack.report.diff;
    if(diff?.baseline_sha256){
      const changes=add(el,"details");
      add(changes,"summary","Écarts avec la référence fournie");
      for(const [field,title] of [["agents","Placements"],["definitions","Définitions"],["gadget_models","Objets"]]){
        const {added,changed,removed}=diff[field];
        add(changes,"p",title+" · "+added.length+" ajout(s) · "+changed.length+" modification(s) · "+removed.length+" retrait(s)");
      }
      add(changes,"p","Portées "+(diff.ranges_changed?"modifiées":"identiques")+" · Métadonnées "+
          (diff.metadata_changed?"modifiées":"identiques")+". Comparaison du sous-ensemble fourni uniquement.");
      add(changes,"p","SHA-256 · "+diff.baseline_sha256);
    }else if(pack.package) add(el,"p","Aucune référence fournie pour la comparaison.");
    if(pack.package)action(el,"Télécharger agents.json",()=>download("agents.json",pack.package),"primary");
    action(el,"Rapport des exclusions",()=>download("rapport-kryta.json",JSON.stringify(pack.report,null,2)));
  }else add(el,"p","Kryta · Aucune décision de placement validée pour ce dossier. Export de population indisponible.");
  $("drawer").showModal();
};
$("close").onclick=()=>$("drawer").close();
openVisit(0);
new ResizeObserver(resize).observe(canvas);
