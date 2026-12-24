#!/usr/bin/env bash
# publish_check.sh — 发布前安全检查（发布门禁）
#
# 用法：在仓库根目录运行  bash scripts/publish_check.sh
# 铁律：任何 push / Release / 打 tag 之前必须先跑本脚本；非 git 仓库或扫描失败时
# 脚本直接拒绝放行（exit 2），不得以「跳过」当作通过。
#
# 检查项：HEAD 配置占位符（taxonomy.*、settings.* 词表）/ git 全历史与当前树敏感模式 /
# 被跟踪的产物、登录态、KB 体检产出文件。

set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
FAIL=0

echo "🔍 发布前安全检查 — $(basename "$REPO")"
if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
    echo "用法: bash scripts/publish_check.sh   （发布前安全检查；非 git 目录 exit 2）"
    exit 0
fi


# 必须在 git 仓库内运行；不是 git 仓库时直接拒绝，不得给出“通过”
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "❌ 不是 git 仓库（无 .git）—— 发布前检查必须在 git 仓库内运行，拒绝给出通过结论"
    exit 2
fi
if ! command -v python3 >/dev/null 2>&1; then
    echo "❌ 发布前检查需要 python3（结构化配置校验与敏感模式扫描）——拒绝给出通过结论"
    exit 2
fi
echo ""

# ── 1. HEAD taxonomy 占位符检查 ──
# 覆盖所有可能生效的 taxonomy 配置：assets/config 与 scripts/config 下的 .json / .yaml / .yml
# （config_loader 查找顺序：<dir>/taxonomy.json → taxonomy.yaml → taxonomy.yml，dirs 依序）。
# 每个存在的文件都做结构化校验：knowledge_base_id 必须是 YOUR_* 占位符字符串，
# 拒绝非字符串、非占位值、重复键与解析失败——不能「出现占位符注释就放行」，也不能漏掉优先级更高的 .json。
TAX_FOUND=0
for f in assets/config/taxonomy.json assets/config/taxonomy.yaml assets/config/taxonomy.yml scripts/config/taxonomy.json scripts/config/taxonomy.yaml scripts/config/taxonomy.yml; do
    [ -f "$f" ] || continue
    TAX_FOUND=1
    if python3 - "$f" <<'PY'
import json
import re
import sys

path = sys.argv[1]
KEY = "knowledge_base_id"


def _reject_dups(pairs):
    seen = set()
    out = {}
    for k, v in pairs:
        if k in seen:
            raise ValueError(f"重复键: {k}")
        seen.add(k)
        out[k] = v
    return out


def get_kb():
    text = open(path, encoding="utf-8").read()
    if path.endswith(".json"):
        obj = json.loads(text, object_pairs_hook=_reject_dups)
        return (obj or {}).get(KEY, None)
    try:
        import yaml
    except Exception:
        yaml = None
    if yaml is None:
        # 无 PyYAML：保守文本校验（先跳过注释行并去掉行内注释；完整校验建议安装 PyYAML）
        kept = []
        for ln in text.splitlines():
            if ln.lstrip().startswith('#'):
                continue
            kept.append(re.sub(r'\s+#.*$', '', ln).rstrip())
        if re.search(r'\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|\\x[0-9a-fA-F]{2}', '\n'.join(kept)):
            raise ValueError("含转义序列，无 PyYAML 时无法验证")
        if any(l.endswith('\\') for l in kept):
            raise ValueError("含续行反斜杠，无 PyYAML 时无法验证")
        # 任何含 knowledge_base_id 的行都必须是单行「键: 值」写法；显式键/引号键/多行等非常规写法一律拒绝
        hits = [l for l in kept if 'knowledge_base_id' in l]
        if not hits:
            return None
        if len(hits) > 1:
            raise ValueError("重复键或非常规写法: knowledge_base_id")
        m = re.match(r'^\s*["\']?knowledge_base_id["\']?\s*:\s*["\']?([A-Za-z0-9_\-]+)["\']?\s*$', hits[0])
        if not m:
            raise ValueError("非常规写法: knowledge_base_id")
        return m.group(1)
    class _UniqLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            # 只对显式键查重：merge（<<: *anchor）带入的键允许被显式键覆盖
            seen = []
            for knode, _ in node.value:
                if getattr(knode, 'tag', '') == 'tag:yaml.org,2002:merge':
                    continue
                k = self.construct_object(knode, deep=deep)
                if k in seen:
                    raise ValueError(f"重复键: {k}")
                seen.append(k)
            return super().construct_mapping(node, deep=deep)
    obj = yaml.load(text, Loader=_UniqLoader) or {}
    return obj.get(KEY, None)


try:
    kb = get_kb()
except Exception as e:
    sys.stderr.write(f"taxonomy 解析失败/重复键: {e}\n")
    sys.exit(1)
if not isinstance(kb, str) or not (kb.startswith("YOUR_") or kb.startswith("your_")):
    sys.stderr.write(f"knowledge_base_id 非占位符/非字符串或缺失: {kb!r}\n")
    sys.exit(1)
sys.exit(0)
PY
    then
        echo "  ✓ $f 的 knowledge_base_id 为占位符"
    else
        echo "  ✗ $f 的 knowledge_base_id 非占位符（或重复键/解析失败）— 禁止发布！"
        FAIL=1
    fi
done
if [ "$TAX_FOUND" -eq 0 ]; then
    echo "  ⚠️  未找到 taxonomy 配置（跳过检查）"
fi

# ── 1b. 公开设定：兴趣/地域词表须为空列表 ──
# 接受条件：键缺失（代码默认即 []，不会启用兴趣加成），或键值显式写作 `[]`（可带行内注释）。
# 其余任何写法都拦截：
#   - 行内非空列表：interest_keywords: ["婚姻", "公司"]
#   - 块状列表：interest_keywords: 换行后跟 `- 婚姻`
#   - 空值 / null：interest_keywords: 后无值（下一行是同级键或文件结束）
#   - 引号键名、显式键 ? key、标量、嵌套值等其他非 [] 写法
# 有 PyYAML 时做完整结构化解析（拒绝重复键，覆盖显式键/转义键名/flow 映射等非规范写法），
# 同时始终跑逐行正则；无 PyYAML 时退化为保守文本校验（对显式键/flow/转义/续行等非常规写法拒绝；完整校验建议安装 PyYAML）。
# 另外检查 settings.json / settings.yml（若存在），因为 config_loader 可能优先读它们。
for f in assets/config/settings.yaml scripts/config/settings.yaml assets/config/settings.yml scripts/config/settings.yml assets/config/settings.json scripts/config/settings.json; do
    [ -f "$f" ] || continue
    if ! command -v python3 >/dev/null 2>&1; then
        echo "  ✗ $f 的 1b 检查需要 python3（未找到）——拒绝给出通过结论"
        FAIL=1
        continue
    fi
    if ! python3 - "$f" <<'PY'
import json
import re
import sys

path = sys.argv[1]
keys = ("interest_keywords", "jurisdiction_keywords")


def check_obj(obj, bad):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and not (isinstance(v, list) and len(v) == 0):
                bad.append(f"{k}: {v!r}")
            check_obj(v, bad)
    elif isinstance(obj, list):
        for x in obj:
            check_obj(x, bad)


def _reject_dups(pairs):
    seen = set()
    out = {}
    for k, v in pairs:
        if k in seen:
            raise ValueError(f"重复键: {k}")
        seen.add(k)
        out[k] = v
    return out


bad = []
text = open(path, encoding="utf-8").read()
if path.endswith(".json"):
    try:
        check_obj(json.loads(text, object_pairs_hook=_reject_dups), bad)
    except Exception as e:
        bad.append(f"JSON 解析失败/重复键: {e}")
else:
    try:
        import yaml
    except Exception:
        yaml = None
    if yaml is not None:
        class _UniqLoader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                # 只对显式键查重：merge（<<: *anchor）带入的键允许被显式键覆盖
                seen = []
                for knode, _ in node.value:
                    if getattr(knode, 'tag', '') == 'tag:yaml.org,2002:merge':
                        continue
                    k = self.construct_object(knode, deep=deep)
                    if k in seen:
                        raise ValueError(f"重复键: {k}")
                    seen.append(k)
                return super().construct_mapping(node, deep=deep)
        try:
            check_obj(yaml.load(text, Loader=_UniqLoader), bad)
        except Exception as e:
            bad.append(f"YAML 解析失败/重复键: {e}")
        # 逐行正则兜底（与结构化结果互补）
        pat = re.compile(r'^(\s*)["\']?(interest_keywords|jurisdiction_keywords)["\']?\s*:(.*)$')
        for raw in text.splitlines():
            m = pat.match(raw)
            if not m:
                continue
            key, rest = m.group(2), m.group(3)
            rest_nc = re.sub(r'\s+#.*$', '', rest).strip()   # 去掉行内注释
            if re.sub(r'\s+', '', rest_nc) != '[]':
                msg = f"{key}: {rest_nc or '(空值/null)'}"
                if msg not in bad:
                    bad.append(msg)
    else:
        # 无 PyYAML：保守文本校验（跳过注释行并去掉行内注释；完整校验建议安装 PyYAML）
        kept = []
        for raw in text.splitlines():
            if raw.lstrip().startswith('#'):
                continue
            line = re.sub(r'\s+#.*$', '', raw).rstrip()
            kept.append(line)
            if line.endswith('\\'):
                bad.append("含续行反斜杠，无 PyYAML 时无法验证词表")
            if 'interest_keywords' in line or 'jurisdiction_keywords' in line:
                if not re.match(r'^\s*["\']?(interest_keywords|jurisdiction_keywords)["\']?\s*:\s*\[\s*\]\s*$', line):
                    bad.append(f"非规范写法: {line.strip()[:80]}")
        if re.search(r'\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|\\x[0-9a-fA-F]{2}', '\n'.join(kept)):
            bad.append("含转义序列，无 PyYAML 时无法验证词表")
if bad:
    sys.stderr.write("   非空或非法写法: " + "; ".join(bad) + "\n")
    sys.exit(1)
sys.exit(0)
PY
    then
        echo "  ✗ $f 的 interest_keywords / jurisdiction_keywords 非空（公开版须为 []）"
        FAIL=1
    fi
done
echo ""

# ── 2. git 历史敏感模式扫描（教训：HEAD 干净 ≠ 历史干净）──
# 用 python 扫描：不按整行丢弃占位符行；逐次检查 knowledge_base_id 赋值，
# 占位符（YOUR_* / your_kb_id / your_* / 作者ID）跳过，其余值（含行内注释里的第二个赋值）命中。
SCAN_PY_FILE=$(mktemp "${TMPDIR:-/tmp}/wk-publish-scan.XXXXXX") || { echo "  ✗ 无法创建临时扫描脚本"; exit 2; }
trap 'rm -f "$SCAN_PY_FILE" "${GREP_RAW:-}" "${LOG_RAW:-}"' EXIT
cat > "$SCAN_PY_FILE" <<'PY'
import re
import sys

KB_KEY = re.compile(r'(?<![A-Za-z0-9_])["\']?knowledge_base_id["\']?\s*[:=]\s*')
PLACEHOLDER = re.compile(r'^(YOUR_[A-Za-z_]+|your_kb_id|your_[a-z_]+|作者ID|占位符)$')
BENIGN = re.compile(r'^(\.\.\.|…|<[^>]*>$|$)')
OTHER = re.compile(r'folder_[0-9]{10,}|ghp_[A-Za-z0-9]{20,}|ima-openapi-apikey[: =][^ "]{8,}')
IDENT = re.compile(r'^[A-Za-z0-9_-]{3,}$')
CODE_VARS = {'kb_id', 'kb', 'KB', 'kbId', 'kb_val', 'knowledge_base_id'}   # 代码变量引用（非字面量）


def value_after(rest):
    rest = rest.lstrip()
    if not rest:
        return '', False
    if rest[0] in ('"', "'"):
        q = rest[0]
        end = rest.find(q, 1)
        return (rest[1:end] if end != -1 else rest[1:]), True
    tok = re.split(r'[\s,#}\])]+', rest, maxsplit=1)[0]
    return tok.strip('`.,;:，。；：'), False


def line_is_sensitive(line):
    if OTHER.search(line):
        return True
    for m in KB_KEY.finditer(line):
        matched = m.group(0)
        quoted_key = ('"' in matched) or ("'" in matched)
        val, quoted_val = value_after(line[m.end():])
        if PLACEHOLDER.match(val):
            continue
        if quoted_key:
            # 引号键：
            #  - 带引号值：排除良性模板（... / <KB_ID> / 空）后，像标识符即命中
            #  - 裸值：纯数字任意长度命中；裸标识符除代码变量引用（kb_id/kb/KB 等）外一律命中
            if quoted_val:
                if BENIGN.match(val):
                    continue
                if IDENT.match(val):
                    return True
                continue
            if re.fullmatch(r'\d+', val or ''):
                return True
            if val and val not in CODE_VARS and not val.startswith('#'):
                return True
            continue
        # 未加引号的 YAML 键：非占位值即命中；但模板/表达式（{expr}、<…>、$…、…、占位符）视为非字面量
        if val and not val.startswith('#') and not val.startswith(('{', '<', '$', '…', '占位符')):
            return True
    return False


try:
    # 按字节读入再宽松解码：历史/文件含非 UTF-8 字节（如 GBK 文本）时不得崩溃（否则会 fail-open）。
    # 可接受一个原始字节文件路径参数（当前树扫描用：git grep 输出落文件，避免 bash 变量剥离 NUL 造成关键字粘连绕过）；
    # 按 b'\n' 切行以保留 NUL 等原始字节。
    if len(sys.argv) > 1:
        with open(sys.argv[1], 'rb') as _fh:
            _data = _fh.read()
    else:
        _data = sys.stdin.buffer.read()
    raw = [ln.decode('utf-8', errors='replace') for ln in _data.split(b'\n')]
    out = []
    for i, line in enumerate(raw, 1):
        if re.match(r'^Binary files .+ differ$', line):
            continue
        if line_is_sensitive(line):
            out.append(f'{i}:{line}')
            if len(out) >= 20:
                break
    sys.stdout.write('\n'.join(out))
except Exception as e:
    sys.stderr.write(f'scan error: {e}\n')
    sys.exit(2)
PY

echo ""
echo "  扫描 git 全历史敏感模式（耗时与仓库规模相关）..."
# 历史补丁落临时文件：`--text` 让二进制变更也输出正文（否则提交后删除的二进制正文不进行）；
# 不经 bash 变量（命令替换会剥 NUL），由 python 按字节读入保留 NUL/非法字节；显式检查 git log 退出码。
LOG_RAW=$(mktemp "${TMPDIR:-/tmp}/wk-publish-log.XXXXXX") || { echo "  ✗ 无法创建临时历史扫描文件"; exit 2; }
LC_ALL=C git log --all -p --text -- . ":(exclude)scripts/publish_check.sh" > "$LOG_RAW" 2>/dev/null
LOG_RC=$?
if [ "$LOG_RC" -gt 0 ]; then
    echo "  ✗ git log 执行失败（rc=${LOG_RC}）— 无法完成历史扫描，拒绝给出通过结论"
    exit 2
fi
if ! HITS=$(python3 "$SCAN_PY_FILE" "$LOG_RAW"); then
    echo "  ✗ 敏感扫描执行失败 — 无法完成历史扫描，拒绝给出通过结论"
    exit 2
fi
if [ -n "$HITS" ]; then
    echo "  ✗ git 历史发现敏感模式（发布前必须清除：filter-repo 重写或删除对应 tag）："
    echo "$HITS"
    FAIL=1
else
    echo "  ✓ git 历史无 KB_ID / folder_id / token / api-key 模式"
fi

# ── 2b. 被跟踪文件（当前树）敏感模式扫描 ──
# 用 --cached 扫索引（已暂存内容），-a 连含 NUL 的二进制文件也按文本扫描；
# git grep 原始输出落临时文件再由 python 读字节（不经 bash 变量：bash 命令替换会剥掉 NUL，
# 使 `abc\0knowledge_base_id` 粘成 `abcknowledge_base_id` 绕过 lookbehind）；
# git grep 自身失败（rc>1，如索引损坏）必须 exit 2，不能因管道掩盖而 fail-open。
GREP_RAW=$(mktemp "${TMPDIR:-/tmp}/wk-publish-grep.XXXXXX") || { echo "  ✗ 无法创建临时扫描文件"; exit 2; }
# LC_ALL=C：避免 macOS 的 git 在 UTF-8 locale 下遇非法多字节字节（如 GBK）提前中止正则匹配导致漏扫
LC_ALL=C git grep -a --cached -nE 'knowledge_base_id|folder_[0-9]|ghp_|ima-openapi-apikey' -- . \
    ':(exclude)scripts/publish_check.sh' > "$GREP_RAW" 2>/dev/null
GREP_RC=$?
if [ "$GREP_RC" -gt 1 ]; then
    echo "  ✗ git grep 执行失败（rc=${GREP_RC}）— 无法完成当前树扫描，拒绝给出通过结论"
    exit 2
fi
if ! TREE_HITS=$(python3 "$SCAN_PY_FILE" "$GREP_RAW"); then
    echo "  ✗ 敏感扫描执行失败 — 无法完成当前树扫描，拒绝给出通过结论"
    exit 2
fi
if [ -n "$TREE_HITS" ]; then
    echo "  ✗ 被跟踪文件发现敏感模式（排除 publish_check.sh 自身规则文本）："
    echo "$TREE_HITS"
    FAIL=1
else
    echo "  ✓ 被跟踪文件无 folder_id(数字) / token / api-key 模式"
fi

# ── 3. 被跟踪的运行时产物 / 登录态 / 备份 ──
TRACKED=$(git ls-files | grep -E \
    '\.state\.json|_state\.json|\.bak-|^\.workbuddy/|mp_articles.*\.json|yuanbao_links|queued_cache|needs_llm|^周报_|run-report|ima_import_report|candidates(_merged)?\.jsonl|(^|/)session\.json$|wechat_session|^\.env|\.env$|imported_cache|scoring-training\.jsonl|scoring-training\.json|(^|/)kb_tree[^/]*|(^|/)kb_audit[^/]*|(^|/)kb_url_cache[^/]*|(^|/)kb_repair_plan[^/]*|(^|/)dup_analysis[^/]*|(^|/)taxonomy\.local\.' || true)
if [ -n "$TRACKED" ]; then
    echo ""
    echo "  ✗ 被跟踪的产物/敏感文件（git rm --cached 移除并补 .gitignore）："
    echo "$TRACKED"
    FAIL=1
else
    echo ""
    echo "  ✓ 无被跟踪的产物 / 登录态 / 备份文件"
fi

# ── 4. 未推送提交提醒 ──
echo ""
UNPUSHED=$(git log --oneline @{u}.. 2>/dev/null || git log --oneline origin/main.. 2>/dev/null || true)
if [ -n "$UNPUSHED" ]; then
    echo "  ⚠️  存在未推送提交（推送前确保已通过全部检查）："
    echo "$UNPUSHED" | sed 's/^/      /'
fi

echo ""
if [ $FAIL -eq 0 ]; then
    echo "✅ 发布前检查通过 — 可以 push / 打 tag / 发 Release"
    exit 0
else
    echo "❌ 发布前检查未通过 — 修复后再发布"
    exit 1
fi
