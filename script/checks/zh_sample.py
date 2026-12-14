"""语义抽样报告：从每个脚本的**文末往前**抽若干槽位，逐行给出日文原句/英文原句/官中/最终文本。

    python script/checks/sample.py --per-script 3 --out tmp/sample_tail.md
    python script/checks/sample.py --per-script 2 --random 4 --seed 2013 --out tmp/sample_rand.md

判读方式：最终文本必须是**该行日文原句**的译文。若最终文本读起来是官中那句的改写、
而日文原句是另一句，就是错位。抽样优先取文末——一旦行序失步，偏移会累积到文末。
"""
import argparse
import collections
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402


def load_jp():
    jp = collections.defaultdict(dict)
    with open(paths.ZH_PAIRING, 'r', encoding='utf-8') as fh:
        for line in fh:
            rec = json.loads(line)
            if rec['kind'] in ('dlg', 'ctrl') and rec['idx'] is not None:
                jp[rec['script']][rec['idx']] = rec['jp']
    return jp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-script', type=int, default=3)
    ap.add_argument('--random', type=int, default=0)
    ap.add_argument('--seed', type=int, default=2013)
    ap.add_argument('--out', default='tmp/sample.md')
    ap.add_argument('--split', type=int, default=0,
                    help='>0 时按脚本切成 N 份，写到 tmp/sample_<i>.md')
    args = ap.parse_args()

    inputs = slots.load_inputs()
    jp = load_jp()
    rng = random.Random(args.seed)
    lines = ['# 语义抽样报告', '',
             '每块四行：`JP` 日文原句 / `OFF` 官中 / `FIN` 最终文本 / `SRC` 来源与槽位号。',
             '判读：`FIN` 必须是 `JP` 的译文；若 `FIN` 读起来对应另一句日语，就是错位。', '']
    total = 0
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        recs = list(slots.iter_slot_plan(inputs, script))
        if not recs:
            continue
        picks = recs[-args.per_script:]
        if args.random:
            pool = [r for r in recs if r not in picks]
            picks += rng.sample(pool, min(args.random, len(pool)))
        picks.sort(key=lambda r: r['final'])
        lines.append('## %s（%d 槽，抽取 %d）' % (script, len(recs), len(picks)))
        for rec in picks:
            row = rec['row']
            jp_text = jp[script].get(row, '<无>') if row is not None else '<无（Steam 新写）>'
            lines.append('```')
            lines.append('JP   %s' % jp_text)
            lines.append('OFF  %s' % rec['official'])
            lines.append('FIN  %s' % rec['text'])
            lines.append('SRC  %s final=%d%s'
                         % (rec['src'], rec['final'],
                            '' if row is None else ' row=%d' % row))
            lines.append('```')
            total += 1
        lines.append('')
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    if args.split and args.split > 0:
        head, body = lines[:5], lines[5:]
        # 按 `## 脚本` 切块后轮转分配到 N 份，保证每份脚本数均衡
        chunks, cur = [], []
        for line in body:
            if line.startswith('## ') and cur:
                chunks.append(cur)
                cur = []
            cur.append(line)
        if cur:
            chunks.append(cur)
        parts = [[] for _ in range(args.split)]
        for i, chunk in enumerate(chunks):
            parts[i % args.split].extend(chunk + [''])
        for i, part in enumerate(parts):
            path = args.out.replace('.md', '_%d.md' % i)
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(head + part) + '\n')
            print('  %s（%d 个脚本块）' % (path, sum(1 for x in part if x.startswith('## '))))
    else:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(lines) + '\n')
        print('抽样 %d 行 → %s' % (total, args.out))


if __name__ == '__main__':
    main()
