#!/usr/bin/env python3
"""
微信读书搜一搜 公众号文章发现器（mp 直链版）

原理：微信读书网页版「搜一搜」可搜索公众号文章，返回 mp.weixin.qq.com 原文直链。
这是 2026-07-29 微信关闭 MP 跨号接口后唯一稳定的公众号文章发现通道。

前置：已通过微信读书扫码登录，登录态保存在 ~/.config/weread_state.json（由 scripts/weread_login.py 写入）

用法：
  python3 fetch_weread_week.py                    # 全部公众号
  python3 fetch_weread_week.py --account 山东高法  # 指定公众号
  python3 fetch_weread_week.py --days 4           # 最近N天（默认4，见下）

窗口为什么默认 4 天（按每周两次的调度节奏，如周二、周五 9:00）：
  两次调度的实际间隔为：
    周二→周五 = 3 天 ； 周五→下周二 = 4 天（跨周末）
  固定 3 天窗口会在**周二那期漏掉第 4 天（周一）**的文章；4 天可完整覆盖最长间隔。
  多覆盖的 1 天属上期已抓范围，由 `import_ima.py` 的跨期去重兜底（见 imported_cache）。
  更大的窗口会让两期窗口大幅重叠、抓取量翻倍并拉长单次运行时间，故默认 4 天。
"""

import json
import sys
import re
import asyncio
import argparse
from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
OUT = BASE / "mp_articles_weread.json"
STATE_PATHS = [
    Path.home() / ".config" / "weread_state.json",  # 登录态（weread_login.py 写入）
]

ACCOUNTS = ["山东高法", "上海一中法院", "上海二中院", "中国应用法学", "人民司法杂志社"]

# 来源级标题过滤：排除「无实务价值」的推送
#
# 背景：公众号性质不同，有的号兼做期刊发行/征文运营（如最高法机关刊《人民司法》
# 的杂志社号「人民司法杂志社」）：推送多为征文启事/期号目录/订阅广告，单篇实务
# 论文占比很低 —— 若不在此层拦掉，这些条目会经评分、精修一路流到周报候选池与
# IMA 知识库。
#
# 为什么用黑名单而非白名单：白名单（如「标题含"|"」）会误杀无署名的实务短文。
# 黑名单规则明确、零误杀，代价是需在发现新噪音类型时补规则。
#
# ⚠️ 发现该号推送新类型的运营内容（非实务文章）时，往这里补一条正则。
SKIP_PATTERNS = {
    "人民司法杂志社": [
        r"期目录",        # 《人民司法》2026年第18期目录
        r"总目录",        # 2025年《人民司法·案例》总目录
        r"征文启事",      # "劝学杯"/"两江·渝法红研杯"/"亭城杯" 等
        r"欢迎订阅",      # 订阅广告
        r"开始订阅",
        r"一书在手",
        r"用稿要求",      # 用稿要求及投稿方式
        r"编委座谈会",
        r"法律智库已上线",
    ],
}

SEARCH_URL = "https://search.weixin.qq.com/cgi-bin/newsearchweb/userclientjump?path=page/search/weread&query={kw}&platform=pc"


def parse_date(date_str: str) -> datetime:
    """解析微信读书的相对/绝对时间"""
    now = datetime.now(timezone(timedelta(hours=8)))
    if not date_str:
        return None
    m = re.search(r'(\d+)\s*分钟前', date_str)
    if m:
        return now - timedelta(minutes=int(m.group(1)))
    m = re.search(r'(\d+)\s*小时前', date_str)
    if m:
        return now - timedelta(hours=int(m.group(1)))
    m = re.search(r'(\d+)\s*天前', date_str)
    if m:
        return now - timedelta(days=int(m.group(1)))
    m = re.search(r'(\d+)\s*个月前', date_str)
    if m:
        return now - timedelta(days=30 * int(m.group(1)))
    m = re.search(r'(\d+)\s*年前', date_str)
    if m:
        return now - timedelta(days=365 * int(m.group(1)))
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone(timedelta(hours=8)))
        except ValueError:
            return None
    return None


def load_state() -> list:
    """加载登录态 cookie，必须含有效 wr_vid（微信读书登录凭证），否则视为未登录。

    本地 expires 已过期的 cookie 自动补丁到远期（2030-01-01）后再返回：
    微信读书服务端 session 与本地 cookie expires 并非同步失效（expires 已过
    但服务端仍可能有效）；不补丁会被 Playwright 按过期处理，表现为「登录态过期」
    的假失效——遇到时勿急着重扫，本函数已兜底。
    """
    PATCH_TO = 1893456000  # 2030-01-01
    now_ts = datetime.now().timestamp()
    for p in STATE_PATHS:
        if p.exists():
            try:
                data = json.loads(p.read_text())
            except json.JSONDecodeError:
                continue
            cookies = data.get("cookies", []) if isinstance(data, dict) else []
            if any(c.get("name") == "wr_vid" and c.get("value") for c in cookies):
                for c in cookies:
                    exp = c.get("expires")
                    if exp is not None and exp > 0 and exp < now_ts:
                        c["expires"] = PATCH_TO
                return cookies
    return []


def is_skipped(account: str, title: str) -> bool:
    """按号判断标题是否为无实务价值的运营内容（见 SKIP_PATTERNS）。"""
    for pat in SKIP_PATTERNS.get(account, []):
        if re.search(pat, title):
            return True
    return False


async def search_account(context, account: str, days: int) -> list:
    """搜索一个公众号的文章"""
    page = await context.new_page()

    kw = quote(account)
    await page.goto(SEARCH_URL.format(kw=kw), wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(8)

    # 滚动加载（最多 6 轮）
    prev = 0
    for r in range(6):
        for _ in range(3):
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(2)
        await asyncio.sleep(3)
        c = await page.evaluate("document.querySelectorAll('.search_list_item').length")
        if c == prev and r > 2:
            break
        prev = c
        if c > 500:
            break

    # 提取元数据
    arts_json = await page.evaluate("""(() => {
        const arts = [];
        document.querySelectorAll('.search_list_item').forEach((item, i) => {
            const t = item.querySelector('.article__title-text');
            const d = item.querySelector('.article__desc');
            const s = item.querySelector('.source__title');
            const dt = item.querySelector('.source__text.date');
            arts.push({
                idx: i,
                title: (t?.textContent || '').trim(),
                desc: (d?.textContent || '').trim().substring(0, 300),
                source: (s?.textContent || '').trim(),
                date: (dt?.textContent || '').trim(),
            });
        });
        return JSON.stringify(arts);
    })()""")
    arts = json.loads(arts_json)

    # 提取 mp 直链（拦截 window.open）
    urls_json = await page.evaluate("""(async function() {
        var sleep = ms => new Promise(r => setTimeout(r, ms));
        var items = document.querySelectorAll('.search_list_item');
        var orig = window.open;
        var results = [];
        var targets = Array.from({length: items.length}, (_, i) => i);
        for (var i = 0; i < targets.length; i++) {
            var captured = '';
            window.open = function(u) { captured = u; };
            items[targets[i]].scrollIntoView({block: 'center', behavior: 'instant'});
            items[targets[i]].click();
            await sleep(40);
            results.push({idx: targets[i], url: captured});
        }
        window.open = orig;
        return JSON.stringify(results);
    })()""")
    urls = json.loads(urls_json)
    url_map = {r["idx"]: r["url"] for r in urls}

    # URL 提取诊断：有元数据但直链全空 = 页面结构变化
    if arts and not any(url_map.values()):
        print(f"  [WARN] {account}: 提取到 {len(arts)} 条元数据但 mp 直链全为空，疑似页面结构变化", file=sys.stderr)

    # 合并 + 过滤
    cutoff = datetime.now(timezone(timedelta(hours=8))) - timedelta(days=days)
    results = []
    seen = set()
    for a in arts:
        url = url_map.get(a["idx"], "")
        if not url or "mp.weixin.qq.com" not in url:
            continue
        # 严格公众号名匹配（搜索结果可能混入其他号）
        if a["source"] != account:
            continue
        # 来源级噪音过滤（见 SKIP_PATTERNS）
        if is_skipped(account, a["title"]):
            continue
        if url in seen:
            continue
        seen.add(url)
        pub = parse_date(a["date"])
        if pub is None:
            continue  # 无法确定时间的文章跳过
        if pub < cutoff:
            continue
        results.append({
            "title": a["title"],
            "url": url,
            "publish_time": pub.strftime("%Y-%m-%d %H:%M"),
            "digest": a["desc"],
            "_source": account,
        })

    await page.close()
    return results


async def main_async(accounts, days):
    from playwright.async_api import async_playwright

    cookies = load_state()
    if not cookies:
        print("❌ 未找到有效微信读书登录态（缺 wr_vid）。请重新扫码：python3 scripts/weread_login.py", file=sys.stderr)
        sys.exit(1)

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=True)
        except Exception as e:
            print(f"❌ 浏览器启动失败: {e}", file=sys.stderr)
            print("请先安装 playwright 浏览器：python3 -m playwright install chromium", file=sys.stderr)
            sys.exit(1)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        )
        await context.add_cookies(cookies)

        # weread 备份标签页保持 session + 登录态过期检测
        keep = await context.new_page()
        await keep.goto("https://weread.qq.com/", wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3)
        live = await context.cookies("https://weread.qq.com")
        if not any(c.get("name") == "wr_vid" and c.get("value") for c in live):
            print("❌ 微信读书登录态已过期。请重新扫码：python3 scripts/weread_login.py", file=sys.stderr)
            sys.exit(1)

        all_articles = []
        empty_accounts = []
        for account in accounts:
            print(f"搜索: {account} ...")
            try:
                arts = await search_account(context, account, days)
                print(f"  -> {len(arts)} 篇")
                if not arts:
                    empty_accounts.append(account)
                all_articles.extend(arts)
            except Exception as e:
                print(f"  [ERR] {account}: {e}")
                empty_accounts.append(account)

        await browser.close()

    all_articles.sort(key=lambda x: x.get("publish_time", ""), reverse=True)
    OUT.write_text(json.dumps(all_articles, ensure_ascii=False, indent=2))
    print(f"\n总计 {len(all_articles)} 篇，已写入 {OUT}")
    for a in all_articles[:10]:
        print(f"  [{a['_source']}] {a['title'][:45]} | {a['publish_time']}")
    if empty_accounts:
        print(f"⚠️ 无结果账号: {', '.join(empty_accounts)}")


def main():
    parser = argparse.ArgumentParser(description="微信读书 公众号文章发现")
    parser.add_argument("--account", type=str, help="只搜索指定公众号")
    parser.add_argument("--days", type=int, default=4, help="最近N天（默认4，匹配每周两次的调度节奏）")
    args = parser.parse_args()

    accounts = ACCOUNTS
    if args.account:
        accounts = [a for a in ACCOUNTS if args.account.lower() in a.lower()]

    print(f"微信读书搜一搜: {len(accounts)} 个公众号, 最近 {args.days} 天")
    print()
    asyncio.run(main_async(accounts, args.days))


if __name__ == "__main__":
    main()
