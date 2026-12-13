// Offline check of the atlas produced by tools/py4gw/rich_demo.py (SYN-RICH-E-01).
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {chromium} = require("playwright");
const {pathToFileURL} = require("node:url");
const path = require("node:path");

async function check(browser){
  const file=path.resolve(process.argv[2]);
  const folder=process.argv[3]||path.dirname(file);
  const page=await browser.newPage({offline:true,viewport:{width:1440,height:900}});
  const errors=[];
  page.on("pageerror",err=>errors.push(String(err)));
  page.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.resourceType());});
  page.setDefaultTimeout(6000);
  const $=s=>page.locator(s);
  const text=s=>$(s).textContent();
  const jump=ms=>$("#scrub").evaluate((el,n)=>{
    el.value=n;
    el.dispatchEvent(new Event("input"));
  },ms);
  const hash=async()=>{
    const state=await page.evaluate(()=>JSON.stringify({
      clock:document.querySelector("#scrub").value,
      sheet:document.querySelector(".rich-sheet").textContent,
      quests:document.querySelector(".rich-quests").textContent,
      selection:document.querySelector(".rich-focus").textContent,
      count:document.querySelector("#rich-count").textContent,
      map:dots.map(({o})=>o)
    }));
    return createHash("sha256").update(state).digest("hex");
  };
  await page.goto(pathToFileURL(file).href);
  assert.equal(await text("#source"),"Simulation");
  await $("#map").selectOption("16");
  assert.equal(await $("#rich-tab").getAttribute("aria-pressed"),"true");
  assert.ok(await page.evaluate(()=>Math.abs(dots[0].y-dots[1].y)>20));
  assert.match(await text(".rich-quests"),/501active/);
  const query=$("#rich-search"),type=$("#rich-type");
  // Search shortcut, query, Enter reaches the source without opening another view.
  await page.keyboard.press("/");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"rich-search");
  await page.keyboard.type("degats");
  await page.keyboard.press("Enter");
  assert.match(await text(".rich-focus"),/Dégâts de compétence/);
  assert.equal(await $("#scrub").inputValue(),"1300");
  assert.match(await text(".rich-sheet"),/00:01\.000/);
  await query.fill("");
  await type.selectOption("30");
  await query.press("Enter");
  assert.match(await text(".rich-focus"),/Même instant/);
  assert.match(await text(".rich-focus"),/N° 1 → N° 2 · -0.1 fraction/);
  const first=await text("#rich-count");
  const next=page.getByRole("button",{name:"Événement suivant"});
  await next.press("Enter");
  assert.notEqual(await text("#rich-count"),first);
  assert.equal(await $("#scrub").inputValue(),"1500");
  await $(".rich-focus button").last().click();
  assert.equal(await $("#track").inputValue(),"2");
  await $("#rich-local").check();
  await $("#track").selectOption("3");
  assert.equal(await text("#rich-count"),"Aucun résultat");
  await $("#track").selectOption("all");
  assert.notEqual(await text("#rich-count"),"Aucun résultat");
  await query.fill("<b>zzz</b>");
  assert.equal(await text("#rich-count"),"Aucun résultat");
  await query.fill("");
  const codes=await type.locator("option").evaluateAll(opts=>
    opts.map(o=>o.value).filter(k=>/^\d+$/.test(k)));
  assert.equal(codes.length,32);
  for(const code of codes){
    await type.selectOption(code);
    await query.press("Enter");
    const current=await text(".rich-focus");
    assert.ok(current.includes(" · "+code),code+" missing");
    assert.doesNotMatch(current,/undefined|NaN/);
    if(["34","35","36","37"].includes(code))assert.match(current,/non vérifiée/);
  }
  await type.selectOption("dialog");
  await jump(0);
  assert.match(await text(".rich-focus"),/Proposés 12, 13 · Déduits 14/);
  await jump(1000);
  assert.match(await text(".rich-focus"),/Envoi seul insuffisant/);
  await jump(2100);
  assert.match(await text(".rich-focus"),/Réponse confirmée.*Réponse 15/);
  await jump(2400);
  assert.match(await text(".rich-quests"),/501terminée/);
  await jump(5400);
  assert.match(await text(".rich-focus"),/Objet N° 9000.*Non observé/);
  assert.match(await text(".rich-quests"),/502inconnue/);
  await type.selectOption("");
  await $("#track").selectOption("2");
  for(const [ms,status] of [[3000,"Oui"],[6000,"Non"],[8500,"Inconnu"]]){
    await jump(ms);
    assert.ok((await text(".rich-sheet")).includes("Brûlure"+status));
  }
  await $("#rich-known").check();
  assert.doesNotMatch(await text(".rich-sheet"),/BrûlureInconnu/);
  await $("#rich-known").uncheck();
  await $("#track").selectOption("3");
  await jump(7000);
  assert.match(await text(".rich-sheet"),/non observé/);
  await jump(10000);
  assert.match(await text(".rich-sheet"),/non observé/);
  await $("#track").selectOption("4");
  assert.match(await text(".rich-sheet"),/Modèle 9/);
  await $("#track").selectOption("1");
  await jump(0);
  const checkpoints=new Map();
  for(let n=0;n<=22;n++){
    if(n)await $("#next").press("Enter");
    if(n%2===0)checkpoints.set(await $("#scrub").inputValue(),await hash());
  }
  assert.match(await text(".rich-sheet"),/Arme15/);
  for(const [ms,expected] of [...checkpoints].reverse()){
    await jump(ms);
    assert.equal(await hash(),expected,"linear vs seek "+ms);
  }
  assert.match(await text(".rich-sheet"),/Arme12/);
  assert.match(await text(".rich-sheet"),/Référence du nomInconnu/);
  await $("#rich-compare").selectOption({index:1});
  assert.equal((await text(".rich-comparison")).match(/SHA-256/g).length,2);
  await jump(19000);
  assert.match(await text(".rich-comparison"),/Hors de la visite/);
  await $("#scrub").press("Home");
  await $("#play").click();
  await page.waitForFunction(()=>Number(document.querySelector("#scrub").value)>700);
  await $("#play").click();
  assert.equal(await $("#play").getAttribute("aria-label"),"Lire");
  await jump(3000);
  await $("#track").selectOption("2");
  for(const width of [1440,1024,820,390,320]){
    await page.setViewportSize({width,height:900});
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))));
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
      document.querySelector("#analysis").scrollWidth<=document.querySelector("#analysis").clientWidth &&
      document.querySelector("#rich-marks").getBoundingClientRect().bottom<=document.querySelector("#scrub").getBoundingClientRect().top),
      "overflow "+width);
    await page.screenshot({path:path.join(folder,"rich-"+width+".png"),fullPage:true});
  }
  await $("#rich-marks").click({position:{x:0,y:4}});
  assert.equal(await $("#scrub").inputValue(),"0");
  await $("#map").selectOption("12");
  assert.equal(await $("#rich-tab").isVisible(),false);
  assert.equal(await $("#rich-strip").isVisible(),false);
  await $("#map").selectOption("16");
  assert.equal(await query.inputValue(),"");
  // Browser fault injection, without changing the recorder or synthetic file.
  await page.evaluate(()=>{
    const v=visits[id];
    Object.assign(v.rich[0].window,{unsupported:true,possibly_full:true,competing_reader:true});
    openVisit(id);
  });
  await type.selectOption("risk");
  assert.match(await text(".rich-focus"),/pleine.*concurrent.*non pris en charge/);
  await page.evaluate(()=>{visits[id].rich[0].window=null;openVisit(id);});
  assert.match(await text("#analysis"),/Journal indisponible/);
  await $('[data-tab="movement"]').click();
  assert.match(await text("#analysis"),/Observation/);
  assert.deepEqual(errors,[]);
  console.log("Rich atlas OK | 32 codes | keyboard, tied impacts, interactions, quests, comparison, failure | "+
    checkpoints.size+" replay hashes | 5 layouts | offline");
}

(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true});
  try{await check(browser);}finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
