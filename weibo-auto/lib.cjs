// 微博自动化工具库（技术赛道账号 · 全权运营用）
// 依赖：Playwright + 持久 profile /Users/liamwang/.weibo-profile-pw（扫码一次后长期复用，不再需要登录）
const fs = require('fs');
const path = require('path');
const PW = '/Users/liamwang/WorkBuddy/Claw/自媒体/x运营/node_modules/playwright';
const { chromium } = require(PW);

const PROFILE = '/Users/liamwang/.weibo-profile-pw';
const UID = '6637931064';
const HOME = 'https://weibo.com';
const PROFILE_URL = `https://weibo.com/u/${UID}`;
const SESSION_DIR = '/Users/liamwang/.weibo-session';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launch() {
  const ctx = await chromium.launchPersistentContext(PROFILE, {
    headless: true,
    viewport: { width: 1280, height: 1000 },
    locale: 'zh-CN',
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  return { ctx, page };
}

async function gotoHome(page) {
  await page.goto(HOME, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await sleep(5500);
}

// 判活：只认首页发布框 textarea（历史约定）
async function check(page) {
  await gotoHome(page);
  const st = await page.evaluate(() => {
    const ta = document.querySelector('textarea');
    return {
      hasTextarea: !!ta,
      url: location.href,
      title: document.title,
      snippet: document.body.innerText.replace(/\s+/g, ' ').slice(0, 80),
    };
  });
  if (st.hasTextarea) {
    await backupCookies(page.context());
  }
  return st;
}

async function backupCookies(ctx) {
  try {
    fs.mkdirSync(SESSION_DIR, { recursive: true });
    const cookies = await ctx.cookies();
    fs.writeFileSync(path.join(SESSION_DIR, 'cookies-latest.json'), JSON.stringify(cookies));
    fs.writeFileSync(
      path.join(SESSION_DIR, 'state.txt'),
      `${new Date().toISOString()} login=true cookies=${cookies.length}\n`
    );
    fs.chmodSync(path.join(SESSION_DIR, 'cookies-latest.json'), 0o600);
  } catch (e) {
    // 备份失败不影响主流程
  }
}

// 发布图文。images: 本地绝对路径数组（按顺序）；declare: 'ai' | 'fiction' | null
async function publish(page, { text, images = [], declare = null }) {
  await gotoHome(page);
  const hasTa = await page.evaluate(() => !!document.querySelector('textarea'));
  if (!hasTa) return { ok: false, reason: 'NOT_LOGGED_IN' };

  if (images.length) {
    await page.locator('input[type=file]').first().setInputFiles(images);
    await sleep(7000 + images.length * 3500);
  }
  const ta = page.locator('textarea').first();
  await ta.click();
  await ta.fill(text);
  await sleep(1200);

  if (declare) {
    const label = declare === 'ai' ? '内容由AI生成' : '内容为虚构演绎';
    await page.evaluate(() => {
      const el = [...document.querySelectorAll('span,div,a,button')]
        .filter((e) => e.offsetParent && (e.innerText || '').trim() === '内容声明')
        .pop();
      if (el) el.click();
    });
    await sleep(1800);
    const opt = page.locator(`text=${label}`).first();
    if (await opt.count()) {
      await opt.click({ timeout: 5000 }).catch(() => {});
      await sleep(1000);
    }
    await page.keyboard.press('Escape').catch(() => {});
    await sleep(800);
  }

  const send = page.locator('button.woo-button-primary', { hasText: '发送' }).last();
  if (!(await send.count())) return { ok: false, reason: 'NO_SEND_BUTTON' };
  await send.click({ timeout: 8000 }).catch(() => {});
  await sleep(6000);
  const after = await page.evaluate(() => {
    const ta = document.querySelector('textarea');
    const msgs = (document.body.innerText.match(/(发布成功|发送成功|系统繁忙|验证码|频繁|失败)[^\n]{0,20}/g) || []).slice(0, 4);
    return { taLen: ta ? ta.value.length : -1, msgs };
  });
  return { ok: after.taLen === 0, after };
}

// 拉取个人主页最新 N 条（便于回读核实）
async function latestPosts(page, n = 5) {
  await page.goto(PROFILE_URL, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await sleep(6500);
  return page.evaluate((n) => {
    return [...document.querySelectorAll('article')].slice(0, n).map((a) => ({
      text: (a.innerText || '').replace(/\n+/g, ' | ').slice(0, 300),
    }));
  }, n);
}

// 按正文前缀删除自己的一条微博
async function deletePost(page, textPrefix) {
  await page.goto(PROFILE_URL, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await sleep(6500);
  const idx = await page.evaluate((prefix) => {
    const arts = [...document.querySelectorAll('article')];
    return arts.findIndex((a) => (a.innerText || '').includes(prefix));
  }, textPrefix);
  if (idx < 0) return { ok: false, reason: 'NOT_FOUND' };
  const art = page.locator('article').nth(idx);
  await art.scrollIntoViewIfNeeded().catch(() => {});
  await art.hover();
  await sleep(900);
  const rect = await page.evaluate((i) => {
    const a = document.querySelectorAll('article')[i];
    const ico = a.querySelector('[class*=moreIcon]');
    if (!ico) return null;
    const r = ico.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }, idx);
  if (!rect) return { ok: false, reason: 'NO_MORE_ICON' };
  await page.mouse.move(rect.x, rect.y);
  await sleep(300);
  await page.mouse.click(rect.x, rect.y);
  await sleep(1500);
  const del = await page.evaluate(() => {
    const el = [...document.querySelectorAll('*')].filter(
      (e) => e.offsetParent && e.children.length === 0 && (e.innerText || '').trim() === '删除'
    )[0];
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  });
  if (!del) return { ok: false, reason: 'NO_DELETE_ITEM' };
  await page.mouse.move(del.x, del.y);
  await sleep(200);
  await page.mouse.click(del.x, del.y);
  await sleep(2000);
  const ok = await page.evaluate(() => {
    const btn = [...document.querySelectorAll('button,a,span,div')]
      .filter((e) => e.offsetParent && e.children.length === 0 && /^(确定|确认|删除)$/.test((e.innerText || '').trim()))
      .pop();
    if (!btn) return null;
    const r = btn.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  });
  if (!ok) return { ok: false, reason: 'NO_CONFIRM' };
  await page.mouse.move(ok.x, ok.y);
  await sleep(200);
  await page.mouse.click(ok.x, ok.y);
  await sleep(4000);
  return { ok: true };
}

module.exports = { launch, check, publish, latestPosts, deletePost, backupCookies, UID };
