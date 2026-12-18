// Run one published program per page, using the same controls as visitors.
const { chromium } = require('playwright');
const { readFileSync, writeFileSync } = require('node:fs');
const { createHash } = require('node:crypto');
const assert = require('node:assert/strict');

async function checkAllPrograms(baseURL, outputPath) {
  const checksums = JSON.parse(readFileSync('lift_annotations/dashboard/data/program_hashes.json'));
  const browser = await chromium.launch({ headless: true });
  const results = {};
  const failures = [];
  const pending = Object.entries(checksums).values();
  async function checkPage() {
    const page = await browser.newPage({ baseURL });
    for (const [identifier, hash] of pending) {
      try {
        await page.goto('/cases/' + identifier + '/prolog');
        const source = await page.locator('.program-source code').textContent();
        assert.equal(createHash('sha256').update(source).digest('hex'), hash);
        await page.locator('[data-run]').click();
        await page.locator('[data-state="match"],[data-state="mismatch"],[data-state="error"]').waitFor();
        const state = await page.locator('[data-program]').getAttribute('data-state');
        assert.equal(state, 'match', await page.locator('[data-execution-status]').innerText());
        const answer = await page.locator('[data-output]').innerText();
        const expectedChecks = {
          Accepted: ['False', 'True'], Dismissed: ['False', 'False'], Remanded: ['True', 'Skipped']
        };
        assert.deepEqual(await page.locator('[data-check] strong').allTextContents(), expectedChecks[answer]);
        assert.ok(await page.locator('[data-definition="remand_required"]').count());
        assert.ok(await page.locator('[data-definition="eligibility_met"]').count());
        results[identifier] = answer;
        if (Object.keys(results).length % 50 === 0) console.log(Object.keys(results).length, 'checked');
      } catch (error) {
        console.error(identifier, error.message);
        failures.push(identifier);
      }
    }
  }
  try {
    await Promise.all(Array.from({ length: 4 }, checkPage));
  } finally {
    await browser.close();
  }
  writeFileSync(outputPath, JSON.stringify(results, null, 2));
  console.log(Object.keys(results).length, 'verified,', failures.length, 'failures');
  assert.equal(failures.length, 0);
}

checkAllPrograms(process.argv[2], process.argv[3]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
