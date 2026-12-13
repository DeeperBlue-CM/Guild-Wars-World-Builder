// SYN-REVIEW-01. Use the original synthetic demo only.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {pathToFileURL}=require("node:url");
const {chromium}=require("playwright");

async function check(browser) {
  const file=path.resolve(process.argv[2]), url=pathToFileURL(file).href;
  const page=await browser.newPage({offline:true});
  page.setDefaultTimeout(5000);
  const errors=[];
  page.on("pageerror",error=>errors.push(String(error)));
  page.on("request",r=>{if(r.url()!==url&&!r.url().startsWith("blob:"))errors.push("external");});
  const $=selector=>page.locator(selector);
  const dialog=$("#review");
  const button=label=>dialog.getByRole("button",{name:label,exact:true});
  const state=async pattern=>assert.match(await $("#review .review-state").innerText(),pattern);
  async function download(button) {
    const [download]=await Promise.all([page.waitForEvent("download"),button.click()]);
    return fs.readFileSync(await download.path(),"utf8");
  }
  async function load(raw,ok=false){
    await $("#downloads p[aria-live]").last().evaluate(el=>el.textContent="");
    await $("#review-file").setInputFiles({name:"avis.json",mimeType:"application/json",buffer:Buffer.from(raw)});
    await page.getByText(ok?/Journal chargé/:/Journal incompatible/).waitFor();
  }
  const escape=()=>page.keyboard.press("Escape");
  const open=()=>$(".review-button").first().press("Enter");
  await page.goto(url);
  const initial=await page.evaluate(()=>JSON.stringify(db));
  await open();
  await state(/Sans avis/);
  assert.equal(await button("Annuler le dernier avis").isDisabled(),true);
  await button("À retenir").press("Enter");
  await state(/À retenir/);
  await button("Écartée").click();
  await state(/Écartée/);
  await button("Annuler le dernier avis").click();
  await state(/À retenir/);
  await escape();
  for(const slot of [1,2]){
    const card=$("#analysis article").filter({hasText:"Groupe candidat"}).nth(slot-1);
    await card.locator(".review-button").click();
    assert.ok((await dialog.locator(".review-proof").innerText()).includes("Ennemis · C1 · Visite "+slot));
    await escape();
  }
  await $('[data-tab="conditions"]').click();
  await open();
  await state(/Sans avis/);
  await button("À approfondir").click();
  const raw=await download(button("Enregistrer tous les avis"));
  const doc=JSON.parse(raw);
  assert.deepEqual(doc.events,[["patrols/0","keep"],["patrols/0","reject"],["patrols/0","undo"],["conditions/0","defer"]]);
  assert.match(doc.scope,/^[0-9a-f]{64}$/);
  assert.doesNotMatch(raw,/chenal|Traverser|modèle|observations|placements/);
  assert.equal(await page.evaluate(()=>JSON.stringify(db)),initial);
  await page.reload();
  await $("#export").click();
  const journal=$("#downloads").getByText("Journal des avis");
  assert.equal(await journal.isDisabled(),true);
  await load(raw,true);
  await load(raw,true);
  for(const change of [
    {scope:"a".repeat(64)}, {version:2}, {events:[]}, {events:[["groups/0","keep"],...doc.events]},
    {events:[...doc.events,["groups/0","undo"]]}, {events:[...doc.events,["groups/0","keep"],["groups/99","keep"]]},
    {events:[...doc.events,["conditions/0","defer"]]}, {events:[...doc.events,["groups/0","approve"]]},
    {unexpected:"text"}
  ]) await load(JSON.stringify({...doc,...change},null,2));
  await load(raw.replace('"version": 1','"version": 1, "version": 1'));
  await load("{");
  await load(" ".repeat(1024*1024+1));
  assert.equal(await download(journal),raw);
  assert.equal(await download($("#downloads").getByText("Télécharger agents.json")),
               fs.readFileSync(path.join(path.dirname(file),"12","agents.json"),"utf8"));
  await escape();
  await open();
  await state(/À retenir/);
  await button("Annuler le dernier avis").press("Enter");
  await state(/Sans avis/);
  await escape();
  await $('[data-tab="conditions"]').click();
  await open();
  await state(/À approfondir/);
  for(const width of [1440,390,320]) {
    await page.setViewportSize({width,height:700});
    assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth));
    if(width===390)await page.screenshot({path:path.join(path.dirname(file),"atlas-avis.png")});
  }
  await escape();
  // Inject a counterexample and an existing reference in a UI-only synthetic variant.
  const variant=fs.readFileSync(file,"utf8").replace(/(<script id="data"[^>]*>)(.*?)(<\/script>)/,(_,a,data,b)=>{
    const db=JSON.parse(data);
    db.analysis.conditions[0].counterexamples=[{visit:0,sample:12,t_ms:6000}];
    const diff=db.export.report.diff;
    diff.baseline_sha256="b".repeat(64);
    diff.agents={added:[4],changed:[1,3],removed:[2]};
    return a+JSON.stringify(db).replaceAll("<","\\u003c")+b;
  });
  await page.goto("about:blank");
  await page.setContent(variant);
  await $('[data-tab="conditions"]').click();
  await open();
  assert.match(await dialog.innerText(),/1 contre-exemple/);
  await dialog.getByText(/Contre-exemple · C1 · Visite/).click();
  assert.equal(await $("#sample").innerText(),"13 / 49");
  await $("#export").click();
  await $("#downloads summary").getByText("Écarts avec la référence fournie").click();
  assert.match(await $("#downloads").innerText(),/Placements · 1 ajout.*2 modification.*1 retrait/);
  await page.goto(url);
  await $("#export").click();
  const events=Array.from({length:5000},(_,i)=>["patrols/0",i%2?"keep":"defer"]);
  await load(JSON.stringify({...doc,events:[...events,["groups/0","reject"]]},null,2));
  await load(JSON.stringify({...doc,events},null,2),true);
  await escape();
  await open();
  await state(/Journal complet/);
  assert.ok(await button("Écartée").isDisabled());
  await button("Annuler le dernier avis").click();
  await state(/À approfondir/);
  assert.deepEqual(errors,[]);
  console.log("Review OK | keyboard, undo, replay, conflicts, counterexample, baseline, 3 widths | offline");
}

(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true});
  try {await check(browser);}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
