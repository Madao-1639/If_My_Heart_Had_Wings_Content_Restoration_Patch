"""生成语义裁定工单：每个脚本一份，交给并发 subagent 逐块读语义定对齐。

工单内容（`tmp/align_work/<script>.md`）：
  · ORIG 侧：原版行号 + 日文原文 + 羽翼中文（这些是「可采纳的文本」）；
  · STEAM 侧：Steam 槽位 + 英文原文 + 官方中文 + 产物 final 槽位 + 台账动作；
  · 待裁定块清单（`ambiguous` 块与脚本尾部未覆盖槽位）。

同时写出 `tmp/align_work/<script>.task.json`（机器可读），subagent 只需按工单格式
产出 `tmp/align_work/<script>.json`。裁定口径见 `doc/alignment.md`。
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PATCH)

from tool import arcbuild  # noqa: E402
from tool import fancn  # noqa: E402
from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402

WORK = os.path.join(PATCH, 'tmp', 'align_work')


def load_pairing():
    """(脚本, 原版行) → 日文原文。"""
    jp = collections.defaultdict(dict)
    with open(paths.ZH_PAIRING, 'r', encoding='utf-8') as fh:
        for line in fh:
            rec = json.loads(line)
            if rec['kind'] in ('dlg', 'ctrl') and rec['idx'] is not None:
                jp[rec['script']][rec['idx']] = rec['jp']
    return jp


def load_steam_rows():
    """脚本 → {槽位: 英文原文}（Steam 侧脚本的 `\\x14` 行）。"""
    sys.path.insert(0, PATCH)
    from tool import scriptext  # 复用还原补丁的行解析器
    rows = collections.defaultdict(dict)
    for name_bytes, data in arcbuild.read_raw(os.path.join(paths.STEAM, 'Rio.arc')):
        name = name_bytes.decode('utf-16le')
        if not name.lower().endswith('.ws2'):
            continue
        for row in scriptext.script_rows(name, data):
            if row['kind'] in ('dlg', 'ctrl'):
                rows[name[:-4]][row['idx']] = row['jp']
    return rows


def load_adjudication():
    cells = collections.defaultdict(dict)
    folder = os.path.join(PATCH, 'resource', 'adjudication')
    if not os.path.isdir(folder):
        return cells
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith('.jsonl'):
            continue
        with open(os.path.join(folder, fn), 'r', encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                for cell in rec.get('cells') or []:
                    if 'slot' in cell:
                        cells[rec['script']][cell['slot']] = cell
    return cells


def collect():
    inputs = slots.load_inputs()
    jp = load_pairing()
    steam = load_steam_rows()
    adj = load_adjudication()
    work = {}
    for script in sorted(inputs['baseline']):
        if not slots.in_scope(script):
            continue
        blocks = []
        pending_final = {}
        for rec in slots.iter_slot_plan(inputs, script):
            if rec['pending']:
                pending_final[rec['final']] = rec
        if not pending_final:
            continue
        carrier = (inputs['carrier'].get(script) or {}).get('blocks') or []
        seen = set()
        for block in carrier:
            if 'steam' not in block or 'orig' not in block:
                continue
            o0, o1 = block['orig']
            s0, s1 = block['steam']
            if block['kind'] != 'ambiguous' and (o1 - o0) == (s1 - s0):
                continue
            live = [s for s in range(s0, s1 + 1)
                    if any(r['final'] is not None and r['steam'] == s
                           for r in pending_final.values())]
            if not live:
                continue
            seen.update(live)
            blocks.append({'orig': [o0, o1], 'steam': [s0, s1],
                           'form': block.get('form'), 'live': live})
        tail = [s for s in pending_final.values()
                if s['steam'] is not None and s['steam'] not in seen]
        work[script] = {
            'script': script,
            'blocks': blocks,
            'tail': [{'final': r['final'], 'steam': r['steam']} for r in tail],
            'jp': {str(k): v for k, v in sorted(jp[script].items())},
            'fan': {str(k): v for k, v in sorted(fancn.load_map(script).items())},
            'steam_en': {str(k): v for k, v in sorted(steam[script].items())},
            'official': {str(r['final']): r['official']
                         for r in pending_final.values()},
            'final_of_steam': {str(r['steam']): r['final']
                               for r in pending_final.values() if r['steam'] is not None},
            'adjudication': {str(k): v for k, v in sorted(adj[script].items())},
        }
    return work


HEADER = '''# 语义对齐裁定工单 — {script}

你的任务：把下面的 **STEAM 侧槽位** 逐格对齐到 **ORIG 侧原版行**，输出一份 JSON。
判定依据只能是语义（英文/日文/中文各自读通），不要靠位置猜。

## 规则

1. 只处理工单里列出的槽位（`blocks[].live` 与 `tail[]`），其它槽位已在承载图里定案。
2. **块内单调**：STEAM 槽位递增时，原版行号必须递增（可以跳号，不可回退）。
3. 三选一：
   - 该 Steam 行与某条原版行是同一句话 → `原版行号`；
   - 该 Steam 行是 Steam 新写（原版没有这句话，或原版被删后新写的替代/过渡）→ `null`；
   - 该 Steam 行其实是两句原版行合并 → 填**首行**行号，并在 `merged` 里列出被合并的行。
4. 判据提示：
   - Steam 英文、原版日文是同一句的两种语言 ⇒ 语义一一对应（人名、动作、物件都对得上）；
   - 原版行比 Steam 多 = 原版被删的 H 行或细节行，那几行**不占** Steam 槽位；
   - Steam 行比原版多 = Steam 新写或把一句拆成两句，多出来的填 `null`（或按合并处理）；
   - 台账（`adjudication`）已定的动作是**脚本层**结论，不是文本对齐结论，只作参考。
5. 对 `null` 的槽位额外给 `polish`：**只修硬伤的官中**——错译、漏字、机翻腔、
   繁简混杂、`{{字:・}}` 注音残留、全角拼音乱码；并把译名统一到羽翼口径
   （见文末译名表）。没有硬伤就省略 `polish`，不要为了改而改。
6. 保留行尾 `%K`/`%P` 与行内 `\\n` 的原样形态（除 `polish` 外不要改动标点形态）。

## 输出

把结果写到 `{out_path}`，编码 UTF-8，格式：

```json
{{
  "script": "{script}",
  "blocks": [
    {{"orig": [o0, o1], "steam": [s0, s1],
      "pairs": {{"<steam槽位>": <原版行号或 null>, ...}},
      "merged": {{"<steam槽位>": [行号, ...]}},
      "polish": {{"<steam槽位>": "润色后的中文"}},
      "note": "一句话说明这个块的形态（改写/压缩/删段/新写…）"}}
  ],
  "tail": {{
    "pairs": {{"<steam槽位>": <原版行号或 null>, ...}},
    "merged": {{...}},
    "polish": {{...}},
    "note": "..."
  }}
}}
```

`pairs` 必须覆盖该块所有 `live` 槽位；`merged`/`polish` 可为空或省略。
'''

FOOTER = '''
## 译名表（羽翼口径，`polish` 与判断人名时用）

{terms}
'''


def terminology():
    table = fancn.load_name_table()
    rows = []
    for key, value in sorted(table.items()):
        rows.append('| `%s` | %s |' % (key, value))
    extra = '''
| 官方写法 | 统一为 | 说明 |
| --- | --- | --- |
| 滑翔机社 | 滑翔部 | 日文 ソアリング部 |
| 社长 | 会长 | 日文 部長 |
| 社员 | 部员 | 日文 部員 |
| 学生社团活动室 | 活动室 | 日文 部室 |
'''
    return '\n'.join(['| `%LC` 键 | 羽翼译名 |', '| --- | --- |'] + rows) + '\n' + extra


CTX = 4


def render(script, data):
    lines = [HEADER.format(script=script,
                           out_path='tmp/align_work/%s.json' % script)]
    lines.append('## 逐块对照（`<<<` 标记的是**待裁定**的块内行；无标记的是上下文，仅供读懂承接）')
    max_orig = max([int(k) for k in data['jp']] or [0])
    for block in data['blocks']:
        o0, o1 = block['orig']
        s0, s1 = block['steam']
        lines.append('')
        lines.append('### 块 orig[%d..%d]  steam[%d..%d]  form=%s'
                     % (o0, o1, s0, s1, block['form']))
        lines.append('')
        lines.append('ORIG（原版行）')
        lines.append('```')
        for row in range(max(0, o0 - CTX), min(max_orig, o1 + CTX) + 1):
            mark = '<<<' if o0 <= row <= o1 else '   '
            lines.append('%s o%-5d JP  %s' % (mark, row, data['jp'].get(str(row), '<无>')))
            lines.append('%s o%-5s FAN %s' % (mark, '', data['fan'].get(str(row), '<无>')))
        lines.append('```')
        lines.append('STEAM（槽位 → 产物 final）')
        lines.append('```')
        for steam in range(max(0, s0 - CTX), s1 + CTX + 1):
            final = data['final_of_steam'].get(str(steam))
            mark = '<<<' if steam in block['live'] else '   '
            if final is None:
                lines.append('%s s%-5d EN  %s' % (mark, steam, data['steam_en'].get(str(steam), '<无>')))
                continue
            lines.append('%s s%-5d -> final %-5d EN  %s'
                         % (mark, steam, final, data['steam_en'].get(str(steam), '<无>')))
            lines.append('%s s%-5s    %-13s OFF %s'
                         % (mark, '', '', data['official'].get(str(final), '<无>')))
        lines.append('```')
        lines.append('待裁定 live 槽位：%s' % block['live'])
    if data['tail']:
        lines.append('')
        lines.append('### 脚本尾部（不在承载图任何分块内）')
        lo = min(i['steam'] for i in data['tail'])
        lines.append('')
        lines.append('尾行的原版侧全貌（含上文）')
        lines.append('```')
        for row in sorted(int(k) for k in data['jp']):
            if row >= lo - 20:
                lines.append('    o%-5d JP  %s' % (row, data['jp'][str(row)]))
                lines.append('    o%-5s FAN %s' % ('', data['fan'].get(str(row), '<无>')))
        lines.append('```')
        lines.append('STEAM 尾行')
        lines.append('```')
        for item in data['tail']:
            steam, final = item['steam'], item['final']
            lines.append('<<< s%-5d -> final %-5d EN  %s'
                         % (steam, final, data['steam_en'].get(str(steam), '<无>')))
            lines.append('    s%-5s    %-13s OFF %s'
                         % ('', '', data['official'].get(str(final), '<无>')))
        lines.append('```')
        lines.append('待裁定 live 槽位：%s' % [i['steam'] for i in data['tail']])
    lines.append('')
    lines.append('## 台账参考（脚本层结论，不是文本对齐结论）')
    lines.append('```')
    for block in data['blocks']:
        for steam in block['live']:
            cell = data['adjudication'].get(str(steam))
            if cell:
                lines.append('s%-5d %s' % (steam, json.dumps(cell, ensure_ascii=False)))
    for item in data['tail']:
        cell = data['adjudication'].get(str(item['steam']))
        if cell:
            lines.append('s%-5d %s' % (item['steam'], json.dumps(cell, ensure_ascii=False)))
    lines.append('```')
    lines.append(FOOTER.format(terms=terminology()))
    return '\n'.join(lines)


def main():
    os.makedirs(WORK, exist_ok=True)
    work = collect()
    total = 0
    for script, data in sorted(work.items()):
        with open(os.path.join(WORK, '%s.md' % script), 'w', encoding='utf-8') as fh:
            fh.write(render(script, data))
        with open(os.path.join(WORK, '%s.input.json' % script), 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        n = sum(len(b['live']) for b in data['blocks']) + len(data['tail'])
        total += n
        print('%-12s blocks=%-3d tail=%-3d live=%d' % (script, len(data['blocks']), len(data['tail']), n))
    print('脚本 %d 份，待裁定槽位 %d' % (len(work), total))


if __name__ == '__main__':
    main()
