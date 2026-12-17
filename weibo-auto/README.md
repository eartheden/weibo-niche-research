# weibo-auto · 微博运营自动化（阿麦 · 职场/搞钱赛道）

账号 uid `6637931064`（现昵称「阿麦的养生日常」，待改「阿麦的职场笔记」）的全权运营工具。目标：**扫码一次后长期复用登录态，无需再次登录**。

## 登录态持久化（已落地 2026-12-17）

- 登录 profile：`/Users/liamwang/.weibo-profile-pw`（Playwright `launchPersistentContext`，真实落盘）。
- 凭据备份：`~/.weibo-session/cookies-latest.json`（每次 `check` 自动刷新，权限 600）。
- 当前 cookie：21 条，`SUB` 有效期至 **2027-12-17**。
- 不要做的事：
  - 不要 `agent-browser close --all`、不要用临时 profile、不要 `state load` 到新上下文（会破坏/失效）。
  - 不要把 profile 或 cookie 文件复制进项目/GitHub。
- 兜底：若某天 `check` 返回 `hasTextarea=false`，**先重载并确认不是误判**；确失效时用 profile 打开 `https://passport.weibo.com/sso/signin?entry=miniblog&source=miniblog` 出二维码，让用户扫一次，之后仍自动落盘。

## 用法

```bash
cd /Users/liamwang/WorkBuddy/自媒体运营/weibo-auto

node wb.cjs check                                  # 判活：只看发布框 textarea
node wb.cjs posts 5                                # 回读主页最新 5 条
node wb.cjs post --text-file 稿子.txt \
  --img /abs/card.png,/abs/card2.png \
  --declare ai                                     # 可选 ai | fiction
node wb.cjs delete --prefix "正文开头前15字"        # 删掉自己的一条
node render-card.cjs /abs/card.html /abs/card.png  # HTML→1080×1440 PNG，并输出溢出指标
node shot-profile.cjs /abs/shot.png                # 主页截图
```

- 以上 node 命令都要带 `NODE_PATH=/Users/liamwang/WorkBuddy/Claw/自媒体/x运营/node_modules`。
- `render-card.cjs` 输出 `{sh,ch,bodyH,listBottom,bottomTop}`：要求 `sh<=1440` 且 `listBottom<=bottomTop-8`。

- 发布：`https://weibo.com` 首页发布框，`input[type=file]` 传图（支持多图），`textarea` 填文案，点 `button.woo-button-primary` 发送。成功判据：发送后 `textarea` 清空。
- 声明：`--declare ai` 勾「内容由AI生成」；`--declare fiction` 勾「内容为虚构演绎」。
- 失败返回码：2=未登录、3=发布失败、4=删除失败。

## 已知限制

- 置顶（`/ajax/statuses/setTopStatus`）是微博会员功能，本号试用次数已用完；未开会员，置顶不可用（2026-12-17 实测）。
- 昵称修改接口（`commitnickname`）报 `AC010701 系统繁忙`，且账号未绑手机；2026-12-17 再试 3 个候选名仍失败，需在微博 App 手动改（每年 1 次）。
- 账号当前昵称：`阿麦的养生日常`（历史遗留）；头像已换奶油纸底+墨黑 M+焦橙递增柱（2026-12-17）；简介已换职场版；首帖已发（工资袋 NO.01）。
- 日更（2026-12-18 开）：每天 12:00 含周末发 1 条，流程 `职场搞钱IP/日更SOP.md`，排期 `职场搞钱IP/日更排期-2026-12-19起.md`，账本 `职场搞钱IP/发布记录.md`，自动化 `95baef6c-15bb-4492-b56b-701dead4e459`（DAILY 12:00，validFrom 2026-12-19）。
- 历史 31 条养生微博已全部删除（2026-12-17 23:50，`/ajax/statuses/destroy` POST `id=<mid>`，页内 fetch 带 `x-xsrf-token` + credentials，1.8–2.7s/条，31/31 成功）；主页全部微博 = 1。备份在 `职场搞钱IP/旧博文备份-2026-12-17（删除前）.json`（不入库）。
- 批量删帖要点：`/ajax/statuses/mymblog?uid=6637931064&page=N&feature=0` 列全部 mid（每页 20）；destroy 成功返回的是被删微博 JSON（含 `"id"`、`visible`），**不是** `{"ok":1}`，HTTP 200 且含被删 id 即成功。
