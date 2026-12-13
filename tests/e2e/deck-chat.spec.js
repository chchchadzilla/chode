const { chromium } = require('playwright');
const fs = require('fs');
const [url, proj, shots] = process.argv.slice(2);
const out = []; let failed = 0;
const ok = (name, cond, extra) => { out.push(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + extra : ''}`); if (!cond) failed++; };
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  const external = [];
  page.on('request', r => { if (!r.url().startsWith('http://127.0.0.1') && !r.url().startsWith('data:')) external.push(r.url()); });
  await page.goto(url);
  await page.waitForSelector('#chat .empty');
  ok('A1 empty state shown', (await page.textContent('#chat .empty')).includes('What should we build'));
  ok('A2 title names the project', (await page.title()).includes('proj-deck'), await page.title());
  ok('A3 brain shown', (await page.textContent('#brain')).includes('local'));
  await page.screenshot({ path: shots + '/01-empty.png' });

  // B: a message in ask mode → permission card → allow
  await page.fill('#box', 'add a farewell function');
  await page.click('#sendBtn');
  await page.waitForSelector('#chat .card.ask');
  ok('B1 permission card with a diff', (await page.textContent('#chat .card.ask')).includes('edit_file') && await page.locator('#chat .card.ask .diffpre .add').count() > 0);
  await page.waitForFunction(() => document.getElementById('cNeed').textContent === '1');
  ok('B2 needs-you count and title', (await page.title()).startsWith('(1) '), await page.title());
  await page.screenshot({ path: shots + '/02-permission.png' });
  await page.click('#chat .card.ask [data-allow]');
  await page.waitForFunction(() => /Done\. I added/.test(document.getElementById('chat').textContent));
  ok('B3 file changed in the project', fs.readFileSync(proj + '/app.py', 'utf8').includes('def bye'));
  ok('B4 work folded', (await page.textContent('#chat details.work summary')).startsWith('Worked'));
  ok('B5 markdown rendered', await page.locator('#chat .msg.bot .b li').count() === 2 && await page.locator('#chat .msg.bot .b code').count() >= 1);
  await page.waitForFunction(() => document.getElementById('cNeed').textContent === '0');
  ok('B6 title cleared', !(await page.title()).startsWith('('));
  await page.screenshot({ path: shots + '/03-chat-done.png' });

  ok('Z1 no console errors', errors.length === 0, errors.join(' | ').slice(0, 300));
  ok('Z2 nothing loaded from the network', external.length === 0, external.join(' ').slice(0, 200));
  console.log(out.join('\n')); console.log(failed ? `\n${failed} FAILED` : '\nALL PASS');
  await browser.close();
})().catch(e => { console.log(out.join('\n')); console.log('CRASH', e.message.slice(0, 600)); process.exit(1); });
