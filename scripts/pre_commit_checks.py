#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pre-commit 检查脚本
用法: python pre_commit_checks.py <检查类型> [文件列表]
检查类型: syntax, sensitive, forbidden, style, handover
"""

import os
import sys
import re
import ast
import subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent


def check_python_syntax(files):
    """检查 Python 语法错误"""
    errors = []
    for fpath in files:
        fpath = Path(fpath)
        if not fpath.exists() or fpath.suffix != '.py':
            continue
        try:
            with open(fpath, 'r', encoding='utf-8') as f:
                source = f.read()
            ast.parse(source, filename=str(fpath))
        except SyntaxError as e:
            errors.append(f'{fpath}:{e.lineno}:{e.offset}: 语法错误: {e.msg}')
        except UnicodeDecodeError:
            errors.append(f'{fpath}: 文件编码错误，请使用 UTF-8')
        except Exception as e:
            errors.append(f'{fpath}: 解析错误: {str(e)}')
    return errors


def check_sensitive_info(files):
    """检查是否包含敏感信息"""
    addr_words = [''.join(chr(c) for c in codes) for codes in (
        (0x5730, 0x5740),
        (0x4F4F, 0x5740),
        (0x5730, 0x5740, 0x662F),
    )]
    cloud_words = [
        '_'.join(['aws', 'access', 'key']),
        '_'.join(['aws', 'secret', 'key']),
        '_'.join(['api', 'key']),
    ]
    sensitive_patterns = [
        (r'1[3-9]\d{9}', '手机号码'),
        (r'\d{17}[\dXx]', '身份证号码'),
        (r'(密码|password|pwd|passwd)\s*[:=]\s*["\']?[^\s"\']+["\']?', '密码配置'),
        (r'(密钥|secret|key|token)\s*[:=]\s*["\']?[^\s"\']{10,}["\']?', '密钥/Token'),
        ('(' + '|'.join(addr_words) + ')' + r'[:：\s]*[\u4e00-\u9fa50-9]+', '个人地址'),
        ('|'.join(cloud_words), '云服务密钥'),
    ]

    errors = []
    for fpath in files:
        fpath = Path(fpath)
        if not fpath.exists():
            continue
        try:
            with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
            for lineno, line in enumerate(lines, 1):
                for pattern, desc in sensitive_patterns:
                    if re.search(pattern, line, re.IGNORECASE):
                        errors.append(
                            f'{fpath}:{lineno}: 疑似{desc}: {line.strip()[:80]}'
                        )
        except Exception:
            continue
    return errors


def check_forbidden_files(files):
    """检查禁止提交的文件"""
    forbidden_patterns = [
        (r'^archive_output/', '归档输出目录'),
        (r'/archive_output/', '归档输出目录'),
        (r'\.pyc$', 'Python 编译文件'),
        (r'__pycache__/', 'Python 缓存目录'),
        (r'\.DS_Store$', 'macOS 系统文件'),
        (r'~$', '临时文件'),
        (r'\.swp$', 'Vim 交换文件'),
        (r'\.log$', '日志文件'),
        (r'node_modules/', 'node_modules 目录'),
        (r'venv/', '虚拟环境目录'),
    ]

    errors = []
    for fpath in files:
        fpath_str = str(fpath).replace('\\', '/')
        for pattern, desc in forbidden_patterns:
            if re.search(pattern, fpath_str):
                errors.append(f'{fpath}: 禁止提交{desc}')
                break
    return errors


def check_code_style(files):
    """检查代码风格（基本检查）"""
    errors = []
    for fpath in files:
        fpath = Path(fpath)
        if not fpath.exists() or fpath.suffix != '.py':
            continue
        try:
            with open(fpath, 'r', encoding='utf-8') as f:
                lines = f.readlines()
            for lineno, line in enumerate(lines, 1):
                if len(line.rstrip()) > 120:
                    errors.append(
                        f'{fpath}:{lineno}: 行过长 ({len(line.rstrip())} > 120 字符)'
                    )
                if line.rstrip() != line.rstrip('\n') and line.rstrip('\n').endswith(' '):
                    errors.append(
                        f'{fpath}:{lineno}: 行尾有多余空格'
                    )
            if lines and not lines[-1].endswith('\n'):
                errors.append(f'{fpath}: 文件末尾缺少换行')
        except Exception:
            continue
    return errors


def check_handover():
    """运行交接检查，验证脚本功能"""
    errors = []
    archive_script = PROJECT_ROOT / 'archive_dragonboat.py'
    sample_dir = PROJECT_ROOT / 'raw_samples'

    if not archive_script.exists():
        errors.append('找不到归档脚本: archive_dragonboat.py')
        return errors

    if not sample_dir.exists():
        errors.append('找不到样例素材目录: raw_samples/')
        return errors

    sample_files = list(sample_dir.iterdir())
    if not sample_files:
        errors.append('样例素材目录为空: raw_samples/')
        return errors

    try:
        result = subprocess.run(
            [sys.executable, str(archive_script), 'scan',
             str(sample_dir), '--output', '/tmp/archive_test_scan'],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            errors.append(f'扫描功能测试失败:\n{result.stderr[:500]}')
        else:
            if '扫描完成' not in result.stdout and '共发现' not in result.stdout:
                errors.append('扫描功能输出异常，未找到预期的统计信息')
    except subprocess.TimeoutExpired:
        errors.append('扫描功能测试超时')
    except Exception as e:
        errors.append(f'扫描功能测试异常: {str(e)}')

    try:
        result = subprocess.run(
            [sys.executable, str(archive_script), 'preview',
             str(sample_dir), '--output', '/tmp/archive_test_preview'],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            errors.append(f'预览功能测试失败:\n{result.stderr[:500]}')
        else:
            if '预览模式' not in result.stdout and '总计' not in result.stdout:
                errors.append('预览功能输出异常，未找到预期的预览信息')
    except subprocess.TimeoutExpired:
        errors.append('预览功能测试超时')
    except Exception as e:
        errors.append(f'预览功能测试异常: {str(e)}')

    return errors


def print_result(check_name, errors):
    """打印检查结果"""
    if not errors:
        print(f'✓ {check_name}: 通过')
        return True
    print(f'✗ {check_name}: 未通过 ({len(errors)} 个问题)')
    for e in errors:
        print(f'  - {e}')
    print()
    return False


def main():
    if len(sys.argv) < 2:
        print('用法: python pre_commit_checks.py <检查类型> [文件列表]')
        print('检查类型: syntax, sensitive, forbidden, style, handover, all')
        sys.exit(1)

    check_type = sys.argv[1]
    files = [Path(f).resolve() for f in sys.argv[2:]]

    all_passed = True

    if check_type in ('syntax', 'all'):
        errors = check_python_syntax(files)
        if not print_result('Python 语法检查', errors):
            all_passed = False

    if check_type in ('sensitive', 'all'):
        errors = check_sensitive_info(files)
        if not print_result('敏感信息检查', errors):
            all_passed = False

    if check_type in ('forbidden', 'all'):
        errors = check_forbidden_files(files)
        if not print_result('禁止提交文件检查', errors):
            all_passed = False

    if check_type in ('style', 'all'):
        errors = check_code_style(files)
        if not print_result('代码风格检查', errors):
            all_passed = False

    if check_type in ('handover', 'all'):
        errors = check_handover()
        if not print_result('交接检查（功能验证）', errors):
            all_passed = False

    if not all_passed:
        print('\n❌ 部分检查未通过，请修复后再提交')
        print('提示: 如需跳过某项检查（紧急情况），可使用 git commit --no-verify')
        sys.exit(1)
    else:
        print('\n✅ 所有检查通过！')
        sys.exit(0)


if __name__ == '__main__':
    main()
