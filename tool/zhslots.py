"""槽位计划：把「还原后产物槽位」映射到「原版行」，从而取羽翼中文。

产物 = 还原补丁 `asset/zh-CN/Rio.arc` 的 `.lng`（官方中文基线，已含还原内容）。
本模块不改写它，只回答一个问题：**某个产物槽位该取哪一行羽翼文本**。

判定链（自上而下，先命中先赢）：

1. `restore_plan` 的 `slot_sources` 直接给出该槽来源：
   `['orig', 原版行]`  → 羽翼已落地（还原补丁自己就取羽翼），原样复用；
   `['steam', 槽位]`   → 该槽是 Steam 侧保留行，需按承载图反查原版行。
2. `carrier_map` 的分块：
   `match`/`anchor` 且两侧行数相等 → 块内线性 1:1，直接得原版行；
   `ambiguous` 或行数不等 → 查 `resource/zh_align/ambiguous.json` 的逐块裁定；
   `steam_only` → Steam 新写，无原版行（取官中 + 润色）。
3. 不在任何分块内（脚本尾部菜单/尾行）→ 查 `resource/zh_align/tail.json`。

裁定表里 `null` 表示「确认无原版对应行」⇒ 沿用官中文本（再由 `polish.json` 润色）；
裁定表**缺项**表示「尚未裁定」⇒ `pending`，构建与闸都拒绝。

`text_overrides`（匹配行文本覆盖）优先级最高：该槽位脚本指令不动但文本取原版行羽翼，
还原补丁已按此落地，本模块同样直接取羽翼。
"""
import json
import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from tool import fancn
from tool import lng as lng_codec
from tool import paths

# 已落地的羽翼来源（无需再动）
SRC_FAN = 'fan'
# 需要按承载图反查原版行
SRC_STEAM = 'steam'
# 无可采纳文本，沿用官中
SRC_OFFICIAL = 'official'


def load_arc_lngs(members):
    """[(name_bytes, data)] → {脚本名: [文本]}（只取 `.lng` 成员）。"""
    out = {}
    for name_bytes, data in members:
        name = name_bytes.decode('utf-16le')
        if not name.lower().endswith('.lng'):
            continue
        out[name[:-4]] = lng_codec.parse_lng_tolerant(data, lng_codec.KEY_STEAM_ZHCN)
    return out


def _read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def _strip_tail_markers(text):
    while text.endswith('%K') or text.endswith('%P'):
        text = text[:-2]
    return text


def _apply_polish(polish_map, final, official, rec):
    """无原版行的槽位：有润色就取润色，否则沿用官中。"""
    text = polish_map.get(str(final))
    if text is None:
        return official
    rec['polished'] = True
    return text


def join_merged(fan, rows):
    """一格 Steam 行合并了多条原版行 ⇒ 按行尾标记归一后拼接羽翼文本。"""
    parts = []
    for i, row in enumerate(rows):
        text = fan.get(row)
        if text is None:
            continue
        parts.append(_strip_tail_markers(text) if i < len(rows) - 1 else text)
    return ''.join(parts) if parts else None


def load_inputs(base_path=None):
    from tool import arcbuild

    baseline = load_arc_lngs(arcbuild.read_raw(base_path or paths.ZH_BASE))
    official = load_arc_lngs(arcbuild.read_raw(paths.ZH_OFFICIAL))
    plan = _read_json(paths.ZH_PLAN, {})
    carrier = _read_json(paths.ZH_CARRIER, {})
    ambiguous = _read_json(paths.ZH_AMBIGUOUS, {})
    tail = _read_json(paths.ZH_TAIL, {})
    polish = _read_json(paths.ZH_POLISH, {})
    overrides = _read_json(paths.ZH_OVERRIDES, {})
    split_pairs = _read_json(paths.ZH_SPLIT, {})
    annotations = _read_json(paths.ZH_ANNOTATIONS, {})
    return {'baseline': baseline, 'official': official, 'plan': plan,
            'carrier': carrier, 'ambiguous': ambiguous, 'tail': tail,
            'polish': polish, 'overrides': overrides, 'split_pairs': split_pairs, 'annotations': annotations}


def in_scope(script):
    return not script.startswith(paths.ZH_OUT_OF_SCOPE)


def classify_blocks(blocks):
    """`carrier_map` 分块 → {steam槽位: ('row', 原版行) / ('amb', 块) / ('none',)}"""
    out = {}
    for block in blocks:
        if 'steam' not in block:
            continue
        s0, s1 = block['steam']
        if 'orig' not in block:
            for slot in range(s0, s1 + 1):
                out[slot] = ('none', None)
            continue
        o0, o1 = block['orig']
        n_orig = o1 - o0 + 1
        n_steam = s1 - s0 + 1
        if block['kind'] != 'ambiguous' and n_orig == n_steam:
            for i in range(n_steam):
                out[s0 + i] = ('row', o0 + i)
        else:
            for slot in range(s0, s1 + 1):
                out[slot] = ('amb', (o0, o1, s0, s1))
    return out


def find_block_verdict(ambiguous, script, key):
    """按 (orig 区间, steam 区间) 定位逐块裁定。

    返回 `(pairs, merged)` 或 None；`pairs` 为 {steam槽位: 原版行|None}，
    `merged` 为 {steam槽位: [原版行, ...]}。
    """
    entries = ambiguous.get(script) or []
    s0, s1 = key[2], key[3]
    for entry in entries:
        if tuple(entry['orig']) != (key[0], key[1]):
            continue
        if tuple(entry['steam']) != (s0, s1):
            continue
        pairs = {int(k): v for k, v in entry['pairs'].items()}
        merged = {int(k): v for k, v in (entry.get('merged') or {}).items()}
        return pairs, merged
    return None


def iter_slot_plan(inputs, script):
    """逐产物槽位产出 dict（已应用拆格层）。

    `split_pairs` 是最高优先级的一层：`resource/zh_align/split_pairs.json` 的条目按产物 final
    覆盖最终文本。被覆盖的记录额外带 `split=True` 与 `split_from`（覆盖前的文本），供闸门
    核对「控制符序列与软换行个数未被改动」。
    """
    split_map = (inputs.get('split_pairs') or {}).get(script) or {}
    ann_map = (inputs.get('annotations') or {}).get(script) or {}
    for rec in _iter_slot_plan_base(inputs, script):
        new_text = split_map.get(str(rec['final']))
        if new_text is not None and new_text != rec['text']:
            rec['split'] = True
            rec['split_from'] = rec['text']
            rec['text'] = new_text
        ann = ann_map.get(str(rec['final']))
        if ann is not None and ann != rec['text']:
            rec['annotated'] = True
            rec['annot_from'] = rec['text']
            rec['text'] = ann
        yield rec


def _iter_slot_plan_base(inputs, script):
    """逐产物槽位产出 dict，供构建与检查共用。

    字段：
      final       产物 `.lng` 下标（引擎按 idx 取值，等价于脚本 `\\x14` 的 idx）
      steam       Steam 侧槽位号（`orig` 来源为 None）
      row         原版行号（无对应行为 None）
      src         `fan` / `steam` / `official`
      official    官中文本（基线槽位原文，便于对照与润色）
      text        最终文本
      pending     尚未裁定的标记
    """
    baseline = inputs['baseline']
    plan = inputs['plan']
    carrier = inputs['carrier']
    ambiguous = inputs['ambiguous']
    tail = inputs['tail']
    polish = inputs['polish']
    overrides = inputs.get('overrides') or {}
    if script not in baseline:
        raise KeyError('基线缺脚本 %s' % script)
    texts = baseline[script]
    fan = fancn.load_map(script)

    hosts = plan.get('hosts') or {}
    a1 = plan.get('A1') or {}
    host = hosts.get(script)
    if script in a1:
        sources = [('orig', i) for i in range(len(texts))]
    elif host and 'plan' in host:
        sources = [(k, v) for k, v in host['plan']['slot_sources']]
    else:
        sources = [('steam', i) for i in range(len(texts))]
    if len(sources) != len(texts):
        raise AssertionError('%s: slot_sources %d != lng %d'
                            % (script, len(sources), len(texts)))
    text_overrides = {}
    if host and 'plan' in host:
        text_overrides = {int(k): v for k, v in (host['plan'].get('text_overrides') or {}).items()}
    blocks = classify_blocks((carrier.get(script) or {}).get('blocks') or [])
    tail_map = tail.get(script) or {}
    polish_map = polish.get(script) or {}
    override_map = {int(k): v for k, v in ((overrides.get(script) or {}).items())}

    for final, (kind, key) in enumerate(sources):
        official = texts[final]
        rec = {'final': final, 'steam': None if kind == 'orig' else key,
               'row': None, 'src': SRC_OFFICIAL, 'official': official,
               'text': None, 'pending': False}
        if kind == 'orig':
            rec['row'] = key
            rec['src'] = SRC_FAN
            rec['text'] = fan.get(key)
            if rec['text'] is None:
                rec['text'] = official
                rec['pending'] = True
                rec['reason'] = '原版行无羽翼文本'
            yield rec
            continue

        if key in override_map:
            row = override_map[key]
            rec['row'] = row
            if row is None:
                rec['text'] = _apply_polish(polish_map, final, official, rec)
            else:
                rec['src'] = SRC_FAN
                rec['text'] = fan.get(row)
            yield rec
            continue

        if key in text_overrides:
            row = text_overrides[key]
            rec['row'] = row
            rec['src'] = SRC_FAN
            rec['text'] = fan.get(row, official)
            yield rec
            continue

        verdict = blocks.get(key)
        if verdict is None:
            if str(key) in tail_map:
                row = tail_map[str(key)]
                rec['row'] = row
                if row is None:
                    rec['text'] = _apply_polish(polish_map, final, official, rec)
                else:
                    rec['src'] = SRC_FAN
                    rec['text'] = fan.get(row)
                yield rec
                continue
            rec['pending'] = True
            rec['reason'] = '槽位不在承载图任何分块内，且 tail.json 未裁定'
            rec['text'] = official
            yield rec
            continue

        flavour, extra = verdict
        if flavour == 'row':
            rec['row'] = extra
            rec['src'] = SRC_FAN
            rec['text'] = fan.get(extra)
            if rec['text'] is None:
                rec['text'] = official
                rec['pending'] = True
                rec['reason'] = '原版行无羽翼文本'
            yield rec
            continue
        if flavour == 'none':
            rec['text'] = _apply_polish(polish_map, final, official, rec)
            yield rec
            continue

        found = find_block_verdict(ambiguous, script, extra)
        if found is None:
            rec['pending'] = True
            rec['reason'] = 'ambiguous 块未裁定 %s' % (extra,)
            rec['text'] = official
            yield rec
            continue
        pairs, merged = found
        if key in merged:
            rows = merged[key]
            rec['row'] = rows[0]
            rec['src'] = SRC_FAN
            rec['merged'] = rows
            rec['text'] = join_merged(fan, rows) or official
            yield rec
            continue
        if key not in pairs:
            rec['pending'] = True
            rec['reason'] = 'ambiguous 块裁定缺该槽位 %s' % (extra,)
            rec['text'] = official
            yield rec
            continue
        row = pairs[key]
        rec['row'] = row
        if row is None:
            rec['text'] = _apply_polish(polish_map, final, official, rec)
        else:
            rec['src'] = SRC_FAN
            rec['text'] = fan.get(row)
            if rec['text'] is None:
                rec['text'] = official
                rec['pending'] = True
                rec['reason'] = '裁定行无羽翼文本'
        yield rec


def build_texts(inputs, script):
    return [rec['text'] for rec in iter_slot_plan(inputs, script)]


def pending_items(inputs):
    out = []
    for script in sorted(inputs['baseline']):
        if not in_scope(script):
            continue
        for rec in iter_slot_plan(inputs, script):
            if rec['pending']:
                out.append((script, rec['final'], rec.get('reason')))
    return out
