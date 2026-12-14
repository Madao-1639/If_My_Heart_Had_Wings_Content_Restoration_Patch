"""把 subagent 的逐脚本裁定（`tmp/align_work/<script>.json`）合并入库。

产出三张裁定表（`resource/zh_align/`）：

  `ambiguous.json`  承载图 `ambiguous` 块的逐块裁定：块区间 + `pairs`（Steam 槽位 →
                    原版行 或 null）+ `merged`（一格合并多行）+ 形态说明；
  `tail.json`       脚本尾部（不在任何分块内）的槽位裁定；
  `polish.json`     「无原版对应行」槽位的润色文本，**按产物 final 槽位编号**。

合并规则：`pairs` 里 `null` ⇒ 该槽无原版对应行，沿用官中；给了 `polish` 的槽位
必须也是 `null`（有原版行就该取羽翼文本，不允许拿润色覆盖）。`merged` 的多行在
`tool/slots.py` 侧按行尾标记归一后拼接。

    python script/zh/merge_verdicts.py [--dry-run]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import paths  # noqa: E402

WORK = os.path.join(PATCH, 'tmp', 'align_work')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    ambiguous, tail, polish = {}, {}, {}
    # `polish.json` 是**累积表**：merge 只补缺，不改已有值，也不删人工条目
    # （人工发现、subagent 工单外的润色都直接写在这张表里）。
    try:
        with open(paths.ZH_POLISH, 'r', encoding='utf-8') as fh:
            polish = json.load(fh)
    except FileNotFoundError:
        polish = {}
    conflicts = []
    counts = {'blocks': 0, 'pairs': 0, 'null': 0, 'merged': 0, 'polish': 0}
    for fn in sorted(os.listdir(WORK)):
        if not fn.endswith('.json') or fn.endswith('.input.json'):
            continue
        script = fn[:-5]
        with open(os.path.join(WORK, fn), 'r', encoding='utf-8') as fh:
            got = json.load(fh)
        with open(os.path.join(WORK, '%s.input.json' % script), 'r', encoding='utf-8') as fh:
            spec = json.load(fh)
        final_of_steam = {int(k): v for k, v in (spec.get('final_of_steam') or {}).items()}
        blocks = []
        for block in got.get('blocks') or []:
            pairs = {str(int(k)): v for k, v in (block.get('pairs') or {}).items()}
            merged = {str(int(k)): v for k, v in (block.get('merged') or {}).items()}
            rec = {'orig': block['orig'], 'steam': block['steam'],
                   'pairs': pairs, 'note': block.get('note', '')}
            if merged:
                rec['merged'] = merged
            blocks.append(rec)
            counts['blocks'] += 1
            counts['pairs'] += len(pairs)
            counts['null'] += sum(1 for v in pairs.values() if v is None)
            counts['merged'] += len(merged)
            for key, text in (block.get('polish') or {}).items():
                final = final_of_steam.get(int(key))
                if final is None:
                    raise AssertionError('%s: polish 槽 %s 无产物 final' % (script, key))
                slot = str(final)
                if slot in polish.get(script, {}) and polish[script][slot] != text:
                    conflicts.append((script, slot))
                polish.setdefault(script, {}).setdefault(slot, text)
                counts['polish'] += 1
        if blocks:
            ambiguous[script] = blocks
        tail_got = got.get('tail') or {}
        if tail_got:
            pairs = {str(int(k)): v for k, v in (tail_got.get('pairs') or {}).items()}
            tail[script] = pairs
            counts['pairs'] += len(pairs)
            counts['null'] += sum(1 for v in pairs.values() if v is None)
            counts['merged'] += len(tail_got.get('merged') or {})
            for key, text in (tail_got.get('polish') or {}).items():
                final = final_of_steam.get(int(key))
                if final is None:
                    raise AssertionError('%s: tail polish 槽 %s 无产物 final' % (script, key))
                slot = str(final)
                if slot in polish.get(script, {}) and polish[script][slot] != text:
                    conflicts.append((script, slot))
                polish.setdefault(script, {}).setdefault(slot, text)
                counts['polish'] += 1

    if conflicts:
        print('[冲突] polish 表已有不同取值 %d 处：%s' % (len(conflicts), conflicts[:8]))
        return 1

    print('脚本 %d / 块 %d / 槽位 %d（null %d）/ merged %d / polish %d'
          % (len(set(ambiguous) | set(tail)), counts['blocks'], counts['pairs'],
             counts['null'], counts['merged'], counts['polish']))
    if args.dry_run:
        return 0
    os.makedirs(paths.ZH_ALIGN, exist_ok=True)
    for path, data in ((paths.ZH_AMBIGUOUS, ambiguous), (paths.ZH_TAIL, tail),
                       (paths.ZH_POLISH, polish)):
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write('\n')
        print('[写出] %s' % path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
