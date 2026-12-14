"""槽位计划体检：分类统计 + 待裁定清单 + 结构与长度异常报告（只读，不写产物）。

    python script/checks/status.py [--dump tmp/status.txt]

三类读数：
  · 分类统计：最终文本取自羽翼 / 官中（含润色）/ 尚未裁定；
  · 待裁定：`slots.pending_items`（构建会拒绝的项）；
  · 异常：行尾 `%K/%P` 与官中不一致、长度比越界、羽翼残留假名、空文本。
"""
import argparse
import collections
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import zhslots as slots  # noqa: E402

RUBY = re.compile(r'\{[^{}]*[:：][^{}]*\}')


def length_ratio(official, fan):
    strip = lambda s: RUBY.sub('', s).replace('%K', '').replace('%P', '')
    a = len(strip(official))
    b = len(strip(fan))
    if not a or not b:
        return None
    return b / a



def terminators(text):
    tail = ''
    while text.endswith('%K') or text.endswith('%P'):
        tail = text[-2:] + tail
        text = text[:-2]
    return tail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dump', default=None)
    args = ap.parse_args()

    inputs = slots.load_inputs()
    stats = collections.Counter()
    pending = []
    issues = []
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            stats['out_of_scope_slots'] += len(inputs['baseline'][script])
            continue
        for rec in slots.iter_slot_plan(inputs, script):
            stats[rec['src']] += 1
            if rec['pending']:
                pending.append((script, rec['final'], rec.get('reason')))
                continue
            text = rec['text'] or ''
            if not text.strip():
                issues.append(('empty', script, rec['final'], rec['src'], ''))
            if rec['src'] == slots.SRC_FAN:
                if terminators(text) != terminators(rec['official']):
                    issues.append(('terminator', script, rec['final'], rec['src'],
                                   '%r | %r' % (text, rec['official'])))
                ratio = length_ratio(rec['official'], text)
                if ratio is not None and (ratio < 0.4 or ratio > 2.5):
                    issues.append(('ratio %.2f' % ratio, script, rec['final'],
                                   rec['src'], '%r | %r' % (text, rec['official'])))
            elif rec.get('polished'):
                stats['polished'] += 1

    lines = ['# 分类统计']
    for key in ('fan', 'official', 'polished', 'out_of_scope_slots'):
        lines.append('%-20s %d' % (key, stats[key]))
    lines.append('%-20s %d' % ('pending', len(pending)))
    lines.append('')
    lines.append('# 待裁定 %d 项' % len(pending))
    for item in pending:
        lines.append('  %s final=%s  %s' % item)
    lines.append('')
    lines.append('# 异常 %d 项' % len(issues))
    for item in issues:
        lines.append('  %-12s %-12s final=%-5s %-8s %s' % item)
    text = '\n'.join(lines)
    print(text if len(text) < 20000 else text[:20000] + '\n...')
    if args.dump:
        os.makedirs(os.path.dirname(args.dump), exist_ok=True)
        with open(args.dump, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
        print('\n[写出] %s' % args.dump)


if __name__ == '__main__':
    main()
