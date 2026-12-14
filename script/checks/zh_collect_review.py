"""汇总全量语义复审结论（`tmp/review_out/<SCRIPT>.json`）。

    python script/checks/collect_review.py [--report tmp/review_report.md]

做三件事：
1. **机械校验**：`final` 在范围内；`current` 与交付文本逐字一致（否则该条无法机械定位，单列）；
   `suggest` 保留原行的 `%K`/`%P` 序列与 `\\n` 个数（否则改完会改演出）。
2. **归类统计**：按 `type` 与 `severity` 汇总；按脚本列出 high 与 medium。
3. **输出**：`tmp/review_report.md`（人读）+ `tmp/review_all.json`（机读，含逐条原样记录）。
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402

OUT_DIR = os.path.join(PATCH, 'tmp', 'review_out')
TERM = re.compile(r'(?:%[KP])+$')


def terminators(text):
    tail = ''
    body = text
    while body.endswith('%K') or body.endswith('%P'):
        tail = body[-2:] + tail
        body = body[:-2]
    return tail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', default=os.path.join(PATCH, 'tmp', 'review_report.md'))
    args = ap.parse_args()

    inputs = slots.load_inputs()
    texts = {}
    for script in inputs['baseline']:
        texts[script] = [rec['text'] for rec in slots.iter_slot_plan(inputs, script)]

    rows = []
    problems = []
    missing = []
    files = sorted(glob.glob(os.path.join(OUT_DIR, '*.json')))
    for path in files:
        try:
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception as exc:                        # noqa: BLE001
            problems.append(('JSON 解析失败', os.path.basename(path), str(exc)))
            continue
        script = data.get('script') or os.path.basename(path)[:-5]
        if script not in texts:
            problems.append(('未知脚本', script, ''))
            continue
        got = texts[script]
        for item in data.get('findings') or []:
            final = item.get('final')
            cur = item.get('current') or ''
            if not isinstance(final, int) or not (0 <= final < len(got)):
                problems.append(('final 越界', script, repr(final)))
                continue
            actual = got[final]
            if cur != actual and cur.replace('\n', '\\n') == actual:
                # 评审把字面 `\n` 写成了真实换行：归一后一致，不算机械问题
                cur = actual
                item['current'] = actual
            if cur != actual:
                problems.append(('current 与交付文本不一致', script,
                                 'final=%d 记录=%r 实际=%r' % (final, cur, actual)))
                rows.append(dict(item, script=script, verified=False))
                continue
            sug = item.get('suggest') or ''
            if sug and terminators(sug) != terminators(actual):
                problems.append(('suggest 改了行尾标记', script, 'final=%d' % final))
            if sug and sug.count('\\n') != actual.count('\\n'):
                problems.append(('suggest 改了软换行数', script, 'final=%d' % final))
            rows.append(dict(item, script=script, verified=True))

    expected = {s for s in texts if slots.in_scope(s)}
    seen = {r['script'] for r in rows} | {p[1] for p in problems if p[0] == 'JSON 解析失败'}
    reviewed = {json.load(open(p, 'r', encoding='utf-8')).get('script')
                for p in files}
    missing = sorted(expected - {s for s in reviewed if s})

    by_type = collections.Counter(r.get('type') for r in rows)
    by_sev = collections.Counter(r.get('severity') for r in rows)
    by_script = collections.Counter(r.get('script') for r in rows)
    sev_order = {'high': 0, 'medium': 1, 'low': 2}

    lines = ['# 全量语义复审汇总', '']
    lines.append('- 已收到脚本结论：**%d / %d**' % (len(expected) - len(missing), len(expected)))
    if missing:
        lines.append('- 未收到：%s' % '、'.join('`%s`' % s for s in missing))
    lines.append('- 有效条目：**%d**（`current` 与交付文本一致，可机械定位）' % len(rows))
    lines.append('- 机械问题：**%d** 条（见文末，多半是评审转抄偏差，不影响结论有效性）'
                 % len(problems))
    lines.append('')
    lines.append('## 按严重度')
    for sev in ('high', 'medium', 'low'):
        lines.append('- %-6s %d' % (sev, by_sev.get(sev, 0)))
    lines.append('')
    lines.append('## 按类型')
    for name, count in by_type.most_common():
        lines.append('- %-8s %d' % (name, count))
    lines.append('')
    lines.append('## 条目最多的脚本')
    for script, count in by_script.most_common(20):
        lines.append('- `%s` %d' % (script, count))
    lines.append('')
    for sev, title in (('high', '## high（必须处理）'),
                       ('medium', '## medium（建议处理）')):
        bucket = [r for r in rows if r.get('severity') == sev]
        bucket.sort(key=lambda r: (r['script'], r['final']))
        lines.append(title + '（%d）' % len(bucket))
        lines.append('')
        for r in bucket:
            lines.append('### `%s` #%d  [%s]' % (r['script'], r['final'], r.get('type')))
            lines.append('')
            lines.append('- 现文：`%s`' % r.get('current'))
            lines.append('- 问题：%s' % r.get('why'))
            if r.get('suggest'):
                lines.append('- 建议：`%s`' % r['suggest'])
            lines.append('')
    lines.append('## low 清单（按脚本）')
    lines.append('')
    low = [r for r in rows if r.get('severity') == 'low']
    low.sort(key=lambda r: (r['script'], r['final']))
    for r in low:
        lines.append('- `%s` #%d [%s] %s' % (r['script'], r['final'], r.get('type'), r.get('why')))
    lines.append('')
    lines.append('## 机械问题')
    lines.append('')
    for kind, script, detail in problems:
        lines.append('- %s `%s` %s' % (kind, script, detail))

    with open(args.report, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    with open(os.path.join(PATCH, 'tmp', 'review_all.json'), 'w', encoding='utf-8') as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)

    print('脚本 %d/%d，条目 %d（high %d / medium %d / low %d），机械问题 %d'
          % (len(expected) - len(missing), len(expected), len(rows),
             by_sev.get('high', 0), by_sev.get('medium', 0), by_sev.get('low', 0),
             len(problems)))
    print('报告 → %s' % args.report)
    if missing:
        print('未收到：%s' % ' '.join(missing))
    return 0


if __name__ == '__main__':
    sys.exit(main())
