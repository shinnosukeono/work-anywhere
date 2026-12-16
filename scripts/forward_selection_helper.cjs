const assert = require('node:assert/strict');

// Exercise the public settings entry. Phones show the sidebar only after Back.
async function startForwarding(page) {
  const fromList = !await page.locator('#settingsButton').isVisible();
  const threadId = fromList ? await page.evaluate(() => selectedThread.id) : null;
  const threadTitle = fromList ? await page.evaluate(() => selectedThread.title) : null;
  if (fromList) await page.click('#back');
  await page.click('#settingsButton');
  await page.getByRole('button', {name:'转发消息', exact:true}).click();
  if (fromList) {
    await page.locator('#forwardThreadPicker').waitFor();
    const target=page.locator(`#projects .thread[data-thread-id="${threadId}"]:visible`).first();
    if(!await target.count()){
      if(!await page.locator('#sessionSearch').isVisible())await page.locator('#sessionSearchToggle').click();
      await page.locator('#sessionSearch').fill(threadTitle);
    }
    await target.click();
  }
  await page.locator('#forwardSelectionBar').waitFor();
  assert.equal(await page.locator('.forward-select:checked').count(), 0);
  assert(await page.locator('#forwardSelectionNext').isDisabled());
}
module.exports = {startForwarding};
