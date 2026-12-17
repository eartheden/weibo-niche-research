const PW = '/Users/liamwang/WorkBuddy/Claw/自媒体/x运营/node_modules/playwright';
const { chromium } = require(PW);
(async () => {
  const html = process.argv[2], out = process.argv[3];
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1440 }, deviceScaleFactor: 1 });
  await p.goto('file://' + html);
  await p.waitForTimeout(1000);
  const overflow = await p.evaluate(() => ({ sh: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight, bodyH: document.body.scrollHeight, listBottom: (document.querySelector('.list')?.getBoundingClientRect().bottom||0), bottomTop: (document.querySelector('.bottom')?.getBoundingClientRect().top||0) }));
  console.log(JSON.stringify(overflow));
  await p.screenshot({ path: out });
  await b.close();
})();
