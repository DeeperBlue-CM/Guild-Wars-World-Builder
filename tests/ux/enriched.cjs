// The generated synthetic replay lab is always offline and standalone.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {createHash} = require("node:crypto");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

async function check(browser) {
  const file = path.resolve(process.argv[2]);
  const dir = path.dirname(file);
  const url = pathToFileURL(file).href;
  const page = await browser.newPage({offline:true});
  const errors = [];
  page.setDefaultTimeout(5000);
  page.on("pageerror", e=>errors.push(String(e)));
  page.on("request", r=>{if(r.url()!==url) errors.push("external request")});
  await page.goto(url);
  const $ = sel=>page.locator(sel);
  const txt = sel=>$(sel).innerText();
  assert.equal(await $("#workspace").isVisible(),true);
  assert.match(await txt("#subject"), /Saignement observé/);
  assert.match(await txt("#why"), /Saignement absent à 0 ms, présent à 500 ms/);
  const initialSubject=await txt("#subject");
  assert.match(await txt("#readout"), /Brûlure\s*Inconnu/);
  for(const width of [1440,1024,768,390,320]) {
    await page.setViewportSize({width,height:960});
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    assert.ok(await page.evaluate(()=>document.body.scrollWidth <= innerWidth),"overflow "+width);
    await page.screenshot({path:path.join(dir,"rejeu-"+width+".png"),fullPage:true});
  }
  await page.setViewportSize({width:1440,height:960});
  await page.keyboard.press("/");
  await page.keyboard.type("degats");
  assert.equal(await $(".entry").count(),2);
  await page.keyboard.press("Enter");
  assert.equal(await txt("#clock"),"250 ms");
  assert.match(await txt("#subject"), /Dégâts reçus/);
  assert.equal(await $("#a2").getAttribute("aria-pressed"),"true");
  await $("#proof summary").click();
  assert.match(await txt("#raw"),/"order": 2/);
  await $(".entry").last().click();
  assert.match(await txt("#raw"),/"order": 3/);
  await $("#proof summary").click();
  await $("#query").fill("sans correspondance");
  assert.match(await txt("#empty"),/Aucun résultat/);
  await $("#query").press("Escape");
  await $("#filter").selectOption("3");
  assert.equal(await $(".entry").count(),1);
  await $(".entry").click();
  assert.match(await txt("#readout"),/Objet 03/);
  await $("#filter").selectOption("0");
  await $("#a1").click();
  assert.match(await txt("#readout"),/révision 3/);
  const seek = ms=>$("#scrub").evaluate((s,t)=>{s.value=t;s.dispatchEvent(new Event("input"))},ms);
  const snapshot = async()=>createHash("sha256").update(await page.evaluate(()=>JSON.stringify(
    ["clock","readout","subject","raw","digest"].map(id=>document.getElementById(id).textContent)
  ))).digest("hex");
  await seek(0);
  const times = await page.evaluate(()=>JSON.parse(document.getElementById("fixture").textContent).checkpoints.map(x=>x.t_ms));
  const hashes = new Map([[0,await snapshot()]]);
  for(const time of times.slice(1)) {
    await page.keyboard.press("ArrowRight");
    assert.equal(Number(await $("#scrub").inputValue()),time);
    hashes.set(time,await snapshot());
  }
  assert.match(await txt("#gap"),/Hors visibilité/);
  for(const time of times.reverse()){
    await seek(time);
    assert.equal(await snapshot(),hashes.get(time),"linear vs seek "+time);
    if(time===500)assert.equal(await txt("#subject"),initialSubject);
  }
  await $("#next").click();await $("#prev").click();
  assert.equal(await txt("#clock"),"0 ms");
  await $("#rate").selectOption("2");
  await $("#play").click();
  await page.waitForFunction(()=>document.getElementById("scrub").value==="1500");
  assert.match(await txt("#play"),/Lire/);
  await page.setContent(fs.readFileSync(file,"utf8").replace(/<script type="application\/json" id="fixture">.*?<\/script>/,
    '<script type="application/json" id="fixture">{}</script>'));
  assert.ok(await $("#failure").isVisible());
  assert.deepEqual(errors,[]);
  console.log("Rejeu enrichi OK | 5 layouts | keyboard, tied impacts, search, filters, empty, gap, failure, offline | "+hashes.size+" checkpoints");
}
(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true});
  try {await check(browser)} finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
