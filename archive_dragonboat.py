#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
龙舟盛会资料归档脚本
功能：扫描目录，按年份/村落/活动环节/人物/龙舟编号/类型归档；
     处理文件名混乱、时间缺失、重复文件；
     预览模式、正式归档、索引生成、缺失清单、处理日志；
     老人访谈资料隐私标记。
"""

import os
import sys
import re
import json
import hashlib
import shutil
import argparse
from datetime import datetime
from pathlib import Path
from collections import defaultdict


SUPPORTED_EXTENSIONS = {
    'image': {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp', '.heic'},
    'video': {'.mp4', '.mov', '.avi', '.mkv', '.wmv', '.flv', '.m4v'},
    'audio': {'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.wma'},
    'text':  {'.txt', '.md', '.docx', '.doc', '.rtf'}
}

ACTIVITY_KEYWORDS = {
    '傩舞': ['nuo', '傩舞', 'nuowu', '跳傩', 'exorcism'],
    '采茶戏': ['tea', '采茶', 'caicha', 'opera', '戏'],
    '竞渡': ['race', '竞渡', 'jindu', '龙舟赛', '比赛', '划龙舟'],
    '龙舟饭': ['feast', '饭', 'food', 'dinner', 'banquet', '龙舟饭', '聚餐'],
    '祈福旗': ['prayer', 'flag', '祈福', '旗', 'qifu']
}

VILLAGE_KEYWORDS = {
    '张村': ['zhangcun', '张村', 'zhang'],
    '李村': ['licun', '李村', 'li'],
    '王村': ['wangcun', '王村', 'wang', '王府'],
    '赵村': ['zhaocun', '赵村', 'zhao'],
    '刘村': ['liucun', '刘村', 'liu'],
    '陈村': ['chencun', '陈村', 'chen']
}

PRIVACY_SURNAMES = ['王', '李', '张', '刘', '陈', '杨', '赵', '黄', '周', '吴', '徐', '孙', '胡', '朱', '高', '林', '何', '郭', '马', '罗']
ELDER_TITLES = ['老伯', '婆婆', '爷爷', '奶奶', '大爷', '大妈', '公公', '阿婆', '阿公']


def get_file_type(filepath):
    ext = filepath.suffix.lower()
    for ftype, exts in SUPPORTED_EXTENSIONS.items():
        if ext in exts:
            return ftype
    return None


def compute_md5(filepath, chunk_size=8192):
    h = hashlib.md5()
    try:
        with open(filepath, 'rb') as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def extract_year(filename, filepath):
    patterns = [
        r'(20\d{2})[-_./ ]?(\d{2})[-_./ ]?(\d{2})',
        r'(20\d{2})(\d{2})(\d{2})',
        r'(20\d{2})',
    ]
    for p in patterns:
        m = re.search(p, filename)
        if m:
            return m.group(1)
    try:
        ts = filepath.stat().st_mtime
        return datetime.fromtimestamp(ts).strftime('%Y')
    except Exception:
        return None


def extract_activity(filename, filepath):
    lower_name = filename.lower()
    for activity, keywords in ACTIVITY_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in lower_name:
                return activity
    return None


def extract_village(filename):
    lower_name = filename.lower()
    for village, keywords in VILLAGE_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in lower_name:
                return village
    return None


def extract_boat_number(filename):
    patterns = [
        r'龙舟[\s_]*?(\d{1,4})',
        r'boat[\s_]*?(\d{1,4})',
        r'编号[\s_]*?(\d{1,4})',
        r'no[\s._]*?(\d{1,4})',
    ]
    for p in patterns:
        m = re.search(p, filename, re.IGNORECASE)
        if m:
            return m.group(1).zfill(3)
    return None


def extract_person(filename, content_text=None):
    candidates = []
    if content_text:
        for surname in PRIVACY_SURNAMES:
            for title in ELDER_TITLES:
                pat = re.escape(surname) + r'(' + '|'.join([re.escape(t) for t in ELDER_TITLES]) + r')'
                m = re.search(pat, content_text)
                if m:
                    candidates.append(surname + m.group(1))
    for surname in PRIVACY_SURNAMES:
        for title in ELDER_TITLES:
            target = surname + title
            if target in filename:
                candidates.append(target)
    return candidates[0] if candidates else None


def has_privacy_info(filepath):
    phone_pat = r'1[3-9]\d{9}'
    addr_pat = r'(地址|住址|地址是)[:：\s]*[\u4e00-\u9fa50-9]+'
    id_pat = r'\d{17}[\dXx]'
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            text = f.read()
        has_phone = bool(re.search(phone_pat, text))
        has_addr = bool(re.search(addr_pat, text))
        has_id = bool(re.search(id_pat, text))
        person = extract_person(filepath.name, text)
        return (has_phone or has_addr or has_id), person, text
    except Exception:
        return False, None, None


class DragonBoatArchiver:
    def __init__(self, source_dir, output_dir, preview=True, verbose=False):
        self.source_dir = Path(source_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.preview = preview
        self.verbose = verbose
        self.archive_root = self.output_dir / 'archive'
        self.duplicates_dir = self.output_dir / 'duplicates'
        self.index_file = self.output_dir / 'index.json'
        self.index_csv = self.output_dir / 'index.csv'
        self.missing_file = self.output_dir / 'missing_info.txt'
        self.log_file = self.output_dir / f'process_log_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt'
        self.privacy_file = self.output_dir / 'privacy_marked.txt'
        self.file_records = []
        self.duplicate_map = defaultdict(list)
        self.hash_seen = {}
        self.missing_records = []
        self.privacy_records = []
        self.action_log = []

    def log(self, msg):
        ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        entry = f'[{ts}] {msg}'
        self.action_log.append(entry)
        if self.verbose:
            print(entry)

    def scan_files(self):
        self.log(f'开始扫描目录: {self.source_dir}')
        count = 0
        for root, dirs, files in os.walk(self.source_dir):
            for fname in files:
                fpath = Path(root) / fname
                ftype = get_file_type(fpath)
                if ftype is None:
                    continue
                count += 1
                md5 = compute_md5(fpath)
                record = {
                    'original_path': str(fpath),
                    'original_name': fname,
                    'file_type': ftype,
                    'extension': fpath.suffix.lower(),
                    'size': fpath.stat().st_size if fpath.exists() else 0,
                    'md5': md5,
                    'year': extract_year(fname, fpath),
                    'activity': extract_activity(fname, fpath),
                    'village': extract_village(fname),
                    'boat_number': extract_boat_number(fname),
                    'person': None,
                    'is_private': False,
                    'is_duplicate': False,
                    'duplicate_of': None,
                    'content_text': None
                }
                if ftype == 'text':
                    has_priv, person, text = has_privacy_info(fpath)
                    record['is_private'] = has_priv
                    record['person'] = person
                    record['content_text'] = text
                else:
                    record['person'] = extract_person(fname)
                    title_match = any(t in fname for t in ELDER_TITLES)
                    if title_match or 'interview' in fname.lower() or '访谈' in fname or '口述' in fname:
                        record['is_private'] = True
                if md5:
                    self.duplicate_map[md5].append(record)
                self.file_records.append(record)
        self.log(f'扫描完成，共找到 {count} 个支持的文件')

    def detect_duplicates(self):
        self.log('开始检测重复文件...')
        dup_count = 0
        for md5, records in self.duplicate_map.items():
            if len(records) > 1:
                records.sort(key=lambda r: r['original_name'])
                primary = records[0]
                for rec in records[1:]:
                    rec['is_duplicate'] = True
                    rec['duplicate_of'] = primary['original_path']
                    dup_count += 1
        self.log(f'检测到 {dup_count} 个重复文件')

    def build_target_path(self, rec):
        year = rec['year'] or '未知年份'
        village = rec['village'] or '未知村落'
        activity = rec['activity'] or '未分类活动'
        person = rec['person'] or '未知人物'
        boat = rec['boat_number'] or '无编号'
        ftype = rec['file_type']
        parts = [year, village, activity]
        if rec['person']:
            parts.append(person)
        if rec['boat_number']:
            parts.append(f'龙舟{boat}')
        parts.append(ftype)
        return Path(*parts)

    def build_new_name(self, rec, used_names=None):
        if used_names is None:
            used_names = set()
        parts = []
        if rec['year']:
            parts.append(rec['year'])
        if rec['village']:
            parts.append(rec['village'])
        if rec['activity']:
            parts.append(rec['activity'])
        if rec['boat_number']:
            parts.append(f'龙舟{rec["boat_number"]}')
        if rec['person']:
            parts.append(rec['person'])
        if rec['is_duplicate']:
            orig_stem = Path(rec['original_name']).stem
            parts.append(orig_stem)
        if not parts:
            parts.append('未分类')
        base = '_'.join(parts)
        suffix = rec['extension']
        if rec['is_private']:
            base += '[私密]'
        ts = datetime.now().strftime('%H%M%S%f')[:-3]
        candidate = f'{base}_{ts}{suffix}'
        counter = 1
        while candidate in used_names:
            candidate = f'{base}_{ts}_{counter}{suffix}'
            counter += 1
        used_names.add(candidate)
        return candidate

    def check_missing(self, rec):
        missing = []
        for field, label in [('year', '年份'), ('village', '村落'), ('activity', '活动环节')]:
            if not rec[field]:
                missing.append(label)
        return missing

    def plan_actions(self):
        self.log('生成归档计划...')
        used_names = set()
        for rec in self.file_records:
            if rec['is_duplicate']:
                rec['target_dir'] = self.duplicates_dir
            else:
                sub = self.build_target_path(rec)
                rec['target_dir'] = self.archive_root / sub
            rec['new_name'] = self.build_new_name(rec, used_names)
            rec['target_path'] = str(rec['target_dir'] / rec['new_name'])
            missing = self.check_missing(rec)
            if missing:
                self.missing_records.append({
                    'file': rec['original_name'],
                    'missing_fields': missing,
                    'path': rec['original_path']
                })
            if rec['is_private']:
                person = rec.get('person') or '未知人物'
                self.privacy_records.append({
                    'file': rec['original_name'],
                    'person': person,
                    'target_path': rec['target_path'],
                    'note': '包含访谈/个人隐私信息，请勿公开传播'
                })

    def print_preview(self):
        print('\n' + '=' * 80)
        print('  龙舟资料归档 - 预览模式')
        print('=' * 80)
        for rec in self.file_records:
            status = '[重复]' if rec['is_duplicate'] else '[归档]'
            priv = '[私密]' if rec['is_private'] else ''
            src = rec['original_name']
            dst = os.path.relpath(rec['target_path'], self.output_dir)
            print(f'{status}{priv} {src}')
            print(f'        -> {dst}')
            missing = self.check_missing(rec)
            if missing:
                print(f'        !! 缺失信息: {", ".join(missing)}')
        print()
        print(f'总计: {len(self.file_records)} 个文件')
        print(f'  - 归档: {sum(1 for r in self.file_records if not r["is_duplicate"])} 个')
        print(f'  - 重复: {sum(1 for r in self.file_records if r["is_duplicate"])} 个')
        print(f'  - 私密: {sum(1 for r in self.file_records if r["is_private"])} 个')
        print(f'  - 缺失信息: {len(self.missing_records)} 个')
        print('=' * 80)

    def execute_actions(self):
        self.log('开始执行归档...')
        if not self.preview:
            self.archive_root.mkdir(parents=True, exist_ok=True)
            self.duplicates_dir.mkdir(parents=True, exist_ok=True)
        for rec in self.file_records:
            src = Path(rec['original_path'])
            dst = Path(rec['target_path'])
            if not self.preview:
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(src, dst)
                    self.log(f'已复制: {src.name} -> {os.path.relpath(dst, self.output_dir)}')
                except Exception as e:
                    self.log(f'复制失败: {src.name} - {e}')
            else:
                self.log(f'[预览] 将复制: {src.name} -> {os.path.relpath(dst, self.output_dir)}')

    def write_outputs(self):
        self.log('生成输出文件...')
        if self.preview:
            return
        serializable = []
        for r in self.file_records:
            d = {}
            for k, v in r.items():
                if k == 'content_text':
                    continue
                if isinstance(v, Path):
                    d[k] = str(v)
                else:
                    d[k] = v
            serializable.append(d)
        with open(self.index_file, 'w', encoding='utf-8') as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
        with open(self.index_csv, 'w', encoding='utf-8') as f:
            headers = ['原文件名', '年份', '村落', '活动', '人物', '龙舟编号', '类型', '是否私密', '是否重复', '归档路径']
            f.write(','.join(headers) + '\n')
            for r in self.file_records:
                row = [
                    r['original_name'],
                    r.get('year') or '',
                    r.get('village') or '',
                    r.get('activity') or '',
                    r.get('person') or '',
                    r.get('boat_number') or '',
                    r['file_type'],
                    '是' if r['is_private'] else '否',
                    '是' if r['is_duplicate'] else '否',
                    os.path.relpath(r['target_path'], self.output_dir)
                ]
                f.write(','.join(row) + '\n')
        with open(self.missing_file, 'w', encoding='utf-8') as f:
            f.write('缺失信息清单\n')
            f.write('=' * 50 + '\n')
            if self.missing_records:
                for m in self.missing_records:
                    f.write(f"文件: {m['file']}\n")
                    f.write(f"  缺失: {', '.join(m['missing_fields'])}\n")
                    f.write(f"  路径: {m['path']}\n\n")
            else:
                f.write('所有文件信息完整\n')
        with open(self.privacy_file, 'w', encoding='utf-8') as f:
            f.write('私密资料标记清单（请勿公开）\n')
            f.write('=' * 50 + '\n')
            if self.privacy_records:
                for p in self.privacy_records:
                    f.write(f"文件: {p['file']}\n")
                    f.write(f"  人物: {p['person']}\n")
                    f.write(f"  归档位置: {p['target_path']}\n")
                    f.write(f"  说明: {p['note']}\n\n")
            else:
                f.write('未检测到私密资料\n')
        with open(self.log_file, 'w', encoding='utf-8') as f:
            f.write('龙舟资料归档处理日志\n')
            f.write('=' * 50 + '\n')
            f.write(f'开始时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n')
            f.write(f'源目录: {self.source_dir}\n')
            f.write(f'输出目录: {self.output_dir}\n\n')
            for entry in self.action_log:
                f.write(entry + '\n')
            f.write(f'\n结束时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n')
        self.log(f'索引已写入: {self.index_file}')
        self.log(f'CSV索引已写入: {self.index_csv}')
        self.log(f'缺失清单已写入: {self.missing_file}')
        self.log(f'私密清单已写入: {self.privacy_file}')
        self.log(f'处理日志已写入: {self.log_file}')

    def run(self):
        if not self.source_dir.exists():
            print(f'错误: 源目录不存在: {self.source_dir}', file=sys.stderr)
            sys.exit(1)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.scan_files()
        self.detect_duplicates()
        self.plan_actions()
        if self.preview:
            self.print_preview()
        else:
            self.execute_actions()
            self.write_outputs()
            print(f'\n归档完成！')
            print(f'  归档目录: {self.archive_root}')
            print(f'  重复文件: {self.duplicates_dir}')
            print(f'  索引文件: {self.index_file}')
            print(f'  处理日志: {self.log_file}')


def main():
    parser = argparse.ArgumentParser(description='龙舟盛会资料归档脚本')
    parser.add_argument('source', nargs='?', default='./raw_samples', help='源素材目录 (默认: ./raw_samples)')
    parser.add_argument('-o', '--output', default='./archive_output', help='输出目录 (默认: ./archive_output)')
    parser.add_argument('-y', '--yes', action='store_true', help='直接执行归档，不先预览')
    parser.add_argument('-v', '--verbose', action='store_true', help='输出详细日志')
    args = parser.parse_args()
    preview = not args.yes
    archiver = DragonBoatArchiver(args.source, args.output, preview=preview, verbose=args.verbose)
    archiver.run()


if __name__ == '__main__':
    main()
