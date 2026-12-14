"""双向覆盖率报告：产物侧「取羽翼 / 沿用官中」与语料侧「已采纳 / 未采纳」。

    python script/checks/coverage.py [--list-unused]

产物侧（分母 = 本工程范围内的产物槽位）：
  羽翼文本 / 沿用官中（= Steam 新写，无原版对应行）
语料侧（分母 = `fan_cn` 主线段条目数）：
  被采纳的羽翼行 / 未被采纳的羽翼行

两侧都按「一个原版行最多被一个产物槽位消费」统计；重复消费由 `gate.py` V-8 拦截。
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import fancn  # noqa: E402
from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list-unused', action='store_true')
    args = ap.parse_args()

    inputs = slots.load_inputs()
    out_side = collections.Counter()
    used = collections.defaultdict(set)
    per_script = []
    for script in sorted(inputs['baseline']):
        n = len(inputs['baseline'][script])
        if not slots.in_scope(script):
            out_side['out_of_scope'] += n
            continue
        got_fan = got_official = got_polished = 0
        for rec in slots.iter_slot_plan(inputs, script):
            if rec['src'] == slots.SRC_FAN:
                got_fan += 1
                if rec['row'] is not None:
                    used[script].add(rec['row'])
                elif rec.get('merged'):
                    used[script].update(rec['merged'])
            else:
                got_official += 1
                if rec.get('polished'):
                    got_polished += 1
        out_side['fan'] += got_fan
        out_side['official'] += got_official
        out_side['polished'] += got_polished
        out_side['in_scope'] += n
        per_script.append((script, n, got_fan, got_official, got_polished))

    corpus_total = corpus_used = 0
    unused = []
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        fan = fancn.load_map(script)
        corpus_total += len(fan)
        mine = used.get(script, set())
        corpus_used += len(mine & set(fan))
        for row in sorted(set(fan) - mine):
            unused.append((script, row, fan[row]))

    in_scope = out_side['in_scope']
    print('# 产物侧（分母 = 本工程范围 %d 槽位）' % in_scope)
    print('  取自羽翼      %6d  %6.2f%%' % (out_side['fan'], 100.0 * out_side['fan'] / in_scope))
    print('  沿用官中      %6d  %6.2f%%   （其中已润色 %d）'
          % (out_side['official'], 100.0 * out_side['official'] / in_scope,
             out_side['polished']))
    print('  小计          %6d' % in_scope)
    print('  后日谈不处理  %6d' % out_side['out_of_scope'])
    print('  产物槽位总数  %6d' % (in_scope + out_side['out_of_scope']))
    print()
    print('# 语料侧（分母 = fan_cn 主线段 %d 条）' % corpus_total)
    print('  已采纳        %6d  %6.2f%%' % (corpus_used, 100.0 * corpus_used / corpus_total))
    print('  未采纳        %6d  %6.2f%%' % (corpus_total - corpus_used,
                                            100.0 * (corpus_total - corpus_used) / corpus_total))
    if args.list_unused:
        dump = os.path.join(PATCH, 'tmp', 'unused_corpus.txt')
        with open(dump, 'w', encoding='utf-8') as fh:
            for script, row, text in unused:
                fh.write('%s\t%d\t%s\n' % (script, row, text))
        print('\n未采纳明细 → %s' % dump)
    else:
        by_script = collections.Counter()
        for script, _, _ in unused:
            by_script[script] += 1
        print('  未采纳最多的脚本：%s' % by_script.most_common(8))
    print()
    print('# 逐脚本（槽位 / 羽翼 / 官中 / 润色）')
    for script, n, fan, official, polished in per_script:
        flag = '' if official else ''
        print('  %-12s %-5d %-5d %-4d %-3d %s' % (script, n, fan, official, polished, flag))
    return 0


if __name__ == '__main__':
    sys.exit(main())
