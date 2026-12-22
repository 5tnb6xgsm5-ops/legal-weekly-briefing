#!/usr/bin/env python3
"""IMA 静默失败巡检（Phase 6 收尾，不阻断流程）

用法：
    python3 scripts/inspect_ima.py            # 跑 3 项断言，输出一行结论
    python3 scripts/inspect_ima.py --verbose  # 逐项明细

为什么有这个脚本：
  知识库导入的失败模式是「静默」的——文档落错文件夹不会报警，needs_llm 遗留一周
  也不会报警；这类静默失败没有可依赖的触发信号，只能主动巡检。
  所以把常见的静默失败点变成断言，让错误自己冒出来。

3 项断言（只做最关键的）：
  I1 KB 根目录有非文件夹条目  → 防条目散落在根目录
  I2 needs_llm_classify.jsonl 非空 → 防遗留到下轮
  I3 ima_import_queue.jsonl 非空 → 防队列未清空（Phase 6 收尾要求截断）

关于 I1：需要调用 IMA OpenAPI 才能列出根目录。脚本本身不捆绑任何 IMA 客户端；
  如你已另装 IMA 命令行工具（提供 `ima_api.cjs`），可设环境变量 IMA_API_JS 指向它，
  I1 会调用它做巡检；否则 I1 自动跳过（跳过≠通过）。日常入库与状态核查请用
  scripts/import_ima.py（或官方 OpenAPI / IMA 网页端）。

退出码：0 = 全部正常；1 = 有告警（调用方自行决定是否阻断，默认不阻断）。
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SKILL_ROOT = BASE.parent

NEEDS_LLM = BASE / "needs_llm_classify.jsonl"
IMA_QUEUE = BASE / "ima_import_queue.jsonl"
# 可选：外部 IMA 命令行工具（ima_api.cjs）的路径，由环境变量 IMA_API_JS 指定；不设则跳过 I1
IMA_API_JS = os.environ.get("IMA_API_JS", "")
TAXONOMY_LOCAL = Path.home() / ".config" / "legal-weekly" / "taxonomy.local.yaml"


def _load_kb_id():
    """从本地 taxonomy 读真实 KB_ID（仓库版恒为占位符）。"""
    if not TAXONOMY_LOCAL.exists():
        return None
    try:
        import yaml
        tax = yaml.safe_load(TAXONOMY_LOCAL.read_text(encoding="utf-8")) or {}
        kb = tax.get("knowledge_base_id", "")
        kb = str(kb).strip() if kb is not None else ""   # 未加引号的纯数字 YAML 值统一转字符串
        return kb if kb and not kb.startswith("YOUR_") else None
    except Exception:
        return None


def check_root_stray(kb_id):
    """I1: KB 根目录不应有非文件夹条目（media_type != 99 即文档）。"""
    if not kb_id:
        return None, "跳过（未配置 taxonomy.local.yaml 的 KB_ID）"
    api_js = Path(IMA_API_JS).expanduser() if IMA_API_JS else None
    if api_js is None or not api_js.exists():
        return None, "跳过（未提供可选的 IMA 命令行工具；可设 IMA_API_JS 指定 ima_api.cjs，或用 scripts/import_ima.py / 网页端核对）"
    try:
        out = subprocess.run(
            ["node", str(api_js), "openapi/wiki/v1/get_knowledge_list",
             json.dumps({"knowledge_base_id": kb_id, "limit": 50})],
            capture_output=True, text=True, timeout=30, cwd=str(api_js.parent),
        )
        data = json.loads(out.stdout or "{}")
        if data.get("code") != 0:
            return None, f"跳过（API 返回 code={data.get('code')}: {data.get('msg', '')[:40]}）"
        items = (data.get("data") or {}).get("knowledge_list", [])
        stray = [it.get("title", "") for it in items if it.get("media_type") != 99]
        if stray:
            preview = "、".join(t[:18] for t in stray[:3])
            more = f" 等 {len(stray)} 篇" if len(stray) > 3 else ""
            return False, f"根目录散落 {len(stray)} 篇：{preview}{more}"
        return True, "根目录干净（仅文件夹）"
    except Exception as e:
        return None, f"跳过（{type(e).__name__}）"


def _count_lines(path):
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def check_needs_llm():
    """I2: needs_llm_classify.jsonl 必须为空（Phase 5 兜底后应清空）。"""
    n = _count_lines(NEEDS_LLM)
    if n:
        return False, f"{n} 条待分类未兜底（Phase 5 未执行或未清空）"
    return True, "已清空"


def check_queue():
    """I3: ima_import_queue.jsonl 必须为空（Phase 6 入库后应存档截断）。"""
    n = _count_lines(IMA_QUEUE)
    if n:
        return False, f"{n} 条未入库或未截断（Phase 6 未收尾）"
    return True, "已清空"


def main():
    parser = argparse.ArgumentParser(description="IMA 静默失败巡检")
    parser.add_argument("--verbose", action="store_true", help="逐项明细")
    args = parser.parse_args()

    kb_id = _load_kb_id()
    results = [
        ("I1-根目录散落", check_root_stray(kb_id)),
        ("I2-needs_llm", check_needs_llm()),
        ("I3-IMA队列", check_queue()),
    ]

    warn, skip = [], []
    for label, (ok, detail) in results:
        if ok is False:
            warn.append(f"{label}: {detail}")
        elif ok is None:
            skip.append(label)
        if args.verbose:
            mark = "✓" if ok is True else ("⚠️" if ok is False else "–")
            print(f"  {mark} [{label}]  {detail}")

    total = len(results)
    if warn:
        print(f"⚠️ IMA 巡检 {total - len(warn) - len(skip)}/{total} 通过，{len(warn)} 项告警：")
        for w in warn:
            print(f"    · {w}")
        print("  → 处理方式见 references/ima-pitfalls.md")
        return 1

    if skip:
        print(f"✓ IMA 巡检 {total - len(skip)}/{total} 通过（{len(skip)} 项跳过，跳过≠通过）：{', '.join(skip)}")
        return 0
    print(f"✓ IMA 巡检 {total}/{total} 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
