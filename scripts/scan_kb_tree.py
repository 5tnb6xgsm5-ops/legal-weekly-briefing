#!/usr/bin/env python3
"""递归扫描 IMA 知识库全树，导出清单 JSON。

用法（用 venv python，含 requests 与 pyyaml）：
    python3 scan_kb_tree.py <out.json>

凭据读取（仅在实际执行扫描时）：
    KB_ID   ~/.config/legal-weekly/taxonomy.local.yaml 的 knowledge_base_id
    凭据    ~/.config/ima/client_id、~/.config/ima/api_key
"""
import argparse
import json
import sys
from pathlib import Path

CFG = Path.home() / ".config" / "ima"
TAXONOMY_LOCAL = Path.home() / ".config" / "legal-weekly" / "taxonomy.local.yaml"
API = "https://ima.qq.com/openapi/wiki/v1/"

KB = ""
H = {}


def _load_credentials():
    """读取 KB_ID 与 IMA OpenAPI 凭据；缺失时给出可读提示并退出。"""
    global KB, H
    try:
        import yaml
        KB = str((yaml.safe_load(TAXONOMY_LOCAL.read_text(encoding="utf-8")) or {}).get("knowledge_base_id") or "").strip()
        H = {
            "ima-openapi-clientid": (CFG / "client_id").read_text(encoding="utf-8").strip(),
            "ima-openapi-apikey": (CFG / "api_key").read_text(encoding="utf-8").strip(),
            "Content-Type": "application/json",
        }
    except Exception as e:
        print(f"❌ 读取配置/凭据失败（{type(e).__name__}）：请先准备 {TAXONOMY_LOCAL}"
              f"（含 knowledge_base_id）与 {CFG}/client_id、{CFG}/api_key", file=sys.stderr)
        sys.exit(1)


def list_dir(folder_id=None):
    """列目录，自动分页。返回条目列表。"""
    import requests  # 延迟导入：仅真正扫描时依赖（--help 不要求已安装）
    items, cursor = [], ""
    while True:
        body = {"knowledge_base_id": KB, "limit": 50, "cursor": cursor}
        if folder_id:
            body["folder_id"] = folder_id
        r = requests.post(API + "get_knowledge_list", headers=H, json=body, timeout=30).json()
        if r.get("code") != 0:
            print(f"  ! 列目录失败 folder={folder_id}: {r.get('code')} {r.get('msg')}",
                  file=sys.stderr)
            return items
        data = r.get("data") or {}
        items += data.get("knowledge_list") or []
        if data.get("is_end") or not data.get("next_cursor"):
            break
        cursor = data["next_cursor"]
    return items


def walk(folder_id=None, path="/", depth=0):
    """递归遍历，返回 (docs, folders)。"""
    docs, folders = [], []
    for it in list_dir(folder_id):
        if it.get("media_type") == 99:
            folders.append({"id": it["media_id"], "title": it.get("title", ""), "path": path})
            sub_docs, sub_folders = walk(it["media_id"], path + it.get("title", "") + "/", depth + 1)
            docs += sub_docs
            folders += sub_folders
        else:
            docs.append({
                "media_id": it.get("media_id", ""),
                "title": it.get("title", ""),
                "media_type": it.get("media_type"),
                "parent_folder_id": it.get("parent_folder_id", ""),
                "path": path,
            })
    return docs, folders


def main():
    ap = argparse.ArgumentParser(
        description="递归扫描 IMA 知识库全树，导出清单 JSON（需先配置 IMA 凭据与 taxonomy.local.yaml）")
    ap.add_argument("out", nargs="?", default="kb_tree.json", help="输出 JSON 路径（默认 kb_tree.json）")
    args = ap.parse_args()

    _load_credentials()
    docs, folders = walk()
    result = {"kb_id": KB, "docs": docs, "folders": folders}
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"文件夹 {len(folders)} 个，文档 {len(docs)} 篇 → {args.out}")
    by_path = {}
    for d in docs:
        by_path[d["path"]] = by_path.get(d["path"], 0) + 1
    for p, n in sorted(by_path.items()):
        print(f"  {p or '/'}  {n} 篇")


if __name__ == "__main__":
    main()
