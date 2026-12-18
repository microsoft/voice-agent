import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';

assert.ok(process.argv[2], 'Pass a WAV file containing a short spoken greeting.');
const browser = await chromium.launch({
  channel: 'msedge',
  args: [
    '--enable-unsafe-swiftshader',
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${resolve(process.argv[2])}%noloop`,
  ],
});
const url = 'http://127.0.0.1:8799/';
const page = await browser.newPage({ viewport: { width: 1150, height: 800 } });
const errors = [];
page.on('response', (r) => {
  if (r.status() >= 400) console.error(r.status(), r.url());
});
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (msg) => {
  if (msg.type() === 'error') console.error(msg.text());
});
await page.addInitScript(() => {
  const read = AnalyserNode.prototype.getFloatTimeDomainData;
  AnalyserNode.prototype.getFloatTimeDomainData = function (samples) {
    read.call(this, samples);
    if (samples.some((v) => Math.abs(v) > 0.01)) window.played = true;
  };
});
try {
  await page.goto(url);
  await page.waitForSelector('#talk:enabled', { timeout: 12000 });
  for (const gesture of ['Bow', 'Curious', 'Comfort', 'Celebrate', 'Wave']) {
    await page.getByText(gesture, { exact: true }).click();
    assert.equal(await page.locator('canvas').getAttribute('data-gesture'), gesture);
  }
  await page.fill('input', 'Please wave and say hello in five words.');
  await page.press('input', 'Enter');
  await page.waitForFunction(
    () => window.played && document.querySelectorAll('#chat div').length >= 3,
    null,
    { timeout: 45000 },
  );
  await page.waitForSelector('form button:enabled');
  await page.evaluate(() => {
    window.played = false;
  });
  await page.click('#talk');
  await page.waitForFunction(() => window.played && document.querySelectorAll('.user').length === 2, null, {
    timeout: 45000,
  });
  await page.click('#end');
  assert.equal(await page.textContent('#talk'), 'Start talking');
  assert.deepEqual(errors, []);
  console.info(
    'Gesture controls, typed turn, synthetic microphone transcript and audible agent replies passed.',
  );
} finally {
  console.info(await page.textContent('#state'), errors, await page.locator('#chat div').count());
  await browser.close();
}
