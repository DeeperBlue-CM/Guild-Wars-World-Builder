// SYN-REFORGED-UX-G-01. Inject synthetic presentation data only into the
// in-memory atlas produced by rich_demo.py. Never read a live host or write a visit.
const assert=require("node:assert/strict");
const path=require("node:path");
const {pathToFileURL}=require("node:url");
const {chromium}=require("playwright");

async function check(browser){
  const url=pathToFileURL(path.resolve(process.argv[2])).href;
  const page=await browser.newPage({offline:true,viewport:{width:1440,height:900}});
  page.setDefaultTimeout(45000);
  page.setDefaultNavigationTimeout(60000);
  const errors=[];
  page.on("pageerror",error=>errors.push(String(error)));
  page.on("request",request=>{if(request.url()!==url)errors.push(request.resourceType());});
  const $=selector=>page.locator(selector);
  const text=selector=>$(selector).textContent();
  const search=async term=>{
    await $("#rich-search").fill(term);
    await $("#rich-search").press("Enter");
  };
  async function checkWidths(){
    for(const width of [1440,1024,820,390,320]){
      await page.setViewportSize({width,height:900});
      await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))));
      const fits=await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
        ["#analysis",".rich-controls",".rich-sheet",".rich-focus",".rich-results"].every(selector=>{
          const el=document.querySelector(selector);
          return el.clientWidth>0&&el.scrollWidth<=el.clientWidth+1;
        }));
      assert.ok(fits,"Reforged overflow at "+width);
      assert.ok(await $(".rich-sheet h3").isVisible());
    }
  }
  await page.goto(url);
  assert.equal(await text("#source"),"Simulation");
  const [first,other]=await page.evaluate(()=>{
    const ids=[1,2].map(n=>visits.findIndex(v=>v.map_id===16&&v.slot===n&&v.category==="enemy"));
    if(ids.includes(-1)||db.digests[ids[0]]===db.digests[ids[1]])throw Error("Expected two demo visits");
    for(const i of ids){
      const actor=visits[i].rich[0].entities.find(row=>row.local_id===2);
      actor.change.values.name_ref=512;
    }
    const rows=visits[ids[0]].rich;
    const hint=rows.flatMap(row=>row.window.events).find(event=>event.code===40);
    hint.value=29;
    for(const row of rows){
      const actor=row.entities.find(e=>e.local_id===2);
      if(actor)actor.state.burning=row.t_ms>=3000&&row.t_ms<8500?row.t_ms<6000:null;
    }
    db.private_names={[db.digests[ids[0]]]:{512:"Archiviste fictif"}};
    db.condition_skills={burning:480};
    db.visual_hints={29:["weakness","cracked_armor"]};
    openVisit(ids[0],0,2);
    return ids;
  });
  assert.match(await text(".rich-sheet h3"),/^Archiviste fictif · N° 2/);
  await page.keyboard.press("/");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"rich-search");
  await page.keyboard.type("ARCHIVISTE");
  await page.keyboard.press("Enter");
  assert.match(await text(".rich-focus"),/Référence du nom Archiviste fictif · 512/);
  await search("indice visuel");
  assert.match(await text(".rich-focus"),/Effet 29 · Indice visuel · Faiblesse ou Armure brisée · état non confirmé/);
  assert.match(await text(".rich-sheet"),/FaiblesseInconnu/);
  assert.match(await text(".rich-sheet"),/Armure briséeInconnu/);
  assert.match(await text(".rich-sheet"),/BrûlureInconnu/);
  await search("brulure oui");
  assert.equal(await $("#scrub").inputValue(),"3000");
  assert.match(await text(".rich-focus"),/Brûlure Oui · effet 480/);
  for(const name of ["Profil","Mesures et états"]){
    await page.getByText(name,{exact:true}).filter({visible:true}).press("Enter");
  }
  assert.equal(await $(".rich-sheet details[open]").count(),2);
  assert.match(await $(".rich-sheet").innerText(),/Archiviste fictif · 512/);
  assert.match(await $(".rich-sheet").innerText(),/Oui · effet 480/);
  await checkWidths();
  // SYN-ATLAS-H-01. Only measured changes belong to the condition filter.
  // A visual hint and a first appearance are distinct observations.
  const type=$("#rich-type"),query=$("#rich-search"),clock=$("#scrub");
  const prev=page.getByRole("button",{name:"Événement précédent"});
  const next=page.getByRole("button",{name:"Événement suivant"});
  await $("#rich-local").press("Space");
  await type.selectOption("condition");
  await search("indice visuel");
  assert.equal(await text("#rich-count"),"Aucun résultat");
  await search("brulure");
  assert.equal(await text("#rich-count"),"1 / 3");
  assert.match(await text(".rich-focus"),/Brûlure Oui · effet 480 \(avant · Inconnu\)/);
  await next.press("Enter");
  assert.equal(await clock.inputValue(),"6000");
  assert.match(await text(".rich-focus"),/Brûlure Non \(avant · Oui · effet 480\)/);
  await next.press("Enter");
  assert.equal(await clock.inputValue(),"8500");
  assert.match(await text(".rich-focus"),/Brûlure Inconnu \(avant · Non\)/);
  assert.ok(await next.isDisabled());
  await clock.press("End");
  await prev.press("Enter");
  assert.equal(await clock.inputValue(),"8500");
  await prev.press("Enter");
  assert.equal(await clock.inputValue(),"6000");
  await query.fill("");
  await type.selectOption("equipment");
  assert.equal(await text("#rich-count"),"Aucun résultat");
  await $("#track").selectOption("1");
  await type.selectOption("profile");
  await query.press("Enter");
  assert.equal(await clock.inputValue(),"1000");
  assert.match(await text(".rich-focus"),/Référence du nom 45 \(avant · Inconnu\)/);
  await type.selectOption("equipment");
  assert.equal(await text("#rich-count"),"0 / 3");
  await next.press("Enter");
  assert.equal(await clock.inputValue(),"5500");
  assert.match(await text(".rich-focus"),/Arme 15 \(avant · 12\) · Contrôle précédent 00:01\.000/);
  assert.match(await text(".rich-sheet"),/Arme15/);
  await next.press("Enter");
  assert.match(await text(".rich-focus"),/Arme 12 \(avant · 15\)/);
  await prev.press("Enter");
  assert.equal(await clock.inputValue(),"5500");
  assert.match(await text(".rich-sheet"),/Arme15/);
  await checkWidths();
  // An equal reference from another visit must not resolve against the first digest.
  await page.evaluate(i=>openVisit(i,0,2),other);
  assert.doesNotMatch(await text("#analysis"),/Archiviste fictif/);
  assert.match(await text(".rich-sheet"),/Référence du nom512/);
  await search("archiviste");
  assert.equal(await text("#rich-count"),"Aucun résultat");
  await page.evaluate(i=>{delete db.private_names;openVisit(i,0,2);},first);
  assert.doesNotMatch(await text("#analysis"),/Archiviste fictif/);
  assert.match(await text(".rich-sheet"),/Référence du nom512/);
  assert.deepEqual(errors,[]);
  console.log("Reforged atlas OK | private names by digest, effect 480, ambiguous clue 29, profile/equipment/condition filters, keyboard, search | 5 layouts | offline");
}

(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true,args:["--disable-gpu"],timeout:120000});
  try{await check(browser);}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
