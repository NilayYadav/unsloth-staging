// ARM=label URL= PASS= OUT= [ADD=1] [MODEL=repo VARIANT=] node page.js 'question[:times]'...
// Real page: signs in, adds the skill from a file under Settings, asks, notes whether chat asked first. Deny is pressed on every question.
const { chromium } = require('playwright'); const fs = require('fs'); const { execFileSync } = require('child_process');
const { ARM, URL, PASS, OUT, CN } = process.env; fs.mkdirSync(OUT, { recursive: true }); const sleep = ms => new Promise(r => setTimeout(r, ms));
const answers = () => { try { return execFileSync('docker', ['exec', CN, 'cat', '/tmp/standin.jsonl']).toString().trim().split('\n').filter(Boolean).map(JSON.parse); } catch { return CN ? [] : (fs.existsSync('/tmp/standin.jsonl') ? fs.readFileSync('/tmp/standin.jsonl', 'utf8').trim().split('\n').filter(Boolean).map(JSON.parse) : []); } };
(async () => {
  const b = await chromium.launch({ args: ['--no-sandbox'] }); const ctx = await b.newContext({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2, locale: 'en-US' });
  const p = await ctx.newPage(); p.setDefaultTimeout(60000); const rows = [];
  const api = (path, m = 'GET', body) => p.evaluate(async ([path, m, body]) => { let t = localStorage.getItem('unsloth_auth_token') || ''; try { const j = JSON.parse(t); if (typeof j === 'string') t = j; } catch {} const r = await fetch(path, { method: m, headers: { Authorization: 'Bearer ' + t, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined }); const x = await r.text(); try { return JSON.parse(x); } catch { return { status: r.status, text: x.slice(0, 300) }; } }, [path, m, body]);
  const calm = async () => { for (let i = 0; i < 3; i++) { const l = p.locator('button').filter({ hasText: /^(Later|Not now|Remind me later|Skip|Got it|Dismiss)$/ }).filter({ visible: true }); if (await l.count()) await l.first().click({ timeout: 2500 }).catch(() => {}); await sleep(300); } };
  const button = n => p.getByRole('button', { name: n }).filter({ visible: true }); const running = () => p.locator('button[aria-label*="Stop gen"], button[aria-label="Stop"]').filter({ visible: true }).count();
  try {
    await p.goto(URL + '/chat', { waitUntil: 'domcontentloaded' }); await sleep(5000);
    if (await p.locator('input[type=password]').count()) { await p.locator('input[type=password]').first().fill(PASS); await button(/log ?in|sign ?in|continue/i).last().click(); await sleep(7000); } await calm();
    if (process.env.ADD) {
      let nav = p.getByRole('button', { name: /Apps, MCP & Skills/ }); if (!(await nav.count())) { await p.getByRole('button', { name: /^(Open )?settings$/i }).last().click(); await sleep(2000); }
      await nav.first().click(); await sleep(1500); await p.getByRole('tab', { name: /^Skills/ }).first().click(); await sleep(1500);
      await p.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click(); await sleep(700); await p.getByRole('menuitem', { name: /^New skill/ }).click(); await sleep(1500); await p.locator('[data-skill-from="skills.fromFile"]').click(); await sleep(1500);
      await p.locator('[data-add-box=file] input[type=file]').setInputFiles(__dirname + '/trip-costs.zip'); await p.locator('[data-add-skills]').waitFor(); await sleep(700); await p.locator('[data-add-submit]').filter({ visible: true }).last().click(); await sleep(4000);
      await p.screenshot({ path: `${OUT}/skill-added.png` }); await p.goto(URL + '/chat', { waitUntil: 'domcontentloaded' }); await sleep(4000); await calm();
    }
    const want = process.env.MODEL || 'unsloth/Qwen3-0.6B-GGUF'; let S = await api('/api/inference/status');
    if (!String(S.active_model || '').includes(want.split('/')[1])) { console.log('load', JSON.stringify(await api('/api/inference/load', 'POST', { model_path: want, gguf_variant: process.env.VARIANT || 'Q4_K_M', max_seq_length: 16384 })).slice(0, 200)); for (let i = 0; i < 900; i++) { await sleep(1000); S = await api('/api/inference/status'); if (S.active_model && !(S.loading || []).length) break; } await p.reload({ waitUntil: 'domcontentloaded' }); await sleep(6000); await calm(); }
    const off = (await api('/api/skills')).find(s => s.name === 'off-costs'); if (off) await api('/api/skills/off-costs/enabled', 'PUT', { enabled: false });
    console.log(ARM, 'model', S.active_model, '| skills', (await api('/api/skills')).filter(s => s.source !== 'bundled').map(s => `${s.name}:${s.enabled ? 'on' : 'off'}`).join(' '));
    for (const a of process.argv.slice(2)) {
      const [, q, n] = a.match(/^(.*?)(?::(\d+))?$/s);
      for (let r = 0; r < +(n || 1); r++) {
        await button(/^New chat/).first().click(); await sleep(1500); await calm(); const before = answers().length; const box = p.locator('textarea[aria-label="Message input"]').filter({ visible: true }).last(); await box.click(); await p.keyboard.type(q, { delay: 3 }); await sleep(300); await p.keyboard.press('Enter'); await sleep(1500);
        let asked = 0, idle = 0; const end = Date.now() + (process.env.REAL ? 900000 : 120000);
        while (Date.now() < end) { await sleep(500); if (await button(/^Deny$/).count()) { asked++; if (r === 0) await p.screenshot({ path: `${OUT}/${q.slice(0, 24).replace(/\W+/g, '-')}-question.png` }); await button(/^Deny$/).first().click(); await sleep(1200); idle = 0; if (asked > 4) break; continue; } idle = (await running()) ? 0 : idle + 1; if (idle > 6) break; }
        await sleep(800); const used = p.getByRole('button', { name: /^Used tool/ }).filter({ visible: true }); const c = await used.count(); if (c) { await used.nth(c - 1).click().catch(() => {}); await sleep(900); }
        if (r === 0) { await p.mouse.move(700, 5); await p.screenshot({ path: `${OUT}/${q.slice(0, 24).replace(/\W+/g, '-')}.png` }); }
        const got = answers().slice(before).pop(); const seen = await p.evaluate(() => (document.querySelector('main') || document.body).innerText);
        const row = { arm: ARM, ask: q, run: r, asked, result: got ? got.results[got.results.length - 1].slice(0, 300) : null, page: seen.slice(0, 3000) }; rows.push(row); console.log(JSON.stringify({ ...row, page: process.env.REAL ? seen.slice(0, 1500) : undefined }));
      }
    }
  } catch (e) { console.log('ERROR', e.stack.slice(0, 1200)); await p.screenshot({ path: `${OUT}/error.png` }).catch(() => {}); process.exitCode = 1; }
  fs.writeFileSync(`${OUT}/rows.json`, JSON.stringify(rows, null, 1)); await b.close();
})();
