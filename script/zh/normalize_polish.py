"""把 `polish.json` 的换行形态对齐到该槽位官中原文（幂等）。

`.lng` 里的软换行是**字面两字符 `\\` + `n`**，不是 0x0A 换行（`doc/file-formats.md`）。
人工/subagent 写的润色偶尔会写成真实换行，渲染时会变成非法字符，故在此统一：

- 官中该槽含字面 `\\n` ⇒ 润色里的真实换行转回字面 `\\n`
- 官中该槽含真实换行 ⇒ 润色里的字面 `\\n` 转成真实换行

    python script/zh/normalize_polish.py [--dry-run]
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

LITERAL = '\\n'


def fix(text, like):
    want_literal = LITERAL in like
    want_real = '\n' in like
    if want_literal and not want_real:
        return text.replace('\r\n', '\n').replace('\n', LITERAL)
    if want_real and not want_literal:
        return text.replace(LITERAL, '\n')
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    inputs = slots.load_inputs()
    with open(paths.ZH_POLISH, 'r', encoding='utf-8') as fh:
        polish = json.load(fh)
    changed = 0
    for script, entries in polish.items():
        official = inputs['baseline'][script]
        for final, text in list(entries.items()):
            want = fix(text, official[int(final)])
            if want != text:
                entries[final] = want
                changed += 1
                print('%s final=%s 换行形态已归一' % (script, final))
    if args.dry_run:
        print('[dry-run] 需修 %d 条' % changed)
        return 0
    if changed:
        with open(paths.ZH_POLISH, 'w', encoding='utf-8') as fh:
            json.dump(polish, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write('\n')
    print('已修 %d 条' % changed)
    return 0


if __name__ == '__main__':
    sys.exit(main())
