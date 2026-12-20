// Follow the current sidebar interaction without changing product state directly.
async function openFixtureThread(page, title) {
  const target = page.locator('.thread:visible').filter({hasText: title}).first();
  await page.waitForFunction(() => document.querySelector('.thread') || document.querySelector('#projects details.project'));
  if (!await target.count()) {
    const headings = page.locator('#projects details.project:not([open]) > summary');
    while (await headings.count() && !await target.count()) await headings.first().click();
  }
  await target.click();
}
module.exports = {openFixtureThread};
