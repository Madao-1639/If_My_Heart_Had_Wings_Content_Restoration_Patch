"""按还原计划的**插入点**推导「Steam 槽位 → 原版行」，比承载图锚点更可靠。

原理：还原计划的 `inserts = [(after_slot, r0, r1)]` 是逐段语义裁定过的——它明确说
「原版行 r0..r1 插在 Steam 槽位 `after_slot` 之后」。据此，两个插入点之间的
Steam 保留槽位与未被插入的原版行**只能用同一段**：

    区间 i：[prev_after+1 .. after_slot] 的保留槽位  ×  [prev_r1+1 .. r0-1] 的原版行

两侧条数相等 ⇒ 段内保序 1:1；不相等 ⇒ 该区间**无法机械定案**，必须读语义。

这样得到的口径与承载图互补：承载图靠语音/CG/跳转 token 锚点，插错锚时整段连带偏移；
本模块靠计划里已裁定的 H 场景边界，且**主动把条数不等的区间标出来**（承载图只标
`ambiguous` 块，漏掉「锚点整体错位但块自身等长」的情形，见 `AMA_004`）。
"""
import json
import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from tool import fancn
from tool import paths


def _plan():
    with open(paths.ZH_PLAN, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def _n_orig(script):
    fan = fancn.load_map(script)
    return (max(fan) + 1) if fan else 0


def derive(script, n_slots):
    """返回 dict：

    assign     {steam槽位: 原版行}  段内条数相等、机械可定的部分
    ambiguous  [(s_lo, s_hi, rows_lo, rows_hi, n_rows)]  条数不等、须读语义的区间
    kind       'host' / 'identity' / 'inconsistent'
    """
    plan = _plan()
    host = (plan.get('hosts') or {}).get(script)
    n_orig = _n_orig(script)
    if not (host and 'plan' in host):
        # 无插入计划：原版行与产物槽位逐位对应（多出的槽位即 Steam 侧多写）
        assign = {i: i for i in range(min(n_slots, n_orig))}
        amb = []
        if n_slots > n_orig:
            amb.append((n_orig, n_slots - 1, n_orig, n_orig - 1, 0))
        elif n_orig > n_slots:
            amb.append((n_slots, n_slots - 1, n_slots, n_orig - 1, n_orig - n_slots))
        return {'assign': assign, 'ambiguous': amb,
                'kind': 'identity' if not amb else 'identity-gap'}
    body = host['plan']
    sources = [(k, v) for k, v in body['slot_sources']]
    inserts = body.get('inserts') or []
    drops = set(body.get('drops') or [])
    overrides = {int(k): v for k, v in (body.get('text_overrides') or {}).items()}
    inserted = [r for _, r0, r1 in inserts for r in range(r0, r1 + 1)]
    seq_orig = [v for k, v in sources if k == 'orig']
    if seq_orig != inserted:
        return {'assign': {}, 'ambiguous': [], 'kind': 'inconsistent'}
    ins_set = set(inserted)
    bounds = []
    prev_s, prev_r = -1, 0
    for after, r0, r1 in inserts:
        bounds.append((prev_s + 1, after, prev_r, r0 - 1))
        prev_s, prev_r = after, r1 + 1
    bounds.append((prev_s + 1, n_slots - 1, prev_r, n_orig - 1))
    assign, amb = {}, []
    for s_lo, s_hi, r_lo, r_hi in bounds:
        s_hi = min(s_hi, n_slots - 1)
        if s_hi < s_lo:
            continue
        kept = [s for s in range(s_lo, s_hi + 1) if s not in drops]
        rows = [r for r in range(r_lo, r_hi + 1) if r not in ins_set]
        if len(kept) == len(rows):
            for s, r in zip(kept, rows):
                assign[s] = r
        else:
            amb.append((s_lo, s_hi, r_lo, r_hi, len(rows)))
    for s, r in overrides.items():
        assign[s] = r
    return {'assign': assign, 'ambiguous': amb, 'kind': 'host'}
