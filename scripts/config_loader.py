"""配置加载器：按扩展名解析 YAML / JSON 配置。

本仓库的配置位于 assets/config/：settings.yaml、sources.yaml、taxonomy.yaml；
加载器同时兼容 .json（便于外部调用方把自定义配置放进独立目录后注入），按扩展名解析。

查找顺序：<dir>/<stem>.json → <dir>/<stem>.yaml → <dir>/<stem>.yml
"""
import json
import os
from pathlib import Path

_EXTS = ('.json', '.yaml', '.yml')


def find_config(dirs, stem):
    """按 dirs 顺序查找配置，返回首个存在的 Path；都找不到返回 None。

    可选：若设置了环境变量 LEGAL_WEEKLY_CONFIG_DIR，则优先从该目录查找
    （用于把一个隔离目录里的配置注入本次运行，便于复现历史期或批量调用）。
    未设置时行为不变（向后兼容）。
    """
    override = os.environ.get('LEGAL_WEEKLY_CONFIG_DIR')
    search = ([override] if override else []) + list(dirs)
    for d in search:
        for ext in _EXTS:
            p = Path(d) / f'{stem}{ext}'
            if p.exists():
                return p
    return None


def load_config(path):
    """按扩展名解析配置：.json 走 json，.yaml/.yml 走 pyyaml。缺失返回 {}。"""
    if path is None:
        return {}
    path = Path(path)
    if not path.exists():
        return {}
    text = path.read_text(encoding='utf-8')
    if path.suffix.lower() == '.json':
        return json.loads(text) or {}
    try:
        import yaml
    except ImportError:
        return {}
    return yaml.safe_load(text) or {}
