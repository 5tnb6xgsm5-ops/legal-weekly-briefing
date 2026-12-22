#!/usr/bin/env bash
# legal-weekly-briefing 安装脚本
# 用法: 在仓库根目录执行  bash scripts/install.sh
#（请先 clone 仓库或下载发布包后再本地执行本脚本，不要把远端脚本直接管道给 shell）

set -e

SKILL_NAME="legal-weekly-briefing"
SKILL_DIR="${SKILL_DIR:-$HOME/.workbuddy/skills/$SKILL_NAME}"
REPO_URL="${REPO_URL:-https://github.com/5tnb6xgsm5-ops/legal-weekly-briefing.git}"

case "${1:-}" in
  -h|--help)
    echo "用法: bash scripts/install.sh   （无参数；安装/更新 skill 到 ${SKILL_DIR}）"
    exit 0
    ;;
esac

echo "📦 安装 $SKILL_NAME ..."

# 如果已经是 git 仓库，直接拉取（网络失败不阻断，继续用本地版本）
if [ -d "$SKILL_DIR/.git" ]; then
    echo "  已存在，更新..."
    cd "$SKILL_DIR" && git pull --ff-only || {
        echo "   ⚠️  更新失败（网络不可达？），继续使用本地版本"
        cd - > /dev/null
    }
else
    # 首次安装：克隆仓库
    if [ -f "SKILL.md" ]; then
        # 本地目录模式：已经在 skill 目录中
        SKILL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
        echo "  本地安装: $SKILL_DIR"
    else
        git clone "$REPO_URL" "$SKILL_DIR" || {
            echo "❌ 克隆失败（网络不可达？）：$REPO_URL"
            exit 1
        }
    fi
fi

# 检查 Python
if ! command -v python3 &> /dev/null; then
    echo "❌ 需要 Python 3.9+"
    exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "   Python $PYTHON_VERSION ✓"

# 建议安装：pyyaml（缺失时使用内置默认配置，不阻断运行）
python3 -c 'import yaml' 2>/dev/null || {
    echo "   ⚠️  pyyaml 未安装（建议安装，缺失时用内置默认配置）——尝试安装（约束 >=6.0,<7）..."
    python3 -m pip install --quiet "pyyaml>=6.0,<7" || {
        echo "   ❌ 自动安装失败，请手动执行: pip3 install 'pyyaml>=6.0,<7'"
        echo "   （缺失时仍可运行，但部分阈值回落到内置默认值）"
    }
}

# Level 3 内容发现依赖（微信读书/元宝抓取需要）
# 两层都要装：playwright 包 + chromium 内核。只装包不装内核时，
# chromium.launch() 仍然失败，表现为「浏览器启动失败」而非缺少依赖，用户难自查。
if ! python3 -c 'import playwright' 2>/dev/null; then
    echo "   ⚠️  playwright 未安装（Level 3 自动发现文章需要）——尝试安装（约束 >=1.40,<2）..."
    python3 -m pip install --quiet "playwright>=1.40,<2" || {
        echo "   ❌ 自动安装失败，请手动执行: pip3 install 'playwright>=1.40,<2'"
        echo "   （缺失时微信读书/元宝抓取脚本无法运行，只能降级 WebSearch）"
    }
fi

if python3 -c 'import playwright' 2>/dev/null; then
    if ! python3 -c 'from playwright.sync_api import sync_playwright as s; p=s().start(); p.chromium.launch(headless=True).close(); p.stop()' 2>/dev/null; then
        echo "   ⚠️  chromium 内核缺失（微信读书/元宝抓取必需）——尝试安装（约 150MB，首次较慢）..."
        python3 -m playwright install chromium || {
            echo "   ❌ 内核安装失败，请手动执行: python3 -m playwright install chromium"
        }
    fi
fi

# 验证安装（门禁失败不阻断安装：W1 登录态等前置条件需用户后续配置）
echo ""
echo "🧪 验证安装..."
cd "$SKILL_DIR"
PYTHONPATH=scripts python3 scripts/verify.py || {
    echo "   ⚠️  部分门禁未通过（详见上方，多为登录态等前置条件），安装本身已完成"
}

echo ""
echo "🚀 快速体验:"
echo "   cd $SKILL_DIR && python3 scripts/demo.py"
echo ""
echo "✅ $SKILL_NAME 安装完成！"
