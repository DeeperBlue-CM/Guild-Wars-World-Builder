"use strict";
// Local opinions on a frozen set of synthetic findings. Never edits a visit or placement.
function makeReviewBook() {
  const entries = new Map(), keys = new Map();
  const labels = new Map([
    ["keep","À retenir"], ["defer","À approfondir"], ["reject","Écartée"], ["undo","Annulation"]
  ]);
  if(db.source==="synthetic" && db.review_scope) {
    for(const kind of ["patrols","groups","conditions","dialogues"]) {
      findings[kind].forEach((item,index)=>{
        const key=kind+"/"+index;
        entries.set(key,item);
        keys.set(item,key);
      });
    }
  }
  const dialog=$("review");
  let history=[], active=new Map();
  // Every new opinion reserves one additional event for a possible undo.
  const maxOpinions=5000;
  let opinions=0;
  const current=(key,states=active)=>states.get(key)?.at(-1);
  const status=key=>labels.get(current(key))||"Sans avis";
  const documentFor=events=>JSON.stringify({version:1,scope:db.review_scope,events},null,2);
  const save=()=>download("avis.json",documentFor(history));

  function apply(states,key,op) {
    if(!entries.has(key)||!labels.has(op)) throw Error();
    const stack=states.get(key)||[];
    if(op==="undo") {
      if(!stack.length) throw Error();
      stack.pop();
    } else {
      if(op===stack.at(-1)) throw Error();
      stack.push(op);
    }
    states.set(key,stack);
  }

  function restore(raw) {
    const doc=JSON.parse(raw);
    // Require our own serialization. Duplicate keys, extra text and altered scope fail closed.
    if(!Array.isArray(doc.events)||doc.events.length>2*maxOpinions||doc.events.length<history.length||
       documentFor(doc.events)!==raw) throw Error();
    const states=new Map();
    let count=0;
    doc.events.forEach((event,index)=>{
      if(!Array.isArray(event)||event.length!==2) throw Error();
      const [key,op]=event;
      if(index<history.length && (history[index][0]!==key||history[index][1]!==op)) throw Error();
      apply(states,key,op);
      if(op!=="undo" && ++count>maxOpinions) throw Error();
    });
    history=doc.events;
    active=states;
    opinions=count;
  }

  function cardButton(el,item) {
    const key=keys.get(item);
    if(!key) return;
    const button=action(el,"",()=>open(key,refresh),"review-button");
    function refresh() {
      button.textContent=current(key) ? "Avis · "+status(key) : "Donner un avis";
    }
    refresh();
  }

  function open(key,onChange) {
    pause();
    dialog.replaceChildren();
    const item=entries.get(key);
    const top=add(dialog,"div",undefined,"line");
    add(top,"h2","Revue locale").id="review-title";
    action(top,"Fermer",()=>dialog.close());
    add(dialog,"h3",item.title);
    add(dialog,"p","Carte "+item.map_id+" · Contexte "+item.context+" · "+item.evidence.length+" référence(s)");
    const first=item.evidence[0], origin=visits[first.visit];
    action(dialog,"Voir la preuve · "+kinds[origin.category][0]+" · "+ref(origin,first.sample),()=>{
      dialog.close();
      jump(first,first.local_id??first.members?.[0]??item.local_id??null);
    },"review-proof");
    add(dialog,"p",item.detail);
    if(item.counterexamples?.length) {
      add(dialog,"strong",item.counterexamples.length+" contre-exemple(s) à examiner");
      for(const e of item.counterexamples) {
        action(dialog,"Contre-exemple · "+ref(visits[e.visit],e.sample),()=>{dialog.close();jump(e);});
      }
    }
    const live=add(dialog,"p",undefined,"review-state");
    live.setAttribute("role","status");
    const controls=add(dialog,"div",undefined,"review-choices");
    const buttons=new Map();
    for(const [op,label] of labels) {
      buttons.set(op,action(controls,op==="undo"?"Annuler le dernier avis":label,()=>{
        apply(active,key,op);
        history.push([key,op]);
        if(op!=="undo") opinions++;
        update();
        onChange();
        live.focus();
      }));
    }
    live.tabIndex=-1;
    const details=add(dialog,"details");
    const summary=add(details,"summary");
    const list=add(details,"ol");
    add(dialog,"p","Un avis reste une hypothèse. Il ne valide aucun placement. Enregistrez le journal avant de quitter.");
    const saveButton=action(dialog,"Enregistrer tous les avis",save,"primary");
    function update() {
      live.textContent="Avis actuel · "+status(key)+(opinions>=maxOpinions?" · Journal complet, annulations disponibles":"");
      for(const [op,button] of buttons) {
        button.disabled=op==="undo"?!current(key):(opinions>=maxOpinions||current(key)===op);
        if(op!=="undo") press(button,current(key)===op);
      }
      saveButton.disabled=!history.length;
      list.replaceChildren();
      history.forEach(([target,op],i)=>{
        if(target===key) add(list,"li",labels.get(op)).value=i+1;
      });
      summary.textContent="Historique de cette fiche · "+list.childElementCount;
    }
    update();
    dialog.showModal();
  }

  function transfer(el) {
    if(!entries.size) return;
    const notice=add(el,"p","Avis locaux · "+history.length+" opération(s) pour cet atlas.");
    notice.setAttribute("aria-live","polite");
    const button=action(el,"Journal des avis · JSON",save);
    button.disabled=!history.length;
    const file=$("review-file");
    action(el,"Recharger les avis…",()=>file.click());
    file.onchange=async()=>{
      const upload=file.files[0];
      file.value="";
      if(!upload) return;
      try {
        if(upload.size>1024*1024) throw Error();
        restore(await upload.text());
        inspect();
        button.disabled=!history.length;
        notice.textContent="Journal chargé · "+history.length+" opération(s).";
      } catch {
        notice.textContent="Journal incompatible ou historique divergent. Les avis actuels sont conservés.";
      }
    };
  }
  return {cardButton,transfer};
}
