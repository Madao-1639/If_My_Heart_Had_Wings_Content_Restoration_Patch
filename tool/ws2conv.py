# -*- coding: utf-8 -*-
"""原版 WS2 → Steam WS2 编码转换（公共工序，本体线与 L4 共用）。

两版引擎各自带一张 256 项操作数格式表；本模块负责：
  1. 从原版 AdvHD.exe 提取原版格式表（自校验 entry[0x21]）；
  2. 按表线性解析原版脚本；
  3. 应用两版格式差（CONV，9 条）并重定基携带「解码流内绝对偏移」的跳转
     （0x01.a / 0x01.b / 0x02 / 0x06）；
  4. 用 Steam 表（tool/ws2dis.FORMATS）回读校验。

格式差依据 = 两版 256 项格式表**全量差分**：实质内容差恰 9 条，
其余差异为终止符 0xff 提取约定差或 Steam 独有新 opcode（原版脚本不会发出，
Steam 表回读会兜底拦截）。实测出现面见 convert_sl_ws2.py 的历史输出。

⚠️ 0x01.a/b、0x02、0x06 的目标值是**解码流内的绝对字节偏移**（真实 Steam 脚本
2116/2116 个可解析目标全部对齐到指令起点）；值为 0 表示「无此目标」，必须跳过。
`a != 0` 时优先于 `b`（引擎 sub_459DA0）。

⚠️ `tool/ws2dis.disassemble()` 的 `ok` 标志只校验尾部长度，查不出流中部失步，
不能当「可解析」凭证——一切以本模块 parse + Steam 表回读为准。
"""
import struct

from tool import ws2dis

ORIG_TABLE_OFF = 0x1212c0          # 原版 exe 内 256 项格式指针表的文件偏移

# ('mid1', n): 操作数倒数第 n 字节前插 1 字节 0x00
# ('end1', b): 操作数尾插 1 字节（b 为 None 时插 b'\x00'）
# ('end4', None): 操作数尾插 4 字节 0x00（f32 0.0）
CONV = {
    0x11: ('mid1', 4),
    0x14: ('end1', None),
    0x15: ('end1', None),
    0x16: ('end1', None),
    0x1c: ('end1', None),
    0x1e: ('end4', None),
    0x28: ('end4', None),
    0x35: ('end1', b'\x01'),
    0x56: ('end4', None),
}


def apply_conv(op, ops):
    """对单条原版指令应用两版操作数格式差（`CONV` 唯一实现）。"""
    rule = CONV.get(op)
    if rule is None:
        return ops
    kind, tail = rule
    if kind == 'mid1':
        assert len(ops) >= tail
        return ops[:-tail] + b'\x00' + ops[-tail:]
    if kind == 'end1':
        return ops + (tail if tail is not None else b'\x00')
    return ops + b'\x00\x00\x00\x00'

# op → 携带「解码流内绝对偏移」的 u32 字段在操作数内的偏移列表
REBASE_OPS = {0x01: (7, 11), 0x02: (0,), 0x06: (0,)}


# ── 跨引擎「参数来源掩码」归一（只改取值、不改长度；坐标偏移全不动）──────────
# `0x46`（即时设置图层 4 浮点参数）与 `0x47`（向动画组追加 6 浮点动画段）均带 1 字节
# 参数来源掩码 `mask`（字面量 vs 浮点变量表 `var[int(f)]`）。两版引擎位解释不等价：
# 原版 `1.0.2.1` 只测一次 `mask & 0x80`（整组开关，`0x00`/`0x80`）；Steam `1.7.2.3` 按
# `0x80 >> k` 逐浮点独立判定（`0x46` 4 位 `0x80..0x10`，全读变量=`0xf0`；`0x47` 6 位
# `0x80..0x04`，本作实测为 `0x00`/`0x10`/`0xc0`）。
# 原版 `0x80` 直接进 Steam 时，只有 `f0` 读变量表、其余浮点被误作字面量数值直接生效，
# 动画照跑但位置/缩放/透明度终点错乱且不报错。
# 语义与反汇编依据见 doc/engine-mechanics.md「动画组的工作机制与跨引擎标志换算」。

def norm_op46_flag(ops):
    """`0x46` 参数来源掩码：原版 `0x80`（整组读变量）→ Steam `0xf0`（f0..f3 逐位读变量，幂等）。

    操作数布局 `<通道>\\0` ＋ u16 prop ＋ **u8 mask** ＋ 4×f32（`tool/ws2fmt.txt` 的 `0x46`），
    所以 mask 在首个 NUL 之后的第 3 个字节。
    """
    i = ops.find(b'\x00')
    if 0 <= i and len(ops) > i + 3 and ops[i + 3] == 0x80:
        return ops[:i + 3] + b'\xf0' + ops[i + 4:]
    return ops


def norm_op47_flag(ops, last_drag_type):
    """`0x47` 动画段参数来源掩码：原版 `0x80` → Steam `0x10` / `0xc0`（幂等）。

    布局 `<通道>\\0` ＋ `<动画名>\\0` ＋ u16 prop ＋ u8 easing ＋ **u8 mask** ＋ 4×f32 ＋ …，
    所以 mask 在**第二个** NUL 之后第 5 个字节（`ws2fmt.txt` 的 `0x47 = 06 08 | 06 08 | 01 00 | 00 05…`）。

    Steam 逐参数判定 6 位（`f0..f3, duration, delay`）：原版 `prop=0`（跟随上一条 `0x45`
    `type=6`，前 3 项字面 `1.0`、仅 `f3` 读变量）⇒ `0x10`；`prop=1/2`（`f0/f1` 读变量）⇒ `0xc0`。
    全原版库中 `(prop, drag)` 仅出现 `(0,6)/(1,0)/(2,2)` 三组，按整脚本走 `norm_flags()` 100% 吻合。
    """
    i = ops.find(b'\x00')
    j = ops.find(b'\x00', i + 1) if i >= 0 else -1
    if j < 0 or len(ops) <= j + 4 or ops[j + 4] != 0x80:
        return ops
    return ops[:j + 4] + (b'\x10' if last_drag_type == 6 else b'\xc0') + ops[j + 5:]


def norm_flags(instrs):
    """整表标志字节归一（`0x46` + `0x47`，长度不变 ⇒ 偏移可直接沿用）。

    返回新的 `[(op, ops)]`；对已是 Steam 取值的流是恒等变换（幂等）。
    `0x47` 的取值依赖**流内前文**（上一条 `0x45` 的 type），所以必须整表走。
    """
    out = []
    drag = None
    for op, ops in instrs:
        if op == 0x46:
            ops = norm_op46_flag(ops)
        elif op == 0x45:
            k = ops.find(b'\x00')
            if k >= 0 and len(ops) >= k + 3:
                drag = int.from_bytes(ops[k + 1:k + 3], 'little', signed=True)
        elif op == 0x47:
            ops = norm_op47_flag(ops, drag)
        out.append((op, ops))
    return out


def load_orig_formats(orig_dir):
    """从原版 exe 提取 256 项操作数格式表，返回 {op: [type codes]}（不含 0xff）。"""
    from pathlib import Path
    b = (Path(orig_dir) / 'AdvHD.exe').read_bytes()
    e = struct.unpack_from('<I', b, 0x3c)[0]
    nsec = struct.unpack_from('<H', b, e + 6)[0]
    optsize = struct.unpack_from('<H', b, e + 20)[0]
    imagebase = struct.unpack_from('<I', b, e + 24 + 28)[0]
    secs = []
    off = e + 24 + optsize
    for i in range(nsec):
        _, vsize, vaddr, rawsize, rawoff = struct.unpack_from('<8sIIII', b, off + i * 40)
        secs.append((vaddr, max(vsize, rawsize), rawoff, rawsize))

    def va2off(va):
        rva = va - imagebase
        for vaddr, vsize, rawoff, rawsize in secs:
            if vaddr <= rva < vaddr + vsize:
                o = rawoff + (rva - vaddr)
                if o < rawoff + rawsize:
                    return o
        return None

    ptr21 = struct.unpack_from('<I', b, ORIG_TABLE_OFF + 4 * 0x21)[0]
    o21 = va2off(ptr21)
    assert b[o21:o21 + 6] == bytes([0x06, 0x08, 0x01, 0x01, 0x01, 0xff]), \
        '原版格式表基址校验失败: op21 @%#x' % ptr21

    fmts = {}
    for op in range(256):
        ptr = struct.unpack_from('<I', b, ORIG_TABLE_OFF + 4 * op)[0]
        if not ptr:
            continue
        o = va2off(ptr)
        assert o is not None, (op, hex(ptr))
        fmt = []
        i = 0
        while b[o + i] != 0xff:
            fmt.append(b[o + i])
            i += 1
        fmts[op] = fmt
    # 0x1b 的表项描述符抽取不全（只出 [0]，丢字符串字段）：原版脚本里
    # `1b 00 "好きです"` 这类带内嵌字符串的写法会让线性解析在字符串首字节上
    # 撞「tableless op」（CO1_016_A 首次触发；此前多数需解析脚本
    # 均不含 0x1b 故未暴露）。经验修补 = steam 侧 0x49 的形状加前导 u8
    # （[0,6,8,6,8,10,8]）；判据 = 全库 158 个 orig 脚本线性解析全部自洽
    # （0xff 恰收尾 + 8 字节尾）、其余脚本的 0x14 计数一个不变、CO1_016_A
    # 该串正确解出「好きです」（对应 steam 侧同位 "I like it"）。
    # 0x1b 仍无 CONV 规则 ⇒ 含 0x1b 的 orig span 不得进插入区间
    # （CO1_016_A 的 0x1b 在末行 span，正常还原不触及）。
    fmts[0x1b] = [0, 6, 8, 6, 8, 10, 8]
    return fmts


def parse(data, fmts):
    """按格式表线性解析。

    返回 (instrs, tail)：instrs = [(op, operand_bytes)]（含末尾 0xff），
    tail = 0xff 之后的 8 字节固定尾部（重建时必须原样附回）。
    """
    pos, instrs = 0, []
    n = len(data)
    while pos < n:
        op = data[pos]
        fmt = fmts.get(op)
        p = pos + 1
        if fmt is None:
            assert op == 0xff and n - pos == 9, 'unexpected tableless op %#x @%#x' % (op, pos)
            instrs.append((op, b''))
            return instrs, data[pos + 1:]
        i = 0
        m = len(fmt)
        while i < m:
            c = fmt[i]
            if c >= 0x80:
                break
            if c == 7:
                cnt = data[p]
                p += 1
                rep = fmt[i + 1]
                i += 2
                for _ in range(cnt):
                    if rep in ws2dis.STR_TYPES:
                        p += ws2dis._strlen(data, p) + 1
                    else:
                        p += ws2dis.TYPE_SIZE.get(rep, 0)
                continue
            if c in ws2dis.STR_TYPES:
                p += ws2dis._strlen(data, p)
            else:
                p += ws2dis.TYPE_SIZE.get(c, 0)
            i += 1
        instrs.append((op, data[pos + 1:p]))
        pos = p
        if op == 0xff:
            assert n - pos == 8, 'tail must be 8 bytes, got %d' % (n - pos)
            return instrs, data[pos:]
    raise AssertionError('parse ran off end without 0xff')


def convert(instrs):
    """应用格式差转换，并重定基块内跳转（跨块目标由调用方二次回写）。

    返回 [(op, ops)]。转换逐指令确定新尺寸，故先建「原偏移→新偏移」映射，
    再发出并把 0x01.a/0x01.b/0x02/0x06 的非零目标改写为块内新偏移。
    ⚠️ 目标若指向**本块之外**（如 H 场景退出口指向脚本尾），不在 orig_offs 里，
    会触发 assert —— 此类块必须由调用方拆分或改走 writer 的跨块回写。
    """
    def new_size(op, ops):
        rule = CONV.get(op)
        if rule is None:
            return 1 + len(ops)
        return 1 + len(ops) + (1 if rule[0] in ('mid1', 'end1') else 4)

    new_offs = {}
    orig_pos = new_pos = 0
    for op, ops in instrs:
        new_offs[orig_pos] = new_pos
        orig_pos += 1 + len(ops)
        new_pos += new_size(op, ops)

    out = []
    for op, ops in instrs:
        ops = apply_conv(op, ops)
        for k in REBASE_OPS.get(op, ()):
            v = struct.unpack_from('<I', ops, k)[0]
            if v == 0:
                continue
            assert v in new_offs, \
                'op %#x field %#x target %#x not at an instruction start' % (op, k, v)
            ops = ops[:k] + struct.pack('<I', new_offs[v]) + ops[k + 4:]
        out.append((op, ops))
    return out


def emit(instrs, tail):
    return b''.join(bytes([op]) + ops for op, ops in instrs) + tail


def convert_script(raw, orig_dir, steam_unlock=None):
    """整脚本转换（A-1 / SL 用）：原版编码字节 → Steam 编码字节，含回读校验。

    三步：
      ⓪ **解锁对归一**（`steam_unlock` 非空时）：原版编号空间的 `(A,B)` 不能照抄进
         Steam 侧（见 `tool/cgunlock.py`）——有同帧则改写成 Steam 的 `(A,B)`，
         原版独有帧则整对丢弃。丢弃会让后续指令前移，所以必须**在 `convert()` 之前**
         做，并把所有跳转目标按「被删字节数」前移，再交给 `convert()` 做格式转换与重定基。
      ① `convert()` 应用格式差并重定基；
      ② `norm_flags()` 归化 `0x46`/`0x47` 的跨引擎标志字节（长度不变，不影响偏移）。
    """
    from tool import ws2, cgunlock
    d = ws2.decode(raw)
    instrs, tail = parse(d, load_orig_formats(orig_dir))
    if steam_unlock:
        seq, p = [], 0
        for op, ops in instrs:
            seq.append((p, op, ops))
            p += 1 + len(ops)
        kept = cgunlock.rewrite_unlock_pairs(seq, steam_unlock)
        if len(kept) != len(seq):
            # 被丢弃的指令区间（按原始偏移累计），用于把跳转目标前移
            keep_off = {off for off, _op, _ops in kept}
            drops = []                     # [(原偏移, 长度)] 升序
            for off, op, ops in seq:
                if off not in keep_off:
                    drops.append((off, 1 + len(ops)))
            drop_ends = [off + ln for off, ln in drops]

            def shift(tgt):
                """原偏移 → 删对后的偏移（tgt 落在被删区间内则报错）。"""
                import bisect
                k = bisect.bisect_right(drop_ends, tgt)
                if k < len(drops) and drops[k][0] <= tgt < drop_ends[k]:
                    raise AssertionError(
                        'jump target %#x lands inside a dropped unlock pair' % tgt)
                return tgt - sum(ln for _off, ln in drops[:k])

            fixed = []
            for off, op, ops in kept:
                for koff in REBASE_OPS.get(op, ()):
                    if len(ops) < koff + 4:
                        continue
                    v = struct.unpack_from('<I', ops, koff)[0]
                    if v == 0:
                        continue
                    ops = ops[:koff] + struct.pack('<I', shift(v)) + ops[koff + 4:]
                fixed.append((op, ops))
            instrs = fixed
    conv = norm_flags(convert(instrs))
    out_decoded = emit(conv, tail)
    back, back_tail = parse(out_decoded, ws2dis.FORMATS)
    assert len(back) == len(conv), 'instruction count changed: %d -> %d' % (len(conv), len(back))
    assert [op for op, _ in back] == [op for op, _ in conv], 'opcode sequence changed'
    assert [ops for _, ops in back] == [ops for _, ops in conv], 'operand roundtrip mismatch'
    assert back_tail == tail, 'tail changed'
    starts = set()
    p = 0
    for op, ops in conv:
        starts.add(p)
        p += 1 + len(ops)
    for op, ops in conv:
        for k in REBASE_OPS.get(op, ()):
            v = struct.unpack_from('<I', ops, k)[0]
            if v == 0:
                continue
            assert v in starts, \
                'rebased target %#x (op %#x field %#x) not at instruction start' % (v, op, k)
    return ws2.encode(out_decoded)


# ── 脚本头部前缀插指令（跨脚本接缝的入口清屏用）──────────────────────────────
CLEAR_OP = 0x37


def insert_head_clear(decoded, chans):
    """在**解码流**最前面插入 `37 <通道>\0` 清屏，并把所有绝对偏移字段整体重定基。

    用途：跨脚本接缝的入口状态规范化（见 tool/perfsync.py「跨脚本接缝」）。清屏是
    **幂等**的（通道不在屏时清它是空操作），所以多入口（剧情前序／回想列表列表页）
    共用同一个前缀清屏不需要分来源；重复清只浪费 1 条指令，不影响画面。

    `decoded` 是**解码后**的 Steam 编码流（`convert_script` 的产物再 `ws2.decode`）。
    返回 `(new_decoded, n_rebased)`；`chans` 为空时原样返回。

    硬约束（调用方负责断言，本函数内部能查的都查了）：
      1. 重定基后每个非零目标都必须落在**指令起点**；
      2. 反汇编自洽；
      3. 末尾 8 字节尾表**不变**（`0x14`/`0x0f` 条数没变）；
      4. 只发 `0x37`，**不携带任何 `0x04` 成就钩子**（不新增成就触发点）。
    """
    chans = [c for c in (chans or [])]
    if not chans:
        return decoded, 0
    ins = b''.join(bytes([CLEAR_OP]) + c.encode('ascii') + b'\x00' for c in chans)
    n = len(ins)
    out = bytearray(ins + decoded)
    insts, _ok = ws2dis.disassemble(bytes(out))
    rebased = 0
    for off, op, sz, _ops in insts:
        ks = REBASE_OPS.get(op)
        if not ks:
            continue
        base = off + 1
        for k in ks:
            if sz - 1 < k + 4:
                continue
            v = struct.unpack_from('<I', out, base + k)[0]
            if v == 0:                     # 0 = 无此目标，必须跳过
                continue
            struct.pack_into('<I', out, base + k, v + n)
            rebased += 1
    new = bytes(out)
    # ── 自校验 ──
    insts2, ok2 = ws2dis.disassemble(new)
    assert ok2, 'insert_head_clear: 插入后反汇编不自洽'
    starts = {off for off, _op, _sz, _o in insts2}
    for off, op, sz, ops2 in insts2:
        for k in REBASE_OPS.get(op, ()):
            if sz - 1 < k + 4:
                continue
            v = struct.unpack_from('<I', ops2, k)[0]
            assert not v or v in starts, \
                'insert_head_clear: 重定基目标 %#x（op %#x @%#x）不落在指令起点' % (v, op, off)
    assert new[-8:] == decoded[-8:], 'insert_head_clear: 尾表被改动'
    assert sum(1 for _o, op, _s, _p in insts2 if op == 0x14) == \
           sum(1 for _o, op, _s, _p in ws2dis.disassemble(decoded)[0] if op == 0x14), \
        'insert_head_clear: 0x14 条数变化（.lng 对位会错）'
    return new, rebased


def _find_row_batches(insts, row):
    """定位第 `row` 条 `0x14` 前缀区内的全部 `0x64`…`0x65` 视觉批次范围。

    返回 `[(lo_idx, hi_idx), ...]`（均为 `insts` 列表下标）。不要求批内仅含 PNG/PNA
    （兼容 `0x35`/`0x3a` 视频图层批次），但要求 `0x64`/`0x65` 严格配对。
    """
    r, start, end = 0, 0, None
    for idx, (_off, op, _sz, _ops) in enumerate(insts):
        if op == 0x14:
            if r == row:
                end = idx
                break
            r += 1
            start = idx + 1
    assert end is not None, 'row %d 超出脚本 0x14 范围（共 %d 行）' % (row, r)
    batches, i = [], start
    while i < end:
        if insts[i][1] == 0x64:
            j = i + 1
            while j < end and insts[j][1] != 0x65:
                assert insts[j][1] != 0x64, 'row %d: 嵌套 0x64 @%d' % (row, j)
                j += 1
            assert j < end and insts[j][1] == 0x65, 'row %d: 0x64 @%d 未闭合' % (row, i)
            batches.append((i, j))
            i = j + 1
        else:
            i += 1
    return batches


def verify_batch_clear(decoded, row, batch_idx, chan, expect_displays=None):
    """核查目标行的第 `batch_idx` 个 `0x64`…`0x65` 批次已含 `0x37 <chan>\\0` 且锚点匹配。"""
    insts, ok = ws2dis.disassemble(decoded)
    assert ok, 'verify_batch_clear: 反汇编不自洽'
    batches = _find_row_batches(insts, row)
    assert 0 <= batch_idx < len(batches), \
        'row %d: batch_idx %d 越界（共 %d 批）' % (row, batch_idx, len(batches))
    lo, hi = batches[batch_idx]
    displays, clears = set(), set()
    for k in range(lo + 1, hi):
        _off, op, _sz, ops = insts[k]
        if op in (0x33, 0x34, 0x35):
            parts = ops.split(b'\x00')
            if len(parts) >= 2:
                displays.add((parts[0].decode('cp932', 'replace'),
                              parts[1].decode('cp932', 'replace').upper()))
        elif op == CLEAR_OP:
            clears.add(ops.split(b'\x00')[0].decode('cp932', 'replace'))
    for slot, fname in (expect_displays or ()):
        assert (slot, fname.upper()) in displays, \
            'row %d batch %d: 缺锚点显示 (%s, %s)，实有 %r' % (
                row, batch_idx, slot, fname, sorted(displays))
    return chan in clears


def insert_batch_clear(decoded, row, batch_idx, chan, expect_displays=None):
    """在解码流第 `row` 行第 `batch_idx` 个 `0x64`…`0x65` 批次尾前插入 `0x37 <chan>\\0`。

    幂等：该批次已含 `0x37 <chan>\\0` 时跳过并返回 `(decoded, 0, False)`。
    插入后对全脚本所有非零 `REBASE_OPS` 偏移（`>= ins_off`）重定基并做回读自校验：
      1. 反汇编自洽；2. 重定基目标落指令起点；3. 尾表与 `0x14` 条数不变；4. `verify_batch_clear` 通过。
    返回 `(new_decoded, n_rebased, applied)`。
    """
    if verify_batch_clear(decoded, row, batch_idx, chan, expect_displays=expect_displays):
        return decoded, 0, False
    insts, _ok = ws2dis.disassemble(decoded)
    orig_n14 = sum(1 for _o, op, _s, _p in insts if op == 0x14)
    lo, hi = _find_row_batches(insts, row)[batch_idx]
    # 插在紧邻 `0x65` 之前的批尾标记（`0x3e` / `0x66`）之前
    pos_idx = hi
    while pos_idx - 1 > lo and insts[pos_idx - 1][1] in (0x3e, 0x66):
        pos_idx -= 1
    ins_off = insts[pos_idx][0]
    ins_bytes = bytes([CLEAR_OP]) + chan.encode('ascii') + b'\x00'
    n = len(ins_bytes)
    out = bytearray(decoded[:ins_off] + ins_bytes + decoded[ins_off:])
    insts2, ok2 = ws2dis.disassemble(bytes(out))
    assert ok2, 'insert_batch_clear: 插入后反汇编不自洽'
    rebased = 0
    for off, op, sz, _ops in insts2:
        ks = REBASE_OPS.get(op)
        if not ks:
            continue
        base = off + 1
        for k in ks:
            if sz - 1 < k + 4:
                continue
            v = struct.unpack_from('<I', out, base + k)[0]
            if v >= ins_off:
                struct.pack_into('<I', out, base + k, v + n)
                rebased += 1
    new = bytes(out)
    insts3, ok3 = ws2dis.disassemble(new)
    assert ok3, 'insert_batch_clear: 重定基后反汇编不自洽'
    starts = {off for off, _op, _sz, _o in insts3}
    for off, op, sz, ops3 in insts3:
        for k in REBASE_OPS.get(op, ()):
            if sz - 1 < k + 4:
                continue
            v = struct.unpack_from('<I', ops3, k)[0]
            assert not v or v in starts, \
                'insert_batch_clear: 重定基目标 %#x（op %#x @%#x）不落在指令起点' % (v, op, off)
    assert new[-8:] == decoded[-8:], 'insert_batch_clear: 尾表被改动'
    assert sum(1 for _o, op, _s, _p in insts3 if op == 0x14) == orig_n14, \
        'insert_batch_clear: 0x14 条数变化（.lng 对位会错）'
    assert verify_batch_clear(new, row, batch_idx, chan, expect_displays=expect_displays), \
        'insert_batch_clear: 回读校验未命中 r%d b%d %s' % (row, batch_idx, chan)
    return new, rebased, True
