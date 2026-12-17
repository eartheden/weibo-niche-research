#!/usr/bin/env node
// 用法：
//   node wb.cjs check                       判活（只认发布框 textarea）
//   node wb.cjs posts [n]                   看主页最新 n 条
//   node wb.cjs post --text-file a.txt [--img a.png,b.png] [--declare ai|fiction]
//   node wb.cjs delete --prefix "正文开头"
const fs = require('fs');
const [cmd, ...rest] = process.argv.slice(2);
const lib = require('./lib.cjs');

function arg(name) {
  const i = rest.indexOf('--' + name);
  return i > -1 ? rest[i + 1] : undefined;
}

(async () => {
  const { ctx, page } = await lib.launch();
  try {
    if (cmd === 'check') {
      const st = await lib.check(page);
      console.log(JSON.stringify(st));
      process.exitCode = st.hasTextarea ? 0 : 2;
    } else if (cmd === 'posts') {
      const n = parseInt(rest[0] || '5', 10);
      console.log(JSON.stringify(await lib.latestPosts(page, n), null, 1));
    } else if (cmd === 'post') {
      const textFile = arg('text-file');
      const text = textFile ? fs.readFileSync(textFile, 'utf8').trim() : arg('text');
      const images = (arg('img') || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const declare = arg('declare') || null;
      if (!text) throw new Error('missing --text-file or --text');
      const r = await lib.publish(page, { text, images, declare });
      console.log(JSON.stringify(r));
      process.exitCode = r.ok ? 0 : 3;
    } else if (cmd === 'delete') {
      const prefix = arg('prefix');
      if (!prefix) throw new Error('missing --prefix');
      const r = await lib.deletePost(page, prefix);
      console.log(JSON.stringify(r));
      process.exitCode = r.ok ? 0 : 4;
    } else {
      console.log('usage: wb.cjs check|posts|post|delete');
      process.exitCode = 1;
    }
  } finally {
    await ctx.close();
  }
})().catch((e) => {
  console.error('ERR', e.message.slice(0, 200));
  process.exitCode = 1;
});
