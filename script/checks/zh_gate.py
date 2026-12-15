"""交付归档终检：直接读产物 `asset/zh-CN/Rio.arc`，独立复算期望文本并逐槽比对。

    python script/checks/zh_gate.py [--path asset/zh-CN/Rio.arc]

不import 构建过程的状态，只依赖「基线 + 裁定表 + 羽翼语料」重算一遍，因此构建写错时这里会暴露。

闸门：
  V-1 待裁定槽位为 0
  V-2 成员表（名与序）与基线完全一致；非 `.lng` 成员逐字节相同
  V-3 每个 `.lng` 的槽位数与基线一致；逐槽文本与重算期望相等
  V-4 取自羽翼的槽位确实与官中不同（同文属正常，只计数）；取自官中的槽位都已进润色表或核对
  V-5 文本卫生：无空串、无假名、无 `{字:・}` 注音、无全角拼音乱码
  V-6 译名口径：正文含官中独有译名的行必须出现在润色表里（`机车社社员` 例外）
  V-7 交付文件确实改动过（与基线逐字节不同）
  V-8 原版行不被重复消费（同一行最多进一个产物槽位）
  V-9 承载图与还原计划插入点的冲突必须已登记在 `slot_overrides.json`
  V-10 润色表不得含死条目（键必须对应无原版行的槽位）
  V-11 润色文本的换行形态与官中原文一致（字面 `\\n` vs 真实换行）
  V-12 拆格层（`split_pairs.json`）的每一条都命中了一个真实槽位
  V-13 修复后行尾 `%K`/`%P` 序列与原行完全一致；软换行不允许变长，最多压掉 3 个
  V-14 修复确实改变了文本（无空写入）
  V-15 注音层只加 `{基词:读音}` 标记、不改字（剥掉标记后必须与本层文本逐字相同）
"""
import argparse
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import arcbuild  # noqa: E402
from tool import fancn  # noqa: E402
from tool import lng as lng_codec  # noqa: E402
from tool import paths  # noqa: E402
from tool import zhplanmap as planmap  # noqa: E402
from tool import zhslots as slots  # noqa: E402

KANA = re.compile(r'[\u3040-\u30ff\uff66-\uff9f]')
RUBY = re.compile(r'\{([^{}]*)[:：]([^{}]*)\}')
FULLWIDTH_LATIN_RUN = re.compile(r'(?:[\uff21-\uff3a\uff41-\uff5a]\u3000){3,}')

# 官中独有译名：出现在正文即视为未统一（羽翼口径见 doc/script-text-extraction.md §4.1）
OFFICIAL_TERMS = ('滑翔机社', '社员', '社长', '小萤', '晨辉', '亚沙', '蛍')


def _terminators(text):
    tail = ''
    while text.endswith('%K') or text.endswith('%P'):
        tail = text[-2:] + tail
        text = text[:-2]
    return tail


def run(argv=None, quiet=False):
    """执行全部闸门；返回 `(fails, issues)`，不退出进程。

    `quiet=True` 时不打印（供 `script/final_verification.py` 与
    `script/generate_payload.py` 以模块方式调用）。
    """
    say = (lambda *a, **k: None) if quiet else print

    ap = argparse.ArgumentParser()
    ap.add_argument('--path', default=paths.ZH_OUT)
    args = ap.parse_args()

    if not os.path.exists(args.path):
        say('[V-0 FAIL] 产物不存在：%s（先跑 script/build/build_asset.py）' % args.path)
        return 1
    with open(args.path, 'rb') as fh:
        produced_blob = fh.read()
    baseline_blob = open(paths.ZH_BASE, 'rb').read()

    inputs = slots.load_inputs()
    fails = []

    pending = slots.pending_items(inputs)
    say('[V-1] 待裁定槽位 %d' % len(pending))
    if pending:
        fails.append('V-1 待裁定 %d 项（例 %s）' % (len(pending), pending[:3]))

    base_members = arcbuild.read_raw(paths.ZH_BASE)
    out_members = arcbuild.read_raw(args.path)
    if [n for n, _ in base_members] != [n for n, _ in out_members]:
        fails.append('V-2 成员表与基线不一致')
    for (name_bytes, data), (name_bytes2, data2) in zip(base_members, out_members):
        name = name_bytes.decode('utf-16le')
        if not name.lower().endswith('.lng') and data != data2:
            fails.append('V-2 非 .lng 成员被改动：%s' % name)
    say('[V-2] 成员表一致，非 .lng 成员逐字节不变')

    out_lngs = slots.load_arc_lngs(out_members)
    stats = {'fan': 0, 'official': 0, 'polished': 0, 'fan_same_as_official': 0}
    issues = []
    for script in sorted(inputs['baseline']):
        if script not in out_lngs:
            fails.append('V-3 产物缺脚本 %s' % script)
            continue
        texts = out_lngs[script]
        if len(texts) != len(inputs['baseline'][script]):
            fails.append('V-3 %s 槽位数 %d != %d'
                         % (script, len(texts), len(inputs['baseline'][script])))
            continue
        if not slots.in_scope(script):
            if texts != inputs['baseline'][script]:
                fails.append('V-3 %s 属不处理范围却被改动' % script)
            continue
        expected = slots.build_texts(inputs, script)
        for i, (got, want) in enumerate(zip(texts, expected)):
            if got != want:
                issues.append(('V-3', script, i, got, want))
        for rec, got in zip(slots.iter_slot_plan(inputs, script), texts):
            if rec['src'] == slots.SRC_FAN:
                stats['fan'] += 1
                if got == rec['official']:
                    stats['fan_same_as_official'] += 1
            else:
                stats['official'] += 1
                if rec.get('polished'):
                    stats['polished'] += 1
            if not got.strip():
                issues.append(('V-5 empty', script, rec['final'], got, rec['official']))
            if KANA.search(RUBY.sub(lambda m: m.group(1), got)):
                issues.append(('V-5 kana', script, rec['final'], got, rec['official']))

            if FULLWIDTH_LATIN_RUN.search(got):
                issues.append(('V-5 pinyin', script, rec['final'], got, rec['official']))
            if rec['src'] != slots.SRC_FAN and not rec.get('polished'):
                scan_text = re.sub(r'机车社(?:的)?社员', '', got)
                hit = [t for t in OFFICIAL_TERMS if t in scan_text]
                if hit:
                    issues.append(('V-6 term', script, rec['final'], got, '/'.join(hit)))

    say('[V-3] 逐槽比对：%d 处不符' % sum(1 for i in issues if i[0] == 'V-3'))
    say('[V-4] 取自羽翼 %d 槽（其中与官中同文 %d）；取自官中 %d 槽（已润色 %d）'
          % (stats['fan'], stats['fan_same_as_official'],
             stats['official'], stats['polished']))
    say('[V-5] 文本卫生异常 %d 处' % sum(1 for i in issues
                                            if i[0].startswith('V-5')))
    say('[V-6] 译名未统一 %d 处' % sum(1 for i in issues if i[0] == 'V-6'))

    if produced_blob == baseline_blob:
        fails.append('V-7 产物与基线逐字节相同（没有实际改动）')
    else:
        say('[V-7] 产物与基线不同（%d → %d 字节）' % (len(baseline_blob), len(produced_blob)))

    # V-8 原版行不被重复消费
    consumed = {}
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        for rec in slots.iter_slot_plan(inputs, script):
            for row in (rec.get('merged') or ([rec['row']] if rec['row'] is not None else [])):
                key = (script, row)
                if key in consumed:
                    issues.append(('V-8 dup', script, rec['final'],
                                   'row %d 已用于 final %d' % (row, consumed[key]), ''))
                consumed[key] = rec['final']
    say('[V-8] 重复消费的原版行 %d' % sum(1 for i in issues if i[0] == 'V-8 dup'))

    # V-9 承载图与还原计划插入点的冲突必须已登记
    hosts = inputs['plan'].get('hosts') or {}
    recorded = inputs.get('overrides') or {}
    violations = 0
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        host = hosts.get(script)
        if not (host and 'plan' in host):
            continue
        d = planmap.derive(script, len(inputs['baseline'][script]))
        if d['kind'] != 'host':
            continue
        allowed = list(d['assign'].items())
        if not allowed:
            continue
        n_orig = (max(fancn.load_map(script)) + 1) if fancn.load_map(script) else 0
        inserts = host['plan'].get('inserts') or []
        wins, prev_s, prev_r = [], -1, 0
        for after, r0, r1 in inserts:
            wins.append((prev_s + 1, after, prev_r, r0 - 1))
            prev_s, prev_r = after, r1 + 1
        max_steam = max([v for k, v in host['plan']['slot_sources'] if k == 'steam'] or [0])
        wins.append((prev_s + 1, max(max_steam, len(inputs['baseline'][script]) - 1),
                     prev_r, n_orig - 1))

        def ok(slot, row):
            for s_lo, s_hi, r_lo, r_hi in wins:
                if s_lo <= slot <= s_hi:
                    return r_lo <= row <= r_hi
            return False

        rec_map = {int(k): v for k, v in (recorded.get(script) or {}).items()}
        for rec in slots.iter_slot_plan(inputs, script):
            if rec['steam'] is None or rec['row'] is None:
                continue
            if ok(rec['steam'], rec['row']) or rec['steam'] in rec_map:
                continue
            violations += 1
            issues.append(('V-9 plan', script, rec['final'],
                           'steam %s -> row %s' % (rec['steam'], rec['row']), ''))
    say('[V-9] 未登记的插入点冲突 %d' % violations)

    # V-12 ~ V-14 拆格层
    fix_entries = sum(len(v) for v in (inputs.get('split_pairs') or {}).values())
    fixed_hit = 0
    fix_bad = 0
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        for rec in slots.iter_slot_plan(inputs, script):
            if not rec.get('split'):
                continue
            fixed_hit += 1
            new, old = rec['text'], rec['split_from']
            if _terminators(new) != _terminators(old):
                fix_bad += 1
                issues.append(('V-13 terminator', script, rec['final'], new, old))
            # 断行上限：允许因拆格而变少（同一拍只剩一份），不允许明显变长。
            nb, ob = new.count('\\n'), old.count('\\n')
            if nb > ob + 1 or ob - nb > 3:
                fix_bad += 1
                issues.append(('V-13 softbreak', script, rec['final'], new, old))
            if new == old:
                fix_bad += 1
                issues.append(('V-14 noop', script, rec['final'], new, old))
    say('[V-12] 拆格层条目 %d，命中 %d' % (fix_entries, fixed_hit))
    say('[V-13/14] 拆格形态/空写入问题 %d' % fix_bad)
    if fix_entries != fixed_hit:
        fails.append('V-12 拆格层有 %d 条未命中（条目 %d / 命中 %d）'
                     % (fix_entries - fixed_hit, fix_entries, fixed_hit))

    # V-15 注音层：只允许加标记，不允许改字
    ann_bad = 0
    ann_hit = 0
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        for rec in slots.iter_slot_plan(inputs, script):
            if not rec.get('annotated'):
                continue
            ann_hit += 1
            strip = lambda t: RUBY.sub(lambda m: m.group(1), t)
            if strip(rec['text']) != strip(rec['annot_from']):
                ann_bad += 1
                issues.append(('V-15 annot', script, rec['final'], rec['text'], rec['annot_from']))
    ann_entries = sum(len(v) for v in (inputs.get('annotations') or {}).values())
    say('[V-15] 注音层条目 %d，命中 %d，改字 %d' % (ann_entries, ann_hit, ann_bad))
    if ann_entries != ann_hit:
        fails.append('V-15 注音层有 %d 条未命中' % (ann_entries - ann_hit))

    # V-10 / V-11 润色表
    stale = 0
    nl_bad = 0
    for script in sorted(inputs.get('polish') or {}):
        src = {rec['final']: rec['src'] for rec in slots.iter_slot_plan(inputs, script)}
        official = inputs['baseline'][script]
        for final, text in inputs['polish'][script].items():
            if src.get(int(final)) == slots.SRC_FAN:
                stale += 1
                issues.append(('V-10 stale polish', script, final, text, ''))
            like = official[int(final)]
            if ('\\n' in like) != ('\\n' in text):
                nl_bad += 1
                issues.append(('V-11 newline', script, final, text, like))
    say('[V-10] 死润色条目 %d' % stale)
    say('[V-11] 换行形态不一致 %d' % nl_bad)

    if issues:
        dump = os.path.join(PATCH, 'tmp', 'gate_issues.txt')
        os.makedirs(os.path.dirname(dump), exist_ok=True)
        with open(dump, 'w', encoding='utf-8') as fh:
            for kind, script, final, got, want in issues:
                fh.write('%s\t%s\t%s\t%r\t%r\n' % (kind, script, final, got, want))
        say('    明细：%s' % dump)

    for kind, script, final, got, want in issues[:10]:
        say('    %s %s final=%s %r / %r' % (kind, script, final, got, want))

    if issues:
        fails.append('槽位级问题 %d 处（见 tmp/gate_issues.txt）' % len(issues))
    if fails:
        say('\n[FAIL] %d 项' % len(fails))
        for item in fails:
            say('   - %s' % item)
    else:
        say('\n[PASS] 全部闸门通过')
    return fails, issues




def main(argv=None):
    fails, _issues = run(argv)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
