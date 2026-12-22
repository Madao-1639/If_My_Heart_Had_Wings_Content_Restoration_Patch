# -*- coding: utf-8 -*-
"""演出同步（演出状态对账）共享库 —— 产出端脚本与闸共用同一套判据。

方针（见 doc/restoration-route.md §7 V-10）：
**与原版相比，每类演出（语音 / CG / 立绘 / 背景）要么两侧同时存在且相等，要么都不存在。**

两版命名差异
------------
* **立绘**：Steam 用 `ST_<罗马字>_<姿势>.PNA`、原版用 `<字母><日文名>_<姿势>.PNA`，
  两套命名**一一对应但内容不保证相同** ⇒ 比之前先用 `norm_sprite` 归一。
  ⚠️ **归一 ≠ 等价**：实测 97 个 `ST_*.PNA` 里 **59 个的尾部差分（表情）层被 Steam 改过**
  （底图逐层像素全同、尾部差分不同），而且**两版脚本列的图层 id 列表也不同**
  （例：产物 `0x39` 列 `{46,29}` ↔ 原版 `{50,39}`）。⇒ 归一只能说「同一姿势」，
  **不能当作「同一张画」或「同一层编排」的证据**；立绘的差分层复原走**按槽 `replace`**
  （带回原版图名 ＋ 原版 id 列表），只换成员字节不够。见 doc/resource-naming.md §3。
* **背景**：文件两版同名（实测 `BG*` 两版归档皆有），但**通道号可能不同**
  （原版 `bg01` ↔ Steam `bg02`，Steam 用 `bg01` 放 CG 替身）⇒ 判「多不多」按
  **在屏图名集合**，不按通道号。
* **CG**（`ev` 通道）：同名；CG 序列另有 `script/checks/cg_seq_check.py` 专管，
  本库把 `ev` 的差异一律降为 `review`，不自动处置。

own / eff
---------
* `own`＝该槽**自带**的演出（该槽 `0x14` 之前、上一条 `0x14` 之后的指令）。
* `eff`＝该槽读到时**在屏**的演出（含前一格延续；语音/画面都是延续语义，
  见 doc/file-formats.md「格内指令的归属次序」）。
"""
import json
import os
import re
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SPRITE_MAP = {
    'ST_KOTORI': 'A小鳥', 'ST_AGEHA': 'Bあげは', 'ST_AMANE': 'C天音',
    'ST_ASA': 'D亜紗', 'ST_YORU': 'E夜瑠', 'ST_HIBARI': 'Fひばり',
    'ST_HOTARU': 'Gほたる', 'ST_AKARI': 'H朱莉', 'ST_KANAKO': 'I佳奈子',
    'ST_TATUYA': 'J達也', 'ST_MASATUGU': 'K柾次', 'ST_KUJIRA': 'L鯨',
    'ST_AOI': 'M碧', 'ST_ISUKA': 'Nイスカ', 'ST_SANAE': 'O早苗',
    'ST_RYOKO': 'P亮子', 'ST_YUKA': 'Q由佳', 'ST_HAT': 'Rハット',
    'ST_TAKAO': 'S隆夫',
}

_STR_RX = re.compile(rb'[\x20-\x7e\x80-\xff]{1,}\x00')
DISPLAY = (0x33, 0x34)
CLEAR = 0x37
VOICE = 0x28
BGM = 0x1E
ROW = 0x14

# **族级清屏**：操作数不带通道号的 `clear bg`／`clear st` 一次清掉该族全部通道
# （实测原版 `st` 160 处／`ev` 184 处／`bg` 20 处／`movie` 12 处）。旧模型只按精确通道名
# 弹栈，`state.pop('bg')` 对 `bg01`／`bg02` 无效 ⇒ 把已清掉的图继续算作在屏，
# 实测会把残留窗口高估 3.5 倍、并造出整组幽灵残留（占当次读数 18%）。
FAMILY = ('bg', 'st')


def _pair(x):
    """兼容 `(off, op, size, ops)` 与 `(op, ops)` 两种指令表示。"""
    return (x[1], x[3]) if len(x) == 4 else (x[0], x[1])


def pop_clear(state, chan):
    """清屏（族级展开）：`bg`／`st` 清同一族全部通道，其余按名清。"""
    if chan in FAMILY:
        for k in [k for k in state if k.startswith(chan)]:
            state.pop(k)
    else:
        state.pop(chan, None)


def row_setters(instrs, entry=None):
    """逐 `14` 行的 **(在屏状态, 赋值块)**。

    * 状态：族级清屏已展开（与 `perf_rows` 同口径）；
    * 赋值块 `setters[r][chan] = (i0, i1)`：把该通道赋成 `states[r][chan]` 的那一次
      **显示块**在 `instrs` 里的下标区间（显示指令＋图层伴生＋前置 `64`）——
      写盘器做「状态对齐」时照抄这一段的字节。
    * `entry`：**跨脚本入场状态**——前序脚本末尾的在屏画面会被带进目标脚本的
      工程前提见 doc/restoration-route.md §4「跨脚本接缝」。缺省 `None` ⇒ 从空屏起算，
      即「单脚本内视角」，与改造前行为完全一致。

    返回 `(states, setters)`，下标与 `14` 出现序一一对应。
    """
    ins = [_pair(x) for x in instrs]
    states, setters = [], []
    state, setter, i, n = dict(entry or {}), {}, 0, len(ins)
    while i < n:
        op, ops = ins[i]
        if op == ROW:
            states.append(dict(state))
            setters.append(dict(setter))
            i += 1
            continue
        if op in DISPLAY:
            s = _strs(ops)
            if len(s) >= 2 and _is_img_chan(s[0]):
                lo = i
                if lo - 1 >= 0 and ins[lo - 1][0] == 0x64:
                    lo -= 1
                k = i + 1
                while k < n and (ins[k][0] in BLOCK_OPS or _is_layer_order(*ins[k])):
                    k += 1
                state[s[0]] = norm_sprite(s[1])
                setter[s[0]] = (lo, k)
                i = k
                continue
        elif op == CLEAR:
            s = _strs(ops)
            if s:
                c = s[0]
                for k in ([k for k in setter if k.startswith(c)] if c in FAMILY else [c]):
                    setter.pop(k, None)
                pop_clear(state, c)
        i += 1
    return states, setters


def pairing_set(instrs):
    """`st*`／`bg*` 通道上出现过的 **(通道, 归一图名)** 配对集合。

    用途：判某个 Steam 显示是不是「外来配对」（原版从未这样用过该通道）——
    V-10／V-11 的守卫判据：**不得按「图名是不是 CG」整类豁免**（原版自己就有 243 个
    「CG 名图挂 `st*/bg*` 通道」的配对），只能按配对判。
    """
    out = set()
    for x in instrs:
        op, ops = _pair(x)
        if op not in DISPLAY:
            continue
        s = _strs(ops)
        if len(s) >= 2 and (s[0].startswith('st') or s[0].startswith('bg')):
            out.add((s[0], norm_sprite(s[1])))
    return out


def _strs(ops):
    out = []
    for m in _STR_RX.finditer(ops):
        try:
            t = m.group(0)[:-1].decode('cp932')
        except UnicodeDecodeError:
            continue
        if any(c.isalnum() or ord(c) > 0x2000 for c in t):
            out.append(t)
    return out


def norm_sprite(name):
    """立绘名归一：Steam `ST_<ROLE>_<pose>` → 原版 `<角色码>_<pose>`。"""
    if not name:
        return name
    m = re.match(r'^(ST_[A-Z]+)_(.*)$', name, re.I)
    if m:
        base = SPRITE_MAP.get(m.group(1).upper())
        if base:
            return base + '_' + m.group(2)
    return name


def layer_ids(rows, chan=None):
    """该槽前缀区里 `0x39`（建层）指令列出的**子图层 id 列表**（按出现顺序）。

    操作数格式（`tool/ws2fmt.txt` 的 0x39 = `06 08 00 00 07 01 ff`）：
    `<通道名>\0` ＋ 1 字节 ＋ 1 字节 ＋ **1 字节条数** ＋ 条数 × u16（子图层 id）。
    实测 p560 `{46,29}` / 原版 o560 `{50,39}`——脚本就是**按这些 id** 让引擎从 PNA 里取子图。
    """
    out = []
    for op, ops in rows:
        if op != 0x39:
            continue
        s = _strs(ops)
        if not s or (chan is not None and s[0] != chan):
            continue
        rest = ops.split(b'\x00', 1)[1]
        if len(rest) < 3:
            continue
        for k in range(rest[2]):
            if 3 + 2 * k + 2 > len(rest):
                break
            out.append(struct.unpack_from('<H', rest, 3 + 2 * k)[0])
    return out


def subimage_verdict(cur_tab, org_tab, ids_cur, ids_org):
    """逐位比「脚本引用的子图」→ `'same'` / `'repoint'` / `'import'`。

    `cur_tab` ＝**当前加载的那个 PNA** 的子图表（`tool/subimg.subimage_table` 的产物；
    产物侧规则＝Steam 归档里有该名就用 Steam 的，否则用原版的），`org_tab` ＝原版那张。
    判「同」的两种情形：**成员内嵌图片字节相同**，或**像素相同**（仅重编码噪声）。

    三档（对应用户定下的逐位流程）：
    - `same`：每位都已相同 ⇒ **不动**；
    - `repoint`：有差异，但**原版那张在当前的 PNA 里另有相同子图** ⇒ 只需改脚本里那一项 id；
    - `import`：有差异且当前 PNA 里找不到 ⇒ **原版独有** ⇒ 须引入原版 PNA
      （同名成员 ⇒ 整名覆盖为原版字节；异名 ⇒ 换用原版成员）。
    """
    if not ids_cur or not ids_org:
        return 'unknown'
    cur_pix = {h for _b, h in cur_tab.values()}
    need_repoint = False
    for k in range(min(len(ids_cur), len(ids_org))):
        a = cur_tab.get(ids_cur[k])
        b = org_tab.get(ids_org[k])
        if b is None:
            # 该 id 在**原版子图表**里不存在 ⇒ 说明本成员上「0x39 的 u16 不等于子图 layer_id」
            # （实测仅 39 处，集中在 `Rハット_01W`、`KUSA01S` 等小立绘；其余 10,465 处成立）
            # ⇒ 本判据对这类成员**不适用**，交人工，不自动处置也不报错。
            return 'unknown'
        if a is None:
            return 'import'
        if a[0] == b[0] or a[1] == b[1]:
            continue
        if b[1] in cur_pix:            # 原版那张在本 PNA 内另有相同子图
            need_repoint = True
        else:
            return 'import'
    return 'repoint' if need_repoint else 'same'


def perf_rows(instrs, entry=None):
    """逐 `14` 槽 → {'own': {...}, 'eff': {...}}。

    `own` 只含本槽自带演出；`eff` 为含延续的末值（`ev`／`st*`／`bg*`／`bgm` 延续，
    `voice` 逐行）。显示值为**归一后**的图名。
    `entry`：跨脚本入场状态（口径同 `row_setters`）；缺省 `None` ⇒ 空屏起算。
    """
    state, rows, own, voice = dict(entry or {}), [], {}, []
    for _off, op, _sz, ops in instrs:
        s = _strs(ops)
        if op in DISPLAY and len(s) >= 2:
            chan, name = s[0], norm_sprite(s[1])
            own.setdefault('display', {})[chan] = name
            state[chan] = name
        elif op == CLEAR and s:
            own.setdefault('clear', set()).add(s[0])
            # 同前缀内「设后即清」⇒ 净效果为无；族级清屏（`bg`／`st`）展开到各通道
            for c in ([k for k in (own.get('display') or {}) if k.startswith(s[0])]
                      if s[0] in FAMILY else [s[0]]):
                (own.get('display') or {}).pop(c, None)
            pop_clear(state, s[0])
        elif op == BGM and s:
            own.setdefault('bgm', []).append(s[0])
            state['bgm'] = s[0]
        elif op == VOICE and len(s) >= 2:
            if s[0].lower().startswith('char'):
                v = [x for x in s if x.upper().endswith('.OGG')]
                if v:
                    voice = v
                    own['voice'] = v
            else:
                own.setdefault('se', []).append(s[1])
        elif op == ROW:
            eff = dict(state)
            eff['voice'] = voice
            rows.append({'own': own, 'eff': eff})
            own, voice = {}, []
    return rows


def _is_img_chan(chan):
    r"""图像类通道：`ev`／`st\d+`／`bg\d+`（排除 `bgm`）。"""
    return chan == 'ev' or bool(re.match(r'^(st|bg)\d', chan))


# 路线/场景代码（= Rio.arc 脚本名前缀）；与 script/checks/cg_seq_check.py 的 `ROUTES` 同源。
ROUTES = {'AGE', 'AMA', 'ASA', 'CO1', 'CO2', 'HUT', 'KOT', 'YOR'}
_CG_RX = re.compile(r'^[A-Z]{3}_\d{2,4}(_\d{2,4}[A-Z]?)?\.PNG$')


def is_cg_name(name):
    """图名是不是 **CG** —— 权威口径与 `script/checks/cg_seq_check.py::is_cg` 完全一致
    权威口径：CG ＝ 名字形如 `{路线名}_{编号}`（`AGE_06_001S`、`KOT_12_003B`）；
    其余（`BG*`／`SKY*`／`EST_*`／`CUTIN_*`／`COM_*`／`ST*`／`IMD*`／`MOS*`）是**其他素材**。

    ⚠️ **为什么判据要按「图名」而不是「通道名」**：Steam 会把**第二张 CG 塞进 `bg` 通道**
    （B→S 交叉淡入的那一层），于是通道名会说谎——按通道判会把 CG 层当「背景」删掉/换掉，
    既破坏 CG 序列，又让 `cg_seq_check` 报出本不该有的缺口。
    **CG 一律归 `cg_seq_check` + `cg_site_rewrites.json` 管，
    本机制不碰**（无论它落在哪个通道）。
    """
    if not name:
        return False
    u = name.upper()
    return u.split('_')[0] in ROUTES and bool(_CG_RX.match(u))


def is_sb_channel(chan):
    """这条显示归不归「立绘/背景演出」机制管：**只看通道，不看图名**。

    * `st*`／`bg*` 通道上的显示一律归本机制——**包括 CG 名图**。Steam 会把第二张 CG
      塞进 `bg` 通道（B→S 交叉淡入那一层），原版也大量这么用（原版 329 处、Steam 249 处）
      ⇒ 这些点是**合法演出**，更该被审。不得按「图名是不是 CG」整类豁免——那会让这类点
      落在「`perf_sync_map` 不覆盖 ＋ `cg_seq_check` 每行只取首张」的缝里，两边都不管。
    * `ev` 通道归 CG 序列线（`cg_seq_check.py` ＋ `cg_site_rewrites.json`）。
    * 其余通道（`bgm` 等）不归本机制。

    槽级归属另由 `slot_owner()` 定：登记进 `cg_site_rewrites.json` 的槽**整槽归 CG 线**。
    两者合起来才是「不多不少」：槽归谁由表定，通道内哪条显示归谁由通道定。
    """
    return bool(chan) and (chan.startswith('st') or chan.startswith('bg'))


_CG_SLOTS = None


def slot_owner(script, slot):
    """该槽归哪条线：`'cg'`（CG 序列线）或 `'perf'`（立绘/背景演出线）。

    口径＝**按槽定罪**：`resource/cg_site_rewrites.json` 里登记过的槽（`sites`／`ev_drops`
    的 `slot`）归 CG 线，其余归演出线。槽级归属与通道级归属（`is_sb_channel`）正交：
    整槽归 CG 线时，该槽所有通道（含 `st*/bg*` 上的 CG 名图）都交 CG 线，本机制不插手。
    """
    global _CG_SLOTS
    if _CG_SLOTS is None:
        s = set()
        p = os.path.join(ROOT, 'resource', 'cg_site_rewrites.json')
        if os.path.exists(p):
            d = json.load(open(p, encoding='utf-8'))
            for k in ('sites', 'ev_drops'):
                for e in (d.get(k) or []):
                    if e.get('script') is not None and e.get('slot') is not None:
                        s.add((e['script'], int(e['slot'])))
        _CG_SLOTS = s
    return 'cg' if (script, slot) in _CG_SLOTS else 'perf'


# 显示块的图层伴生操作码：`39` 建层、`04 LAYER_ORDER` 调用、`09` 图层权重、
# `46` 图层定位、`3e`/`65` 块尾标记；显示指令本身为 `33`/`34`，前置 `64`。
# `0b`（布尔状态写入）与 `04 CG_ACHIEVEMENT`（成就脚本调用）**夹在块内时属块的一段**
# （块要连续扫过去，否则块尾会被截在半路），但**不随块搬运**：它们是**解锁位点**
# （画廊条目号 / 成就调用），不是演出——删块时保留、补块时不重复写。
# ⚠ 两者都必须入 `BLOCK_OPS` 且入 `BLOCK_MOVE_SKIP`：只入 `BLOCK_MOVE_SKIP` 不入
# `BLOCK_OPS` 会让它们在 `replace` 里被当块外孤立指令删掉（见 `BLOCK_MOVE_SKIP` 注释）。
BLOCK_OPS = {0x04, 0x09, 0x0B, 0x39, 0x3E, 0x46, 0x65}
# `04` 只有 `CG_ACHIEVEMENT` 调用是解锁位点；`LAYER_ORDER` 调用属块本身、要随块搬。
# 因此 `BLOCK_MOVE_SKIP` 里的 `04` 由 `_is_unlock_call()` 进一步收窄。
BLOCK_MOVE_SKIP = {0x0B}


def _is_unlock_call(op, ops):
    """该指令是不是**不可搬**的解锁位点（`04 CG_ACHIEVEMENT`）。

    `04 <脚本名>\0` 是 RunFile 子程序调用：`LAYER_ORDER` 属演出块的一部分（随块搬），
    `CG_ACHIEVEMENT` 属**成就触发**（不得随块搬、也不得因块被删而消失）。
    """
    return op == 0x04 and ops.split(b'\x00')[0] == b'CG_ACHIEVEMENT'


def is_unmovable(op, ops):
    """块内不随块搬运的指令（解锁位点）。搬运侧遇到它们要跳过。"""
    return op in BLOCK_MOVE_SKIP or _is_unlock_call(op, ops)


def _is_layer_order(op, ops):
    return op == 0x04 and ops.split(b'\x00')[0] == b'LAYER_ORDER'


def _str_at(ops):
    """操作数首个 NUL 定界字符串（cp932）。"""
    s = _strs(ops)
    return s[0] if s else None


def image_blocks(instrs):
    """某行**前缀区**（`[(op, ops), ...]`）内的图像演出块，按原顺序。

    返回 `[{'kind':'display'|'clear', 'chan':str, 'name':str|None, 'idx':[下标]}]`：
    `display` 块＝显示指令（`33`/`34`，图像通道）＋其后连续的图层伴生
    （`39`/`04 LAYER_ORDER`/`09`/`46`/`3e`/`65`），前置 `64` 一并带上；
    `clear` 块＝`37 <图像通道>`。

    注：本函数仅供 `build_perf_sync_map`/`subimage_check` 枚举立绘显示项；写盘器的
    `perf_sync` 删/换走下面的两层批次模型 `parse_visual_batches()` + `plan_slot_perf_sync()`，
    以 `64 ... 65` 视觉转场批次为单位，不再把 `64`/`3E`/`66`/`65` 挂在单条 `33`/`34` 上。
    """
    out, j, n = [], 0, len(instrs)
    while j < n:
        op, ops = instrs[j][0], instrs[j][1]
        s = _strs(ops)
        if op in DISPLAY and len(s) >= 2 and _is_img_chan(s[0]):
            lo = j
            if lo - 1 >= 0 and instrs[lo - 1][0] == 0x64:
                lo -= 1
            k = j + 1
            while k < n and (instrs[k][0] in BLOCK_OPS or _is_layer_order(*instrs[k][:2])):
                k += 1
            out.append({'kind': 'display', 'chan': s[0], 'name': s[1],
                        'idx': list(range(lo, k))})
            j = k
        elif op == CLEAR and s and _is_img_chan(s[0]):
            out.append({'kind': 'clear', 'chan': s[0], 'name': None,
                        'idx': [j]})
            j += 1
        else:
            j += 1
    return out


# ── 两层视觉转场批次模型（`64 ... 65`）────────────────────────────────────────
# WS2 的视觉变更以 `0x64`（批开始）… `0x65`（执行转场）为完整边界：
#   · 批次外壳：`0x64`（首）、`0x3E` / `0x66 EFMSK_*`（批尾标记）、`0x65`（尾）属于整个批次，
#     不属于某一条 `33`/`34`；
#   · 批内条目：每条 `33`/`34` 携带其紧邻通道伴生（`39`/`04 LAYER_ORDER`/`09`/`46`，以及
#     不可搬的 `0B`/`04 CG_ACHIEVEMENT`），每条 `37`（含单槽 `st01`/`bg01`/`ev` 与族清除
#     `st`/`bg`）单独成项；
#   · 批外指令（`16`/`11`/`12`/`1E`/`1F`/`28`/`29`/`09+45+47+48+57`/`6E`/`6F`/`52`/`01`/`07`）
#     构成时间线骨架，`perf_sync` 就地配对替换批次，绝不跨越批外指令重排。
BATCH_COMP_OPS = {0x09, 0x0B, 0x39, 0x46}
BATCH_TAIL_OPS = {0x3E, 0x66}
BATCH_VISUAL_OPS = {0x33, 0x34, 0x35, 0x37, 0x65, 0x66}


def parse_visual_batches(instrs, context=''):
    """把某槽前缀区（`[(op, ops), ...]`）严格解析成 `64 ... 65` 视觉批次列表。

    返回 `[{'lo': int, 'hi': int, 'items': [...], 'tail': [int, ...]}]`：
    - `lo`/`hi` 分别为 `0x64` / `0x65` 的下标；
    - `items` 为批内按原序排列的通道条目：`{'kind': 'display'|'clear', 'chan': str,
      'name': str|None, 'idx': [int, ...]}`（`clear` 含单通道与族清除 `st`/`bg`）；
    - `tail` 为紧邻 `0x65` 前的 `0x3E`/`0x66` 下标列表。

    边界无法证明时（未闭合/嵌套 `64`、孤立 `65`、批外出现视觉指令、批内出现非视觉指令、
    尾标记后又出现显示/清屏）直接抛 `AssertionError`，携带上下文供人工复核，不默默重排。
    """
    ins = [_pair(x) for x in instrs]
    tag = context or 'prefix'
    batches, i, n = [], 0, len(ins)
    while i < n:
        op, ops = ins[i]
        if op == 0x64:
            lo = i
            j = i + 1
            items, tail = [], []
            in_tail = False
            while j < n and ins[j][0] != 0x65:
                o2, x2 = ins[j]
                if o2 in DISPLAY:
                    assert not in_tail, '%s: 批尾标记后出现显示指令 @%d' % (tag, j)
                    s = _strs(x2)
                    assert len(s) >= 2 and _is_img_chan(s[0]), \
                        '%s: 非图像通道显示指令 @%d: %r' % (tag, j, s)
                    k = j + 1
                    while k < n:
                        o3, x3 = ins[k]
                        if (o3 in BATCH_COMP_OPS or _is_layer_order(o3, x3)
                                or _is_unlock_call(o3, x3)):
                            k += 1
                        else:
                            break
                    items.append({'kind': 'display', 'chan': s[0], 'name': s[1],
                                  'idx': list(range(j, k))})
                    j = k
                elif o2 == CLEAR:
                    assert not in_tail, '%s: 批尾标记后出现清屏指令 @%d' % (tag, j)
                    s = _strs(x2)
                    assert s and (_is_img_chan(s[0]) or s[0] in FAMILY), \
                        '%s: 非图像通道清屏指令 @%d: %r' % (tag, j, s)
                    items.append({'kind': 'clear', 'chan': s[0], 'name': None,
                                  'idx': [j]})
                    j += 1
                elif o2 in BATCH_TAIL_OPS:
                    in_tail = True
                    tail.append(j)
                    j += 1
                else:
                    raise AssertionError('%s: 64..65 批内出现非视觉指令 %#x @%d' % (tag, o2, j))
            assert j < n and ins[j][0] == 0x65, '%s: 0x64 @%d 未闭合（缺 0x65）' % (tag, lo)
            batches.append({'lo': lo, 'hi': j, 'items': items, 'tail': tail})
            i = j + 1
        else:
            assert op not in BATCH_VISUAL_OPS, \
                '%s: 视觉指令 %#x 落在 64..65 批外 @%d' % (tag, op, i)
            i += 1
    return batches


def align_visual_batches(s_batches, o_batches, keep_chans=()):
    """把 Steam 批次 `s_batches[0..m-1]` 与原版批次 `o_batches[0..n-1]` 做保序配对。

    返回严格递增的下标对 `[(si, oi), ...]`：
    - `m == n` ⇒ 逐个就地 1:1 配对（保持批间等待/音频/动画/分支相对位置不变）；
    - `m == 0` 或 `n == 0` ⇒ 空配对；
    - `m != n`（且均非零）⇒ 小规模单调 DP：`ev` 同在为强锚（+100），再按归一化
      `(kind, chan, norm_name)`（+10）与 `(kind, chan)`（+3）打分；若无正分则回落 `[(0, 0)]`。
    """
    m, n = len(s_batches), len(o_batches)
    if m == n:
        return [(k, k) for k in range(m)]
    if m == 0 or n == 0:
        return []
    keep_set = set(keep_chans or ())

    def _feat(batch, is_steam):
        has_ev = False
        exact, coarse = set(), set()
        for it in batch['items']:
            if is_steam and it['kind'] == 'clear' and it['chan'] in keep_set:
                continue
            if it['chan'] == 'ev':
                has_ev = True
            exact.add((it['kind'], it['chan'], norm_sprite(it['name'])))
            coarse.add((it['kind'], it['chan']))
        return has_ev, exact, coarse

    sf = [_feat(b, True) for b in s_batches]
    of = [_feat(b, False) for b in o_batches]

    def _score(i, j):
        se, sx, sc = sf[i]
        oe, ox, oc = of[j]
        w = 0
        if se and oe:
            w += 100
        w += 10 * len(sx & ox)
        w += 3 * len(sc & oc)
        return w

    # dp[i][j] = (total_score, pair_count, pairs) using s[:i], o[:j]
    dp = [[(0, 0, []) for _ in range(n + 1)] for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            best = dp[i - 1][j]
            if dp[i][j - 1][:2] > best[:2]:
                best = dp[i][j - 1]
            w = _score(i - 1, j - 1)
            if w > 0:
                ps, pc, pp = dp[i - 1][j - 1]
                cand = (ps + w, pc + 1, pp + [(i - 1, j - 1)])
                if cand[:2] > best[:2]:
                    best = cand
            dp[i][j] = best
    res = dp[m][n][2]
    return res if res else [(0, 0)]


def plan_slot_perf_sync(s_pfx, o_pfx, spec, context=''):
    """单槽演出同步的唯一权威计划器（写盘器 `tool/writer.py` 与计划器 `build_restore_plan.py` 共用）。

    * `s_pfx`: Steam 槽前缀指令列表（`[(op, ops), ...]`）；
    * `o_pfx`: 原版对齐行前缀指令列表（`mode=='replace'` 时必传，其余可为 `None`）；
    * `spec` : `{'mode': 'drop'|'replace'|'keep', 'channels': [...], 'keep': [...], 'orig_row': r}`。

    返回字典：
      - `kill_idx`   : `set[int]`，须从 `s_pfx` 跳过的下标（不含任何 `is_unmovable`）；
      - `replace_at` : `{s_lo_idx: [('s'|'o', idx), ...]}`，在 Steam 批次起点 `s_lo_idx`
                       就地发出的完整替换指令流（每条指令显式标明来源与唯一归属）；
      - `insert_head`: `[('o', o_idx), ...]`，仅当 Steam 槽无批次而原版有批次时，
                       挂在本槽首个非空前导 `15` 处发出；
      - `hit`, `missed`, `kept`, `kept_missed`, `added`, `actions`：逐槽对账报告字段。
    """
    if not isinstance(spec, dict):
        spec = {'mode': 'drop', 'channels': list(spec)}
    s_ins = [_pair(x) for x in s_pfx]
    o_ins = [_pair(x) for x in o_pfx] if o_pfx is not None else []
    mode = spec.get('mode', 'drop')
    chans = None if mode == 'replace' else set(spec.get('channels') or ())
    keep_chans = set(spec.get('keep') or (spec.get('channels') or () if mode == 'keep' else ()))

    s_batches = parse_visual_batches(s_ins, (context + ' [steam]').strip())
    kill_idx = set()
    replace_at = {}
    insert_head = []
    hit, kept_hit = set(), set()

    if mode == 'keep':
        for sb in s_batches:
            kept_items, dropped_items = [], []
            for it in sb['items']:
                if it['kind'] == 'clear' and it['chan'] in keep_chans:
                    kept_hit.add(it['chan'])
                    dropped_items.append(it)
                else:
                    kept_items.append(it)
            if not dropped_items:
                continue
            if kept_items:
                for it in dropped_items:
                    for idx in it['idx']:
                        if not is_unmovable(*s_ins[idx]):
                            kill_idx.add(idx)
            else:
                for idx in range(sb['lo'], sb['hi'] + 1):
                    if not is_unmovable(*s_ins[idx]):
                        kill_idx.add(idx)
        return {
            'kill_idx': kill_idx,
            'replace_at': replace_at,
            'insert_head': insert_head,
            'hit': sorted(kept_hit),
            'missed': sorted(keep_chans - kept_hit),
            'kept': sorted(kept_hit),
            'kept_missed': sorted(keep_chans - kept_hit),
            'added': 0,
            'actions': len(keep_chans),
        }

    if mode == 'drop':
        for sb in s_batches:
            kept_items, dropped_items = [], []
            for it in sb['items']:
                if it['kind'] == 'display' and it['chan'] in chans:
                    hit.add(it['chan'])
                    dropped_items.append(it)
                elif it['kind'] == 'clear' and it['chan'] in keep_chans:
                    kept_hit.add(it['chan'])
                    dropped_items.append(it)
                else:
                    kept_items.append(it)
            if not dropped_items:
                continue
            if kept_items:
                # 批内仍有其它存活条目 ⇒ 保留批外壳 `64` / `3E` / `66` / `65`；
                # 若被删条目携带解锁位点（`0B`/`04 CG_ACHIEVEMENT`），将其移出至本批 `65` 紧后，
                # 保证 `64 ... 65` 批内不出现悬空解锁指令，重解析幂等。
                rescued = [idx for it in dropped_items for idx in it['idx']
                           if is_unmovable(*s_ins[idx])]
                if rescued:
                    seq = [('s', sb['lo'])]
                    for it in kept_items:
                        for idx in it['idx']:
                            seq.append(('s', idx))
                    for idx in sb['tail']:
                        seq.append(('s', idx))
                    seq.append(('s', sb['hi']))
                    for idx in rescued:
                        seq.append(('s', idx))
                    for idx in range(sb['lo'], sb['hi'] + 1):
                        kill_idx.add(idx)
                    replace_at[sb['lo']] = seq
                else:
                    for it in dropped_items:
                        for idx in it['idx']:
                            kill_idx.add(idx)
            else:
                # 整批条目清空 ⇒ 连同 `64` / `3E` / `66` / `65` 一起删（保留解锁位点）
                for idx in range(sb['lo'], sb['hi'] + 1):
                    if not is_unmovable(*s_ins[idx]):
                        kill_idx.add(idx)
        return {
            'kill_idx': kill_idx,
            'replace_at': replace_at,
            'insert_head': insert_head,
            'hit': sorted(hit),
            'missed': sorted(chans - hit),
            'kept': sorted(kept_hit),
            'kept_missed': sorted(keep_chans - kept_hit),
            'added': 0,
            'actions': 1 + len(keep_chans),
        }

    # mode == 'replace'
    o_batches = parse_visual_batches(o_ins, (context + ' [orig]').strip())
    for sb in s_batches:
        for it in sb['items']:
            if it['kind'] == 'clear' and it['chan'] in keep_chans:
                kept_hit.add(it['chan'])

    def _render_orig_batch(ob):
        o_sb = [it for it in ob['items'] if is_sb_channel(it['chan'])]
        o_ev = any(it['chan'] == 'ev' for it in ob['items'])
        if not o_sb and o_ev:
            return []                          # 原版纯 ev 批：ev 交 CG 线，本机制不搬
        seq = [('o', ob['lo'])]
        for it in o_sb:
            for idx in it['idx']:
                if not is_unmovable(*o_ins[idx]):
                    seq.append(('o', idx))
        for idx in ob['tail']:
            seq.append(('o', idx))
        seq.append(('o', ob['hi']))
        return seq

    def _merge_batch(sb, ob):
        s_keep, s_drop = [], []
        for it in sb['items']:
            if is_sb_channel(it['chan']):
                s_drop.append(it)
            elif it['kind'] == 'clear' and it['chan'] in keep_chans:
                s_drop.append(it)
            else:
                s_keep.append(it)
        s_rescued = [idx for it in s_drop for idx in it['idx']
                     if is_unmovable(*s_ins[idx])]
        o_sb = [it for it in ob['items'] if is_sb_channel(it['chan'])]
        o_ev = any(it['chan'] == 'ev' for it in ob['items'])
        if s_keep:
            # Steam 批含存活 `ev`：保留 Steam 的 `64` 与 `ev` 条目，合入原版 `st*/bg*` 条目，
            # 批尾与 `65` 采用原版配对批次的时序；被删 Steam `sb` 条目上的解锁位点置本批 `65` 紧后。
            seq = [('s', sb['lo'])]
            for it in s_keep:
                for idx in it['idx']:
                    seq.append(('s', idx))
            for it in o_sb:
                for idx in it['idx']:
                    if not is_unmovable(*o_ins[idx]):
                        seq.append(('o', idx))
            for idx in ob['tail']:
                seq.append(('o', idx))
            seq.append(('o', ob['hi']))
            for idx in s_rescued:
                seq.append(('s', idx))
            return seq
        if not o_sb and o_ev:
            return [('s', idx) for idx in s_rescued]
        seq = [('o', ob['lo'])]
        for it in o_sb:
            for idx in it['idx']:
                if not is_unmovable(*o_ins[idx]):
                    seq.append(('o', idx))
        for idx in ob['tail']:
            seq.append(('o', idx))
        seq.append(('o', ob['hi']))
        for idx in s_rescued:
            seq.append(('s', idx))
        return seq

    pairs = align_visual_batches(s_batches, o_batches, keep_chans)
    if not s_batches:
        for ob in o_batches:
            insert_head.extend(_render_orig_batch(ob))
    else:
        pair_by_s = {si: oi for si, oi in pairs}
        last_matched_s = pairs[-1][0] if pairs else -1
        next_o = 0
        for si, sb in enumerate(s_batches):
            for it in sb['items']:
                if is_sb_channel(it['chan']):
                    hit.add(it['chan'])
            if si in pair_by_s:
                oi = pair_by_s[si]
                seq = []
                while next_o < oi:
                    seq.extend(_render_orig_batch(o_batches[next_o]))
                    next_o += 1
                seq.extend(_merge_batch(sb, o_batches[oi]))
                next_o = oi + 1
                if si == last_matched_s:
                    while next_o < len(o_batches):
                        seq.extend(_render_orig_batch(o_batches[next_o]))
                        next_o += 1
                for idx in range(sb['lo'], sb['hi'] + 1):
                    kill_idx.add(idx)
                if seq:
                    replace_at[sb['lo']] = seq
            else:
                s_keep, s_drop = [], []
                for it in sb['items']:
                    if is_sb_channel(it['chan']):
                        s_drop.append(it)
                    elif it['kind'] == 'clear' and it['chan'] in keep_chans:
                        s_drop.append(it)
                    else:
                        s_keep.append(it)
                if s_keep:
                    rescued = [idx for it in s_drop for idx in it['idx']
                               if is_unmovable(*s_ins[idx])]
                    if rescued:
                        seq = [('s', sb['lo'])]
                        for it in s_keep:
                            for idx in it['idx']:
                                seq.append(('s', idx))
                        for idx in sb['tail']:
                            seq.append(('s', idx))
                        seq.append(('s', sb['hi']))
                        for idx in rescued:
                            seq.append(('s', idx))
                        for idx in range(sb['lo'], sb['hi'] + 1):
                            kill_idx.add(idx)
                        replace_at[sb['lo']] = seq
                    else:
                        for it in s_drop:
                            for idx in it['idx']:
                                kill_idx.add(idx)
                else:
                    for idx in range(sb['lo'], sb['hi'] + 1):
                        if not is_unmovable(*s_ins[idx]):
                            kill_idx.add(idx)

    added = (sum(1 for seq in replace_at.values() for side, _ in seq if side == 'o')
             + sum(1 for side, _ in insert_head if side == 'o'))
    return {
        'kill_idx': kill_idx,
        'replace_at': replace_at,
        'insert_head': insert_head,
        'hit': sorted(hit),
        'missed': [],
        'kept': sorted(kept_hit),
        'kept_missed': sorted(keep_chans - kept_hit),
        'added': added,
        'actions': 1 + len(keep_chans),
    }


def row_instrs(instrs):
    """逐 `14` 槽的前缀区指令列表（`[(op, ops), ...]`，不含 `14` 自身）。

    归属口径与 `perf_rows` 一致：**上一条 `14` 之后 → 本槽 `14` 之前**的指令属本槽。
    """
    rows, cur = [], []
    for ins in instrs:
        if ins[1] == ROW:
            rows.append(cur)
            cur = []
        else:
            cur.append((ins[1], ins[3]))
    return rows


def images(state):
    """在屏/自带的图名集合（归一后），不含 `bgm`／`voice`。"""
    return {v for k, v in state.items() if _is_img_chan(k)}


def ev_name(state):
    return state.get('ev')


def classify(prod_own, prod_eff, orig_eff, script=None, slot=None):
    """本槽自带演出 vs 原版对齐行的**在屏**演出 → (extra, review, ev_extra)。

    * `extra`：本槽自带的 `st*`／`bg*` 显示是**多余演出**（原版在屏没有这张图），删。
      判据（容忍两版**通道号错位**，如原版 `bg01` ↔ Steam `bg02`）：
        图名 ∉ 原版在屏图名集合 ∧（原版该通道没有图 ∨ 原版该通道那张图在产物**别处**
        仍在屏）——后一条把「通道号错位、原图仍在屏」与「原版该通道是**另一张图**且
        产物没有」区分开：前者本图多余（删），后者属**取值不同**（不删，登记 review）。
    * `review`：其余差异（原版该通道是另一张图且产物没有 = different；原版在屏有、
      产物没有 = missing），逐条登记供人工裁定，不自动处置。
    * `ev_extra`：`ev` 通道的多余显示单列（CG 序列另有 `cg_seq_check.py` 专管）。

    `script` / `slot` 给了就按 **`slot_owner()`** 判槽归属：登记进
    `cg_site_rewrites.json` 的槽**整槽归 CG 线**，本机制不插手；其余槽按通道判
    （`st*`/`bg*` 全归本机制，含 CG 名图）。
    """
    o_img = images(orig_eff)
    p_img = images(prod_eff)
    extra, review, ev_extra = [], [], []
    own_by_cg = (script is not None and slot is not None
                 and slot_owner(script, slot) == 'cg')
    for chan, name in sorted((prod_own.get('display') or {}).items()):
        if name in o_img:
            continue                                  # 原版在屏也有这张图 ⇒ 不多余
        if is_sb_channel(chan):                       # `st*`/`bg*`，**不看图名**
            if own_by_cg:
                continue                              # 整槽归 CG 线
            if chan not in orig_eff or orig_eff[chan] in p_img:
                extra.append(chan)
            else:
                review.append({'kind': 'different', 'chan': chan,
                               'prod': name, 'orig': orig_eff.get(chan)})
        elif chan == 'ev':
            ev_extra.append(chan)
        # 其余（`bgm` 等非图像通道）不进本机制
    for chan in sorted(set(orig_eff) - set(prod_eff)):
        if _is_img_chan(chan) and orig_eff[chan] not in p_img:
            review.append({'kind': 'missing', 'chan': chan,
                           'prod': None, 'orig': orig_eff[chan]})
    return sorted(extra), review, sorted(ev_extra)


_QUIRKS = None


def _quirks():
    global _QUIRKS
    if _QUIRKS is None:
        p = os.path.join(ROOT, 'resource', 'carrier_quirks.json')
        out = {}
        if os.path.exists(p):
            for x in json.load(open(p, encoding='utf-8')).get('quirks', []):
                if x.get('kind') not in ('false_anchor', 'missing_seam'):
                    continue
                s = (x.get('mechanical') or {}).get('steam') or []
                if len(s) != 2:
                    continue
                out.setdefault(x['script'], set()).update(range(s[0], s[1] + 1))
        _QUIRKS = out
    return _QUIRKS


_ALIGN_FIX = None


def align_fixes():
    """`resource/align_fixes.json` —— 人工定案的逐槽对齐 → `{(脚本, steam 槽): 原版行|None}`。

    残余对齐评审的落地形态：机械可判的（承载图 anchor/match、语音自证、1:1 内插）不入本表；
    只有「承载图给不出映射 ∧ 语音自证失败 ∧ 缺口非 1:1」的槽才由人工定案写在这里。
    `None` ＝ 该槽无对应原版行（Steam 自写）⇒ 从对齐来源剔除。
    """
    global _ALIGN_FIX
    if _ALIGN_FIX is None:
        p = os.path.join(ROOT, 'resource', 'align_fixes.json')
        out = {}
        if os.path.exists(p):
            for sc, m in (json.load(open(p, encoding='utf-8')).get('fixes') or {}).items():
                for k, r in m.items():
                    out[(sc, int(k))] = (None if r is None else int(r))
        _ALIGN_FIX = out
    return _ALIGN_FIX


def align_map(script, carrier):
    """Steam 槽 → 原版行：承载图 `anchor`/`match` **等长**块线性内插。

    **剔除已知假锚/漏缝**：`resource/carrier_quirks.json` 里 `kind ∈ {false_anchor,
    missing_seam}` 的机械配对不得用作演出同步的对齐来源——机械配错会把**别的行**的演出
    搬过来。
    **人工定案优先**：`resource/align_fixes.json` 的条目覆盖推断值（`null` ＝ 剔除）。
    """
    s2o = {}
    for b in carrier[script]['blocks']:
        if b['kind'] not in ('anchor', 'match'):
            continue
        o, s = b.get('orig'), b.get('steam')
        if not o or not s or (o[1] - o[0]) != (s[1] - s[0]):
            continue
        for k in range(s[1] - s[0] + 1):
            s2o[s[0] + k] = o[0] + k
    for k in _quirks().get(script, ()):
        s2o.pop(k, None)
    for (sc, k), r in align_fixes().items():
        if sc != script:
            continue
        if r is None:
            s2o.pop(k, None)
        else:
            s2o[k] = r
    return s2o


def voice_align(s_own, o_own, s2o, override=False):
    """按**本槽自带语音号**校正/补齐 Steam 槽 → 原版行的对齐。

    语音号是**自证**的对位信号：整脚本内同号行唯一即可定案，且判定本身即「两侧语音号
    相等」这条可信度判据。两种用法：

    * `override=False`（缺省）：只给承载图**给不出映射**的槽（`ambiguous` 块中部）补对齐；
    * `override=True`：承载图给了映射、但该槽语音与映射到的原版行**不一致**且语音号在
      整脚本内唯一时，**以语音为准改写**该映射（承载图的机械锚可能是假锚，见
      `resource/carrier_quirks.json`）。

    找不到唯一同号行 ⇒ 保留原映射（`override` 时）或不补（否则）。
    返回补齐/校正后的 `{steam 槽: 原版行}`（新 dict，不改入参）。
    """
    by_voice = {}
    for i, r in enumerate(o_own):
        for v in (r.get('voice') or []):
            by_voice.setdefault(v, []).append(i)
    out = dict(s2o)
    for k, r in enumerate(s_own):
        vs = r.get('voice') or []
        if len(vs) != 1:
            continue
        cand = by_voice.get(vs[0]) or []
        if len(cand) != 1:
            continue
        cur = out.get(k)
        if cur is None:
            out[k] = cand[0]
        elif override and cur != cand[0] and vs[0] not in (o_own[cur].get('voice') or []):
            out[k] = cand[0]
    return out


def interp_align(s2o):
    """在两个**已对齐**槽之间补 1:1 缺口：两侧空档长度相等时逐槽内插。

    承载图的 `ambiguous` 块中部给不出映射，但若某个缺口两侧的「未对齐槽数」与
    「原版行数」相等，则该段是 1:1（只是机械锚没钉上）⇒ 逐槽内插。长度不等 ⇒ 不插
    （真缺口，交人工）。
    """
    ks = sorted(s2o)
    out = dict(s2o)
    for a, b in zip(ks, ks[1:]):
        gap_k = b - a - 1
        gap_r = s2o[b] - s2o[a] - 1
        if gap_k > 0 and gap_k == gap_r:
            for i in range(1, gap_k + 1):
                out[a + i] = s2o[a] + i
    return out


def product_sequence(drops, inserts, n_steam):
    """复现写盘器的产物槽序：`[('steam', k) | ('orig', r), ...]`。

    与 `tool/writer.rebuild_host`／`script/verify_sync.expected_sequence` 同口径
    （锚点已由计划器 normalize 到保留槽）。
    """
    by_anchor = {}
    for a, r0, r1 in inserts:
        by_anchor.setdefault(a, []).append((r0, r1))
    seq = []
    for r0, r1 in sorted(by_anchor.get(-1, [])):
        seq.extend(('orig', r) for r in range(r0, r1 + 1))
    drp = set(drops)
    for k in range(n_steam):
        if k not in drp:
            seq.append(('steam', k))
        for r0, r1 in sorted(by_anchor.get(k, [])):
            seq.extend(('orig', r) for r in range(r0, r1 + 1))
    return seq


def restored_scope(s_own, o_own, drops, inserts, n_steam):
    """逐 Steam 保留槽 k：k 设置的显示**是否在「还原演出在屏」的行上仍然在屏**。

    用于把演出同步**限制在还原范围内**：只有「还原内容在屏时也看得见」的 Steam 演出
    才做同步；否则两侧差属 Steam 与原版的版本差（如 AGE_010 前段的 `BG20B_01B/S`、
    立绘姿势差），不属还原范围（改动面收敛，见 doc/restoration-route.md §2）。
    """
    origin_src, setter = {}, {}
    out = {}
    for kind, idx in product_sequence(drops, inserts, n_steam):
        own = (s_own[idx] if kind == 'steam' else o_own[idx]).get('display') or {}
        for chan in own:
            origin_src[chan] = kind
            setter[chan] = idx if kind == 'steam' else None
        if any(v == 'orig' for v in origin_src.values()):
            for chan, src in origin_src.items():
                if src == 'steam' and setter[chan] is not None:
                    out[setter[chan]] = True
    return out


# ── 跨脚本接缝（seam）─────────────────────────────────────────────────────────
# 背景：`0x07 <脚本名>` 是跨脚本跳转，前序脚本末尾的在屏画面会被带进目标脚本
# （工程前提与实测缺陷形态见 doc/restoration-route.md §4「跨脚本接缝」）。
# 因此「某脚本第一行看到什么」取决于**谁跳进来**，
# 而单脚本视角（`row_setters`/`perf_rows` 从空屏起算）在结构上看不见这件事。
#
# 本项目已实测的缺陷形态：Steam 在被删 H 段的收场处新增了一幕 `st03`（全黑 PNG），
# 补丁把删掉的 A-1 整脚本补回后，该黑幕无人接管、一路盖住新补回的 HS 场景 ⇒ 黑屏。
#
# 判据（与处置动作的后果直接相关，不做「按图名/按引用数」之类的代理量）：
#   产物入场通道 = ∪ { 产物前序脚本末尾在屏通道 }
#   原版入场通道 = ∪ { 原版前序脚本末尾在屏通道 }
#   需清通道     = 产物入场通道 − 原版入场通道
# 清屏**幂等**（通道不在屏时清它是空操作）⇒ 多入口（剧情前序 / 回想列表）不需分来源。
JUMP = 0x07


def script_profile(instrs):
    """单脚本 → {'end': 末尾在屏状态, 'jumps': [0x07 目标名大写], 'put': 设过的通道}。

    `end` 只保留图像类通道（`ev`／`st*`／`bg*`），值已归一（与 `perf_rows` 同口径）。
    `put` 收集该脚本**碰过**的通道（显示或清屏，族级清屏展开到族名），
    用于「这个脚本会不会自己接管该通道」的判断。
    """
    ins = [_pair(x) for x in instrs]
    state, put = {}, set()
    jumps = []
    for op, ops in ins:
        if op == JUMP:
            s = _strs(ops)
            if s:
                jumps.append(s[0].upper())
            continue
        if op in DISPLAY:
            s = _strs(ops)
            if len(s) >= 2 and _is_img_chan(s[0]):
                state[s[0]] = norm_sprite(s[1])
                put.add(s[0])
        elif op == CLEAR:
            s = _strs(ops)
            if not s:
                continue
            ch = s[0]
            if ch in FAMILY:
                put |= {k for k in state if k.startswith(ch)}
                put.add(ch)
            else:
                put.add(ch)
            pop_clear(state, ch)
    return {'end': {k: v for k, v in state.items() if _is_img_chan(k)},
            'jumps': jumps, 'put': put}


def entry_channels(profiles, targets, orig=False):
    """逐目标脚本 → 其**各入场路径**的末尾在屏通道并集。

    `profiles` = {脚本名: script_profile(...)}；`targets` = 需要算的脚本名集合。
    只沿 `0x07` 边收集（`0x02`/`0x06` 是文件内跳转，不跨脚本）。
    """
    out = {t: {} for t in targets}
    for pre, p in profiles.items():
        for t in p['jumps']:
            if t not in out or t == pre:
                continue
            for chan, val in p['end'].items():
                out[t].setdefault(chan, set()).add(val)
    return out


def seam_clear(prod_profiles, orig_profiles, targets):
    """→ {目标脚本: [需清的通道, ...]}（`targets` 内每个脚本都出现，**空集也写**）。

    判据见本节抬头。空集也返回是关键：让「查过且为空」与「根本没查」在产物上可区分，
    否则下一批新增内容会以同样方式静默复发。
    """
    pc = entry_channels(prod_profiles, targets)
    oc = entry_channels(orig_profiles, targets, orig=True)
    out = {}
    for t in targets:
        out[t] = sorted(c for c in pc.get(t, {}) if c not in oc.get(t, {}))
    return out


def seam_rows(prod_profiles, orig_profiles, targets):
    """闸用：逐目标脚本给出**带两侧状态**的明细（不只计数）。"""
    pc = entry_channels(prod_profiles, targets)
    oc = entry_channels(orig_profiles, targets, orig=True)
    rows = []
    for t in sorted(targets):
        have, want = pc.get(t, {}), oc.get(t, {})
        rows.append({
            'script': t,
            'prod_entry': {k: sorted(v) for k, v in sorted(have.items())},
            'orig_entry': {k: sorted(v) for k, v in sorted(want.items())},
            'clear': sorted(c for c in have if c not in want),
            'extra_value': sorted(c for c in have if c in want and have[c] != want[c]),
        })
    return rows
