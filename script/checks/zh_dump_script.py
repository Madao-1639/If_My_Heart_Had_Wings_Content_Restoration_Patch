"""生成全量语义复审用的逐脚本阅读稿（`tmp/review/<script>.md`）。

    python script/checks/dump_script.py --script AGE_001 [--script ...]
    python script/checks/dump_script.py --all

口径：
- `FIN` 是**玩家实际看到的文本**（交付 `.lng` 的内容），按槽位顺序排列；
- `JP` 是该槽位对应的原版日文原句（`resource/corpus/pairing.jsonl`），
  没有原版对应行时标 `<Steam新写>`——这类是 Steam 改写/新增，没有日文可对照；
- 行首 `#` 后的数字是产物 `final` 槽位号，报问题时用它定位。
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import arcbuild  # noqa: E402
from tool import lng as lng_codec  # noqa: E402
from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402

OUT = os.path.join(PATCH, 'tmp', 'review')


def load_jp():
    jp = collections.defaultdict(dict)
    with open(paths.ZH_PAIRING, 'r', encoding='utf-8') as fh:
        for line in fh:
            rec = json.loads(line)
            if rec['kind'] in ('dlg', 'ctrl') and rec['idx'] is not None:
                jp[rec['script']][rec['idx']] = rec['jp']
    return jp


HEADER = """# 逐脚本阅读稿 — {script}

产物槽位 **{total}** 个；其中 {with_jp} 个有原版日文可对照，{without_jp} 个是 Steam 新写（无日文对照）。

读法：每槽两行，`FIN` 是玩家看到的最终中文，`JP` 是该槽对应的原版日文原句。
`#N` 是产物槽位号，报问题时必须带着它。

```
"""


def dump_script(script, inputs, jp):
    recs = list(slots.iter_slot_plan(inputs, script))
    total = len(recs)
    with_jp = sum(1 for r in recs if r['row'] is not None)
    lines = [HEADER.format(script=script, total=total, with_jp=with_jp,
                           without_jp=total - with_jp)]
    for rec in recs:
        lines.append('#%d' % rec['final'])
        lines.append('FIN %s' % rec['text'])
        if rec['row'] is None:
            lines.append('JP  <Steam新写>')
        else:
            lines.append('JP  %s' % jp[script].get(rec['row'], '<无>'))
    lines.append('```')
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--script', action='append', default=[])
    ap.add_argument('--all', action='store_true')
    args = ap.parse_args()

    inputs = slots.load_inputs()
    jp = load_jp()
    names = args.script or ([s for s in sorted(inputs['baseline'])
                             if slots.in_scope(s)] if args.all else [])
    if not names:
        print('用法：--script NAME 或 --all')
        return 1
    os.makedirs(OUT, exist_ok=True)
    for script in names:
        path = os.path.join(OUT, '%s.md' % script)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(dump_script(script, inputs, jp))
        print('%-12s %d 槽 -> %s' % (script, len(inputs['baseline'][script]), path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
