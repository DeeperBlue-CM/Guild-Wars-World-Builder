// Coverage map on SYN-WORLD-01 only. Builds its own synthetic inputs offline.
// Usage: node tests/ux/coverage.cjs [output-folder]   (Playwright + Microsoft Edge)
const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const root = path.resolve(__dirname, "../..");
const python = process.env.PYTHON || "python";

function run(args, expected = 0) {
  const result = spawnSync(python, ["-B", ...args], {cwd: root, encoding: "utf8"});
  assert.equal(result.status, expected, result.stderr);
  return result.stdout.trim().split(/\r?\n/);
}

function inputs(folder) {
  const [manifest] = run(["tools/py4gw/world_demo.py", path.join(folder, "home")]);
  // Invented trapezoids around the synthetic glade only. Map 8 has no mask.
  const pathing = path.join(folder, "pathing.json");
  fs.writeFileSync(pathing, JSON.stringify({format: "gwwb-pathing", version: 1, maps: [{map_id: 7, plane_map: [[0, 0]],
    planes: [{zplane: 0, trapezoids: [{XTL: -1500, XTR: 1500, YT: 800, XBL: -1700, XBR: 1700, YB: -800}]}]}]}));
  // Invented variant list: map 8 plays the event variant of map 7.
  const variants = path.join(folder, "variants.json");
  fs.writeFileSync(variants, JSON.stringify({format: "gwwb-map-variants", version: 1, source: "py4gw-reforged",
    variants: [{map_id: 8, base_map_id: 7, event: "Wintersday"}]}));
  const page = path.join(folder, "coverage.html");
  run(["tools/py4gw/coverage_map.py", manifest, "--pathing", pathing, "--context-file", variants,
       "--summary", path.join(folder, "summary.json"), "--html", page]);
  // The widget path: every session of the local source folder, no map context.
  const local = path.join(folder, "local");
  run(["-c", "import sys; sys.path.insert(0, 'tools/py4gw/WorldBuilder'); " +
       "from gwwb_world.world_coverage import build_local_map; " +
       "r = build_local_map(sys.argv[1], sys.argv[2]); assert r['state'] == 'ok' and r['sessions'] == 1, r",
       path.join(folder, "home", "sessions", "synthetic"), local]);
  const plain = path.join(local, "coverage-map.html");
  const empty = path.join(folder, "coverage-empty.html");
  run(["tools/py4gw/coverage_map.py", "--summary", path.join(folder, "empty.json"), "--html", empty]);
  const broken = path.join(folder, "broken.json");
  fs.writeFileSync(broken, '{"format":"gwwb-session","secret":"SYNTHETIC_ECHO_PROBE"}');
  const error = path.join(folder, "coverage-error.html");
  run(["tools/py4gw/coverage_map.py", broken, "--summary", path.join(folder, "never.json"), "--html", error], 2);
  assert.equal(fs.existsSync(path.join(folder, "never.json")), false);
  return {page, plain, empty, error};
}

async function open(browser, file, width) {
  const url = pathToFileURL(file).href;
  const page = await browser.newPage({viewport: {width, height: 900}, offline: true});
  const errors = [];
  page.setDefaultTimeout(5000);
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  page.on("request", r => { if (r.url() !== url && !r.url().startsWith("data:")) errors.push("external request"); });
  await page.goto(url);
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  return {page, errors};
}

async function fits(page, name) {
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "overflow " + name);
}

async function check(browser, folder) {
  const files = inputs(folder);
  const html = fs.readFileSync(files.page, "utf8");
  assert.doesNotMatch(html, /<script[^>]+src|<link[^>]+href|https?:\/\/(?!www\.w3\.org)/i);

  for (const width of [360, 1440]) {
    const {page, errors} = await open(browser, files.page, width);
    const $ = sel => page.locator(sel);
    assert.equal(await $("#workspace").isVisible(), true);
    assert.match(await $("#privacy").innerText(), /Private by default/);
    assert.match(await $("#privacy").innerText(), /Nothing is uploaded/);
    // Keyboard: the first stop is the map and plane selector, then the layer toggles.
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.id), "scope");
    assert.equal(await $("#scope option").count(), 2);
    assert.equal(await $("#scope").inputValue(), "0");
    // Map context is text only: the event variant and its regular map stay separate scopes.
    assert.deepEqual(await $("#scope option").allInnerTexts(),
                     ["Map 7 · regular · plane 0", "Map 8 · Wintersday variant of map 7 · plane 0"]);
    assert.match(await $("#context").innerText(), /^Regular map, kept apart from any event variant/);
    assert.match(await $("#map").getAttribute("aria-label"), /Map 7 · regular · plane 0/);
    assert.match(await $("#coverage").innerText(), /^Explored \d+\.\d% of reachable cells$/);
    assert.match(await $("#coverage-detail").innerText(), /^\d+ of \d+ reachable cells traversed/);
    await fits(page, "measured " + width);
    await page.screenshot({path: path.join(folder, "coverage-measured-" + width + ".png"), fullPage: true});
    await page.keyboard.press("ArrowDown");
    await page.evaluate(() => document.getElementById("scope").dispatchEvent(new Event("change")));
    assert.equal(await $("#scope").inputValue(), "1");
    assert.equal(await $("#coverage").innerText(), "Coverage unknown");
    assert.match(await $("#context").innerText(), /^Wintersday variant of map 7, kept apart from the regular map \(basis: host map variant list\)\.$/);
    assert.match(await $("#caption").innerText(), /^Map 8 · Wintersday variant of map 7 · plane 0\./);
    assert.match(await $("#coverage-detail").innerText(), /no reachable mask/);
    assert.doesNotMatch(await $("#workspace").innerText(), /\d+(\.\d+)?\s*%/);
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.id), "layer-unknown");
    const before = await $("#map").evaluate(c => c.toDataURL());
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.id), "layer-path");
    await page.keyboard.press("Space");
    assert.equal(await $("#layer-path").isChecked(), false);
    assert.notEqual(await $("#map").evaluate(c => c.toDataURL()), before);
    await page.keyboard.press("Space");
    assert.equal(await $("#layer-path").isChecked(), true);
    const focus = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);
    assert.notEqual(focus, "none");
    assert.match(await $("#map").getAttribute("aria-label"), /Coverage unknown/);
    assert.match(await $("#reasons").textContent(), /unverified compass range/);
    await fits(page, "map " + width);
    await page.screenshot({path: path.join(folder, "coverage-" + width + ".png"), fullPage: true});
    assert.deepEqual(errors, []);
    await page.close();
  }

  // Built by the widget path from the local sessions folder, without map context.
  for (const width of [360, 1440]) {
    const {page, errors} = await open(browser, files.plain, width);
    const $ = sel => page.locator(sel);
    assert.equal(await $("#workspace").isVisible(), true);
    assert.deepEqual(await $("#scope option").allInnerTexts(), ["Map 7 · plane 0", "Map 8 · plane 0"]);
    assert.equal(await $("#context").innerText(), "Season unknown: no map variant information for this map.");
    assert.equal(await $("#coverage").innerText(), "Coverage unknown");
    await fits(page, "local " + width);
    await page.screenshot({path: path.join(folder, "coverage-local-" + width + ".png"), fullPage: true});
    assert.deepEqual(errors, []);
    await page.close();
  }

  for (const [file, id, text] of [[files.empty, "#empty", /No exploration recorded yet/],
                                  [files.error, "#error", /could not be read/]]) {
    for (const width of [360, 1440]) {
      const {page, errors} = await open(browser, file, width);
      assert.equal(await page.locator(id).isVisible(), true);
      assert.equal(await page.locator("#workspace").isVisible(), false);
      assert.match(await page.locator(id).innerText(), text);
      assert.doesNotMatch(await page.content(), /SYNTHETIC_ECHO_PROBE/);
      await fits(page, id + " " + width);
      await page.screenshot({path: path.join(folder, "coverage" + id.replace("#", "-") + "-" + width + ".png")});
      assert.deepEqual(errors, []);
      await page.close();
    }
  }
  console.log("Coverage map OK | 360 and 1440 px | keyboard, measured and unknown coverage, layers, map context, local folder, empty, error | offline");
}

(async () => {
  const folder = process.argv[2] ? path.resolve(process.argv[2]) : fs.mkdtempSync(path.join(os.tmpdir(), "gwwb-coverage-"));
  fs.mkdirSync(folder, {recursive: true});
  const browser = await chromium.launch({channel: "msedge", headless: true});
  try { await check(browser, folder); } finally { await browser.close(); }
  console.log(folder);
})().catch(err => { console.error(err); process.exitCode = 1; });
