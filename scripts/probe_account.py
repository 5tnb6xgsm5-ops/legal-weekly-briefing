#!/usr/bin/env python3
"""新号可搜性探测（加号前置步骤）

用途：加新公众号进 ACCOUNTS 之前，先确认该号在微信读书搜一搜里
存在、可拿到 mp 直链、且确切 source 名是什么。

为什么必须探测：
  1) fetch_weread_week.py 的匹配是**严格相等**（source != account 即跳过），
     名字差一个字 = 0 结果（例：内容号叫「人民司法杂志社」，不是「人民司法」）。
  2) 探测脚本若漏掉「先访问 weread.qq.com 建 session」这一步，
     搜索页会返回 **0 条**——这是**假 0 命中**，会被误判成「该号搜不到」。

用法：
  python3 scripts/probe_account.py 人民司法              # 探测单个号
  python3 scripts/probe_account.py --baseline            # 跑池内号做对照组
  python3 scripts/probe_account.py 新号A 新号B            # 批量

判读规则（0 命中时必做）：
  | 对照组结果 | 判定 | 处置 |
  |-----------|------|------|
  | 也 0 条 | 工具故障（多半漏建 session / 登录态失效） | 修脚本，勿下「搜不到」结论 |
  | 有结果 | 新号确不可搜 | 才可判定该通道拿不到该号 |

基线判读：对照组（--baseline）只要能搜出结果即说明通道正常，不要求具体条数；
  结果为 0 时按工具故障处理。
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
STATE = Path.home() / ".config" / "weread_state.json"
SEARCH_URL = (
    "https://search.weixin.qq.com/cgi-bin/newsearchweb/userclientjump"
    "?path=page/search/weread&query={kw}&platform=pc"
)
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 池内号（对照组用）
BASELINE_ACCOUNTS = ["山东高法", "中国应用法学"]


def load_state() -> list:
    """加载登录态，并把本地已过期 cookie 补丁到远期（服务端 session 常仍有效）。"""
    if not STATE.exists():
        print(f"❌ 未找到登录态 {STATE}，请先跑 weread_login.py", file=sys.stderr)
        sys.exit(1)
    d = json.loads(STATE.read_text())
    cookies = d["cookies"] if isinstance(d, dict) else d
    for c in cookies:
        exp = c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            c["expires"] = 4102444800
    if not any(c.get("name") == "wr_vid" and c.get("value") for c in cookies):
        print("❌ 登录态缺 wr_vid，请重新扫码：python3 scripts/weread_login.py", file=sys.stderr)
        sys.exit(1)
    return cookies


async def probe(ctx, kw: str) -> list:
    page = await ctx.new_page()
    await page.goto(SEARCH_URL.format(kw=quote(kw)), wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(10)
    for _ in range(3):
        for _ in range(3):
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(2)
        await asyncio.sleep(2)
        if await page.evaluate("document.querySelectorAll('.search_list_item').length") > 300:
            break
    raw = await page.evaluate("""(() => {
        const out = [];
        document.querySelectorAll('.search_list_item').forEach((item) => {
            const t = item.querySelector('.article__title-text');
            const s = item.querySelector('.source__title');
            const dt = item.querySelector('.source__text.date');
            out.push({
                title: (t?.textContent || '').trim(),
                source: (s?.textContent || '').trim(),
                date: (dt?.textContent || '').trim(),
            });
        });
        return JSON.stringify(out);
    })()""")
    await page.close()
    return json.loads(raw)


async def main():
    ap = argparse.ArgumentParser(description="微信读书搜一搜 · 新号可搜性探测")
    ap.add_argument("accounts", nargs="*", help="待探测的公众号名")
    ap.add_argument("--baseline", action="store_true", help="跑池内号做对照组")
    ap.add_argument("--dump", action="store_true", help="打印全部命中标题（看栏目构成用）")
    args = ap.parse_args()

    targets = BASELINE_ACCOUNTS if (args.baseline or not args.accounts) else args.accounts

    from playwright.async_api import async_playwright
    cookies = load_state()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(user_agent=UA)
        await ctx.add_cookies(cookies)

        # ⚠️ 关键：必须先访问 weread.qq.com 建立 session，否则搜索页返回 0 条
        keep = await ctx.new_page()
        await keep.goto("https://weread.qq.com/", wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3)

        summary = {}
        for kw in targets:
            print(f"\n{'=' * 62}\n查询词：{kw}\n{'=' * 62}")
            try:
                arts = await probe(ctx, kw)
            except Exception as e:
                print(f"  [ERROR] {e}")
                continue
            print(f"  总命中：{len(arts)} 条")
            if not arts:
                print("  ⚠️ 0 命中 —— 先跑 --baseline 对照组，再判定是否可搜")
                summary[kw] = 0
                continue

            srcs = Counter(a["source"] for a in arts)
            exact = srcs.get(kw, 0)
            print(f"  source 分布（前 12）：")
            for s, n in srcs.most_common(12):
                mark = "  ← 严格匹配命中" if s == kw else ""
                print(f"    {n:>4} 条  「{s}」{mark}")

            if exact == 0:
                print(f"  ⚠️ 无 source 严格等于「{kw}」的条目 —— 名字可能不准，")
                print(f"     从上方分布里挑最接近的名字重试（严格相等匹配，差一字即 0）")
            else:
                hits = [a for a in arts if a["source"] == kw]
                print(f"\n  ✅ 严格匹配 {exact} 条，最近样本：")
                for a in hits[:12]:
                    print(f"    [{a['date']}] {a['title'][:58]}")
                if args.dump:
                    print(f"\n  --- 全部 {exact} 条（看栏目构成）---")
                    for a in hits:
                        print(f"    [{a['date']:>12}] {a['title'][:70]}")
            summary[kw] = exact

        await browser.close()

    print(f"\n{'=' * 62}\n汇总\n{'=' * 62}")
    for k, v in summary.items():
        print(f"  {v:>4} 条  {k}")
    if all(v == 0 for v in summary.values()):
        print("\n  🔴 全部为 0 —— 判为工具故障（检查登录态 / session 建立步骤），"
              "不得据此判定「搜不到」")


if __name__ == "__main__":
    asyncio.run(main())
