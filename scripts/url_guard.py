#!/usr/bin/env python3
"""入库前校验——IMA 静默失败与来源污染的唯一防线。

两道独立校验，各防一类事故：

① **完整性**（`check_url`）——防静默失败
   背景：IMA `import_urls` 对一条「参数错误」的微信链接
   **仍返回 ret_code=0** 并照常生成知识库条目，只是正文抓不到——失败完全静默，
   服务端不报警。故「链接是否完整」只能在入库前于本地校验。
   判据：微信文章（/s?__biz=…）必须含 __biz/mid/idx/sn 且 sn 恰 32 位十六进制；
   微信短链（/s/<token>）token 长度 ≥ 10；通用：非空、无空白、无省略号、无 &amp;。

② **来源**（`check_source`）——防非公众号内容污染
   背景：知识库可能混入微博链接（weibo.com）与地方政府网站（*.gov.cn），
   来自三条通道：`.gov.cn` 被误判为「国务院/部委」（在 IMA 白名单内）、
   手工写队列绕过 run_pipeline 的 court_sources 过滤、全程缺来源硬校验。
   需求：**只让高质量的公众号内容入库**。故在入库前强制域名白名单。

用法：
    python3 url_guard.py <url> [<url>...]              # 仅完整性
    python3 url_guard.py --source <url> [<url>...]     # 完整性 + 来源白名单
    python3 url_guard.py --stdin [--source] < urls.txt
    python3 url_guard.py --self-test
"""
import json
import re
import sys
from urllib.parse import urlparse

WECHAT_SN_LEN = 32
_HEX32 = re.compile(r'^[0-9a-f]{32}$', re.I)
_WS = re.compile(r'\s')

# 允许入库的来源域名（精确匹配 host 或其后缀）
# 设计目标：只让高质量的公众号内容入库
ALLOWED_SOURCE_HOSTS = ('mp.weixin.qq.com',)


def check_url(url):
    """校验单条 URL，返回 (ok: bool, reason: str, hint: str)。"""
    if not url or not isinstance(url, str):
        return False, 'URL 为空', ''
    if _WS.search(url):
        return False, 'URL 含空白字符（多为换行/截断产物）', '请取完整单行 URL'
    if '…' in url or '...' in url:
        return False, 'URL 含省略号，是展示截断的产物', '请取完整 URL，勿用省略号形式'
    if '&amp;' in url:
        return False, 'URL 含 HTML 转义 &amp;', '将 &amp; 还原为 &'
    if not url.startswith(('http://', 'https://')):
        return False, '非 http(s) 链接', ''

    if 'mp.weixin.qq.com' in url:
        m = re.search(r'sn=([^&#\s]+)', url)
        if '/s/' in url and not m:
            token = url.split('/s/', 1)[1].split('?')[0].split('#')[0]
            if len(token) < 10:
                return False, f'微信短链 token 过短（{len(token)} 位）', '请取完整短链'
            return True, '', ''
        # /s? 参数式：四个参数缺一不可
        for key in ('__biz=', 'mid=', 'idx=', 'sn='):
            if key not in url:
                return False, f'微信文章 URL 缺参数 {key.rstrip("=")}', 'URL 被截断，请取完整链接'
        sn = m.group(1)
        if not _HEX32.match(sn):
            return False, (
                f'sn 长度 {len(sn)} 位，应为 {WECHAT_SN_LEN} 位十六进制（URL 被截断）'
            ), 'URL 被截断，请取完整链接'
        return True, '', ''

    if not url.startswith(('http://', 'https://')):
        return False, '非 http(s) 链接', ''
    if len(url) < 12:
        return False, 'URL 过短', ''
    return True, '', ''


def check_source(url, allowed=ALLOWED_SOURCE_HOSTS):
    """来源白名单校验：只允许指定域名入库。返回 (ok, reason, hint)。

    为什么需要：
        知识库可能混入微博链接（weibo.com）与地方政府网站（*.gov.cn）。三条通道：
        ① run_pipeline 的 `'gov.cn' in url` 会把任意地方政府网站误判为「国务院/部委」，
           而该类目在 IMA 导入白名单内 → 通过过滤；
        ② 手工写队列时，不经过 run_pipeline 的 court_sources 过滤；
        ③ 全链路缺少「来源必须是公众号」的硬校验。
        因此把来源判定从「分类逻辑」提到「入库硬门禁」——这才是唯一覆盖全部写入
        路径（脚本 / 手工 / MCP）的防线。
    """
    if not url or not isinstance(url, str):
        return False, 'URL 为空', ''
    try:
        parsed = urlparse(url)
    except Exception:
        return False, 'URL 无法解析出域名', ''
    if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password:
        return False, 'URL 形态不合法（仅接受 http/https，且不得含用户信息）', ''
    host = (parsed.hostname or '').lower()  # hostname 自动去端口与 userinfo
    if not host:
        return False, 'URL 无域名', ''
    for a in allowed:
        a = a.lower()
        if host == a or host.endswith('.' + a):
            return True, '', ''
    return (False, f'来源不在白名单：{host}',
            f'本项目只允许 {"/".join(allowed)} 的内容入库（当前为 {host}）')


def check_entry(url, enforce_source=True):
    """入库前完整校验 = 来源白名单 + URL 完整性。返回 (ok, reason, hint)。"""
    if enforce_source:
        ok, reason, hint = check_source(url)
        if not ok:
            return ok, reason, hint
    return check_url(url)


def check_urls(urls):
    """批量校验，返回 (ok_list, bad_list)。bad_list 元素为 (url, reason, hint)。"""
    ok, bad = [], []
    for u in urls:
        passed, reason, hint = check_url(u)
        (ok if passed else bad).append(u if passed else (u, reason, hint))
    return ok, bad


SELF_TEST_CASES = [
    # (url, 期望通过) —— 以下均为合成 exemplar，非真实文章链接
    ('http://mp.weixin.qq.com/s?__biz=EXAMPLEBIZ001==&mid=1000000001&idx=1&sn='
     '0123456789abcdef0123456789abcdef&chksm=examplechksm#rd', True),
    # 截断版：sn 只剩前 17 位（URL 被截断后的典型形态）
    ('https://mp.weixin.qq.com/s?__biz=EXAMPLEBIZ001==&mid=1000000001&idx=1&sn='
     '0123456789abcdef0', False),
    ('https://mp.weixin.qq.com/s?__biz=EXAMPLEBIZ002==&mid=1000000002&idx=2&sn='
     'fedcba9876543210fedcba9876543210&chksm=examplechksm2#rd', True),
    ('https://mp.weixin.qq.com/s/AbCdEfGhIjKlMn', True),
    ('https://mp.weixin.qq.com/s/AbC', False),
    ('http://mp.weixin.qq.com/s?__biz=EXAMPLEBIZ001==&mid=1000000001&idx=1', False),
    ('https://mp.weixin.qq.com/s?__biz=X&mid=1&idx=1&sn=0123456789abcdef0...', False),
    ('https://example.com/a?x=1&amp;y=2', False),
    ('https://example.com/article/12345', True),
    ('', False),
]

# 来源白名单自检（合成 exemplar）
SOURCE_SELF_TEST_CASES = [
    # (url, 期望通过)
    ('https://mp.weixin.qq.com/s/AbCdEfGhIjKlMn', True),
    ('http://mp.weixin.qq.com/s?__biz=EXAMPLEBIZ001==&mid=1000000001&idx=1&sn=0123456789abcdef0123456789abcdef', True),
    # 非白名单来源：社交平台短链
    ('https://weibo.com/1234567890/AbCdEfGhIjKlMn', False),
    # 非白名单来源：地方政府网站（域名后缀 gov.cn 不属于白名单）
    ('https://example.gov.cn/zwgk/content/00000000-0000-0000-0000-000000000000.html', False),
    ('https://sub.example.gov.cn/news/2026/0001.shtml', False),
    # AI+法律板块的媒体来源（有意不入库）
    ('https://example-legaltech.com/ai-lawyer-news', False),
    ('https://www.example-news.co.uk/legal/ai-drafting', False),
    ('https://www.example-news.com/legal/ai-brief-2026-09-18/', False),
    ('https://news.example.cn/newsDetail_forward_00000000', False),
    # 子域名伪装：前缀相似但不等于白名单域名
    ('https://mp.weixin.qq.com.evil.example/s/AbCdEfGhIjKlMn', False),
    ('https://notmp.weixin.qq.com/s/AbCdEfGhIjKlMn', False),
]


def _self_test():
    failed = 0
    for url, want in SELF_TEST_CASES:
        got, reason, _ = check_url(url)
        flag = 'OK ' if got == want else 'FAIL'
        if got != want:
            failed += 1
        print(f'  [{flag}] want={want} got={got} {reason:40s} {url[:70]}')
    total = len(SELF_TEST_CASES)
    print(f'\n完整性自检：{total - failed}/{total} 通过\n')

    sfailed = 0
    for url, want in SOURCE_SELF_TEST_CASES:
        got, reason, _ = check_source(url)
        flag = 'OK ' if got == want else 'FAIL'
        if got != want:
            sfailed += 1
        print(f'  [{flag}] want={want} got={got} {reason:40s} {url[:66]}')
    stotal = len(SOURCE_SELF_TEST_CASES)
    print(f'\n来源白名单自检：{stotal - sfailed}/{stotal} 通过')
    return 1 if (failed or sfailed) else 0


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    if args in (['-h'], ['--help']):
        print(__doc__)
        return 0
    if args == ['--self-test']:
        return _self_test()

    enforce_source = '--source' in args
    args = [a for a in args if a != '--source']

    if args == ['--stdin']:
        urls = [l.strip() for l in sys.stdin if l.strip()]
    else:
        urls = args

    ok, bad = [], []
    for u in urls:
        passed, reason, hint = check_entry(u, enforce_source=enforce_source)
        (ok if passed else bad).append(u if passed else (u, reason, hint))

    print(json.dumps({
        'mode': '完整性+来源白名单' if enforce_source else '仅完整性',
        'ok': len(ok),
        'bad': len(bad),
        'items': [{'url': u, 'reason': r, 'hint': h} for u, r, h in bad],
        'passed': ok,
    }, ensure_ascii=False, indent=2))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
