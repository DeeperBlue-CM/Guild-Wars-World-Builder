// Same local fixture as the playwright-cli run in tools/ux.ps1.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const check = require(path.resolve(process.argv[2]));

async function main() {
  const browser = await chromium.launch({channel: "msedge", headless: true});
  try {
    const page = await browser.newPage({offline: true});
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    assert.equal(await check(page), "GWWB_UX_OK");
    assert.deepEqual(errors, []);
    console.log("GWWB_UX_OK");
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
