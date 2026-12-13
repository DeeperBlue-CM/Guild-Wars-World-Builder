async page => {
  const assert = (ok, message) => { if (!ok) throw new Error(message); };
  const read = id => page.locator('#' + id).textContent();
  const widths = [[1366, 768], [768, 900], [390, 844], [320, 740]];
  let reference;
  for (const [width, height] of widths) {
    await page.setViewportSize({ width, height });
    await page.setContent(__FIXTURE__);
    const points = await page.evaluate(() => {
      const map = document.querySelector('svg').getScreenCTM().inverse();
      return [...document.querySelectorAll('figure button')].map(button => {
        const box = button.getBoundingClientRect();
        const point = new DOMPoint(box.x + box.width / 2, box.y + box.height / 2).matrixTransform(map);
        return [point.x, point.y];
      }).flat();
    });
    reference ??= points;
    assert(points.every((n, i) => Math.abs(n - reference[i]) < 0.1), 'Map drift at ' + width);
    assert(await read('z') === '0', 'Zero lost');
    await page.keyboard.press('Tab');
    assert(await page.locator('#filter:focus-visible').count(), 'Missing visible keyboard focus');
    await page.keyboard.press('Space');
    assert(await page.locator('#known').isHidden(), 'Filter failed');
    assert(await read('entity') === 'Inconnu 42' && await read('z') === 'Inconnue', 'Unknown lost');
    await page.keyboard.press('Tab');
    assert(await page.locator('#unknown:focus-visible').count(), 'Unexpected tab order');
    await page.keyboard.press('Enter');
    assert(await read('ref') === 'fixture-seg / 0', 'Wrong source');
    await page.locator('#reset').click();
    assert(await read('track') === 'fixture-track-2' && await read('count') === '2 entités', 'Reset failed');
    await page.locator('#unknown').click();
    assert(await read('track') === 'fixture-track-1', 'Selection failed');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Overflow ' + width);
    await page.screenshot({path: '.local/ux-' + width + '.png', fullPage:true});
    await page.goto('about:blank');
  }
  return 'GWWB_UX_OK';
}
