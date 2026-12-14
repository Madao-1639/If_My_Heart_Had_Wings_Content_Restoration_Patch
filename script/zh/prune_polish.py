"""删除 `polish.json` 里已不再生效的条目（对应槽位已改取羽翼文本）。

润色只对「无原版对应行」的槽位生效；一旦该槽位被 `slot_overrides.json` 或裁定表
改成有原版行，润色条目就成了死条目。留着会在下次改动时误导，故一律清掉。

    python script/zh/prune_polish.py [--dry-run]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    inputs = slots.load_inputs()
    with open(paths.ZH_POLISH, 'r', encoding='utf-8') as fh:
        polish = json.load(fh)
    stale = []
    for script in sorted(polish):
        src = {rec['final']: (slots.SRC_FAN if rec.get('split') else rec['src'])
               for rec in slots.iter_slot_plan(inputs, script)}
        keep = {}
        for final, text in polish[script].items():
            if src.get(int(final)) == slots.SRC_FAN:
                stale.append((script, final))
            else:
                keep[final] = text
        polish[script] = keep
    print('死条目 %d：%s' % (len(stale), stale))
    if args.dry_run or not stale:
        return 0
    with open(paths.ZH_POLISH, 'w', encoding='utf-8') as fh:
        json.dump(polish, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write('\n')
    print('[写出] %s' % paths.ZH_POLISH)
    return 0


if __name__ == '__main__':
    sys.exit(main())
