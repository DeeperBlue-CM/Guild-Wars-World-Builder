"use strict";

// The atlas owns playback, camera and the selected local track. A separate
// index contains changes only, never a copy of every entity at every sample.
function makeRichReplay(){
  const codes={
    1:"Activation de compétence",2:"Compétence d’attaque",3:"Arrêt de compétence",
    4:"Fin de compétence",5:"Fin de compétence d’attaque",6:"Interruption",
    7:"Compétence instantanée",8:"Arrêt de compétence d’attaque",
    13:"Début d’attaque",14:"Arrêt d’attaque",15:"Fin d’attaque au contact",
    16:"Désactivation",17:"Renversement",18:"Temps d’incantation",
    30:"Dégâts",31:"Critique",32:"Dégâts ignorant l’armure",33:"Soins",
    34:"Santé actuelle",35:"Énergie actuelle",36:"Variation de régénération de santé",
    37:"Variation de régénération d’énergie",38:"Santé maximale atteinte",
    40:"Effet appliqué",41:"Effet retiré",42:"Effet sur cible",
    50:"Énergie gagnée",51:"Énergie dépensée",60:"Dégâts de compétence",
    70:"Signal d’activation",80:"Recharge de compétence",81:"Compétence rechargée"
  };
  const fields={
    primary:"Profession principale",secondary:"Secondaire",name_ref:"Référence du nom",
    level:"Niveau",weapon:"Arme",offhand:"Main secondaire",chest:"Torse",legs:"Jambes",
    head:"Tête",feet:"Pieds",hands:"Mains",costume_head:"Costume tête",costume_body:"Costume corps",
    hp:"Santé",max_hp:"Santé max.",hp_regen:"Régén. santé",energy:"Énergie",max_energy:"Énergie max.",
    energy_regen:"Régén. énergie",bleeding:"Saignement",crippled:"Infirmité",poisoned:"Poison",
    deep_wound:"Blessure profonde",conditioned:"Condition",enchanted:"Enchantement",
    hexed:"Maléfice",weapon_spell:"Sort d’arme",knocked_down:"Au sol",moving:"Déplacement",
    attacking:"Attaque",casting:"Incantation",dead:"Mort",burning:"Brûlure",blindness:"Aveuglement",
    cracked_armor:"Armure brisée",dazed:"Stupeur",disease:"Maladie",weakness:"Faiblesse",
    x:"X",y:"Y",z:"Z",orientation:"Orientation",vx:"Vitesse X",vy:"Vitesse Y",plane:"Plan",
    owner:"Propriétaire local",allegiance:"Allégeance",casting_skill:"Compétence en cours"
  };
  const units={seconds:"s",milliseconds:"ms",signed:"valeur signée",fraction:"fraction",
    amount:"quantité",unverified:"unité non vérifiée"};
  const values={skill:"Compétence",disabled:"Désactivation",effect:"Effet",max_hp_notice:"Avis de santé max."};
  const groups={presence:"Présences",action:"Actions",dialog:"Interactions",quest:"Quêtes",risk:"Alertes"};
  const colors={presence:"#79efd4",action:"#ff9a84",dialog:"#d0b8ff",quest:"#ffcc87",risk:"#f8eabd"};
  const flags=["bleeding","crippled","poisoned","deep_wound","conditioned","enchanted","hexed",
    "weapon_spell","knocked_down","moving","attacking","casting","dead","burning","blindness",
    "cracked_armor","dazed","disease","weakness"];
  const conditions=new Set(["bleeding","crippled","poisoned","deep_wound","conditioned",
    "burning","blindness","cracked_armor","dazed","disease","weakness"]);
  const equipment=new Set(["weapon","offhand","chest","legs","head","feet","hands","costume_head","costume_body"]);
  // Facets overlap. One revision with several changes remains one journal entry.
  const changeFilters={
    profile:"Révisions de fiche",equipment:"Équipement · variations",condition:"Conditions · variations"
  };
  const display=v=>v===true?"Oui":v===false?"Non":number(v);
  function localName(ref){
    return ref==null?null:db.private_names?.[db.digests[visits.indexOf(visit)]]?.[ref];
  }
  function fieldValue(k,v){
    const text=k==="name_ref"&&localName(v);
    if(text)return text+" · "+number(v);
    if(v===true&&db.condition_skills?.[k])return "Oui · effet "+db.condition_skills[k];
    return display(v);
  }
  function describe(keys,current,before){
    return keys.map(k=>fields[k]+" "+fieldValue(k,current[k])+
      (before?" (avant · "+fieldValue(k,before[k])+")":"")).join(" · ");
  }
  const stamp=t=>fmt(t).slice(0,-1)+String(Math.floor(t%1000)).padStart(3,"0");
  const label=i=>i==null?"Inconnu":"N° "+i;
  const fold=s=>s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"");
  function last(rows,time){
    let a=0,b=rows.length;
    while(a<b){
      const m=(a+b)>>1;
      if(rows[m].t_ms<=time)a=m+1;else b=m;
    }
    return a-1;
  }
  function append(map,key,value){
    if(!map.has(key))map.set(key,[]);
    map.get(key).push(value);
  }
  function index(rows){
    const profiles=new Map(), quests=new Map(), subjects=new Map(), log=[];
    let previous=new Map();
    function record(t_ms,group,title,detail,refs=[],code=null,facets=null){
      log.push({t_ms,group,title,detail,refs,code,facets});
    }
    for(const f of rows){
      const seen=new Map();
      for(const e of f.entities){
        const key=e.local_id, old=previous.get(key);
        seen.set(key,e);
        if(e.change){
          const before=old&&profiles.get(key).at(-1).values;
          const fieldsChanged=Object.keys(e.change.values).filter(k=>!before||before[k]!==e.change.values[k]);
          const facets=old?["profile"]:[];
          if(old&&fieldsChanged.some(k=>equipment.has(k)))facets.push("equipment");
          append(profiles,key,{t_ms:f.t_ms,values:e.change.values});
          record(f.t_ms,"presence",old?"Fiche révisée":"Première observation",
            label(key)+" · Modèle "+number(e.model)+" · Rév. "+e.revision+" · "+
            describe(fieldsChanged,e.change.values,before)+
            (old?" · Contrôle précédent "+stamp(e.change.previous_check_ms):""),[key],null,facets);
        }
        if(old){
          const diff=flags.filter(k=>old.state[k]!==e.state[k]);
          if(diff.length)record(f.t_ms,"presence","État modifié",label(key)+" · "+
            describe(diff,e.state,old.state),[key],null,diff.some(k=>conditions.has(k))?["condition"]:null);
        }
      }
      for(const key of previous.keys())if(!seen.has(key))
        record(f.t_ms,"presence","Fin d’observation",label(key)+" · Mort non déduite de l’absence",[key]);
      previous=seen;
      for(const e of f.window.events){
        const parts=[label(e.actor)+" → "+label(e.recipient)];
        if(e.kind)parts.push(values[e.kind]+" "+number(e.value));
        if((e.code===40||e.code===41)&&db.visual_hints?.[e.value]){
          parts.push("Indice visuel · "+db.visual_hints[e.value].map(k=>fields[k]).join(" ou ")+
            " · état non confirmé");
        }
        if(e.unit)parts.push(number(e.magnitude)+" "+units[e.unit]);
        record(e.t_ms,"action",codes[e.code]+" · "+e.code,parts.join(" · "),
          [e.actor,e.recipient].filter(k=>k!=null),e.code);
      }
      const risks=[];
      if(f.window.possibly_full)risks.push("File possiblement pleine");
      if(f.window.competing_reader)risks.push("Lecteur concurrent");
      if(f.window.unsupported)risks.push("Type non pris en charge");
      if(risks.length)record(f.t_ms,"risk","Source à vérifier",risks.join(" · "));
      for(const e of f.interactions){
        const n=e.interaction;
        if(e.subject!=null)subjects.set(n,e);
        const origin=subjects.get(n);
        const detail=["Échange "+n,origin?(origin.gadget?"Objet ":"Repère ")+label(origin.subject):"Sujet inconnu"];
        let title="Ouverture";
        if(e.sent!=null){
          title="Choix envoyé";
          detail.push("Choix "+e.sent,e.offered_natively?"Proposé":"Non observé parmi les propositions",
            "Envoi seul insuffisant pour prouver le résultat");
        }else if(e.response!=null){
          title="Réponse confirmée";
          detail.push("Choix "+e.for_choice,"Réponse "+e.response);
        }else{
          detail.push("Instance "+e.instance,"Contexte "+number(e.context),"Dialogue "+number(e.dialogue),
            "Proposés "+(e.offered.join(", ")||"non observés"),"Déduits "+(e.inferred.join(", ")||"non observés"));
        }
        record(e.t_ms,"dialog",title,detail.join(" · "),origin&&!origin.gadget?[origin.subject]:[]);
      }
      for(const q of f.quests){
        append(quests,q.quest,q);
        record(q.t_ms,"quest","Quête "+q.quest,states[q.state]);
      }
    }
    // Stable sort preserves duplicates and stream order. Cross-stream order is arbitrary.
    log.sort((a,b)=>a.t_ms-b.t_ms);
    for(let i=0;i<log.length;i++){
      const r=log[i];
      r.tied=log[i-1]?.t_ms===r.t_ms||log[i+1]?.t_ms===r.t_ms;
      r.seq=i+1;
    }
    return {log,profiles,quests};
  }

  let data,root,ui,rows,cursor,selected,renderedFrame,renderedRow,renderedTrack,page,comparison;
  const size=8;
  function reset(){
    data=root=ui=rows=comparison=null;
    selected=renderedFrame=renderedRow=renderedTrack=null;
    cursor=-1;page=0;
    $("rich-marks").onclick=null;
  }
  function field(parent,tag,id,name){
    const el=add(parent,tag);
    el.id="rich-"+id;
    el.setAttribute("aria-label",name);
    return el;
  }
  function mark(){
    const c=$("rich-marks"),pen=c.getContext("2d");
    pen.clearRect(0,0,c.width,c.height);
    const lanes=Object.keys(groups);
    const counts=new Map();
    for(const r of rows){
      counts.set(r.group,(counts.get(r.group)||0)+1);
      pen.fillStyle=colors[r.group];
      pen.fillRect((c.width-3)*r.t_ms/(visit.duration_ms||1),lanes.indexOf(r.group)*6,3,5);
    }
    const legend=$("rich-legend");
    legend.replaceChildren();
    for(const lane of lanes)if(counts.has(lane))
      add(legend,"span",groups[lane]+" · "+counts.get(lane)).style.color=colors[lane];
    c.onclick=event=>{
      if(!rows.length)return;
      const time=event.offsetX/c.clientWidth*visit.duration_ms;
      const i=last(rows,time);
      go(i<0||i+1<rows.length&&rows[i+1].t_ms-time<time-rows[i].t_ms?i+1:i);
    };
  }
  function filter(){
    ui.filtered=ui.local.checked;
    const term=fold(ui.search.value.trim());
    const group=ui.type.value;
    rows=data.log.filter(r=>(!group||r.group===group||String(r.code)===group||r.facets?.includes(group))
      &&(!ui.local.checked||r.refs.includes(track))
      &&(!term||fold([r.title,r.detail,stamp(r.t_ms)].join(" ")).includes(term)));
    selected=renderedRow=null;
    page=0;
    mark();
    sync();
  }
  function go(i){
    if(!rows[i])return;
    pause();
    selected=i;
    seek(rows[i].t_ms);
    ui.announce.textContent=stamp(at)+" · "+rows[i].title+" · "+rows[i].detail;
  }
  function listPage(){
    ui.list.replaceChildren();
    for(let i=page*size;i<Math.min(rows.length,(page+1)*size);i++){
      const r=rows[i];
      const b=action(ui.list,"",()=>go(i));
      b.style.setProperty("--event",colors[r.group]);
      add(b,"small",stamp(r.t_ms)+" · "+groups[r.group]+(r.tied?" · même instant":""));
      add(b,"strong",r.title);
      add(b,"span",r.detail);
      b.dataset.row=i;
    }
  }
  function previousIndex(){
    return rows[cursor]?.t_ms<at?cursor:cursor-1;
  }
  function highlight(){
    // Between two events, previous should return to the last observed change.
    ui.prev.disabled=previousIndex()<0;
    if(renderedRow===cursor)return;
    const next=Math.max(0,Math.floor(cursor/size));
    if(renderedRow===null||page!==next){
      page=next;
      listPage();
    }
    renderedRow=cursor;
    ui.total.textContent=rows.length?(cursor+1)+" / "+rows.length:"Aucun résultat";
    ui.next.disabled=cursor+1>=rows.length;
    for(const b of ui.list.children)press(b,Number(b.dataset.row)===cursor);
    const r=rows[cursor];
    ui.focus.replaceChildren();
    if(!r){
      add(ui.focus,"p",rows.length?"Aucun événement à cet instant ou avant.":"Modifiez les filtres ou choisissez une autre visite.");
      return;
    }
    ui.focus.style.setProperty("--event",colors[r.group]);
    add(ui.focus,"small",groups[r.group]+" · "+stamp(r.t_ms)+" · N° "+r.seq);
    add(ui.focus,"h3",r.title);
    add(ui.focus,"p",r.detail);
    if(r.tied)add(ui.focus,"p","Même instant · ordre entre flux inconnu","rich-warning");
    for(const key of new Set(r.refs)){
      action(ui.focus,"Suivre "+label(key),()=>{
        $("track").value=String(key);
        $("track").onchange();
        $("track").focus();
      });
    }
  }
  function facts(parent,entries){
    const dl=add(parent,"dl");
    for(const [k,v] of entries){
      if(ui.known.checked&&v==null)continue;
      add(dl,"dt",fields[k]||k);
      add(dl,"dd",fieldValue(k,v),v==null?"rich-unknown":"");
    }
    if(!dl.children.length)add(parent,"p","Aucune valeur connue");
  }
  function profile(){
    const f=seek.before?null:visit.rich[frame];
    const e=track==null?f?.entities.find(matchesState):f?.entities.find(o=>o.local_id===track);
    ui.sheet.replaceChildren();
    if(!e){
      add(ui.sheet,"p",(track==null?"Aucun repère observé":label(track)+" non observé")+" à cette mesure. L’absence ne prouve pas une mort.");
      return;
    }
    const changes=data.profiles.get(e.local_id);
    const revision=changes[last(changes,at)];
    const name=localName(revision.values.name_ref);
    add(ui.sheet,"h3",(name?name+" · ":"")+label(e.local_id)+" · Modèle "+number(e.model));
    add(ui.sheet,"p","Mesure "+stamp(f.t_ms)+" · Rév. "+e.revision+" · Contrôle "+stamp(e.checked_ms));
    if(!matchesState(e))add(ui.sheet,"p","Hors du plan affiché","rich-warning");
    if(seek.gap)add(ui.sheet,"p","Lacune · dernière mesure connue","rich-warning");
    const active=flags.filter(k=>e.state[k]===true);
    add(ui.sheet,"p",active.map(k=>fields[k]).join(" · ")||"Aucun indicateur positif observé","rich-active");
    facts(ui.sheet,[["hp",e.state.hp],["energy",e.state.energy]]);
    for(const [name,entries] of [["Profil",revision.values],["Mesures et états",e.state]]){
      const details=add(ui.sheet,"details");
      add(details,"summary",name);
      details.open=ui.expanded.has(name);
      details.ontoggle=()=>{
        if(details.isConnected)details.open?ui.expanded.add(name):ui.expanded.delete(name);
      };
      facts(details,Object.entries(entries));
    }
    function matchesState(entity){return matches(entity.state);}
  }
  function questList(){
    ui.quests.replaceChildren();
    const known=[];
    for(const [key,changes] of data.quests){
      const q=changes[last(changes,at)];
      if(q)known.push(["Quête "+key,states[q.state]+" · "+stamp(q.t_ms)]);
    }
    if(known.length)facts(ui.quests,known);
    else add(ui.quests,"p","État inconnu");
  }
  function compare(){
    ui.compare.replaceChildren();
    if(!comparison)return;
    add(ui.compare,"p","Même temps écoulé · identités locales distinctes");
    for(const v of [visit,comparison]){
      const i=last(v.rich,at),f=v.rich[i];
      add(ui.compare,"strong","C"+v.context+" · "+kinds[v.category][0]+" · Visite "+v.slot);
      if(at>v.duration_ms||!f)add(ui.compare,"p","Hors de la visite");
      else{
        const models=new Map();
        for(const e of f.entities)models.set(e.model,(models.get(e.model)||0)+1);
        add(ui.compare,"p",stamp(f.t_ms)+" · "+f.entities.length+" repères");
        add(ui.compare,"p",Array.from(models,([m,n])=>"Modèle "+number(m)+" × "+n).join(" · "));
      }
      add(ui.compare,"p","SHA-256 "+db.digests[visits.indexOf(v)]);
    }
  }
  function sync(){
    if(!root?.isConnected||!rows)return;
    $("rich-cursor").style.left=100*at/(visit.duration_ms||1)+"%";
    const step=seek.before?-1:frame;
    if(step!==renderedFrame||track!==renderedTrack||seek.gap!==ui.gap){
      renderedFrame=step;renderedTrack=track;ui.gap=seek.gap;
      profile();
    }
    if(rows[selected]?.t_ms!==at)selected=null;
    cursor=selected??last(rows,at);
    highlight();
    const change=last(data.log,at);
    if(ui.change!==change){
      ui.change=change;
      questList();
    }
    if(comparison){
      const position=at>comparison.duration_ms?-2:last(comparison.rich,at);
      if(ui.other!==position||ui.current!==step){
        compare();ui.other=position;ui.current=step;
      }
    }
  }
  function show(pane){
    if(!root){
      pane.replaceChildren();
      root=add(pane,"div",undefined,"rich");
      try{
        data=index(visit.rich);
      }catch{
        $("rich-strip").hidden=true;
        add(root,"p","Journal indisponible. Vérifiez la visite ou ouvrez le parcours.","rich-warning");
        return;
      }
      ui={expanded:new Set()};
      const controls=add(root,"div",undefined,"rich-controls");
      ui.search=field(controls,"input","search","Rechercher un événement");
      ui.search.type="search";
      ui.search.placeholder="Rechercher · touche /";
      ui.search.oninput=filter;
      ui.search.onkeydown=e=>{
        if(e.key==="Enter")go(0);
      };
      ui.type=field(controls,"select","type","Flux ou type d’action");
      options(ui.type,[["","Tous les événements"],...Object.entries(changeFilters),...Object.entries(groups),
        ...Object.entries(codes).map(([k,v])=>[k,k+" · "+v])]);
      ui.type.onchange=filter;
      const local=add(controls,"label");
      ui.local=field(local,"input","local","Limiter au repère sélectionné");
      ui.local.type="checkbox";
      ui.local.onchange=filter;
      local.append(" Repère sélectionné");
      const nav=add(controls,"div",undefined,"line");
      ui.prev=action(nav,"←",()=>go(previousIndex()));
      ui.prev.setAttribute("aria-label","Événement précédent");
      ui.total=add(nav,"span");
      ui.total.id="rich-count";
      ui.next=action(nav,"→",()=>go(cursor+1));
      ui.next.setAttribute("aria-label","Événement suivant");
      ui.announce=add(controls,"span","","rich-announce");
      ui.announce.setAttribute("role","status");
      ui.focus=add(root,"article",undefined,"rich-focus");
      const panel=add(root,"article",undefined,"observed");
      add(panel,"small","Fiche · unités source");
      const known=add(panel,"label");
      ui.known=field(known,"input","known","Masquer les valeurs inconnues");
      ui.known.type="checkbox";ui.known.onchange=profile;
      known.append(" Masquer les inconnues");
      ui.sheet=add(panel,"div",undefined,"rich-sheet");
      add(panel,"h3","Quêtes · dernier état");
      ui.quests=add(panel,"div",undefined,"rich-quests");
      const other=visits.flatMap((v,i)=>v!==visit&&v.map_id===visit.map_id&&v.rich?.length?
        [[i,"C"+v.context+" · "+kinds[v.category][0]+" · "+v.slot]]:[]);
      if(other.length){
        const menu=field(panel,"select","compare","Comparer avec une visite");
        options(menu,[["","Comparer une visite…"],...other]);
        menu.onchange=()=>{comparison=visits[menu.value];compare();ui.other=null;};
        ui.compare=add(panel,"div",undefined,"rich-comparison");
      }
      add(root,"p","Pertes et séquence source inconnues · aucun doublon supprimé.","rich-warning");
      const proof=add(root,"details");
      add(proof,"summary","Provenance et limites");
      add(proof,"p","Carte "+visit.map_id+" · Contexte "+visit.context+" · Visite "+visit.slot+" · SHA-256 "+db.digests[id]);
      add(proof,"p","Les horodatages du journal peuvent précéder la mesure suivante. Les numéros suivent l’ordre d’affichage. Les identifiants sont locaux à cette visite.");
      add(proof,"p","Les filtres de changement comparent deux observations et excluent la première. L’heure est celle du constat. Une valeur devenue inconnue ne prouve ni retrait ni guérison.");
      ui.list=add(root,"div",undefined,"rich-results");
    }
    if(!root.isConnected)pane.replaceChildren(root);
    if(!ui){$("rich-strip").hidden=true;return;}
    ui.local.disabled=track==null;
    if(track==null)ui.local.checked=false;
    if(!rows||track!==renderedTrack&&ui.local.checked||ui.filtered&&!ui.local.checked)filter();
    else profile();
    ui.filtered=ui.local.checked;
    sync();
  }
  document.addEventListener("keydown",e=>{
    if(!ui||!root?.isConnected||e.ctrlKey||e.altKey||e.metaKey||document.querySelector("dialog[open]"))return;
    if(e.key==="/"&&e.target.tagName!=="INPUT"){
      e.preventDefault();ui.search.focus();ui.search.select();
    }
  });
  return {reset,show,sync};
}
