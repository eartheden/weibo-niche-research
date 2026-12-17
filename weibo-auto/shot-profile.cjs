const PW = '/Users/liamwang/WorkBuddy/Claw/自媒体/x运营/node_modules/playwright';
const { chromium } = require(PW);
(async () => {
  const ctx = await chromium.launchPersistentContext('/Users/liamwang/.weibo-profile-pw', { headless: true, viewport: { width: 1280, height: 1000 }, locale: 'zh-CN' });
  const page = ctx.pages()[0] || await ctx.newPage();
  await page.goto('https://weibo.com/u/6637931064', { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(()=>{});
  await page.waitForTimeout(7000);
  await page.screenshot({ path: process.argv[2] || '/tmp/wbwork/profile-now.png' });
  const info = await page.evaluate(() => ({
    name: (document.querySelector('[class*=ProfileHeader]')?.innerText||document.body.innerText).replace(/\s+/g,' ').slice(0,260),
    avatar: (document.querySelector('img[class*=avatar], [class*=ProfileHeader] img')||{}).src
  }));
  console.log(JSON.stringify(info));
  await ctx.close();
})();
