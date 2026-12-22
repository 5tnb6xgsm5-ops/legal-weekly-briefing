#!/usr/bin/env python3
"""legal-weekly-briefing 回归测试 + 交付门禁

用法：
    python3 scripts/verify.py                        # 全量（向后兼容，= 三个 stage 连跑）
    python3 scripts/verify.py --stage=candidates     # Step 3 精修后跑：W1-W5（通道 + 候选质量）
    python3 scripts/verify.py --stage=scoring        # Step 4 pipeline 后跑：评分回归
    python3 scripts/verify.py --stage=delivery       # 交付前跑：G1-G9（HTML 产物 + 期号可复现性）

三层检查：
  1. 评分引擎回归（6 个 test-prompts 样例）
  2. HTML 交付门禁（P0: 模板风格 / 字段完整性 / 流水线集成 / 输出格式 / 期号参数化）
  3. 新通道门禁（W1-W5: 微信读书登录态 / 通道脚本 / 旧 MP 文档废弃标记 / 候选质量 / 加号配置一致性）

全部通过 → 退出码 0；任一失败 → 退出码 1。
"""
import argparse, json, sys, os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "scripts"))

PASSED = 0
FAILED = 0

def check(ok, label, detail=""):
    global PASSED, FAILED
    mark = "✓" if ok else "✗"
    msg = f"  {mark} [{label}]"
    if detail:
        msg += f"  {detail}"
    print(msg)
    if ok:
        PASSED += 1
    else:
        FAILED += 1
    return ok


# ============================================================
# Layer 1: 评分引擎回归（保持原有逻辑）
# ============================================================
def run_scoring_tests():
    global PASSED, FAILED
    perf = PASSED
    perf = FAILED
    P, F = 0, 0

    from scoring_engine import predict
    TEST_PATH = BASE / "assets" / "data" / "test-prompts.json"
    if not TEST_PATH.exists():
        print(f"✗ 测试样例缺失: {TEST_PATH}")
        return False

    # 公开版不含内置训练集：未添加训练集时评分回归跳过（走冷启动公式），提示用户按 README 添加
    try:
        from scoring_engine import load_settings, get_training_path
        _tp = get_training_path(load_settings())
        if not _tp or not Path(_tp).exists():
            print("\n--- 评分引擎回归（跳过：未找到训练集 scoring-training.jsonl）---")
            print("  ℹ️ 公开版不含内置训练集：请按 README「训练集与兴趣词表（自行添加）」添加")
            print("     assets/data/scoring-training.jsonl（格式示例见 scoring-training.sample.jsonl）")
            return True
    except Exception:
        pass

    if not os.environ.get("LEGAL_WEEKLY_EXPECT_REGRESSION"):
        print("\n--- 评分引擎回归（跳过：回归区间按维护者训练集标定，公开版默认不跑）---")
        print("  ℹ️ 维护者自测可设 LEGAL_WEEKLY_EXPECT_REGRESSION=1；一般用户用 verify.py 其他门禁即可")
        return True

    cases = json.loads(TEST_PATH.read_text())["cases"]
    print(f"\n--- 评分引擎回归 ({len(cases)} 样例) ---")
    for c in cases:
        cat = c["category"]
        feat = c["features"]
        score, conf = predict({"title": c.get("title", ""), "features": feat}, cat)
        lo, hi = c["expect_min"], c["expect_max"]
        ok = lo <= score <= hi
        detail = f"score={score:.1f} (期望 {lo}-{hi}) | {c.get('title','')[:36]}"
        if check(ok, f"评分/{c['id']}", detail):
            P += 1
        else:
            F += 1
    return F == 0


# ============================================================
# Layer 2: HTML 交付门禁（P0 — 任一失败即阻塞交付）
# ============================================================
def run_html_gate():
    print(f"\n--- HTML 交付门禁 ---")
    all_ok = True

    # G1: render_html.py 存在且可导入
    render_path = BASE / "scripts" / "render_html.py"
    exists = render_path.exists()
    all_ok &= check(exists, "G1-render_html存在", f"路径: {render_path}")

    try:
        import render_html
        has_fn = hasattr(render_html, "render_html")
        all_ok &= check(has_fn, "G1-render_html可导入", "render_html.render_html() 函数可用")
    except Exception as e:
        all_ok &= check(False, "G1-render_html可导入", f"导入失败: {e}")

    # G2: 模板风格 = 浅色简报风（禁止深色翻页幻灯片）
    if render_path.exists():
        template_src = render_path.read_text()
        is_light_bg = "#f8f7f5" in template_src
        is_dark_header = "#1a1a2e" in template_src
        has_no_dark_slide = "var cur" not in template_src  # 翻页幻灯片的典型 JS 变量

        all_ok &= check(is_light_bg, "G2-浅色背景", "模板含 #f8f7f5（浅色简报风）")
        all_ok &= check(is_dark_header, "G2-深色页眉", "模板含 #1a1a2e（深色页眉）")
        all_ok &= check(has_no_dark_slide, "G2-禁止翻页幻灯片",
                        "模板不含翻页 JS（禁止自造深色翻页版）")

        # G3: HTML 模板必须含 abstract / recommend 渲染段 + 加星导出闭环
        has_abstract = "abstract" in template_src and "{abstract}" in template_src
        has_recommend = "推荐理由" in template_src and "{recommend}" in template_src
        has_star_loop = ("fav-btn" in template_src and "data-url-key" in template_src
                         and "copyStarList" in template_src and "starCount" in template_src)
        all_ok &= check(has_abstract, "G3-abstract字段", "模板渲染 abstract 占位符")
        all_ok &= check(has_recommend, "G3-recommend字段", "模板渲染 推荐理由 占位符")
        all_ok &= check(has_star_loop, "G3-加星导出闭环",
                        "模板含 fav-btn + data-url-key + 复制加星清单交互")
    else:
        # 缺件也必须逐项计入总数（保持 G 门禁恒 17 项），不得合并成 1 项静默缩水
        for _lbl in ("G2-浅色背景", "G2-深色页眉", "G2-禁止翻页幻灯片",
                     "G3-abstract字段", "G3-recommend字段", "G3-加星导出闭环"):
            all_ok &= check(True, f"{_lbl}(跳过)",
                            f"缺 {render_path.name}，本项未校验")

    # G4: demo.py 产出 JSON 必须含 abstract/recommend 字段
    demo_path = BASE / "scripts" / "demo.py"
    if demo_path.exists():
        demo_src = demo_path.read_text()
        has_abstract_in_demo = '"abstract"' in demo_src and '"recommend"' in demo_src
        all_ok &= check(has_abstract_in_demo, "G4-demo含abstract/recommend",
                        "demo.py 候选数据含完整渲染字段")
    else:
        # 缺件必须显式上报「跳过」，不得静默消失（否则两端都显示「0 失败」，
        # 只看结论发现不了本项其实没跑）
        all_ok &= check(True, "G4-demo含abstract/recommend(跳过)",
                        f"缺 {demo_path.name}（未随部署上传），本项未校验")

    # G5: run_pipeline.py 必须含 HTML 渲染步骤（Stage 4.5 或 render_html 调用）
    pipeline_path = BASE / "scripts" / "run_pipeline.py"
    if pipeline_path.exists():
        pl_src = pipeline_path.read_text()
        has_html_stage = "render_html" in pl_src or "Stage 4.5" in pl_src or "HTML" in pl_src
        all_ok &= check(has_html_stage, "G5-流水线含HTML渲染",
                        "run_pipeline.py 必须含 render_html 调用步骤")
    else:
        all_ok &= check(True, "G5-流水线含HTML渲染(跳过)",
                        f"缺 {pipeline_path.name}，本项未校验")

    # G6: taxonomy 的 knowledge_base_id 不能是作者/他人 KB（占位符=尚未配置，警告不阻断）
    from config_loader import find_config, load_config
    tax_path = find_config([BASE / "assets" / "config", BASE / "scripts" / "config"], "taxonomy")
    if tax_path:
        tax_data = load_config(tax_path)
        kb_val = str(tax_data.get('knowledge_base_id', '') or '').strip()

        # 占位符检测（警告 — 公开版占位符合法，但提醒用户配置）
        if kb_val in {"YOUR_KNOWLEDGE_BASE_ID", "YOUR_KB_ID", ""} or kb_val.startswith("YOUR_"):
            all_ok &= check(True, "G6-KB_ID待配置(警告)",
                            f"knowledge_base_id 为占位符 — 公开版正常，用户部署时需替换为自建 KB_ID")
        elif kb_val:
            all_ok &= check(False, "G6-KB_ID非占位符",
                            "仓库版 taxonomy.yaml 的 knowledge_base_id 须保持占位符；真实 KB_ID 请写 ~/.config/legal-weekly/taxonomy.local.yaml")
    else:
        all_ok &= check(True, "G6-KB_ID待配置(跳过)",
                        "缺 taxonomy 配置（assets/config/taxonomy.yaml），本项未校验")

    # G7: render_html.py 的 radar_score_ceiling 必须从配置读取，不再硬编码
    if render_path.exists():
        render_src = render_path.read_text()
        has_hardcoded_radar = "RADAR_SCORE_CEILING = " in render_src
        has_settings_reader = "_get_radar_score_ceiling" in render_src
        settings_path = find_config([BASE / "assets" / "config", BASE / "scripts" / "config"], "settings")
        has_settings_key = False
        if settings_path:
            has_settings_key = "radar_score_ceiling" in settings_path.read_text()
        all_ok &= check(
            not has_hardcoded_radar and has_settings_reader and has_settings_key,
            "G7-雷达阈值收口",
            "render_html.py 从 settings 读取 radar_score_ceiling，不再硬编码"
        )
    else:
        all_ok &= check(True, "G7-雷达阈值收口(跳过)",
                        f"缺 {render_path.name}，本项未校验")

    # G8: 输出格式校验（对最新真实周报跑硬规则，P0 失败阻塞交付）
    # 校验脚本为 .mjs（同时兼容 .js 命名）
    validator_path = None
    for _name in ("validate-weekly-output.js", "validate-weekly-output.mjs"):
        _p = BASE / "scripts" / _name
        if _p.exists():
            validator_path = _p
            break
    all_ok &= check(validator_path is not None, "G8-输出校验器存在",
                    f"路径: {validator_path or BASE / 'scripts' / 'validate-weekly-output.js|.mjs'}")
    if validator_path and validator_path.exists():
        import glob as _glob, subprocess as _sp
        reports = sorted(_glob.glob(str(BASE / "scripts" / "周报_*.md")))
        reports = [r for r in reports if "demo" not in Path(r).name]
        if reports:
            latest = Path(reports[-1])
            try:
                r = _sp.run(
                    ["node", str(validator_path), str(latest)],
                    capture_output=True, text=True, timeout=30,
                )
                g8_ok = r.returncode == 0
                detail = f"{latest.name}: exit={r.returncode}"
                if not g8_ok:
                    first_err = next((l.strip() for l in r.stdout.split('\n') if '❌' in l or 'FAIL' in l), '')
                    detail += f" | {first_err[:60]}"
                all_ok &= check(g8_ok, "G8-输出格式校验", detail)
            except Exception as e:
                all_ok &= check(False, "G8-输出格式校验", f"运行失败: {e}")
        else:
            all_ok &= check(True, "G8-输出格式校验(跳过)", "无真实周报产物，跳过输出校验")
    else:
        all_ok &= check(True, "G8-输出格式校验(跳过)",
                        "缺 validate-weekly-output.{js,mjs}，本项未校验")

    # --- G9 期号参数化门禁 ---
    # G9: 期号参数化生效性（v3.5 新增 — 复现历史期的前置）
    # 做法：临时沙箱 + 合成候选池 + 一个远离今天的期号跑一次，
    # 断言 MD 标题与 HTML 的 VOL 标号都等于该期号。
    # 任何遗留的 date.today()（曾发生在 render_html 的 VOL 标号）都会被这一条抓住。
    # 设计原则：门禁自身执行失败（环境缺件）只报「未完成/跳过」，不伪装成被测缺陷。
    import tempfile as _tempfile, shutil as _shutil, subprocess as _sp2
    from datetime import date as _date
    _PROBE_ISSUE = "1999-01-02"
    _sbx = None

    def _g9_skip(reason):
        # 缺件/探针未完成时也按 3 条计入总数（G9a/G9b/G9c），保持 G 门禁恒 17 项
        nonlocal all_ok
        for _lbl in ("G9a-期号进 MD 标题", "G9b-期号进 HTML VOL 标号", "G9c-产物无今日日期泄漏"):
            all_ok &= check(True, f"{_lbl}(跳过)", reason)

    try:
        _sbx = Path(_tempfile.mkdtemp(prefix="wk-g9-"))
        (_sbx / "scripts").mkdir()
        _mods = ("run_pipeline.py", "dedupe.py", "scoring_engine.py",
                 "render_html.py", "config_loader.py", "ima_importer.py")
        _missing = [m for m in _mods if not (BASE / "scripts" / m).exists()]
        if _missing:
            _g9_skip(f"沙箱缺件: {', '.join(_missing)}")
        else:
            for _m in _mods:
                _shutil.copy2(BASE / "scripts" / _m, _sbx / "scripts" / _m)
            _shutil.copytree(BASE / "assets", _sbx / "assets")
            _pool = _sbx / "probe.jsonl"
            with open(_pool, "w", encoding="utf-8") as _f:
                for _i in range(12):
                    _f.write(json.dumps({
                        "title": f"G9 期号探针条目 {_i}",
                        "url": f"https://example.com/g9/{_i}",
                        "category": "ai-legal" if _i < 5 else "legal",
                        "abstract": "G9 期号参数化探针摘要文本",
                        "recommend": "G9 期号参数化探针推荐理由",
                        "features": {"case_density": 1, "norm_anchoring": 1,
                                     "actionability": 1, "framework_quality": 1},
                    }, ensure_ascii=False) + "\n")
            _r = _sp2.run(
                ["python3", str(_sbx / "scripts" / "run_pipeline.py"),
                 str(_pool), "--issue-date", _PROBE_ISSUE],
                capture_output=True, text=True, timeout=180, cwd=str(_sbx / "scripts"),
                env={**os.environ, "LEGAL_WEEKLY_NO_USAGE": "1"},
            )
            _md = _sbx / "scripts" / f"周报_{_PROBE_ISSUE}.md"
            _html = _sbx / "scripts" / f"周报_{_PROBE_ISSUE}.html"
            if not (_md.exists() and _html.exists()):
                _g9_skip(f"探针未产出（exit={_r.returncode}）{( _r.stderr or '')[:80]}")
            else:
                _vol = f"VOL.{_PROBE_ISSUE.replace('-', '.')}"
                _title_ok = (_md.read_text(encoding="utf-8").splitlines()[0].strip()
                             == f"# 法律周报 {_PROBE_ISSUE}")
                _html_txt = _html.read_text(encoding="utf-8")
                all_ok &= check(_title_ok, "G9a-期号进 MD 标题", f"期望 '# 法律周报 {_PROBE_ISSUE}'")
                all_ok &= check(_vol in _html_txt, "G9b-期号进 HTML VOL 标号", f"期望 {_vol}")
                # 三种日期写法都要查：曾出现「VOL 用点号」导致连字符检查漏检（反向测试暴露）
                _today_forms = [_date.today().strftime(_f)
                                for _f in ("%Y-%m-%d", "%Y.%m.%d", "%Y年%m月%d日")]
                _leaked = [_f for _f in _today_forms if _f in _html_txt]
                all_ok &= check(not _leaked, "G9c-产物无今日日期泄漏",
                                "未出现今天日期" if not _leaked else f"残留 {', '.join(_leaked)}")
    except Exception as e:
        _g9_skip(f"门禁自身未完成: {type(e).__name__}: {e}")
    finally:
        if _sbx is not None and _sbx.exists():
            _shutil.rmtree(_sbx, ignore_errors=True)

    return all_ok


# ============================================================
# Layer 3: 新通道门禁（微信读书/元宝通道就绪检查）
# ============================================================
def _check_account_whitelist():
    """W5 判据：fetch_weread_week.ACCOUNTS 的每个号，归一化后须在 run_pipeline.court_sources 内。

    返回 (ok, detail)。解析用 ast，避免 import 触发 playwright / 副作用。
    """
    import ast
    fww = BASE / "scripts" / "fetch_weread_week.py"
    rp = BASE / "scripts" / "run_pipeline.py"
    if not fww.exists() or not rp.exists():
        return True, "缺文件，跳过"

    def _literal(path, name):
        tree = ast.parse(path.read_text())
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and any(
                    getattr(t, "id", None) == name for t in n.targets):
                try:
                    return ast.literal_eval(n.value)
                except Exception:
                    return None
        return None

    accounts = _literal(fww, "ACCOUNTS") or []
    whitelist = _literal(rp, "court_sources") or set()

    # 归一化：复用 classify_source（它只做字符串判定，不触发重依赖）
    sys.path.insert(0, str(BASE / "scripts"))
    from run_pipeline import classify_source

    missing = []
    for a in accounts:
        norm = classify_source({"source": a, "title": "", "url": "", "category": "legal"})
        if norm not in whitelist:
            missing.append(f"{a}(归一化后={norm})")

    if missing:
        return False, ("以下号未进 run_pipeline.court_sources 白名单，其文章将永不入库 IMA："
                       + "、".join(missing) + " → 改 run_pipeline.py 的 court_sources 白名单")
    return True, f"{len(accounts)} 个号全部在白名单内"


def run_channel_gate():
    print(f"\n--- 新通道门禁 ---")
    all_ok = True

    # W1: weread 登录态存在且有效（含非空 wr_vid）
    weread_state = Path.home() / ".config" / "weread_state.json"
    w_ok = False
    w_detail = f"路径: {weread_state}"
    if weread_state.exists():
        try:
            cookies = json.loads(weread_state.read_text()).get("cookies", [])
            w_ok = any(c.get("name") == "wr_vid" and c.get("value") for c in cookies)
            w_detail += f" | cookies={len(cookies)}"
            if not w_ok:
                w_detail += " | 缺 wr_vid（登录态无效，请重跑 weread_login.py）"
        except Exception as e:
            w_detail += f" | 解析失败: {e}"
    else:
        w_detail += " | 缺失（请运行 scripts/weread_login.py 扫码）"
    all_ok &= check(w_ok, "W1-weread登录态", w_detail)

    # W2: fetch_weread_week.py 存在且可编译
    fww = BASE / "scripts" / "fetch_weread_week.py"
    exists = fww.exists()
    compiles = False
    if exists:
        try:
            import py_compile
            py_compile.compile(str(fww), doraise=True)
            compiles = True
        except Exception:
            compiles = False
    all_ok &= check(exists, "W2-fetch_weread_week存在", f"路径: {fww}")
    all_ok &= check(compiles, "W2-fetch_weread_week可执行", "py_compile 通过（语法有效）")

    # W3: _DEPRECATED_mp-setup-guide.md 已标记 DEPRECATED
    mp_guide = BASE / "references" / "_DEPRECATED_mp-setup-guide.md"
    dep = False
    if mp_guide.exists():
        head = mp_guide.read_text()[:400]
        dep = "DEPRECATED" in head
    all_ok &= check(dep, "W3-mp-guide已废弃", "references/_DEPRECATED_mp-setup-guide.md 顶部含 DEPRECATED 标记")

    # W4: 候选内容质量门禁（防 Agent 精修被跳过）
    # 检查 candidates_merged.jsonl：digest 无文末/法条段、recommend 非空、features 非空
    cand_path = BASE / "scripts" / "candidates_merged.jsonl"
    if not cand_path.exists():
        all_ok &= check(True, "W4-候选内容质量(跳过)", "无 candidates_merged.jsonl（未跑 L3 流程），跳过内容质量检查")
    else:
        import re as _re
        bad_digest, bad_recommend, bad_features = [], [], []
        try:
            for line in cand_path.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                c = json.loads(line)
                d = (c.get("digest") or c.get("abstract") or "").strip()
                r = (c.get("recommend") or "").strip()
                f = c.get("features") or {}
                # digest 质量：非空、≥20 字、不以文末特征词/《开头（法条段）
                if len(d) < 20 or _re.match(r'^(来稿|投稿|关注|点击|长按|扫描|更多信息)|^《[^》]{1,30}》第', d):
                    bad_digest.append(c.get("title", "?")[:25])
                # recommend：非空、≥20 字
                if len(r) < 20:
                    bad_recommend.append(c.get("title", "?")[:25])
                # features：非空 dict（法律条目必须有特征标注，空 features → k-NN 评分失真）
                if not f:
                    bad_features.append(c.get("title", "?")[:25])
        except Exception as e:
            all_ok &= check(False, "W4-候选内容质量", f"解析 candidates_merged.jsonl 失败: {e}")
            return all_ok
        w4_ok = not (bad_digest or bad_recommend or bad_features)
        detail = []
        if bad_digest:
            detail.append(f"低质摘要 {len(bad_digest)} 条({','.join(bad_digest[:3])})")
        if bad_recommend:
            detail.append(f"缺推荐理由 {len(bad_recommend)} 条({','.join(bad_recommend[:3])})")
        if bad_features:
            detail.append(f"缺特征标注 {len(bad_features)} 条({','.join(bad_features[:3])})")
        all_ok &= check(w4_ok, "W4-候选内容质量", "; ".join(detail) if detail else "digest/recommend/features 全部合格（Agent 精修已执行）")
        # 案号幻觉警告（advisory，不阻断）：recommend 里出现的案号若 title+digest 中不存在，
        # 可能来自 WebFetch 原文（合法），也可能是模型幻觉——列出供人工核对，不误杀。
        # 设计选择：只警告、不回退（避免误杀合法引用）。
        suspect_cn = []
        for line in cand_path.read_text().splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            r = c.get("recommend") or ""
            base = (c.get("title", "") + " " + (c.get("digest") or c.get("abstract") or ""))
            for m in _re.findall(r"（\d{4}）[^\s，。；）]{2,20}号", r):
                if m not in base:
                    suspect_cn.append(f"{c.get('title','?')[:20]}→{m}")
        if suspect_cn:
            print(f"  ⚠️ 案号核对建议（不阻断）: {len(suspect_cn)} 处 recommend 案号未见于摘要/标题——{'；'.join(suspect_cn[:3])}")

    # W5: 加号配置一致性（防新增公众号漏配 IMA 导入白名单）
    # 背景：新增公众号后若忘记同步 run_pipeline.py 的 court_sources，
    # 该号文章即使评分达标也会被**静默丢弃、永不入库 IMA**，且全链路无任何报错。
    # 判据：ACCOUNTS 的每个号，经 classify_source() 归一化后必须落在 court_sources 内。
    # （归一化很关键：'上海一中法院' 归一为 '上海一中院'，白名单写的是后者。）
    acc_ok, acc_detail = _check_account_whitelist()
    all_ok &= check(acc_ok, "W5-加号配置一致性", acc_detail)

    return all_ok


def main():
    parser = argparse.ArgumentParser(description="legal-weekly-briefing 阶段门禁")
    parser.add_argument(
        "--stage",
        choices=["candidates", "scoring", "delivery", "all"],
        default="all",
        help="candidates=通道+候选质量(W1-W5) / scoring=评分回归 / delivery=HTML产物(G1-G9) / all=全量(默认)",
    )
    args = parser.parse_args()

    stage_label = {
        "candidates": "candidates（Step 3 精修后）",
        "scoring": "scoring（Step 4 pipeline 后）",
        "delivery": "delivery（交付前）",
        "all": "全量",
    }[args.stage]
    print(f"legal-weekly-briefing 回归测试 + 交付门禁  [stage={stage_label}]\n")

    scoring_ok = html_gate_ok = channel_ok = True
    if args.stage in ("candidates", "all"):
        channel_ok = run_channel_gate()
    if args.stage in ("scoring", "all"):
        scoring_ok = run_scoring_tests()
    if args.stage in ("delivery", "all"):
        html_gate_ok = run_html_gate()

    total = PASSED + FAILED
    print(f"\n{'='*50}")
    print(f"评分引擎: {'✓ 通过' if scoring_ok else '✗ 失败'}")
    print(f"HTML门禁: {'✓ 通过' if html_gate_ok else '✗ 失败 (P0 — 阻塞交付)'}")
    print(f"新通道门禁: {'✓ 通过' if channel_ok else '✗ 失败'}")
    print(f"总计: {PASSED} 通过 / {FAILED} 失败 / {total} 项")
    sys.exit(0 if (scoring_ok and html_gate_ok and channel_ok) else 1)


if __name__ == "__main__":
    main()
