#!/bin/bash
# 安装 pre-commit 钩子
# 用法: ./scripts/install_hooks.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR/.."
GIT_HOOKS_DIR="$PROJECT_ROOT/.git/hooks"
PRE_COMMIT_HOOK="$GIT_HOOKS_DIR/pre-commit"

echo "========================================"
echo "  安装 pre-commit 钩子"
echo "========================================"

if [ ! -d "$GIT_HOOKS_DIR" ]; then
    echo "错误: 找不到 Git 仓库，请先初始化 git init" >&2
    exit 1
fi

chmod +x "$SCRIPT_DIR/pre_commit_checks.py"

HOOK_CONTENT='#!/bin/bash
# 龙舟资料归档 - pre-commit 钩子
# 自动安装生成，请勿手动修改

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR/../.."
CHECK_SCRIPT="$PROJECT_ROOT/scripts/pre_commit_checks.py"

if [ ! -f "$CHECK_SCRIPT" ]; then
    echo "警告: 找不到 pre-commit 检查脚本，跳过检查" >&2
    exit 0
fi

cd "$PROJECT_ROOT"

STAGED_FILES=$(git diff --cached --name-only --diff-filter=ACM | grep -v "^$" || true)

if [ -z "$STAGED_FILES" ]; then
    echo "没有暂存的文件，跳过 pre-commit 检查"
    exit 0
fi

echo "========================================"
echo "  运行 pre-commit 检查"
echo "========================================"
echo "暂存文件数: $(echo "$STAGED_FILES" | wc -l | tr -d " ")"
echo

all_passed=true

python3 "$CHECK_SCRIPT" syntax $STAGED_FILES || all_passed=false
python3 "$CHECK_SCRIPT" sensitive $STAGED_FILES || all_passed=false
python3 "$CHECK_SCRIPT" forbidden $STAGED_FILES || all_passed=false
python3 "$CHECK_SCRIPT" style $STAGED_FILES || all_passed=false
python3 "$CHECK_SCRIPT" handover || all_passed=false

if [ "$all_passed" = true ]; then
    echo ""
    echo "✅ 所有 pre-commit 检查通过！"
    exit 0
else
    echo ""
    echo "❌ pre-commit 检查未通过，请修复问题后再提交"
    echo "提示: 如需紧急提交，可使用 git commit --no-verify 跳过检查"
    exit 1
fi
'

echo "$HOOK_CONTENT" > "$PRE_COMMIT_HOOK"
chmod +x "$PRE_COMMIT_HOOK"

echo "✓ pre-commit 钩子已安装到: $PRE_COMMIT_HOOK"
echo ""
echo "安装完成！每次 git commit 时将自动运行以下检查:"
echo "  1. Python 语法检查"
echo "  2. 敏感信息检查（手机号、身份证、密码等）"
echo "  3. 禁止提交文件检查（归档输出、日志、缓存等）"
echo "  4. 代码风格检查"
echo "  5. 交接检查（脚本功能验证）"
echo ""
echo "如需手动运行检查，可执行:"
echo "  python3 scripts/pre_commit_checks.py all <文件列表>"
