// Run with Node and Playwright on the original synthetic demo only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {createHash} = require("node:crypto");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

async function check(browser) {
  const file = path.resolve(process.argv[2]);
  const folder = path.dirname(file);
  const local = process.argv[3] ? path.resolve(process.argv[3]) : path.resolve(__dirname, "../../.local");
  const url = pathToFileURL(file).href;
  const page = await browser.newPage({viewport:{width:1440,height:900}, offline:true});
  const errors = [];
  page.setDefaultTimeout(8000);
  page.on("pageerror", e=>errors.push(String(e)));
  page.on("request", r=>{ if (r.url()!==url && !r.url().startsWith("blob:")) errors.push("external request"); });
  await page.goto(url);
  await page.waitForFunction(()=>document.querySelector("#mesh").textContent.length>0, null, {timeout:5000});
  const $ = sel=>page.locator(sel);
  const text = sel=>$(sel).innerText();
  const snap = async name=>{
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
    assert.equal(await page.evaluate(()=>document.body.scrollWidth <= innerWidth), true, name);
    await page.screenshot({path:path.join(local,"atlas-"+name+".png"),fullPage:true});
  };
  assert.equal(await text("#source"),"Simulation");
  assert.equal(await text("#percent"),"7 / 8");
  assert.match(await text("#analysis"), /2 boucles/i);
  assert.match(await text("#mesh"), /12288 triangles/);
  await snap("2d");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"export");
  await $("#next").click();
  assert.equal(await text("#sample"),"2 / 49");
  await $("#prev").click();
  await $("#play").click();
  await page.waitForFunction(()=>Number(document.querySelector("#scrub").value)>=500);
  await $("#play").click();
  assert.equal(await $("#play").getAttribute("aria-label"),"Lire");
  await $("#scrub").press("End");
  assert.equal(await text("#sample"),"49 / 49");
  await $("#scrub").press("Home");
  // Compare rendered observations and inspector text at identical timestamps,
  // reached once through the step controls and once by random access.
  const replayHash=async()=>{
    const snapshot=await page.evaluate(()=>JSON.stringify({
      sample:document.querySelector("#sample").textContent,
      time:document.querySelector("#time").textContent,
      analysis:document.querySelector("#analysis").textContent,
      dots:dots.map(({x,y,o})=>[x,y,o]), gap:document.querySelector("#gap").textContent
    }));
    return createHash("sha256").update(snapshot).digest("hex");
  };
  const checkpoints=new Map([[0,await replayHash()]]);
  for(const sample of [4,17,31,48]){
    await page.evaluate(n=>{
      for(let i=0;i<n;i++)document.querySelector("#next").click();
    },sample-[...checkpoints.keys()].at(-1));
    assert.equal(await text("#sample"),(sample+1)+" / 49");
    checkpoints.set(sample,await replayHash());
  }
  for(const sample of [17,48,31,4,0]){
    await $("#scrub").evaluate((slider,time)=>{
      slider.value=String(time);
      slider.dispatchEvent(new Event("input",{bubbles:true}));
    },sample*500);
    assert.equal(await replayHash(),checkpoints.get(sample),"seek at "+sample);
  }
  await $("#surface").press("ArrowLeft");
  await $("#surface").press("r");
  await $("#relief").click();
  assert.equal(await $("#relief").getAttribute("aria-pressed"),"true");
  await snap("3d");
  await $("#track").selectOption("2");
  assert.match(await text("#analysis"),/Modèle 502/);
  await $("#analysis article").filter({hasText:"Groupe candidat"}).first().locator("button").last().click();
  assert.match(await text("#sample"),/5 \/ 17/);
  assert.match(await text("#analysis"),/Modèle 802/);
  await $('[data-tab="conditions"]').click();
  assert.match(await text("#analysis"),/quête 81/);
  await $('[data-tab="dialogues"]').click();
  assert.match(await text("#analysis"),/Traverser au gué/);
  await $(".manual select").selectOption("2");
  await page.getByText("Puis dialogue 31",{exact:false}).click();
  assert.equal(await text("#sample"),"2 / 4");
  assert.equal(await $(".manual select").inputValue(),"2");
  await $('[data-tab="gaps"]').click();
  assert.match(await text("#analysis"),/choix 2/);
  // Coverage is a bounded XY inspection window, not a percent of navigable space.
  await $("#map").selectOption("12");
  await $('[data-tab="coverage"]').press("Enter");
  assert.equal(await $(".sectorGrid button").count(),25);
  assert.equal(await $(".sectorGrid .withPoint").count(),8);
  assert.match(await text("#sectorCounts"),/17 à vérifier/);
  assert.doesNotMatch(await text("#analysis"),/%/);
  await snap("coverage");
  await $('.sectorGrid [aria-pressed="true"]').press("Enter");
  await page.keyboard.press("ArrowRight");
  assert.match(await text(".sectorDetail"),/Secteur \(0, 0\)/);
  assert.equal(await $(".sectorGrid button[tabindex='0']").count(),1);
  await $('.sectorMove [aria-label="Est"]').press("Enter");
  assert.match(await text(".sectorDetail"),/Secteur \(0, 0\)/);
  assert.match(await text(".sectorDetail"),/Aucun point/);
  await $("#coverageScope").selectOption({label:"C2 · PNJ et miniatures · P0"});
  assert.equal(await $(".sectorGrid .withPoint").count(),2);
  await page.getByText("Voir un secteur hors grille").click();
  assert.match(await text(".sectorDetail"),/Secteur \(-3, -2\)/);
  await $("#coverageScope").selectOption({label:"C1 · Ennemis · P0"});
  assert.equal(await $(".sectorGrid .withPoint").count(),3);
  const [sectorFile]=await Promise.all([page.waitForEvent("download"),
    page.getByText("Exporter ces secteurs",{exact:true}).click()]);
  assert.equal(sectorFile.suggestedFilename(),"secteurs.json");
  const sectors=JSON.parse(fs.readFileSync(await sectorFile.path()));
  assert.deepEqual(sectors.bounds,[-512,-768,768,512]);
  assert.equal(sectors.reachable_cells,null);
  assert.equal(sectors.plane,0);
  assert.equal(sectors.context,1);
  assert.equal(sectors.category,"enemy");
  assert.equal(sectors.cells.length,25);
  assert.equal(sectors.cells.filter(c=>c.status==="to_check").length,22);
  const witness=sectors.cells.find(c=>c.i===1&&c.j===0);
  assert.deepEqual(witness.evidence.map(e=>e.visit),[2,3]);
  assert.ok(witness.evidence.every(e=>e.sample===4&&e.sha256.length===64));
  assert.doesNotMatch(JSON.stringify(sectors),/chenal|Traverser au/);
  await $('.sectorGrid [aria-label^="Secteur (1, 0)"]').press("Enter");
  await $(".sectorDetail button").nth(1).press("Enter");
  assert.equal(await text("#sample"),"5 / 17");
  assert.match(await text("#analysis"),/Modèle 802/);
  await $("#map").selectOption("13");
  await $('[data-tab="coverage"]').click();
  assert.match(await text("#analysis"),/plan inconnu · 1/);
  assert.equal(await $(".sectorGrid .withPoint").count(),1);
  await $("#coverageScope").selectOption({label:"C1 · PNJ et miniatures · Plan inconnu"});
  assert.equal(await $(".sectorGrid").count(),0);
  assert.match(await text("#analysis"),/Aucun secteur attribué/);
  await $(".surveyWarning button").click();
  await $("#relief").click();
  assert.match(await text("#mesh"),/Altitude inconnue/);
  await $("#scrub").press("ArrowRight");
  assert.match(await text("#gap"),/Lacune/);
  await $("#next").click();
  assert.doesNotMatch(await text("#mesh"),/masqué/);
  await $("#map").selectOption("12");
  await $("#draw").click();
  await $("#surface").press("Enter");
  await $("#surface").click({position:{x:240,y:160}});
  await $("#surface").press("Enter");
  await $("#undo").click();
  await $("#surface").press("Escape");
  await $("#plus").click();
  await $("#center").click();
  await $("#export").click();
  async function download(label,expectedName) {
    const [file] = await Promise.all([page.waitForEvent("download"),$("#downloads").getByText(label).click()]);
    if(expectedName)assert.equal(file.suggestedFilename(),expectedName);
    return fs.readFileSync(await file.path());
  }
  const quality=JSON.parse(await download("Qualité des visites","qualite.json"));
  assert.equal(quality.visits.length,7);
  assert.equal(quality.source_losses,null);
  assert.ok(quality.visits.every(row=>row.source_losses===null));
  assert.deepEqual(await download("Télécharger agents.json"),fs.readFileSync(path.join(folder,"12","agents.json")));
  const report = JSON.parse(await download("Rapport des exclusions"));
  assert.equal(report.included.length,1);
  const data = await download("Analyse et preuves");
  assert.doesNotMatch(data.toString(),/chenal|Traverser au/);
  assert.equal(JSON.parse(data).analysis.groups.length,2);
  const branch=JSON.parse(data).manual_branches[0];
  assert.equal(branch.choice,2);
  assert.equal(branch.origin.sample,2);
  assert.equal(branch.following.sample,3);
  assert.equal(branch.sha256,JSON.parse(data).digests[branch.origin.visit]);
  assert.deepEqual(JSON.parse(data).analysis.dialogues[0].choices[1].targets,[]);
  assert.equal(JSON.parse(await download("Visites manquantes")).jobs.length,1);
  const drawing=JSON.parse(await download("Tracés manuels"));
  assert.equal(drawing.version,2);
  assert.deepEqual(drawing.axes,["x","y"]);
  assert.equal(drawing.lines[0].filehash,987654);
  assert.deepEqual(drawing.lines[0].calibration,{
    version:1,bounds:[-1152,-768,1152,768],raster_bounds:null,z_sign:1,origin:[0,0],
    terrain_axes:["x","z","y"],raster_origin:null,raster_bounds_source:null
  });
  assert.deepEqual(drawing.lines[0].points[0],[0,0]);
  assert.equal(drawing.lines[0].points.length,2);
  const upload = doc=>$("#downloads input").setInputFiles({
    name:"traces.json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify(doc))
  });
  async function reject(doc,pattern) {
    await upload(doc);
    await page.waitForFunction(()=>document.querySelector("#downloads input").value==="" &&
      document.querySelector("#downloads [role=status]").textContent.length>0);
    assert.match(await text("#downloads [role=status]"),pattern);
    assert.equal(await $("#drawer").isVisible(),true);
  }
  await reject({...drawing,source:"invalid"},/incompatibles/);
  const old=structuredClone(drawing);
  old.version=1;
  delete old.lines[0].calibration;
  await reject(old,/Format v1/);
  await reject({...drawing,axes:["y","x"]},/Calage incompatible/);
  for(const change of [{z_sign:-1},{version:2},{origin:[0,1]},{terrain_axes:["x","y","z"]},
                      {bounds:[-902,-768,1402,768]}]){
    const invalid=structuredClone(drawing);
    Object.assign(invalid.lines[0].calibration,change);
    // A valid new stroke before the incompatible one must not be added either.
    invalid.lines.unshift({...drawing.lines[0],points:[[5,6]]});
    await reject(invalid,/Calage incompatible/);
  }
  await upload(drawing);
  await $("#drawer").waitFor({state:"hidden"});
  await $("#export").click();
  assert.deepEqual(JSON.parse(await download("Tracés manuels")),drawing);
  await page.keyboard.press("Escape");
  for (const width of [1024, 820, 390, 320]) {
    await page.setViewportSize({width,height:800});
    await snap(String(width));
    await $('[data-tab="coverage"]').click();
    assert.equal(await $(".sectorGrid").evaluate(g=>g.scrollWidth<=g.clientWidth),true);
    if(width===320)await snap("coverage-320");
    await $('[data-tab="movement"]').click();
  }
  const html = fs.readFileSync(file,"utf8");
  async function variant(change) {
    const next = html.replace(/(<script id="data"[^>]*>)(.*?)(<\/script>)/,(_,a,data,b)=>{
      const db = JSON.parse(data);
      change(db);
      return a+JSON.stringify(db).replaceAll("<","\\u003c")+b;
    });
    await page.goto("about:blank");
    await page.setContent(next);
  }
  await variant(db=>{ db.visits[0].samples[0].t_ms=100; });
  await $("#scrub").press("Home");
  assert.match(await text("#gap"),/Avant la première/);
  assert.equal(await $("#analysis dl").count(),0);
  // Place a four-color calibration tile on an asymmetric world rectangle.
  const png = await page.evaluate(()=>{
    const tile=document.createElement("canvas");
    tile.width=tile.height=2;
    const g=tile.getContext("2d");
    ["#ff0000","#00ff00","#0000ff","#ffff00"].forEach((color,i)=>{
      g.fillStyle=color;g.fillRect(i%2,Math.floor(i/2),1,1);
    });
    return tile.toDataURL();
  });
  await page.setViewportSize({width:1440,height:900});
  const withTile=(db,offset=0)=>{
    const m=db.meshes["12"];
    m.png=png;m.raster_bounds=[-800+offset,-400,600+offset,700];
    m.png_sha256=createHash("sha256").update(Buffer.from(png.split(",")[1],"base64")).digest("hex");
    m.calibration.raster_origin="top-left";m.calibration.raster_bounds_source="manifest";
  };
  await variant(withTile);
  await page.waitForFunction(()=>document.querySelector("#mesh").textContent.includes("Vue du dessus"));
  // Independent oracle from the fixture's extent, 2D fit and requested camera motion.
  // Never reuse the renderer's project() or its inverse for expected values.
  const [w,h]=await $("#surface").evaluate(c=>[c.clientWidth,c.clientHeight]);
  const initialScale=.96*Math.min(w/2304,h/1536);
  const colors=[[255,0,0],[0,255,0],[0,0,255],[255,255,0]];
  const known=[[-600,500],[400,500],[-600,-200],[400,-200]];
  async function checkPixels(s,dx,dy){
    const pixels=known.map(([x,y])=>[w/2+dx+x*s,h/2+dy-y*s]);
    const actual=await page.evaluate(points=>points.map(([x,y])=>
      Array.from(terrain.getContext("2d").getImageData(x,y,1,1).data).slice(0,3)),pixels);
    assert.deepEqual(actual,colors);
  }
  await checkPixels(initialScale,0,0);
  await $("#draw").click();
  await $("#surface").press("+");
  await $("#surface").press("ArrowLeft");
  await $("#surface").press("ArrowUp");
  await $("#surface").press("Shift+ArrowRight");
  const s=1.25*initialScale;
  await checkPixels(s,-24,-25);
  const fmt=new Intl.NumberFormat("fr-FR",{useGrouping:false,maximumFractionDigits:2});
  assert.equal(await text("#coordinates"),"Centre · X "+fmt.format(24/s)+" · Y "+fmt.format(-25/s));
  await $("#surface").press("Enter");
  const position={x:Math.round(w/2-24+400*s),y:Math.round(h/2-25+200*s)};
  await $("#surface").hover({position});
  assert.match(await text("#coordinates"),/Pointeur · X 40[0-3]|Pointeur · X 39[7-9]/);
  await $("#surface").click({position});
  await $("#surface").press("Escape");
  await $("#export").click();
  const tileDrawing=JSON.parse(await download("Tracés manuels","traces.json"));
  const line=tileDrawing.lines[0];
  assert.deepEqual(line.calibration.raster_bounds,[-800,-400,600,700]);
  assert.equal(line.calibration.raster_origin,"top-left");
  assert.equal(line.calibration.raster_bounds_source,"manifest");
  assert.ok(Math.hypot(line.points[0][0]-24/s,line.points[0][1]+25/s)<1e-8);
  assert.ok(Math.hypot(line.points[1][0]-400,line.points[1][1]+200)*s<2);
  await page.keyboard.press("Escape");
  await snap("calibration");
  // Reproduce the audit defect. Only X bounds move; the PNG hash is identical.
  await variant(db=>withTile(db,250));
  await $("#export").click();
  await reject(tileDrawing,/Calage incompatible/);
  await page.keyboard.press("Escape");
  assert.equal(await $("#undo").isDisabled(),true);
  await variant(withTile);
  await $("#export").click();
  await upload(tileDrawing);
  await $("#drawer").waitFor({state:"hidden"});
  assert.equal(await $("#undo").isDisabled(),false);
  await $("#export").click();
  assert.deepEqual(JSON.parse(await download("Tracés manuels")),tileDrawing);
  await page.keyboard.press("Escape");
  await $("#relief").click();
  assert.match(await text("#mesh"),/12288 triangles/);
  assert.equal(await text("#coordinates"),"");
  await variant(db=>{
    db.visits=[]; db.planned=1; db.missing=[[12,"npc",1,1]];
    for (const k in db.analysis) if(Array.isArray(db.analysis[k]))db.analysis[k]=[];
  });
  assert.equal(await $("#play").isDisabled(),true);
  assert.equal(await $("#draw").isDisabled(),false);
  assert.equal(await $("#empty").isVisible(),false);
  await variant(db=>{
    db.visits=[]; db.meshes={}; db.planned=1; db.export=null; db.quality.visits=[];
    for(const k in db.analysis) if(Array.isArray(db.analysis[k]))db.analysis[k]=[];
  });
  assert.equal(await $("#play").isDisabled(),true);
  assert.equal(await $("#empty").isVisible(),true);
  await $('[data-tab="coverage"]').click();
  assert.match(await text("#analysis"),/Aucun relevé disponible/);
  await $("#export").click();
  assert.match(await text("#downloads"),/indisponible/);
  assert.equal(await $("#downloads button").count(),3);
  assert.deepEqual(errors,[]);
  console.log("Atlas OK | 5 layouts | keyboard, playback, gaps, evidence, coverage, 7 downloads, empty plan | calibration, v1 rejected, v2 round trip | offline");
}

(async()=>{
  const browser = await chromium.launch({channel:"msedge",headless:true});
  try { await check(browser); } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
