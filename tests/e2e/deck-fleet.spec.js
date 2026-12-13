const { chromium } = require('playwright');
const fs = require('fs');
const [url, proj, shots] = process.argv.slice(2);
const out = []; let failed = 0;
const ok = (name, cond, extra) => { out.push(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + String(extra).slice(0, 260) : ''}`); if (!cond) failed++; };
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 1, colorScheme: 'dark' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  await page.goto(url);
  await page.waitForSelector('#chat .empty');

  // C: race → wall → both done
  await page.fill('#box', 'add a farewell function');
  await page.click('#raceBtn');
  await page.waitForSelector('#p-wall.on .runner');
  ok('C1 wall shows two runners', await page.locator('#p-wall .runner').count() === 2);
  await page.screenshot({ path: shots + '/10-wall-working.png' });
  await page.waitForFunction(() => document.getElementById('cDone').textContent === '2', null, { timeout: 60000 });
  ok('C2 both Done with a diff stat', (await page.textContent('#p-wall')).includes('1 file +4 −0'), await page.textContent('#p-wall .runner .meta'));
  ok('C3 project untouched so far', !fs.readFileSync(proj + '/app.py', 'utf8').includes('def bye'));
  ok('C4 rail lists the run and both runners', await page.locator('#runs .item.sub').count() === 2 && (await page.textContent('#runs')).includes('Race: add a farewell'));
  await page.screenshot({ path: shots + '/11-wall-done.png' });

  // runner detail
  await page.click('#p-wall .runner >> nth=0 >> text=Open');
  await page.waitForFunction(() => /Done\. I added/.test(document.getElementById('p-runner').textContent));
  ok('C5 runner transcript', (await page.textContent('#p-runner')).includes('Runner 1') && await page.locator('#p-runner details.work').count() >= 1);
  ok('C6 composer now talks to the runner', (await page.textContent('#sendBtn')) === 'Tell' && await page.isHidden('#raceBtn'));
  await page.screenshot({ path: shots + '/12-runner.png' });

  // diff + notes
  await page.click('#p-runner >> text=See changes');
  await page.waitForSelector('#p-diff table.diff tr.add');
  ok('D1 diff table with added lines', await page.locator('#p-diff tr.add').count() === 4, await page.locator('#p-diff tr.add').count());
  await page.click('#p-diff tr.add >> nth=1 >> td.ln button');
  await page.fill('#noteBox', 'Say goodbye instead of bye.');
  await page.click('[data-savenote]');
  ok('D2 note is attached to its line', (await page.textContent('#p-diff .noted')).includes('goodbye') && (await page.textContent('#p-diff')).includes('1 note ready'));
  await page.screenshot({ path: shots + '/13-diff-note.png' });
  await page.click('[data-sendnotes]');
  await page.waitForFunction(() => /Changed the greeting as your note asked/.test(document.getElementById('p-runner').textContent), null, { timeout: 60000 });
  ok('D3 the runner got the note with the quoted code and went back to work', (await page.textContent('#p-runner')).includes("> return 'bye ' + name") && (await page.textContent('#p-runner')).includes('Say goodbye instead'));

  // keep runner 1 → undo
  await page.click('#p-runner .head >> text=Keep');
  await page.waitForSelector('#p-wall.on .banner.ok');
  const kept = fs.readFileSync(proj + '/app.py', 'utf8');
  ok('E1 keep landed runner 1 in the project', kept.includes('def bye') && kept.includes("'hey '"), (await page.textContent('#p-wall .banner')).slice(0, 120));
  ok('E2 the run is cleared but can be undone', (await page.textContent('#p-wall')).includes('Undo the keep') && await page.locator('#p-wall .runner').count() === 0);
  await page.screenshot({ path: shots + '/14-kept.png' });
  await page.click('#p-wall >> text=Undo the keep');
  await page.waitForFunction(() => /put back/.test(document.querySelector('#p-wall .banner')?.textContent || ''));
  ok('E3 undo put the files back', !fs.readFileSync(proj + '/app.py', 'utf8').includes('def bye'));

  // F: a runner that needs permission → Allow from the wall
  await page.fill('#box', 'run a command to build it');
  await page.click('#sideBtn');
  await page.waitForSelector('#p-wall.on .runner.need', { timeout: 60000 });
  ok('F1 needs-you card on the wall with the request', (await page.textContent('#p-wall .runner.need')).includes('wants:') && (await page.textContent('#p-wall .runner.need')).includes('echo built'));
  ok('F2 header count', (await page.textContent('#cNeed')) === '1' && (await page.title()).startsWith('(1)'));
  await page.screenshot({ path: shots + '/15-needs-you.png' });
  // a Tell to a runner that is still busy is refused, and what you typed is still in the box
  await page.click('#p-wall .runner.need >> text=Open');
  await page.waitForSelector('#p-runner.on .head');
  await page.fill('#box', 'please also add a test for it');
  await page.click('#sendBtn');
  await page.waitForFunction(() => /still working/.test(document.querySelector('#p-runner .banner')?.textContent || ''), null, { timeout: 15000 });
  ok('F2b a refused Tell keeps your text', (await page.inputValue('#box')) === 'please also add a test for it', await page.inputValue('#box'));
  await page.fill('#box', '');
  await page.click('#p-runner .head >> text=Side task');
  await page.waitForSelector('#p-wall.on .runner.need');
  await page.click('#p-wall .runner.need [data-ans="y"]');
  await page.waitForFunction(() => /Done/.test(document.querySelector('#p-wall .runner .pill')?.textContent || ''), null, { timeout: 60000 });
  ok('F3 allowed from the wall, runner finished', (await page.textContent('#p-wall')).includes('1 file +1 −0'));
  await page.click('#p-wall >> text=Drop all');
  await page.waitForFunction(() => /dropped runner/.test(document.querySelector('#p-wall .banner')?.textContent || ''));
  ok('F4 dropped, diff parked', (await page.textContent('#p-wall .banner')).includes('parked for 14 days'));

  // G: stop a running turn in the session
  await page.keyboard.press('Escape');
  await page.selectOption('#mode', 'yolo');
  await page.fill('#box', 'do the slow thing');
  await page.click('#sendBtn');
  await page.waitForSelector('#stopBtn:not([hidden])');
  await page.waitForFunction(() => /sleep 20/.test(document.getElementById('chat').textContent));
  const t0 = Date.now();
  await page.click('#stopBtn');
  await page.waitForFunction(() => /interrupted|stopped/.test(document.getElementById('chat').textContent), null, { timeout: 15000 });
  ok('G1 stop ends the turn quickly', Date.now() - t0 < 8000 && await page.isHidden('#stopBtn'), (Date.now() - t0) + 'ms');
  // the bare address gives nothing away, and a request that claims another site is turned away
  const res = await ctx.request.get(new URL('/', url).href, { maxRedirects: 0 });
  const bare = { s: res.status(), t: await res.text(), u: res.headers()['location'] || '' };
  ok('G2 the bare address does not lead to the key', bare.s === 404 && !bare.t.includes(url.split('/t/')[1].replace(/\//g, '')) && !bare.u.includes('/t/'), JSON.stringify(bare).slice(0, 120));

  // H: palette, help, settings, history, attach
  await page.keyboard.press('Control+k');
  await page.fill('#pq', 'mode edits');
  ok('H1 palette filters', (await page.textContent('#plist')).includes('Permission mode: edits') && await page.locator('#plist .item').count() === 1);
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.getElementById('mode').value === 'edits');
  ok('H2 palette ran the command', true);
  await page.click('#chat'); await page.keyboard.press('?');
  ok('H3 help sheet', await page.isVisible('#sheet') && (await page.textContent('#sheetBody')).includes('How the Deck works'));
  await page.screenshot({ path: shots + '/16-help.png' });
  await page.click('#sClose');
  await page.click('#setBtn');
  ok('H4 settings sheet is one screen', await page.locator('#sheetBody label').count() === 5);
  await page.selectOption('#sRun', '3');
  await page.screenshot({ path: shots + '/17-settings.png' });
  await page.click('#sClose');
  await page.fill('#hq', 'slow thing');
  await page.waitForFunction(() => document.querySelectorAll('#hist .item').length >= 1);
  ok('H5 history search finds the session by what was said', (await page.textContent('#hist')).includes('do the slow thing'));
  await page.setInputFiles('#file', { name: 'my notes (v2).txt', mimeType: 'text/plain', buffer: Buffer.from('remember the milk\n') });
  await page.waitForFunction(() => /@\.chode\/uploads\//.test(document.getElementById('box').value));
  const att = (await page.inputValue('#box')).trim().slice(1);
  ok('H6 attached file saved and referenced', fs.readFileSync(proj + '/' + att, 'utf8') === 'remember the milk\n' && !/[ ()]/.test(att), att);

  // I: phone
  await page.setViewportSize({ width: 390, height: 780 });
  await page.screenshot({ path: shots + '/18-phone-chat.png' });
  ok('I1 no sideways scroll on a phone', await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  await page.click('#menuBtn');
  ok('I2 menu opens the rail', await page.isVisible('#rail'));
  await page.screenshot({ path: shots + '/19-phone-menu.png' });

  ok('Z1 no console errors', errors.length === 0, errors.join(' | '));
  console.log(out.join('\n')); console.log(failed ? `\n${failed} FAILED` : '\nALL PASS');
  await browser.close();
})().catch(e => { console.log(out.join('\n')); console.log('CRASH', e.message.slice(0, 900)); process.exit(1); });
