const { chromium } = require('playwright');
const fs = require('fs');
const pages = [
  ['wikipedia', 'https://en.wikipedia.org/wiki/Sloth'],
  ['cnn', 'https://edition.cnn.com/'],
  ['forbes', 'https://www.forbes.com/'],
  ['github', 'https://github.com/unslothai/unsloth'],
  ['huggingface', 'https://huggingface.co/unsloth'],
  ['duckduckgo', 'https://duckduckgo.com/?q=unsloth'],
  ['youtube', 'https://www.youtube.com/'],
  ['theverge', 'https://www.theverge.com/'],
  ['speedtest', 'https://www.speedtest.net/'],
  ['bbc', 'https://www.bbc.com/news'],
  ['imdb', 'https://www.imdb.com/'],
  ['weather', 'https://weather.com/'],
  ['dailymail', 'https://www.dailymail.co.uk/home/index.html'],
  ['stackoverflow', 'https://stackoverflow.com/questions'],
  ['reddit', 'https://www.reddit.com/r/LocalLLaMA/'],
  ['nytimes', 'https://www.nytimes.com/'],
  ['yahoo', 'https://www.yahoo.com/'],
  ['w3schools', 'https://www.w3schools.com/js/'],
];
(async () => {
  fs.mkdirSync('/tmp/shots', { recursive: true });
  const out = {};
  for (const mode of ['off', 'on']) {
    const port = fs.readFileSync(`/tmp/port_${mode}`, 'utf8').trim();
    const browser = await chromium.launch({ headless: false, args: ['--disable-blink-features=AutomationControlled'], proxy: { server: `http://127.0.0.1:${port}` } });
    for (const [name, url] of pages) {
      const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
      const page = await context.newPage();
      let finished = 0; const refused = {};
      page.on('requestfinished', () => finished++);
      page.on('requestfailed', (r) => {
        if ((r.failure()?.errorText || '').includes('TUNNEL')) { const h = new URL(r.url()).host; refused[h] = (refused[h] || 0) + 1; }
      });
      let status = 'error';
      try {
        const response = await page.goto(url, { waitUntil: 'load', timeout: 60000 });
        status = response ? response.status() : 'none';
        await page.waitForTimeout(8000);
      } catch (e) { status = 'ERR ' + String(e.message).split('\n')[0].slice(0, 60); }
      const textLength = await page.evaluate(() => document.body.innerText.length).catch(() => -1);
      await page.screenshot({ path: `/tmp/shots/${name}_${mode}.png` }).catch(() => {});
      out[name] = out[name] || {};
      out[name][mode] = { status, finished, refused: Object.keys(refused).sort(), textLength };
      await context.close();
    }
    await browser.close();
  }
  for (const [name, r] of Object.entries(out)) {
    console.log(`SITE ${name} | off: ${r.off.status} requests=${r.off.finished} refused=${r.off.refused.length} text=${r.off.textLength} | on: ${r.on.status} requests=${r.on.finished} refused=${r.on.refused.length} text=${r.on.textLength} | ${r.on.refused.slice(0, 5).join(',')}`);
  }
})();
