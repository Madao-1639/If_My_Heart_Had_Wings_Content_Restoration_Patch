"""生成修复工单：拆格类（`重复行`）与复判类（其余硬错 + medium 通顺）。

    python script/zh/make_fix_work.py [--per-split 10] [--per-verify 50]

两类工单：

`tmp/fix_work/split_<n>.md`
    「同一拍被拆成两格」的重复。要求把**前一格的羽翼文本按同一语义切分**到两格，
    使两格各自完整、合起来等于原文，且不复述（不是重新翻译，也不要求与英文逐字对应）。
    产物 `tmp/fix_work/split_<n>.json`。

`tmp/fix_work/verify_<n>.md`
    复审给出的逐条建议（`current` → `suggest`）。要求独立判断「改成 suggest 是否真的更好、
    有没有改坏」，给出 approve / reject / revise。
    产物 `tmp/fix_work/verify_<n>.json`。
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
from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402

WORK = os.path.join(PATCH, 'tmp', 'fix_work')
# 硬错：全严重度都收；主观类（通顺/风格）只收 medium
SCOPE_TYPES = {'错字', '繁体', '用语', '错位', '漏行'}
SCOPE_EXTRA = [('通顺', 'medium'), ('风格', 'medium')]


def in_scope(finding):
    if finding.get('severity') == 'high':
        return True
    if finding.get('type') == '重复行':
        return True
    if finding.get('type') in SCOPE_TYPES:
        return True
    for name, sev in SCOPE_EXTRA:
        if finding.get('type') == name and finding.get('severity') == sev:
            return True
    return False


def load_en():
    sys.path.insert(0, PATCH)
    from tool import scriptext
    out = collections.defaultdict(dict)
    for name_bytes, data in arcbuild.read_raw(os.path.join(paths.STEAM, 'Rio.arc')):
        name = name_bytes.decode('utf-16le')
        if not name.lower().endswith('.ws2'):
            continue
        for row in scriptext.script_rows(name, data):
            if row['kind'] in ('dlg', 'ctrl'):
                out[name[:-4]][row['idx']] = row['jp']
    return out


def load_jp():
    jp = collections.defaultdict(dict)
    with open(paths.ZH_PAIRING, 'r', encoding='utf-8') as fh:
        for line in fh:
            rec = json.loads(line)
            if rec['kind'] in ('dlg', 'ctrl') and rec['idx'] is not None:
                jp[rec['script']][rec['idx']] = rec['jp']
    return jp


SPLIT_HEAD = """# 拆格工单 — 第 {n} 批

## 背景

这些槽位的前一格是**羽翼**对一条原版日文的完整翻译，本格是**官方中文**对同一条英文原句
被 Steam 拆开后那半截的照译。结果玩家会连着读两遍同一层意思（有的本格还是残句：
行首全角空格、行尾只剩一个收尾的 `」`）。

## 任务

**把前一格的羽翼文本按同一语义切分到两格**：

- 切点按英文拆句的位置走，但**以中文读得通为准**（不要求与英文逐字对应）；
- 两格合起来 = 前一格原来的完整语义，一个字都不能丢、也不能重复；
- 每一格单独读都要是完整、自然的句子（对话里的续句允许以全角空格 `　` 开头，
  只有句尾引号的那一格保持「收尾引号」形态）；
- 保留 `%K`/`%P` 控制符与 `\n`（软换行）的形态：前一格保留原 `%K`/`%P` 结尾，
  本格保留原 `%K`/`%P` 结尾；`\n` 个数尽量不变，切分导致多/少一个断行可以接受。

不要重新翻译：切分用的字词尽量照抄前一格。

## 输出

写到 `tmp/fix_work/split_{n}.json`：

```json
{{
  "items": [
    {{"script": "AGE_002", "pair": [224, 225],
      "before": "　人数相比之下有宽敞的作业空间，\\n　借给我们相当适合」%K%P",
      "prev_new": "「因为活动内容上有很多互通的地方、\\n　而且拥有相比于人数更加宽敞的作业场所、",
      "cur_new": "　让他们租借给我们正合适呢」%K%P",
      "note": "一句话说明切点"}}
  ]
}}
```

- `pair` = `[前一格 final, 本格 final]`；
- `prev_new` = 前一格改后的文本，`cur_new` = 本格改后的文本；
- `before` = 本格**改前**的文本，逐字照抄（用于机检定位）。

## 逐例

"""


def render_split(n, items, recs, en, jp):
    lines = [SPLIT_HEAD.format(n=n)]
    for it in items:
        script, cur, prev = it['script'], it['final'], it['final'] - 1
        lines.append('### %s  前一格 #%d ／ 本格 #%d' % (script, prev, cur))
        lines.append('')
        lines.append('```')
        ctx = []
        for f in range(max(0, prev - 2), cur + 3):
            rec = recs.get((script, f))
            if not rec or rec['final'] != f:
                continue
            mark = '  >>>' if f in (prev, cur) else '     '
            lines.append('%s #%-5d [%-8s] %s' % (mark, f, rec['src'], rec['text']))
            if f >= prev:
                ctx.append(rec)
        lines.append('```')
        pr = recs.get((script, prev))
        cr = recs.get((script, cur))
        if pr and pr['row'] is not None:
            lines.append('- 前一格对应日文：`%s`' % jp[script].get(pr['row'], '<无>'))
        if cr and cr['steam'] is not None:
            lines.append('- 本格英文原句：`%s`' % en[script].get(cr['steam'], '<无>'))
        lines.append('- 评审意见：%s' % ' '.join(it['why'].split())[:220])
        lines.append('')
    return '\n'.join(lines)


VERIFY_HEAD = """# 复判工单 — 第 {n} 批

## 背景

另一轮评审对交付文本提出了逐条修改建议（`current` → `suggest`）。你的任务是**独立复判**：
改了是否真的更好、有没有把对的地方改坏、有没有引入新错。

你不是原评审人，不要默认建议是对的。判据优先级：

1. **原建议是否解决了一个真实问题**（读不通、错字、语义反、用语不合简中、重复）？不是真问题 ⇒ `reject`。
2. **建议文本本身是否有新错**（更不顺、丢内容、改了人称、控制符形态被破坏）⇒ `reject` 或 `revise`。
3. 建议只属于**文风偏好**、改不改都行的 ⇒ `reject`（本轮不收文风偏好）。
4. 建议正确但措辞还能更好 ⇒ `revise`，给出你的版本。

**不算问题**（遇到就 reject）：已定译名（伊斯卡/帽子/宫田同学/住宿生/老师/姬城妈妈/姬城爸爸/女主播/气象学者/电器商店/看飞机的人/某人的声音/女人的声音/像学姐的女生/穿内衣的姐姐/戴眼镜的姐姐/高个子的姐姐/神秘的美女/惴惴不安的孩子/棒球部/女店员/电话那头的人/阿姨/机车社员/宿管/阵晨风云/阿柾/学姐学长/机库/部员/滑翔部；帽子也指那只鸭子，字面义除外）、
断行位置、语气词多寡、拟声词译法、标点全半角。

## 输出

写到 `tmp/fix_work/verify_{n}.json`：

```json
{{
  "items": [
    {{"script": "AGE_001", "final": 487, "verdict": "approve|reject|revise",
      "current": "原文逐字照抄", "new": "采纳的文本（approve 可留空；revise 必填）",
      "why": "一句话"}}
  ]
}}
```

`current` 必须与工单里的 `current` 逐字相同。`new` 必须保留原行的 `%K`/`%P` 序列与 `\\n` 个数。

## 逐条

"""


def render_verify(n, items, recs, jp):
    lines = [VERIFY_HEAD.format(n=n)]
    for it in items:
        script, final = it['script'], it['final']
        lines.append('### %s #%d  [%s / %s]' % (script, final, it['type'], it['severity']))
        lines.append('')
        lines.append('```')
        for f in (final - 1, final, final + 1):
            rec = recs.get((script, f))
            if not rec or rec['final'] != f:
                continue
            mark = '>>>' if f == final else '   '
            lines.append('%s #%-5d %s' % (mark, f, rec['text']))
        lines.append('```')
        rec = recs.get((script, final))
        if rec and rec['row'] is not None:
            lines.append('- 该槽日文：`%s`' % jp[script].get(rec['row'], '<无>'))
        lines.append('- 原评审：%s' % ' '.join(it['why'].split())[:260])
        lines.append('- 建议改为：`%s`' % it.get('suggest', ''))
        lines.append('')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-split', type=int, default=10)
    ap.add_argument('--per-verify', type=int, default=50)
    args = ap.parse_args()

    inputs = slots.load_inputs()
    rows = json.load(open(os.path.join(PATCH, 'tmp', 'review_all.json'), encoding='utf-8'))
    recs = {}
    for script in inputs['baseline']:
        if not slots.in_scope(script):
            continue
        for rec in slots.iter_slot_plan(inputs, script):
            recs[(script, rec['final'])] = rec
    jp = load_jp()
    en = load_en()

    sel = [r for r in rows if r.get('verified', True) and in_scope(r)]
    splits = [r for r in sel if r['type'] == '重复行']
    verifies = [r for r in sel if r['type'] != '重复行']
    # 同一槽位去重（评审可能对同一行报两类）
    seen = set()
    uniq = []
    for r in verifies:
        key = (r['script'], r['final'])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    verifies = uniq

    os.makedirs(WORK, exist_ok=True)
    n_split = 0
    for i in range(0, len(splits), args.per_split):
        n_split += 1
        batch = splits[i:i + args.per_split]
        path = os.path.join(WORK, 'split_%d.md' % n_split)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(render_split(n_split, batch, recs, en, jp))
        print('%-28s %d 例' % (os.path.basename(path), len(batch)))
    n_verify = 0
    for i in range(0, len(verifies), args.per_verify):
        n_verify += 1
        batch = verifies[i:i + args.per_verify]
        path = os.path.join(WORK, 'verify_%d.md' % n_verify)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(render_verify(n_verify, batch, recs, jp))
        print('%-28s %d 条' % (os.path.basename(path), len(batch)))
    print('拆格 %d 例 / 复判 %d 条（合计 %d）' % (len(splits), len(verifies), len(sel)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
