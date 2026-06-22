#!/bin/bash
# 龙舟资料归档 - 易用入口脚本
# 用法: ./run.sh <命令> [选项]
#
# 命令:
#   scan     (s)  扫描素材目录，统计文件信息
#   preview  (p)  预览归档计划，不实际执行
#   archive  (a)  正式归档（含交互式审核）
#     --fast (-f)  跳过审核，直接归档
#   logs     (l)  查看处理日志
#     --list (-l)  列出所有日志文件
#     --num N      查看第 N 个日志
#     --tail N     仅显示最后 N 行
#   clean    (c)  清理输出目录
#     --force (-f) 不提示确认，直接删除
#     --keep-logs  保留日志文件
#   check    (k)  交接检查，验证素材、输出和隐私清单
#   help     (h)  显示此帮助信息
#
# 全局选项:
#   --source <dir>   指定源素材目录 (默认: ./raw_samples)
#   --output <dir>   指定输出目录 (默认: ./archive_output)
#   --reviewer <名>  指定审核员名称 (默认: 资料员)
#   --verbose, -v    输出详细日志

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY_SCRIPT="$SCRIPT_DIR/archive_dragonboat.py"

show_help() {
    cat << 'EOF'
# 龙舟资料归档 - 易用入口脚本
# 用法: ./run.sh <命令> [选项]
#
# 命令:
#   scan     (s)  扫描素材目录，统计文件信息
#   preview  (p)  预览归档计划，不实际执行
#   archive  (a)  正式归档（含交互式审核）
#     --fast (-f)  跳过审核，直接归档
#   logs     (l)  查看处理日志
#     --list (-l)  列出所有日志文件
#     --num N      查看第 N 个日志
#     --tail N     仅显示最后 N 行
#   clean    (c)  清理输出目录
#     --force (-f) 不提示确认，直接删除
#     --keep-logs  保留日志文件
#   check    (k)  交接检查，验证素材、输出和隐私清单
#   help     (h)  显示此帮助信息
#
# 全局选项:
#   --source <dir>   指定源素材目录 (默认: ./raw_samples)
#   --output <dir>   指定输出目录 (默认: ./archive_output)
#   --reviewer <名>  指定审核员名称 (默认: 资料员)
#   --verbose, -v    输出详细日志
EOF
}

SOURCE="./raw_samples"
OUTPUT="./archive_output"
REVIEWER="资料员"
VERBOSE=""

CMD=""
CMD_ARGS=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        scan|s)
            CMD="scan"
            shift
            ;;
        preview|p)
            CMD="preview"
            shift
            ;;
        archive|a)
            CMD="archive"
            shift
            ;;
        logs|l)
            CMD="logs"
            shift
            ;;
        clean|c)
            CMD="clean"
            shift
            ;;
        check|k)
            CMD="handover"
            shift
            ;;
        help|h)
            CMD="help"
            shift
            ;;
        --source)
            SOURCE="$2"
            shift 2
            ;;
        --output)
            OUTPUT="$2"
            shift 2
            ;;
        --reviewer)
            REVIEWER="$2"
            shift 2
            ;;
        --verbose|-v)
            VERBOSE="--verbose"
            shift
            ;;
        --fast|-f)
            if [[ "$CMD" == "archive" ]]; then
                CMD_ARGS+=("--no-review")
            elif [[ "$CMD" == "clean" ]]; then
                CMD_ARGS+=("--force")
            fi
            shift
            ;;
        --list|-l)
            if [[ "$CMD" == "logs" ]]; then
                CMD_ARGS+=("--list")
            fi
            shift
            ;;
        --num)
            if [[ "$CMD" == "logs" ]]; then
                CMD_ARGS+=("--number" "$2")
                shift 2
            else
                shift
            fi
            ;;
        --tail)
            if [[ "$CMD" == "logs" ]]; then
                CMD_ARGS+=("--tail" "$2")
                shift 2
            else
                shift
            fi
            ;;
        --keep-logs)
            if [[ "$CMD" == "clean" ]]; then
                CMD_ARGS+=("--keep-logs")
            fi
            shift
            ;;
        --force)
            if [[ "$CMD" == "clean" ]]; then
                CMD_ARGS+=("--force")
            fi
            shift
            ;;
        *)
            echo "未知选项: $1" >&2
            echo "使用 './run.sh help' 查看用法" >&2
            exit 1
            ;;
    esac
done

if [[ -z "$CMD" || "$CMD" == "help" ]]; then
    show_help
    exit 0
fi

if [[ ! -f "$PY_SCRIPT" ]]; then
    echo "错误: 找不到归档脚本: $PY_SCRIPT" >&2
    exit 1
fi

echo "========================================"
echo "  龙舟资料归档系统"
echo "========================================"
echo "命令: $CMD"
echo "源目录: $SOURCE"
echo "输出目录: $OUTPUT"
echo "审核员: $REVIEWER"
echo "========================================"
echo

case "$CMD" in
    scan)
        python3 "$PY_SCRIPT" scan "$SOURCE" --output "$OUTPUT" --reviewer "$REVIEWER" $VERBOSE
        ;;
    preview)
        python3 "$PY_SCRIPT" preview "$SOURCE" --output "$OUTPUT" --reviewer "$REVIEWER" $VERBOSE
        ;;
    archive)
        python3 "$PY_SCRIPT" archive "$SOURCE" --output "$OUTPUT" --reviewer "$REVIEWER" $VERBOSE "${CMD_ARGS[@]}"
        ;;
    logs)
        python3 "$PY_SCRIPT" logs --output "$OUTPUT" "${CMD_ARGS[@]}"
        ;;
    clean)
        python3 "$PY_SCRIPT" clean --output "$OUTPUT" "${CMD_ARGS[@]}"
        ;;
    handover)
        python3 "$PY_SCRIPT" handover "$SOURCE" --output "$OUTPUT" --reviewer "$REVIEWER" $VERBOSE
        ;;
esac
