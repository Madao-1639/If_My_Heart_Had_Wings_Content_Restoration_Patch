"""校验一份语义裁定产物（`tmp/align_work/<script>.json`）是否合规。

    python script/zh/validate_work.py <SCRIPT> [<SCRIPT> ...]

判据：JSON 可解析；块区间与工单一致；`pairs` 覆盖全部 live 槽位；块内行号单调；
`null` 只出现在确认无原版对应行的槽位；`polish` 只对 `pairs` 为 `null` 的槽位给值。
区间越界只算**警告**——承载图锚点错绑时真实对应行本就落在工单区间之外，语义结论优先。
任一硬判据不过即退出 1。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
WORK = os.path.join(PATCH, 'tmp', 'align_work')


def check(script):
    errs = []
    warns = []
    src = os.path.join(WORK, '%s.input.json' % script)
    out = os.path.join(WORK, '%s.json' % script)
    if not os.path.exists(out):
        return ['缺少产物 %s' % out]
    with open(src, 'r', encoding='utf-8') as fh:
        spec = json.load(fh)
    try:
        with open(out, 'r', encoding='utf-8') as fh:
            got = json.load(fh)
    except Exception as exc:                      # noqa: BLE001
        return ['JSON 解析失败：%s' % exc]
    if got.get('script') != script:
        errs.append('script 字段不是 %s' % script)
    blocks = got.get('blocks') or []
    want = spec['blocks']
    if len(blocks) != len(want):
        errs.append('块数 %d != 工单 %d' % (len(blocks), len(want)))
    got_by_key = {}
    for block in blocks:
        got_by_key[(tuple(block.get('orig') or ()), tuple(block.get('steam') or ()))] = block
    for spec_block in want:
        key = (tuple(spec_block['orig']), tuple(spec_block['steam']))
        block = got_by_key.get(key)
        if block is None:
            errs.append('缺块 orig=%s steam=%s' % (spec_block['orig'], spec_block['steam']))
            continue
        pairs = {int(k): v for k, v in (block.get('pairs') or {}).items()}
        polish = {int(k): v for k, v in (block.get('polish') or {}).items()}
        live = spec_block['live']
        missing = [s for s in live if s not in pairs]
        if missing:
            errs.append('块 %s 未覆盖 live 槽位 %s' % (spec_block['steam'], missing))
        extra = [s for s in pairs if s not in live]
        if extra:
            errs.append('块 %s 出现非 live 槽位 %s' % (spec_block['steam'], extra))
        o0, o1 = spec_block['orig']
        last = -1
        for slot in sorted(pairs):
            row = pairs[slot]
            if row is None:
                continue
            if not isinstance(row, int):
                errs.append('块 %s 槽 %s 行号不是整数' % (spec_block['steam'], slot))
                continue
            if not (o0 <= row <= o1):
                # 承载图锚点错绑时真实对应行会越出工单区间；语义结论优先，只警告
                warns.append('块 %s 槽 %s 行号 %d 越出 orig[%d..%d]（承载图锚点待核）'
                             % (spec_block['steam'], slot, row, o0, o1))
            if row <= last:
                errs.append('块 %s 槽 %s 行号 %d 非单调（前 %d）'
                            % (spec_block['steam'], slot, row, last))
            last = max(last, row)
        for slot in polish:
            if pairs.get(slot) is not None:
                errs.append('块 %s 槽 %s 有原版行却给了 polish' % (spec_block['steam'], slot))
    tail_spec = spec.get('tail') or []
    if tail_spec:
        tail = got.get('tail') or {}
        pairs = {int(k): v for k, v in (tail.get('pairs') or {}).items()}
        polish = {int(k): v for k, v in (tail.get('polish') or {}).items()}
        live = [item['steam'] for item in tail_spec]
        missing = [s for s in live if s not in pairs]
        if missing:
            errs.append('tail 未覆盖槽位 %s' % missing)
        for slot in polish:
            if pairs.get(slot) is not None:
                errs.append('tail 槽 %s 有原版行却给了 polish' % slot)
    elif got.get('tail'):
        errs.append('工单无 tail，产物却有 tail')
    return errs, warns


def main(argv):
    failed = 0
    for script in argv:
        errs, warns = check(script)
        if errs:
            failed += 1
            print('[FAIL] %s' % script)
            for err in errs:
                print('   - %s' % err)
        else:
            print('[OK]   %s%s' % (script, '' if not warns else '（%d 条警告）' % len(warns)))
        for warn in warns:
            print('   ! %s' % warn)
    print('通过 %d / %d' % (len(argv) - failed, len(argv)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
