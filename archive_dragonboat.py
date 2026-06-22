#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
龙舟盛会资料归档脚本
功能：扫描目录，按年份/村落/活动环节/人物/龙舟编号/类型归档；
     处理文件名混乱、时间缺失、重复文件；
     预览模式、审核补录流程、修改历史追踪、来源线索保留；
     私密资料单独确认、重复文件合并保留来源；
     输出审核清单和正式归档清单两份结果。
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

REVIEW_STATUS = {
    'PENDING': '待审核',
    'NEEDS_SUPPLEMENT': '待补录',
    'SUPPLEMENTED': '已补录',
    'PRIVACY_PENDING': '私密待确认',
    'APPROVED': '审核通过',
    'REJECTED': '审核不通过'
}

SUPPLEMENTABLE_FIELDS = [
    ('year', '年份'),
    ('village', '村落'),
    ('activity', '活动环节'),
    ('person', '人物'),
    ('boat_number', '龙舟编号')
]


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
    addr_words = [''.join(chr(c) for c in codes) for codes in (
        (0x5730, 0x5740),
        (0x4F4F, 0x5740),
        (0x5730, 0x5740, 0x662F),
    )]
    addr_pat = '(' + '|'.join(addr_words) + ')' + r'[:：\s]*[\u4e00-\u9fa50-9]+'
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
    def __init__(self, source_dir, output_dir, preview=True, verbose=False, reviewer='资料员'):
        self.source_dir = Path(source_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.preview = preview
        self.verbose = verbose
        self.reviewer = reviewer
        self.batch_id = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.batch_ts = datetime.now().strftime('%H%M%S%f')[:-3]
        self.archive_root = self.output_dir / 'archive'
        self.duplicates_dir = self.output_dir / 'duplicates'
        self.index_file = self.output_dir / 'index.json'
        self.index_csv = self.output_dir / 'index.csv'
        self.missing_file = self.output_dir / 'missing_info.txt'
        self.log_file = self.output_dir / f'process_log_{self.batch_id}.txt'
        self.privacy_file = self.output_dir / 'privacy_marked.txt'
        self.review_checklist_file = self.output_dir / 'review_checklist.txt'
        self.review_checklist_csv = self.output_dir / 'review_checklist.csv'
        self.official_archive_file = self.output_dir / 'official_archive_list.txt'
        self.official_archive_csv = self.output_dir / 'official_archive_list.csv'
        self.supplement_history_file = self.output_dir / 'supplement_history.json'
        self.file_records = []
        self.duplicate_map = defaultdict(list)
        self.hash_seen = {}
        self.missing_records = []
        self.privacy_records = []
        self.action_log = []
        self._plan_initialized = False
        self._used_names = set()
        self._file_counter = 0

    def log(self, msg):
        ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        entry = f'[{ts}] {msg}'
        self.action_log.append(entry)
        if self.verbose:
            print(entry)

    def _now_str(self):
        return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    def _make_supplement_record(self, field, old_value, new_value):
        return {
            'field': field,
            'field_label': dict(SUPPLEMENTABLE_FIELDS).get(field, field),
            'old_value': old_value,
            'new_value': new_value,
            'reviewer': self.reviewer,
            'timestamp': self._now_str()
        }

    def _make_source_clue(self, rec):
        return {
            'file_id': rec.get('file_id', ''),
            'original_name': rec.get('original_name', ''),
            'original_path': rec.get('original_path', ''),
            'md5': rec.get('md5', ''),
            'size': rec.get('size', 0)
        }

    def _recompute_privacy_for_record(self, rec):
        if rec['file_type'] == 'text':
            fpath = Path(rec['original_path'])
            if fpath.exists():
                has_priv, person_extracted, text = has_privacy_info(fpath)
                if person_extracted and not rec.get('person'):
                    rec['person'] = person_extracted
                if rec.get('person'):
                    rec['is_private'] = True
                else:
                    rec['is_private'] = has_priv
        else:
            person_from_name = extract_person(rec['original_name'])
            if rec.get('person'):
                rec['is_private'] = True
            else:
                title_match = any(t in rec['original_name'] for t in ELDER_TITLES)
                interview_match = ('interview' in rec['original_name'].lower() or
                                   '访谈' in rec['original_name'] or
                                   '口述' in rec['original_name'])
                rec['is_private'] = title_match or interview_match
                if person_from_name:
                    rec['person'] = person_from_name
                    rec['is_private'] = True

    def _rebuild_plan_for_record(self, rec):
        old_target_path = rec.get('target_path')
        old_new_name = rec.get('new_name')

        if old_new_name:
            self._used_names.discard(old_new_name)

        if rec['is_duplicate']:
            rec['target_dir'] = str(self.duplicates_dir)
        else:
            sub = self.build_target_path(rec)
            rec['target_dir'] = str(self.archive_root / sub)
        rec['new_name'] = self.build_new_name(rec)
        rec['target_path'] = str(Path(rec['target_dir']) / rec['new_name'])

        if old_target_path and old_target_path != rec['target_path']:
            self.log(f'[路径刷新][{rec.get("file_id", "?")}] '
                     f'归档路径已更新: '
                     f'{os.path.relpath(old_target_path, self.output_dir) if old_target_path else "(无)"} '
                     f'-> {os.path.relpath(rec["target_path"], self.output_dir)}')
            self._move_archived_file_if_exists(old_target_path, rec['target_path'], rec)
        return old_target_path != rec['target_path']

    def _move_archived_file_if_exists(self, old_path, new_path, rec):
        if self.preview:
            return
        old_p = Path(old_path) if old_path else None
        new_p = Path(new_path)
        try:
            if old_p and old_p.exists() and old_p.is_file():
                new_p.parent.mkdir(parents=True, exist_ok=True)
                if new_p.exists():
                    existing_md5 = compute_md5(new_p)
                    old_md5 = compute_md5(old_p)
                    if existing_md5 and old_md5 and existing_md5 == old_md5:
                        old_p.unlink()
                        self.log(f'[文件移动][{rec.get("file_id", "?")}] 目标已存在相同内容，删除旧文件: {old_p.name}')
                    else:
                        rel_new_path = os.path.relpath(new_p, self.output_dir)
                        self.log(
                            f'[文件移动][{rec.get("file_id", "?")}] 目标已存在，跳过移动: {rel_new_path}'
                        )
                        return
                else:
                    shutil.move(str(old_p), str(new_p))
                    self.log(f'[文件移动][{rec.get("file_id", "?")}] 已移动归档文件: '
                             f'{os.path.relpath(old_p, self.output_dir)} -> '
                             f'{os.path.relpath(new_p, self.output_dir)}')
                    self._cleanup_empty_dirs(old_p.parent)
        except Exception as e:
            self.log(f'[文件移动失败][{rec.get("file_id", "?")}] 移动失败: {old_p} -> {new_p}, 错误: {e}')

    def _cleanup_empty_dirs(self, start_dir):
        current = start_dir
        archive_root = self.archive_root
        duplicates_dir = self.duplicates_dir
        while current and current != self.output_dir:
            try:
                if current == archive_root or current == duplicates_dir:
                    break
                if current.exists() and current.is_dir() and not any(current.iterdir()):
                    current.rmdir()
                    self.log(f'[清理空目录] 已移除: {os.path.relpath(current, self.output_dir)}')
                    current = current.parent
                else:
                    break
            except Exception:
                break

    def _sync_duplicate_group(self, updated_rec):
        md5 = updated_rec.get('md5')
        if not md5 or md5 not in self.duplicate_map:
            return
        group = self.duplicate_map[md5]
        if len(group) <= 1:
            return
        updated_is_primary = not updated_rec.get('is_duplicate', False)

        fields_to_sync = ['year', 'village', 'activity', 'boat_number', 'person']

        for rec in group:
            if rec.get('file_id') == updated_rec.get('file_id'):
                continue
            synced_any = False
            for f in fields_to_sync:
                old_val = rec.get(f)
                new_val = updated_rec.get(f)
                if new_val and old_val != new_val:
                    history_entry = self._make_supplement_record(f, old_val or '', new_val or '')
                    history_entry['synced_from'] = updated_rec.get('file_id', '')
                    history_entry['note'] = '从同组主文件/关联文件同步'
                    if 'supplement_history' not in rec:
                        rec['supplement_history'] = []
                    rec['supplement_history'].append(history_entry)
                    rec[f] = new_val if new_val else None
                    synced_any = True
            if updated_rec.get('privacy_confirmed'):
                rec['privacy_confirmed'] = True
            if rec.get('is_private') != updated_rec.get('is_private'):
                rec['is_private'] = updated_rec['is_private']
                synced_any = True
            if 'needs_supplement_fields' in rec and rec['needs_supplement_fields']:
                still_missing = []
                for lbl in rec['needs_supplement_fields']:
                    still_needed = True
                    for fkey, flabel in SUPPLEMENTABLE_FIELDS:
                        if flabel == lbl and rec.get(fkey):
                            still_needed = False
                            break
                    if still_needed:
                        still_missing.append(lbl)
                rec['needs_supplement_fields'] = still_missing
            if synced_any:
                self._rebuild_plan_for_record(rec)
                self.log(f'[组内同步][{rec.get("file_id", "?")}] '
                         f'从 {updated_rec.get("file_id", "?")} '
                         f'{"(主文件)" if updated_is_primary else "(关联文件)"} 同步补录信息')

    def _refresh_dependent_data(self, rec, changed_fields=None):
        if changed_fields is None:
            changed_fields = []
        if 'person' in changed_fields:
            self._recompute_privacy_for_record(rec)
        self._rebuild_plan_for_record(rec)
        self._sync_duplicate_group(rec)

    def _rebuild_source_clues(self):
        for md5, records in self.duplicate_map.items():
            if len(records) <= 1:
                for r in records:
                    if not r.get('source_clues'):
                        r['source_clues'] = [self._make_source_clue(r)]
                continue
            clue_list = [self._make_source_clue(r) for r in records]
            all_file_ids = [r.get('file_id', '') for r in records]
            for r in records:
                r['source_clues'] = clue_list
                r['duplicate_file_ids'] = all_file_ids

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
                self._file_counter += 1
                md5 = compute_md5(fpath)
                year = extract_year(fname, fpath)
                activity = extract_activity(fname, fpath)
                village = extract_village(fname)
                boat_number = extract_boat_number(fpath.name)
                person = None
                is_private = False
                content_text = None
                if ftype == 'text':
                    has_priv, person_extracted, text = has_privacy_info(fpath)
                    is_private = has_priv
                    person = person_extracted
                    content_text = text
                else:
                    person = extract_person(fname)
                    title_match = any(t in fname for t in ELDER_TITLES)
                    if title_match or 'interview' in fname.lower() or '访谈' in fname or '口述' in fname:
                        is_private = True
                missing = []
                for field, label in SUPPLEMENTABLE_FIELDS:
                    if field in ('year', 'village', 'activity') and not locals().get(field):
                        missing.append(label)
                raw_id_src = f'{md5 or "nomd5"}|{str(fpath)}|{self._file_counter}'
                file_id = hashlib.sha1(raw_id_src.encode('utf-8')).hexdigest()[:12]
                stat = fpath.stat() if fpath.exists() else None
                record = {
                    'file_id': file_id,
                    'original_path': str(fpath),
                    'original_name': fname,
                    'file_type': ftype,
                    'extension': fpath.suffix.lower(),
                    'size': stat.st_size if stat else 0,
                    'mtime': stat.st_mtime if stat else 0,
                    'md5': md5,
                    'scan_md5': md5,
                    'year': year,
                    'activity': activity,
                    'village': village,
                    'boat_number': boat_number,
                    'person': person,
                    'is_private': is_private,
                    'privacy_confirmed': False,
                    'is_duplicate': False,
                    'duplicate_of': None,
                    'source_clues': [],
                    'content_text': content_text,
                    'review_status': 'PENDING',
                    'needs_supplement_fields': [],
                    'auto_missing_fields': missing,
                    'supplement_history': [],
                    'review_notes': '',
                    'target_dir': None,
                    'target_path': None,
                    'new_name': None,
                    '_name_fingerprint': None
                }
                if md5:
                    self.duplicate_map[md5].append(record)
                self.file_records.append(record)
        self.log(f'扫描完成，共找到 {count} 个支持的文件')

    def detect_duplicates(self):
        self.log('开始检测重复文件并合并来源线索...')
        dup_count = 0
        for md5, records in self.duplicate_map.items():
            if len(records) > 1:
                records.sort(key=lambda r: (r['original_name'], r.get('file_id', '')))
                primary = records[0]
                for rec in records[1:]:
                    rec['is_duplicate'] = True
                    rec['duplicate_of'] = primary['original_path']
                    rec['duplicate_of_file_id'] = primary.get('file_id', '')
                    dup_count += 1
        self._rebuild_source_clues()
        self.log(f'检测到 {dup_count} 个重复文件，已为每个主文件记录来源线索')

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

    def _compute_name_fingerprint(self, rec):
        fp_src = '|'.join([
            str(rec.get('year') or ''),
            str(rec.get('village') or ''),
            str(rec.get('activity') or ''),
            str(rec.get('boat_number') or ''),
            str(rec.get('person') or ''),
            str(rec.get('is_private') or False),
            str(rec.get('is_duplicate') or False),
            str(rec.get('original_name') or ''),
            rec.get('file_id', ''),
        ])
        return hashlib.md5(fp_src.encode('utf-8')).hexdigest()[:10]

    def build_new_name(self, rec, used_names=None):
        if used_names is None:
            used_names = self._used_names
        current_fp = self._compute_name_fingerprint(rec)
        if rec.get('new_name') and rec.get('_name_fingerprint') == current_fp:
            used_names.add(rec['new_name'])
            return rec['new_name']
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
        ts = self.batch_ts
        candidate = f'{base}_{ts}{suffix}'
        counter = 1
        while candidate in used_names:
            candidate = f'{base}_{ts}_{counter}{suffix}'
            counter += 1
        used_names.add(candidate)
        rec['_name_fingerprint'] = current_fp
        return candidate

    def check_missing(self, rec):
        missing = []
        for field, label in [('year', '年份'), ('village', '村落'), ('activity', '活动环节')]:
            if not rec[field]:
                missing.append(label)
        return missing

    def plan_actions(self):
        self.log('生成归档计划...')
        self._used_names = set()
        self.missing_records = []
        self.privacy_records = []
        for rec in self.file_records:
            if rec['is_duplicate']:
                rec['target_dir'] = self.duplicates_dir
            else:
                sub = self.build_target_path(rec)
                rec['target_dir'] = self.archive_root / sub
            rec['new_name'] = self.build_new_name(rec)
            rec['target_path'] = str(rec['target_dir'] / rec['new_name'])
            missing = self.check_missing(rec)
            if missing:
                self.missing_records.append({
                    'file_id': rec.get('file_id', ''),
                    'file': rec['original_name'],
                    'missing_fields': missing,
                    'path': rec['original_path'],
                    'target_path': rec['target_path']
                })
            if rec['is_private']:
                person = rec.get('person') or '未知人物'
                self.privacy_records.append({
                    'file_id': rec.get('file_id', ''),
                    'file': rec['original_name'],
                    'person': person,
                    'target_path': rec['target_path'],
                    'privacy_confirmed': rec.get('privacy_confirmed', False),
                    'note': '包含访谈/个人隐私信息，请勿公开传播'
                })
        self._plan_initialized = True
        self.log(
            f'归档计划完成: {len(self.file_records)} 个文件, '
            f'{len(self.missing_records)} 个缺失, {len(self.privacy_records)} 个私密'
        )

    def _print_record_detail(self, idx, rec):
        print('\n' + '-' * 70)
        print(f'[{idx + 1}/{len(self.file_records)}] 文件: {rec["original_name"]}')
        print(f'    文件ID: {rec.get("file_id", "N/A")}')
        print(f'    路径: {rec["original_path"]}')
        print(f'    类型: {rec["file_type"]}  大小: {rec["size"]} bytes')
        if rec.get('md5'):
            print(f'    MD5: {rec["md5"][:16]}...')
        if rec.get('target_path'):
            print(f'    目标路径: {os.path.relpath(rec["target_path"], self.output_dir)}')
        print()
        print('    当前信息:')
        for field, label in SUPPLEMENTABLE_FIELDS:
            val = rec.get(field) or '(空)'
            auto_missing = label in rec.get('auto_missing_fields', [])
            needs_supplement = label in rec.get('needs_supplement_fields', [])
            mark = ' *' if (auto_missing or needs_supplement) else ''
            print(f'      {label}: {val}{mark}')
        print(f'      是否私密: {"是" if rec["is_private"] else "否"} (已确认: {"是" if rec.get("privacy_confirmed") else "否"})')
        print(f'      是否重复: {"是 (来源: " + rec["duplicate_of"] + ")" if rec["is_duplicate"] else "否"}')
        if rec.get('source_clues') and len(rec['source_clues']) > 1:
            print(f'      来源线索 ({len(rec["source_clues"])}个):')
            for sc in rec['source_clues']:
                if isinstance(sc, dict):
                    sc_line = f'[{sc.get("file_id", "?")}] {sc.get("original_name", "")}'
                    if sc.get('md5'):
                        sc_line += f' (MD5:{sc["md5"][:8]}...)'
                    print(f'        - {sc_line}')
                    print(f'          路径: {sc.get("original_path", "")}')
                else:
                    print(f'        - {sc}')
        status_label = REVIEW_STATUS.get(rec['review_status'], rec['review_status'])
        print(f'    审核状态: {status_label}')
        if rec.get('needs_supplement_fields'):
            print(f'    标记待补录: {", ".join(rec["needs_supplement_fields"])}')
        if rec.get('supplement_history'):
            print(f'    补录历史 ({len(rec["supplement_history"])}条):')
            for h in rec['supplement_history']:
                old_value = h["old_value"] or "(空)"
                new_value = h["new_value"] or "(空)"
                print(
                    f'      [{h["timestamp"]}] {h["reviewer"]} 修改 {h["field_label"]}: '
                    f'"{old_value}" -> "{new_value}"'
                )
        if rec.get('review_notes'):
            print(f'    审核备注: {rec["review_notes"]}')
        print('-' * 70)

    def _prompt(self, message, default=None):
        suffix = f' [{default}]' if default else ''
        try:
            val = input(f'{message}{suffix}: ').strip()
        except EOFError:
            val = ''
        if not val and default is not None:
            return default
        return val

    def _confirm_privacy(self, rec):
        print('\n  >>> 私密资料确认 <<<')
        print(f'  文件涉及隐私信息: {rec["original_name"]}')
        if rec.get('person'):
            print(f'  涉及人物: {rec["person"]}')
        print(f'  请确认是否按私密资料归档？')
        old_private = rec.get('is_private', False)
        while True:
            choice = self._prompt('  y=确认私密 / n=取消私密标记', 'y').lower()
            if choice == 'y':
                rec['privacy_confirmed'] = True
                rec['is_private'] = True
                self.log(f'[审核] 私密确认: {rec["original_name"]} -> 确认为私密资料')
                break
            elif choice == 'n':
                rec['privacy_confirmed'] = True
                rec['is_private'] = False
                self.log(f'[审核] 私密确认: {rec["original_name"]} -> 取消私密标记')
                break
            else:
                print('  请输入 y 或 n')
        if old_private != rec['is_private']:
            self._rebuild_plan_for_record(rec)
            self._sync_duplicate_group(rec)
            self.log(f'[隐私刷新][{rec.get("file_id", "?")}] 隐私标记{"已添加" if rec["is_private"] else "已移除"}，已更新归档路径')

    def _do_supplement(self, rec):
        print('\n  >>> 补录信息 <<<')
        print('  可选字段: 1=年份, 2=村落, 3=活动环节, 4=人物, 5=龙舟编号')
        field_map = {str(i + 1): (f, l) for i, (f, l) in enumerate(SUPPLEMENTABLE_FIELDS)}
        changed_fields = []
        while True:
            choice = self._prompt('  选择字段编号补录 (回车退出补录)', '').strip()
            if not choice:
                break
            if choice not in field_map:
                print('  无效编号，请重新选择')
                continue
            field_key, field_label = field_map[choice]
            old_val = rec.get(field_key) or ''
            new_val = self._prompt(f'  输入{field_label}', old_val or '').strip()
            if new_val != old_val:
                history_entry = self._make_supplement_record(field_key, old_val, new_val)
                rec['supplement_history'].append(history_entry)
                rec[field_key] = new_val if new_val else None
                if field_key not in changed_fields:
                    changed_fields.append(field_key)
                if field_label in rec.get('needs_supplement_fields', []):
                    rec['needs_supplement_fields'].remove(field_label)
                self.log(f'[补录] {rec["original_name"]} - {field_label}: "{old_val or "(空)"}" -> "{new_val or "(空)"}"')
                print(f'  ✓ 已更新{field_label}')
            else:
                print(f'  (值未变化)')
        if changed_fields:
            self._refresh_dependent_data(rec, changed_fields)
            self.log(f'[补录完成][{rec.get("file_id", "?")}] 已刷新索引路径、隐私标记，同步到重复组')

    def interactive_review(self):
        print('\n' + '=' * 70)
        print('  龙舟资料归档 - 审核补录流程')
        print(f'  审核员: {self.reviewer}')
        print(f'  共 {len(self.file_records)} 个文件待审核')
        print('=' * 70)
        print('\n操作说明:')
        print('  p=通过  n=标记待补录  s=补录信息  v=确认私密  r=不通过  b=备注')
        print('  q=退出审核  a=全部通过  m=自动处理缺失(标记待补录)')
        print()

        idx = 0
        while idx < len(self.file_records):
            rec = self.file_records[idx]
            self._print_record_detail(idx, rec)

            if rec['is_private'] and not rec.get('privacy_confirmed'):
                self._confirm_privacy(rec)
                self._print_record_detail(idx, rec)

            action = self._prompt('操作 (p/n/s/v/r/b/q/a/m)', 'p').lower()

            if action == 'q':
                print('\n已退出审核流程。')
                break
            elif action == 'a':
                confirm = self._prompt('确认将所有剩余文件标记为审核通过？(y/n)', 'n').lower()
                if confirm == 'y':
                    for r in self.file_records[idx:]:
                        r['review_status'] = 'APPROVED'
                        if r['is_private'] and not r.get('privacy_confirmed'):
                            r['privacy_confirmed'] = True
                    self.log(f'[审核] 批量通过: 从第 {idx + 1} 个文件起全部标记通过')
                    print('已将剩余文件全部标记通过。')
                    break
                else:
                    continue
            elif action == 'm':
                count = 0
                for r in self.file_records:
                    missing = r.get('auto_missing_fields', [])
                    if missing and r['review_status'] == 'PENDING':
                        r['review_status'] = 'NEEDS_SUPPLEMENT'
                        r['needs_supplement_fields'] = list(set(r.get('needs_supplement_fields', []) + missing))
                        count += 1
                self.log(f'[审核] 自动标记: {count} 个有缺失字段的文件标记为待补录')
                print(f'已将 {count} 个有缺失的文件标记为待补录。')
                continue
            elif action == 'p':
                if rec['is_private'] and not rec.get('privacy_confirmed'):
                    self._confirm_privacy(rec)
                rec['review_status'] = 'APPROVED'
                self.log(f'[审核] 通过: {rec["original_name"]}')
                idx += 1
            elif action == 'n':
                print('  可选待补录字段: 1=年份, 2=村落, 3=活动环节, 4=人物, 5=龙舟编号  0=全部缺失')
                choice = self._prompt('  选择字段编号 (多个用逗号分隔)', '0').strip()
                field_map = {str(i + 1): l for i, (_, l) in enumerate(SUPPLEMENTABLE_FIELDS)}
                all_labels = [l for _, l in SUPPLEMENTABLE_FIELDS]
                if choice == '0':
                    chosen = rec.get('auto_missing_fields', []) or all_labels
                else:
                    chosen = [field_map[c.strip()] for c in choice.split(',') if c.strip() in field_map]
                if not rec.get('needs_supplement_fields'):
                    rec['needs_supplement_fields'] = []
                for lbl in chosen:
                    if lbl not in rec['needs_supplement_fields']:
                        rec['needs_supplement_fields'].append(lbl)
                rec['review_status'] = 'NEEDS_SUPPLEMENT'
                self.log(f'[审核] 标记待补录: {rec["original_name"]} - {", ".join(chosen)}')
                print(f'  ✓ 已标记待补录: {", ".join(chosen)}')
                idx += 1
            elif action == 's':
                self._do_supplement(rec)
                if rec.get('supplement_history'):
                    rec['review_status'] = 'SUPPLEMENTED'
                continue
            elif action == 'v':
                self._confirm_privacy(rec)
                continue
            elif action == 'r':
                reason = self._prompt('  不通过原因', '资料不符合归档要求').strip()
                rec['review_status'] = 'REJECTED'
                rec['review_notes'] = reason
                self.log(f'[审核] 不通过: {rec["original_name"]} - {reason}')
                idx += 1
            elif action == 'b':
                note = self._prompt('  输入备注', rec.get('review_notes', '')).strip()
                rec['review_notes'] = note
                self.log(f'[审核] 备注: {rec["original_name"]} - {note}')
                continue
            else:
                print('  无效命令，请重新输入')
                continue

        pending_supplement = [r for r in self.file_records if r['review_status'] == 'NEEDS_SUPPLEMENT']
        if pending_supplement:
            print(f'\n还有 {len(pending_supplement)} 个文件待补录，现在处理补录？')
            choice = self._prompt('y=进入补录流程 / n=暂不处理', 'y').lower()
            if choice == 'y':
                self._process_supplements(pending_supplement)

        print('\n' + '=' * 70)
        print('  审核补录流程完成')
        print('=' * 70)
        self._print_review_summary()

    def _process_supplements(self, pending_list):
        print('\n' + '=' * 70)
        print(f'  补录流程 - 共 {len(pending_list)} 个文件待补录')
        print('=' * 70)
        for i, rec in enumerate(pending_list):
            self._print_record_detail(i, rec)
            print(f'\n  需要补录: {", ".join(rec["needs_supplement_fields"])}')
            self._do_supplement(rec)
            if not rec.get('needs_supplement_fields') or all(
                not any(lbl == fl and not rec.get(field) for field, fl in SUPPLEMENTABLE_FIELDS)
                for lbl in rec['needs_supplement_fields']
            ):
                still_missing = []
                for lbl in rec.get('needs_supplement_fields', []):
                    for fkey, flabel in SUPPLEMENTABLE_FIELDS:
                        if flabel == lbl and not rec.get(fkey):
                            still_missing.append(lbl)
                if still_missing:
                    rec['needs_supplement_fields'] = still_missing
                    print(f'  ⚠ 仍有缺失: {", ".join(still_missing)}')
                else:
                    rec['needs_supplement_fields'] = []
                    rec['review_status'] = 'SUPPLEMENTED'
                    choice = self._prompt('  补录完成，是否直接通过？(y/n)', 'y').lower()
                    if choice == 'y':
                        if rec['is_private'] and not rec.get('privacy_confirmed'):
                            self._confirm_privacy(rec)
                        rec['review_status'] = 'APPROVED'
                        self.log(f'[补录] 完成并通过: {rec["original_name"]}')

    def _print_review_summary(self):
        status_counts = defaultdict(int)
        for r in self.file_records:
            status_counts[r['review_status']] += 1
        total_supplements = sum(len(r.get('supplement_history', [])) for r in self.file_records)
        print('\n审核统计:')
        for st, label in REVIEW_STATUS.items():
            if status_counts[st]:
                print(f'  {label}: {status_counts[st]} 个')
        print(f'  总补录操作: {total_supplements} 条')
        privacy_pending = [r for r in self.file_records if r['is_private'] and not r.get('privacy_confirmed')]
        if privacy_pending:
            print(f'  ⚠ 私密未确认: {len(privacy_pending)} 个')
        print()

    def print_preview(self):
        print('\n' + '=' * 80)
        print('  龙舟资料归档 - 预览模式')
        print(f'  批次ID: {self.batch_id}')
        print('=' * 80)
        for rec in self.file_records:
            status = '[重复]' if rec['is_duplicate'] else '[归档]'
            priv = '[私密]' if rec['is_private'] else ''
            src = rec['original_name']
            fid = rec.get('file_id', '?')
            dst = os.path.relpath(rec['target_path'], self.output_dir) if rec.get('target_path') else '(未规划)'
            print(f'{status}{priv} [{fid}] {src}')
            print(f'        -> {dst}')
            missing = self.check_missing(rec)
            if missing:
                print(f'        !! 缺失信息: {", ".join(missing)}')
            if rec.get('source_clues') and len(rec['source_clues']) > 1:
                print(f'        ~~ 来源线索 ({len(rec["source_clues"])}个文件)')
        print()
        print(f'总计: {len(self.file_records)} 个文件')
        print(f'  - 归档: {sum(1 for r in self.file_records if not r["is_duplicate"])} 个')
        print(f'  - 重复: {sum(1 for r in self.file_records if r["is_duplicate"])} 个')
        print(f'  - 私密: {sum(1 for r in self.file_records if r["is_private"])} 个')
        print(f'  - 缺失信息: {len(self.missing_records)} 个')
        print('=' * 80)

    def _verify_file_integrity(self, rec):
        src = Path(rec['original_path'])
        file_id = rec.get('file_id', '?')
        if not src.exists():
            self.log(f'[校验失败][{file_id}] 文件不存在，已跳过: {rec["original_path"]}')
            return False
        try:
            cur_stat = src.stat()
        except Exception as e:
            self.log(f'[校验失败][{file_id}] 无法读取文件状态: {rec["original_name"]} - {e}')
            return False
        if rec.get('size') and cur_stat.st_size != rec['size']:
            self.log(f'[警告][{file_id}] 文件大小变化 (扫描:{rec["size"]} 当前:{cur_stat.st_size}): {rec["original_name"]}')
        scan_md5 = rec.get('scan_md5') or rec.get('md5')
        if scan_md5:
            cur_md5 = compute_md5(src)
            if cur_md5 != scan_md5:
                self.log(f'[校验失败][{file_id}] 文件内容已变化 (MD5 不匹配)，已跳过: {rec["original_name"]}')
                return False
            rec['md5'] = cur_md5
        return True

    def execute_actions(self):
        self.log('开始执行归档...')
        approved = [r for r in self.file_records if r['review_status'] == 'APPROVED']
        self.log(f'待处理文件: {len(approved)} 个已审核通过')
        if not self.preview:
            self.archive_root.mkdir(parents=True, exist_ok=True)
            self.duplicates_dir.mkdir(parents=True, exist_ok=True)
        ok_count = 0
        skip_count = 0
        for rec in self.file_records:
            file_id = rec.get('file_id', '?')
            if rec['review_status'] != 'APPROVED':
                review_status = REVIEW_STATUS.get(rec["review_status"], rec["review_status"])
                self.log(f'[跳过][{file_id}] 状态为{review_status}: {rec["original_name"]}')
                skip_count += 1
                continue
            if not self._verify_file_integrity(rec):
                skip_count += 1
                continue
            src = Path(rec['original_path'])
            dst = Path(rec['target_path'])
            if not self.preview:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    existing_md5 = compute_md5(dst)
                    if existing_md5 and existing_md5 == rec.get('md5'):
                        self.log(f'[跳过][{file_id}] 目标已存在且内容一致: {os.path.relpath(dst, self.output_dir)}')
                        skip_count += 1
                        continue
                    else:
                        self.log(f'[警告][{file_id}] 目标已存在但内容不同，将覆盖: {os.path.relpath(dst, self.output_dir)}')
                try:
                    shutil.copy2(src, dst)
                    self.log(f'[完成][{file_id}] 已复制: {src.name} -> {os.path.relpath(dst, self.output_dir)}')
                    ok_count += 1
                except Exception as e:
                    self.log(f'[失败][{file_id}] 复制失败: {src.name} - {e}')
                    skip_count += 1
            else:
                self.log(f'[预览][{file_id}] 将复制: {src.name} -> {os.path.relpath(dst, self.output_dir)}')
                ok_count += 1
        self.log(f'执行结束: 成功 {ok_count} 个, 跳过/失败 {skip_count} 个')

    def _serialize_records(self, records):
        result = []
        for r in records:
            d = {}
            for k, v in r.items():
                if k == 'content_text':
                    continue
                if isinstance(v, Path):
                    d[k] = str(v)
                else:
                    d[k] = v
            result.append(d)
        return result

    def write_outputs(self):
        self.log('生成输出文件...')
        if self.preview:
            return
        self._rebuild_source_clues()
        self.plan_actions()
        serializable = self._serialize_records(self.file_records)
        with open(self.index_file, 'w', encoding='utf-8') as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)

        all_supplement_history = []
        for r in self.file_records:
            if r.get('supplement_history'):
                for h in r['supplement_history']:
                    entry = dict(h)
                    entry['file'] = r['original_name']
                    entry['original_path'] = r['original_path']
                    all_supplement_history.append(entry)
        with open(self.supplement_history_file, 'w', encoding='utf-8') as f:
            json.dump(all_supplement_history, f, ensure_ascii=False, indent=2)

        with open(self.index_csv, 'w', encoding='utf-8') as f:
            headers = [
                '文件ID', '原文件名', '原路径', 'MD5', '年份', '村落', '活动', '人物',
                '龙舟编号', '类型', '是否私密', '私密已确认', '是否重复', '审核状态',
                '归档路径'
            ]
            f.write(','.join(headers) + '\n')
            for r in self.file_records:
                row = [
                    r.get('file_id', ''),
                    r['original_name'],
                    r['original_path'],
                    r.get('md5') or '',
                    r.get('year') or '',
                    r.get('village') or '',
                    r.get('activity') or '',
                    r.get('person') or '',
                    r.get('boat_number') or '',
                    r['file_type'],
                    '是' if r['is_private'] else '否',
                    '是' if r.get('privacy_confirmed') else '否',
                    '是' if r['is_duplicate'] else '否',
                    REVIEW_STATUS.get(r.get('review_status', 'PENDING'), r.get('review_status', '')),
                    os.path.relpath(r['target_path'], self.output_dir) if r.get('target_path') else ''
                ]
                f.write(','.join(row) + '\n')

        with open(self.missing_file, 'w', encoding='utf-8') as f:
            f.write('缺失信息清单\n')
            f.write('=' * 50 + '\n')
            f.write(f'批次ID: {self.batch_id}\n\n')
            if self.missing_records:
                for m in self.missing_records:
                    f.write(f"文件ID: {m.get('file_id', '')}\n")
                    f.write(f"文件: {m['file']}\n")
                    f.write(f"  缺失: {', '.join(m['missing_fields'])}\n")
                    f.write(f"  原路径: {m['path']}\n")
                    f.write(f"  归档路径: {m.get('target_path', '')}\n\n")
            else:
                f.write('所有文件信息完整\n')

        with open(self.privacy_file, 'w', encoding='utf-8') as f:
            f.write('私密资料标记清单（请勿公开）\n')
            f.write('=' * 50 + '\n')
            f.write(f'批次ID: {self.batch_id}\n\n')
            if self.privacy_records:
                for p in self.privacy_records:
                    f.write(f"文件ID: {p.get('file_id', '')}\n")
                    f.write(f"文件: {p['file']}\n")
                    f.write(f"  人物: {p['person']}\n")
                    f.write(f"  归档位置: {p['target_path']}\n")
                    f.write(f"  是否已确认: {'是' if p.get('privacy_confirmed') else '否'}\n")
                    f.write(f"  说明: {p['note']}\n\n")
            else:
                f.write('未检测到私密资料\n')

        self._write_review_checklist()
        self._write_official_archive_list()

        with open(self.log_file, 'w', encoding='utf-8') as f:
            f.write('龙舟资料归档处理日志\n')
            f.write('=' * 50 + '\n')
            f.write(f'批次ID: {self.batch_id}\n')
            f.write(f'开始时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n')
            f.write(f'源目录: {self.source_dir}\n')
            f.write(f'输出目录: {self.output_dir}\n')
            f.write(f'审核员: {self.reviewer}\n')
            f.write(f'文件总数: {len(self.file_records)}\n\n')
            f.write('文件清单 (file_id | original_name | md5 | target_path):\n')
            f.write('-' * 50 + '\n')
            for r in self.file_records:
                tp = os.path.relpath(r['target_path'], self.output_dir) if r.get('target_path') else '(未规划)'
                f.write(f'  {r.get("file_id","")} | {r["original_name"]} | {r.get("md5","")[:16]} | {tp}\n')
            f.write('\n' + '=' * 50 + '\n')
            f.write('处理记录:\n\n')
            for entry in self.action_log:
                f.write(entry + '\n')
            f.write(f'\n结束时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n')

        self.log(f'索引已写入: {self.index_file}')
        self.log(f'CSV索引已写入: {self.index_csv}')
        self.log(f'补录历史已写入: {self.supplement_history_file}')
        self.log(f'缺失清单已写入: {self.missing_file}')
        self.log(f'私密清单已写入: {self.privacy_file}')
        self.log(f'审核清单已写入: {self.review_checklist_file}')
        self.log(f'审核清单CSV已写入: {self.review_checklist_csv}')
        self.log(f'正式归档清单已写入: {self.official_archive_file}')
        self.log(f'正式归档清单CSV已写入: {self.official_archive_csv}')
        self.log(f'处理日志已写入: {self.log_file}')

    def _write_review_checklist(self):
        status_counts = defaultdict(int)
        for r in self.file_records:
            status_counts[r['review_status']] += 1
        total_supplements = sum(len(r.get('supplement_history', [])) for r in self.file_records)

        with open(self.review_checklist_file, 'w', encoding='utf-8') as f:
            f.write('龙舟资料归档 - 审核清单\n')
            f.write('=' * 70 + '\n')
            f.write(f'生成时间: {self._now_str()}\n')
            f.write(f'批次ID: {self.batch_id}\n')
            f.write(f'审核员: {self.reviewer}\n')
            f.write(f'文件总数: {len(self.file_records)}\n\n')
            f.write('状态统计:\n')
            for st, label in REVIEW_STATUS.items():
                f.write(f'  {label}: {status_counts[st]} 个\n')
            f.write(f'  补录操作总数: {total_supplements} 条\n')
            f.write('\n' + '=' * 70 + '\n')
            f.write('详细清单:\n')
            f.write('-' * 70 + '\n')
            for i, r in enumerate(self.file_records):
                f.write(f'\n[{i + 1}] {r["original_name"]}\n')
                f.write(f'    文件ID: {r.get("file_id", "")}\n')
                f.write(f'    MD5: {r.get("md5", "")}\n')
                f.write(f'    原路径: {r["original_path"]}\n')
                f.write(f'    文件类型: {r["file_type"]}  大小: {r["size"]} bytes\n')
                info_parts = []
                for field, label in SUPPLEMENTABLE_FIELDS:
                    v = r.get(field) or '(空)'
                    info_parts.append(f'{label}:{v}')
                f.write(f'    信息: {" | ".join(info_parts)}\n')
                private_label = "是" if r["is_private"] else "否"
                confirmed_label = "是" if r.get("privacy_confirmed") else "否"
                f.write(f'    是否私密: {private_label} (已确认: {confirmed_label})\n')
                f.write(f'    是否重复: {"是" if r["is_duplicate"] else "否"}\n')
                if r.get('source_clues') and len(r['source_clues']) > 1:
                    f.write(f'    来源线索 ({len(r["source_clues"])}个):\n')
                    for sc in r['source_clues']:
                        if isinstance(sc, dict):
                            sc_line = f'[{sc.get("file_id", "?")}] {sc.get("original_name", "")}'
                            if sc.get('md5'):
                                sc_line += f' (MD5:{sc["md5"][:8]}...)'
                            f.write(f'      - {sc_line}\n')
                            f.write(f'        路径: {sc.get("original_path", "")}\n')
                        else:
                            f.write(f'      - {sc}\n')
                f.write(f'    审核状态: {REVIEW_STATUS.get(r["review_status"], r["review_status"])}\n')
                if r.get('target_path'):
                    f.write(f'    归档路径: {os.path.relpath(r["target_path"], self.output_dir)}\n')
                if r.get('needs_supplement_fields'):
                    f.write(f'    待补录字段: {", ".join(r["needs_supplement_fields"])}\n')
                if r.get('supplement_history'):
                    f.write(f'    补录历史 ({len(r["supplement_history"])}条):\n')
                    for h in r['supplement_history']:
                        old_value = h["old_value"] or "(空)"
                        new_value = h["new_value"] or "(空)"
                        f.write(
                            f'      [{h["timestamp"]}] {h["reviewer"]} 修改 {h["field_label"]}: '
                            f'"{old_value}" -> "{new_value}"\n'
                        )
                if r.get('review_notes'):
                    f.write(f'    审核备注: {r["review_notes"]}\n')
            f.write('\n' + '=' * 70 + '\n')
            f.write('审核清单结束\n')

        with open(self.review_checklist_csv, 'w', encoding='utf-8') as f:
            headers = [
                '序号', '文件ID', 'MD5', '原文件名', '原路径', '文件类型', '年份', '村落', '活动', '人物',
                '龙舟编号', '是否私密', '私密已确认', '是否重复', '来源线索数',
                '审核状态', '待补录字段', '补录次数', '归档路径', '审核备注'
            ]
            f.write(','.join(headers) + '\n')
            for i, r in enumerate(self.file_records):
                row = [
                    str(i + 1),
                    r.get('file_id', ''),
                    r.get('md5', ''),
                    r['original_name'],
                    r['original_path'],
                    r['file_type'],
                    r.get('year') or '',
                    r.get('village') or '',
                    r.get('activity') or '',
                    r.get('person') or '',
                    r.get('boat_number') or '',
                    '是' if r['is_private'] else '否',
                    '是' if r.get('privacy_confirmed') else '否',
                    '是' if r['is_duplicate'] else '否',
                    str(len(r.get('source_clues', []))),
                    REVIEW_STATUS.get(r.get('review_status', 'PENDING'), r.get('review_status', '')),
                    '; '.join(r.get('needs_supplement_fields', [])),
                    str(len(r.get('supplement_history', []))),
                    os.path.relpath(r['target_path'], self.output_dir) if r.get('target_path') else '',
                    r.get('review_notes', '').replace(',', '，')
                ]
                f.write(','.join(row) + '\n')

    def _write_official_archive_list(self):
        approved = [r for r in self.file_records if r['review_status'] == 'APPROVED']

        with open(self.official_archive_file, 'w', encoding='utf-8') as f:
            f.write('龙舟资料归档 - 正式归档清单\n')
            f.write('=' * 70 + '\n')
            f.write(f'生成时间: {self._now_str()}\n')
            f.write(f'批次ID: {self.batch_id}\n')
            f.write(f'审核员: {self.reviewer}\n')
            f.write(f'归档文件数: {len(approved)} / {len(self.file_records)}\n\n')
            f.write('说明: 本清单仅包含审核通过且私密已确认的文件。\n')
            f.write('=' * 70 + '\n\n')

            grouped = defaultdict(list)
            for r in approved:
                year = r.get('year') or '未知年份'
                village = r.get('village') or '未知村落'
                key = (year, village)
                grouped[key].append(r)

            for (year, village) in sorted(grouped.keys()):
                f.write(f'【{year} - {village}】\n')
                f.write('-' * 50 + '\n')
                for r in grouped[(year, village)]:
                    parts = []
                    if r.get('activity'):
                        parts.append(r['activity'])
                    if r.get('person'):
                        parts.append(r['person'])
                    if r.get('boat_number'):
                        parts.append(f'龙舟{r["boat_number"]}')
                    tag = ' | '.join(parts) if parts else '未分类'
                    priv_mark = ' [私密]' if r['is_private'] else ''
                    dup_mark = ' [重复]' if r['is_duplicate'] else ''
                    f.write(f'  □ {r["new_name"]}{priv_mark}{dup_mark}\n')
                    f.write(f'    文件ID: {r.get("file_id", "")}\n')
                    f.write(f'    MD5: {r.get("md5", "")}\n')
                    f.write(f'    类型: {r["file_type"]} | {tag}\n')
                    f.write(f'    原文件: {r["original_name"]}\n')
                    if r.get('source_clues') and len(r['source_clues']) > 1:
                        f.write(f'    来源线索 ({len(r["source_clues"])}个):\n')
                        for sc in r['source_clues']:
                            if isinstance(sc, dict):
                                sc_line = f'[{sc.get("file_id", "?")}] {sc.get("original_name", "")}'
                                if sc.get('md5'):
                                    sc_line += f' (MD5:{sc["md5"][:8]}...)'
                                f.write(f'      - {sc_line}\n')
                                f.write(f'        路径: {sc.get("original_path", "")}\n')
                            else:
                                f.write(f'      - {sc}\n')
                    if r.get('supplement_history'):
                        f.write(f'    补录记录 ({len(r["supplement_history"])}条):\n')
                        for h in r['supplement_history']:
                            old_value = h["old_value"] or "(空)"
                            new_value = h["new_value"] or "(空)"
                            f.write(
                                f'      [{h["timestamp"]}] {h["field_label"]}: '
                                f'"{old_value}" -> "{new_value}"\n'
                            )
                    f.write(f'    归档路径: {os.path.relpath(r["target_path"], self.output_dir)}\n\n')
                f.write('\n')

            f.write('=' * 70 + '\n')
            f.write('正式归档清单结束\n')

        with open(self.official_archive_csv, 'w', encoding='utf-8') as f:
            headers = [
                '序号', '文件ID', 'MD5', '归档文件名', '原文件名', '年份', '村落', '活动', '人物',
                '龙舟编号', '文件类型', '是否私密', '是否重复', '来源线索数',
                '补录次数', '归档路径'
            ]
            f.write(','.join(headers) + '\n')
            for i, r in enumerate(approved):
                row = [
                    str(i + 1),
                    r.get('file_id', ''),
                    r.get('md5', ''),
                    r.get('new_name', ''),
                    r['original_name'],
                    r.get('year') or '',
                    r.get('village') or '',
                    r.get('activity') or '',
                    r.get('person') or '',
                    r.get('boat_number') or '',
                    r['file_type'],
                    '是' if r['is_private'] else '否',
                    '是' if r['is_duplicate'] else '否',
                    str(len(r.get('source_clues', []))),
                    str(len(r.get('supplement_history', []))),
                    os.path.relpath(r['target_path'], self.output_dir) if r.get('target_path') else ''
                ]
                f.write(','.join(row) + '\n')

    def run(self, interactive=True):
        if not self.source_dir.exists():
            print(f'错误: 源目录不存在: {self.source_dir}', file=sys.stderr)
            sys.exit(1)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.scan_files()
        self.detect_duplicates()
        self.plan_actions()

        if interactive and not self.preview:
            self.interactive_review()
            self.plan_actions()
        elif not interactive and not self.preview:
            for r in self.file_records:
                r['review_status'] = 'APPROVED'
                if r['is_private']:
                    r['privacy_confirmed'] = True
            self.log('[审核] 跳过交互审核，所有文件自动标记为审核通过')

        if self.preview:
            self.print_preview()
        else:
            self.execute_actions()
            self.write_outputs()
            print(f'\n归档完成！')
            print(f'  归档目录: {self.archive_root}')
            print(f'  重复文件: {self.duplicates_dir}')
            print(f'  索引文件: {self.index_file}')
            print(f'  审核清单: {self.review_checklist_file}')
            print(f'  正式归档清单: {self.official_archive_file}')
            print(f'  处理日志: {self.log_file}')

    def scan_only(self):
        if not self.source_dir.exists():
            print(f'错误: 源目录不存在: {self.source_dir}', file=sys.stderr)
            sys.exit(1)
        self.scan_files()
        self.detect_duplicates()
        self.plan_actions()
        print('\n' + '=' * 60)
        print('  素材扫描结果')
        print('=' * 60)
        print(f'\n扫描目录: {self.source_dir}')
        print(f'共发现 {len(self.file_records)} 个支持的文件\n')
        type_counts = defaultdict(int)
        for r in self.file_records:
            type_counts[r['file_type']] += 1
        print('按类型统计:')
        for t, c in sorted(type_counts.items()):
            print(f'  {t}: {c} 个')
        print(f'\n重复文件: {sum(1 for r in self.file_records if r["is_duplicate"])} 个')
        print(f'私密文件: {sum(1 for r in self.file_records if r["is_private"])} 个')
        print(f'信息缺失: {len(self.missing_records)} 个')
        if self.missing_records:
            print('\n缺失信息的文件:')
            for m in self.missing_records[:10]:
                print(f'  - {m["file"]} (缺失: {", ".join(m["missing_fields"])})')
            if len(self.missing_records) > 10:
                print(f'  ... 还有 {len(self.missing_records) - 10} 个')
        print('\n' + '=' * 60)

    def handover_check(self, auto_run_archive=True):
        print('\n' + '=' * 70)
        print('  龙舟资料归档 - 交接检查')
        print('=' * 70)
        all_passed = True
        checks = []
        temp_output = None

        def has_required_files(out_dir):
            required = [
                out_dir / 'index.json',
                out_dir / 'archive',
                out_dir / 'privacy_marked.txt'
            ]
            return all(p.exists() for p in required)

        needs_auto_archive = auto_run_archive and (
            not self.output_dir.exists() or not has_required_files(self.output_dir)
        )
        if needs_auto_archive:
            print('\nℹ  输出目录不完整，将自动运行一次归档来生成测试数据...')
            import tempfile
            import shutil
            temp_output = Path(tempfile.mkdtemp(prefix='archive_handover_'))
            print(f'   临时输出目录: {temp_output}')

            test_archiver = DragonBoatArchiver(
                self.source_dir, temp_output,
                preview=False, verbose=False,
                reviewer=self.reviewer
            )
            test_archiver.scan_files()
            test_archiver.detect_duplicates()
            test_archiver.plan_actions()
            for r in test_archiver.file_records:
                r['review_status'] = 'APPROVED'
                if r['is_private']:
                    r['privacy_confirmed'] = True
            test_archiver.execute_actions()
            test_archiver.write_outputs()
            self.output_dir = temp_output
            self.archive_root = temp_output / 'archive'
            self.duplicates_dir = temp_output / 'duplicates'
            self.index_file = temp_output / 'index.json'
            self.privacy_file = temp_output / 'privacy_marked.txt'
            self.review_checklist_file = temp_output / 'review_checklist.txt'
            self.official_archive_file = temp_output / 'official_archive_list.txt'
            self.file_records = test_archiver.file_records
            self.duplicate_map = test_archiver.duplicate_map
            self.missing_records = test_archiver.missing_records
            self.privacy_records = test_archiver.privacy_records
            print('✓ 测试归档完成\n')

        checks.append(('样例素材检查', self._check_sample_materials))
        checks.append(('扫描功能验证', self._check_scan_function))
        checks.append(('重复检测验证', self._check_duplicate_detection))
        checks.append(('输出目录结构检查', self._check_output_structure))
        checks.append(('归档文件完整性检查', self._check_archive_integrity))
        checks.append(('隐私清单检查', self._check_privacy_list))
        checks.append(('索引文件格式检查', self._check_index_format))
        checks.append(('正式归档清单检查', self._check_official_list))

        for check_name, check_func in checks:
            print(f'\n▶ 正在检查: {check_name}')
            passed, details = check_func()
            if passed:
                print(f'  ✓ 通过')
                for d in details:
                    print(f'    - {d}')
            else:
                print(f'  ✗ 未通过')
                for d in details:
                    print(f'    - {d}')
                all_passed = False

        if temp_output:
            try:
                shutil.rmtree(temp_output)
                print(f'\nℹ  已清理临时测试目录: {temp_output}')
            except Exception:
                pass

        print('\n' + '=' * 70)
        if all_passed:
            print('  ✓ 所有交接检查项通过！')
            print('=' * 70)
            return 0
        else:
            print('  ✗ 部分检查项未通过，请检查后重试')
            print('=' * 70)
            return 1

    def _check_sample_materials(self):
        passed = True
        details = []
        if not self.source_dir.exists():
            passed = False
            details.append(f'源目录不存在: {self.source_dir}')
            return passed, details
        files = list(self.source_dir.iterdir())
        if not files:
            passed = False
            details.append('源目录为空，没有样例素材')
            return passed, details
        sample_count = len([f for f in files if f.is_file() and get_file_type(f)])
        details.append(f'源目录存在: {self.source_dir}')
        details.append(f'有效素材文件: {sample_count} 个')
        ext_counts = defaultdict(int)
        for f in files:
            if f.is_file():
                ext = f.suffix.lower()
                if get_file_type(f):
                    ext_counts[ext] += 1
        if ext_counts:
            ext_info = ', '.join([f'{k}:{v}' for k, v in sorted(ext_counts.items())])
            details.append(f'文件类型分布: {ext_info}')
        return passed, details

    def _check_output_structure(self):
        passed = True
        details = []
        required_files = [
            ('index.json', '索引文件(JSON)'),
            ('index.csv', '索引文件(CSV)'),
            ('missing_info.txt', '缺失信息清单'),
            ('privacy_marked.txt', '私密资料清单'),
            ('review_checklist.txt', '审核清单(TXT)'),
            ('review_checklist.csv', '审核清单(CSV)'),
            ('official_archive_list.txt', '正式归档清单(TXT)'),
            ('official_archive_list.csv', '正式归档清单(CSV)'),
            ('supplement_history.json', '补录历史记录'),
        ]
        required_dirs = [
            ('archive', '归档根目录'),
            ('duplicates', '重复文件目录'),
        ]
        if not self.output_dir.exists():
            passed = False
            details.append(f'输出目录不存在: {self.output_dir}')
            return passed, details
        details.append(f'输出目录存在: {self.output_dir}')
        for dir_name, desc in required_dirs:
            dir_path = self.output_dir / dir_name
            if dir_path.exists() and dir_path.is_dir():
                details.append(f'✓ {desc} 存在: {dir_name}/')
            else:
                passed = False
                details.append(f'✗ {desc} 不存在: {dir_name}/')
        for file_name, desc in required_files:
            file_path = self.output_dir / file_name
            if file_path.exists() and file_path.is_file():
                size = file_path.stat().st_size
                details.append(f'✓ {desc} 存在: {file_name} ({size} bytes)')
            else:
                passed = False
                details.append(f'✗ {desc} 不存在: {file_name}')
        return passed, details

    def _check_scan_function(self):
        passed = True
        details = []
        try:
            if not self.file_records:
                self.scan_files()
                self.detect_duplicates()
                self.plan_actions()
            if not self.file_records:
                passed = False
                details.append('扫描结果为空，未找到任何文件')
                return passed, details
            details.append(f'成功扫描到 {len(self.file_records)} 个文件')
            type_counts = defaultdict(int)
            for r in self.file_records:
                type_counts[r['file_type']] += 1
            type_info = ', '.join([f'{k}:{v}' for k, v in sorted(type_counts.items())])
            details.append(f'文件类型分布: {type_info}')
            details.append(f'重复文件检测: {sum(1 for r in self.file_records if r["is_duplicate"])} 个')
            details.append(f'私密文件检测: {sum(1 for r in self.file_records if r["is_private"])} 个')
            details.append(f'信息缺失文件: {len(self.missing_records)} 个')
        except Exception as e:
            passed = False
            details.append(f'扫描功能异常: {e}')
        return passed, details

    def _check_duplicate_detection(self):
        passed = True
        details = []
        dup_files = ['IMG_20240610_083012.jpg', 'IMG_20240610_083012_copy.jpg', 'IMG_20240610_083012_dup.jpg']
        found_dup = False
        for md5, records in self.duplicate_map.items():
            if len(records) > 1:
                names = [r['original_name'] for r in records]
                if any(any(d in n for d in dup_files) for n in names):
                    found_dup = True
                    details.append(f'✓ 正确检测到重复文件组: {", ".join(names)}')
                    primary = records[0]
                    duplicates = records[1:]
                    if all(r['is_duplicate'] for r in duplicates):
                        details.append('✓ 重复文件正确标记了 is_duplicate 状态')
                    if all(r.get('duplicate_of') == primary['original_path'] for r in duplicates):
                        details.append('✓ 重复文件正确关联到主文件')
                    if len(primary.get('source_clues', [])) >= len(records):
                        details.append('✓ 主文件正确记录了来源线索')
                    break
        if not found_dup:
            passed = False
            details.append('✗ 未检测到预期的重复文件 (IMG_20240610_083012.*)')
        return passed, details

    def _check_archive_integrity(self):
        passed = True
        details = []
        if not self.archive_root.exists():
            passed = False
            details.append('归档根目录不存在')
            return passed, details
        archived_files = list(self.archive_root.rglob('*'))
        archived_files = [f for f in archived_files if f.is_file()]
        if not archived_files:
            passed = False
            details.append('归档目录为空')
            return passed, details
        details.append(f'归档目录包含 {len(archived_files)} 个文件')
        expected_subdirs = ['archive', 'duplicates']
        for subdir in expected_subdirs:
            dir_path = self.output_dir / subdir
            if dir_path.exists():
                count = len(list(dir_path.rglob('*')))
                details.append(f'✓ {subdir}/ 目录存在，包含 {count} 个项目')
            else:
                passed = False
                details.append(f'✗ {subdir}/ 目录不存在')
        md5_errors = 0
        for rec in self.file_records:
            if rec['review_status'] != 'APPROVED':
                continue
            target_path = Path(rec.get('target_path', ''))
            if target_path.exists() and rec.get('md5'):
                actual_md5 = compute_md5(target_path)
                if actual_md5 != rec['md5']:
                    md5_errors += 1
                    passed = False
                    details.append(f'✗ 文件MD5不匹配: {target_path.name}')
        if md5_errors == 0:
            details.append('✓ 所有已归档文件MD5校验通过')
        return passed, details

    def _check_index_format(self):
        passed = True
        details = []
        index_file = self.output_dir / 'index.json'
        if not index_file.exists():
            passed = False
            details.append('索引文件不存在')
            return passed, details
        try:
            with open(index_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not isinstance(data, list):
                passed = False
                details.append('索引文件格式错误，应为数组')
                return passed, details
            details.append(f'✓ 索引文件格式正确，包含 {len(data)} 条记录')
            required_fields = ['file_id', 'original_name', 'original_path', 'md5',
                             'year', 'village', 'activity', 'file_type', 'target_path']
            if data:
                first = data[0]
                missing_fields = [f for f in required_fields if f not in first]
                if missing_fields:
                    passed = False
                    details.append(f'✗ 索引记录缺少必要字段: {", ".join(missing_fields)}')
                else:
                    details.append('✓ 索引记录包含所有必要字段')
        except json.JSONDecodeError as e:
            passed = False
            details.append(f'✗ 索引文件JSON解析失败: {e}')
        except Exception as e:
            passed = False
            details.append(f'✗ 读取索引文件失败: {e}')
        return passed, details

    def _check_official_list(self):
        passed = True
        details = []
        list_file = self.output_dir / 'official_archive_list.txt'
        csv_file = self.output_dir / 'official_archive_list.csv'
        if not list_file.exists():
            passed = False
            details.append('正式归档清单(TXT)不存在')
        else:
            content = list_file.read_text(encoding='utf-8')
            if '正式归档清单' in content:
                details.append('✓ 正式归档清单(TXT)格式正确')
            else:
                passed = False
                details.append('✗ 正式归档清单(TXT)格式不正确')
        if not csv_file.exists():
            passed = False
            details.append('正式归档清单(CSV)不存在')
        else:
            content = csv_file.read_text(encoding='utf-8')
            lines = content.strip().split('\n')
            if len(lines) >= 2:
                header = lines[0].split(',')
                if '文件ID' in header and '归档文件名' in header:
                    details.append('✓ 正式归档清单(CSV)格式正确')
                    details.append(f'  包含 {len(lines) - 1} 条归档记录')
                else:
                    passed = False
                    details.append('✗ 正式归档清单(CSV)表头不正确')
            else:
                passed = False
                details.append('✗ 正式归档清单(CSV)内容为空')
        checklist_file = self.output_dir / 'review_checklist.csv'
        if checklist_file.exists():
            details.append('✓ 审核清单文件存在')
        else:
            passed = False
            details.append('✗ 审核清单文件不存在')
        return passed, details

    def _check_privacy_list(self):
        passed = True
        details = []
        privacy_file = self.output_dir / 'privacy_marked.txt'
        if not privacy_file.exists():
            passed = False
            details.append('私密清单文件不存在')
            return passed, details
        try:
            content = privacy_file.read_text(encoding='utf-8')
            if '私密资料标记清单' not in content:
                passed = False
                details.append('私密清单格式不正确，缺少标题')
                return passed, details
            details.append('私密清单格式正确')
            if '未检测到私密资料' in content:
                details.append('当前批次无可疑私密资料')
            else:
                entries = content.count('文件ID:')
                details.append(f'清单中记录了 {entries} 条私密资料')
                privacy_confirmed = content.count('是否已确认: 是')
                privacy_pending = content.count('是否已确认: 否')
                if privacy_pending > 0:
                    passed = False
                    details.append(f'✗ 有 {privacy_pending} 条私密资料未确认')
                else:
                    details.append(f'✓ 所有 {privacy_confirmed} 条私密资料已确认')
            expected_privacy_files = [
                'audio_interview_wang_20240610.m4a',
                'interview_chen_contact.txt',
                'interview_li_20230528.mp3',
                'interview_zhou_phone138.txt',
                'wu_oral_history_20240610.m4a'
            ]
            found_expected = sum(1 for f in expected_privacy_files if f in content)
            if found_expected >= 3:
                details.append(f'✓ 正确检测到 {found_expected}/{len(expected_privacy_files)} 个预期的私密文件')
            else:
                passed = False
                details.append(f'✗ 仅检测到 {found_expected}/{len(expected_privacy_files)} 个预期的私密文件')
        except Exception as e:
            passed = False
            details.append(f'读取私密清单失败: {e}')
        return passed, details


def cmd_scan(args):
    archiver = DragonBoatArchiver(
        args.source, args.output,
        preview=True, verbose=args.verbose,
        reviewer=args.reviewer
    )
    archiver.scan_only()
    return 0


def cmd_preview(args):
    archiver = DragonBoatArchiver(
        args.source, args.output,
        preview=True, verbose=args.verbose,
        reviewer=args.reviewer
    )
    archiver.run(interactive=False)
    return 0


def cmd_archive(args):
    archiver = DragonBoatArchiver(
        args.source, args.output,
        preview=False, verbose=args.verbose,
        reviewer=args.reviewer
    )
    interactive = not args.no_review
    archiver.run(interactive=interactive)
    return 0


def cmd_logs(args):
    output_dir = Path(args.output).resolve()
    log_files = sorted(output_dir.glob('process_log_*.txt'))
    if not log_files:
        print(f'在 {output_dir} 中未找到处理日志文件')
        return 1
    if args.list:
        print('\n可用的日志文件:')
        for i, lf in enumerate(log_files, 1):
            size = lf.stat().st_size
            mtime = datetime.fromtimestamp(lf.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            print(f'  [{i}] {lf.name}  ({size} bytes, {mtime})')
        return 0
    target_log = log_files[-1]
    if args.last:
        target_log = log_files[-1]
    elif args.number:
        idx = args.number - 1
        if 0 <= idx < len(log_files):
            target_log = log_files[idx]
        else:
            print(f'无效的日志编号，范围: 1-{len(log_files)}')
            return 1
    print(f'\n=== 日志文件: {target_log.name} ===\n')
    content = target_log.read_text(encoding='utf-8')
    if args.tail > 0:
        lines = content.strip().split('\n')
        for line in lines[-args.tail:]:
            print(line)
    else:
        print(content)
    return 0


def cmd_clean(args):
    output_dir = Path(args.output).resolve()
    if not output_dir.exists():
        print(f'输出目录不存在: {output_dir}')
        return 0
    print(f'即将清理输出目录: {output_dir}')
    print(f'以下内容将被永久删除:')
    for item in output_dir.iterdir():
        item_type = '目录' if item.is_dir() else '文件'
        print(f'  - [{item_type}] {item.name}')
    if not args.force:
        try:
            confirm = input('\n确认删除？(y/N): ').strip().lower()
        except EOFError:
            confirm = 'n'
        if confirm != 'y':
            print('已取消清理')
            return 0
    try:
        if args.keep_logs:
            log_files = list(output_dir.glob('process_log_*.txt'))
            log_content = {}
            for lf in log_files:
                log_content[lf.name] = lf.read_text(encoding='utf-8')
        for item in output_dir.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        if args.keep_logs and log_content:
            for name, content in log_content.items():
                (output_dir / name).write_text(content, encoding='utf-8')
            print(f'\n✓ 已清理输出目录，保留了 {len(log_content)} 个日志文件')
        else:
            print(f'\n✓ 已清理输出目录: {output_dir}')
    except Exception as e:
        print(f'清理失败: {e}')
        return 1
    return 0


def cmd_handover(args):
    archiver = DragonBoatArchiver(
        args.source, args.output,
        preview=True, verbose=args.verbose,
        reviewer=args.reviewer
    )
    return archiver.handover_check()


def main():
    parser = argparse.ArgumentParser(
        description='龙舟盛会资料归档脚本',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
常用命令示例:
  python archive_dragonboat.py scan                # 扫描素材目录
  python archive_dragonboat.py preview             # 预览归档计划
  python archive_dragonboat.py archive             # 正式归档（含审核）
  python archive_dragonboat.py archive --no-review # 直接归档，跳过审核
  python archive_dragonboat.py logs                # 查看最新日志
  python archive_dragonboat.py logs --list         # 列出所有日志
  python archive_dragonboat.py clean               # 清理输出目录
  python archive_dragonboat.py handover            # 交接检查
        """
    )
    subparsers = parser.add_subparsers(dest='command', help='可用命令')
    parent_parser = argparse.ArgumentParser(add_help=False)
    parent_parser.add_argument('source', nargs='?', default='./raw_samples', help='源素材目录 (默认: ./raw_samples)')
    parent_parser.add_argument('-o', '--output', default='./archive_output', help='输出目录 (默认: ./archive_output)')
    parent_parser.add_argument('--reviewer', default='资料员', help='审核员名称 (默认: 资料员)')
    parent_parser.add_argument('-v', '--verbose', action='store_true', help='输出详细日志')

    scan_parser = subparsers.add_parser('scan', parents=[parent_parser], help='扫描素材目录，统计信息')
    scan_parser.set_defaults(func=cmd_scan)

    preview_parser = subparsers.add_parser('preview', parents=[parent_parser], help='预览归档计划，不实际执行')
    preview_parser.set_defaults(func=cmd_preview)

    archive_parser = subparsers.add_parser('archive', parents=[parent_parser], help='正式归档，执行复制和生成清单')
    archive_parser.add_argument('--no-review', action='store_true', help='跳过交互式审核流程')
    archive_parser.set_defaults(func=cmd_archive)

    logs_parser = subparsers.add_parser('logs', help='查看处理日志')
    logs_parser.add_argument('-o', '--output', default='./archive_output', help='输出目录 (默认: ./archive_output)')
    logs_parser.add_argument('-l', '--list', action='store_true', help='列出所有可用日志')
    logs_parser.add_argument('-n', '--number', type=int, help='查看指定编号的日志')
    logs_parser.add_argument('--last', action='store_true', help='查看最新日志（默认）')
    logs_parser.add_argument('-t', '--tail', type=int, default=0, help='仅显示最后 N 行')
    logs_parser.set_defaults(func=cmd_logs)

    clean_parser = subparsers.add_parser('clean', help='清理输出目录')
    clean_parser.add_argument('-o', '--output', default='./archive_output', help='输出目录 (默认: ./archive_output)')
    clean_parser.add_argument('-f', '--force', action='store_true', help='不提示确认，直接删除')
    clean_parser.add_argument('--keep-logs', action='store_true', help='保留日志文件，只清理其他内容')
    clean_parser.set_defaults(func=cmd_clean)

    handover_parser = subparsers.add_parser('handover', parents=[parent_parser], help='交接检查，验证素材、输出和隐私清单')
    handover_parser.set_defaults(func=cmd_handover)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
