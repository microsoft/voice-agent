// Checks the lip sync in a browser, without Azure. The server must be running.
import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';

const executablePath = process.env.BROWSER_PATH; // another Chromium than Edge
const browser = await chromium.launch(executablePath ? { executablePath } : { channel: 'msedge' });
try {
  const page = await browser.newPage();
  await page.goto('http://127.0.0.1:8799/');
  const result = await page.evaluate(async () => {
    const { LipSync, Resampler } = await import('/lipsync.js');
    const tone = (hz, seconds = 1) =>
      Float32Array.from(
        { length: 24000 * seconds },
        (_, i) => 0.3 * Math.sin((2 * Math.PI * hz * i) / 24000),
      );
    const level = (hz) => Math.max(...new Resampler().process(tone(hz)).slice(100, -100).map(Math.abs));
    const lips = await LipSync.load();
    async function shapes(size) {
      lips.reset();
      lips.begin(10);
      const speech = tone(220);
      for (let i = 0; i < speech.length; i += size) lips.push(speech.slice(i, i + size));
      await lips.work;
      return lips.queue.map(({ at, weights }) => [at, ...weights]);
    }
    const whole = await shapes(24000),
      pieces = await shapes(777);
    lips.begin(20);
    const late = lips.push(tone(220));
    lips.reset(); // an interruption while the model is still busy
    await late;
    const afterReset = lips.queue.length;
    lips.begin(0);
    await lips.push(new Float32Array(24000));
    return {
      whole,
      pieces,
      afterReset,
      silence: lips.at(0.5),
      kept: level(1000),
      cut: level(11000),
    };
  });
  assert.equal(result.whole.length, 49); // 1 s of 20 ms shapes, less what the resampler holds back
  assert.ok(Math.abs(result.whole[0][0] - 9.92) < 1e-9, 'the first shape is due 80 ms before its audio');
  assert.equal(result.pieces.length, result.whole.length);
  for (const [i, shape] of result.whole.entries())
    for (const [j, value] of shape.entries()) assert.ok(Math.abs(value - result.pieces[i][j]) < 1e-3);
  assert.equal(result.afterReset, 0);
  assert.ok(result.silence.height < 0.1, 'silence closes the mouth');
  assert.ok(
    Math.abs(result.kept - 0.3) < 0.01 && result.cut < 0.01,
    `resampler: ${result.kept}, ${result.cut}`,
  );
  console.info('Lip sync: any piece size, timing, interruption, silence and resampling passed.');
} finally {
  await browser.close();
}
