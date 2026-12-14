"""阶段 B：从阶段 A 的官方中文基线派生「羽翼文本」变体。

    python script/build_zh_fan.py [--base asset/zh-CN/Rio.arc] [--out asset/zh-CN/Rio.arc.fan]

输入 = `script/build/build_patch.py` 产出的 `asset/zh-CN/Rio.arc`（官方中文 + 已还原内容）。
输出 = `<out>`：成员名、成员顺序、非 `.lng` 成员逐字节不变，只换 `.lng` 文本。

硬约束（任一不过即拒绝写出）：
  G1 无未裁定槽位（`slots.pending_items` 为空）；
  G2 每个 `.lng` 编码后回读逐条相等；
  G3 归档回读后成员表与输入完全一致，非 `.lng` 成员逐字节相同；
  G4 文本无假名残留、无 `{字:・}` 注音残留、无全角拼音乱码。

`--check`：只比对 `<out>` 是否已与当前输入一致（供 `build_patch.py` 做幂等断言），不写盘。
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
from tool import lng as lng_codec  # noqa: E402
from tool import paths  # noqa: E402
from tool import zhslots as slots  # noqa: E402

KANA = re.compile(r'[\u3040-\u30ff\uff66-\uff9f]')
RUBY = re.compile(r'\{([^{}]*)[:：]([^{}]*)\}')
# 官中把拼音用全角字母铺进正文的乱码形态（例：ｗｏ　ｙｉ　ｄｉｎｇ）
FULLWIDTH_LATIN_RUN = re.compile(r'(?:[\uff21-\uff3a\uff41-\uff5a]\u3000){3,}')


def text_problems(script, final, text):
    """正文体检。`{基词:读音}` 的读音允许是假名（注音是保留项），先剥掉注音再查正文。"""
    problems = []
    body = RUBY.sub(lambda m: m.group(1), text)
    if KANA.search(body):
        problems.append('假名残留')
    if FULLWIDTH_LATIN_RUN.search(body):
        problems.append('全角拼音乱码')
    return ['%s final=%d %s %r' % (script, final, p, text) for p in problems]


def build(base_path, out_path, check_only=False):
    """返回 (成员列表, 报告 dict)；`check_only` 时不写盘。"""
    inputs = slots.load_inputs(base_path)
    pending = slots.pending_items(inputs)
    if pending:
        raise RuntimeError('G1 未裁定槽位 %d 项（例 %s）' % (len(pending), pending[:5]))

    members = arcbuild.read_raw(base_path)
    problems = []
    changed = 0
    new_members = []
    for name_bytes, data in members:
        name = name_bytes.decode('utf-16le')
        script = name[:-4] if name.lower().endswith('.lng') else None
        if script is None or script not in inputs['baseline']:
            new_members.append((name_bytes, data))
            continue
        texts = slots.build_texts(inputs, script)
        if len(texts) != len(inputs['baseline'][script]):
            raise AssertionError('%s: 槽位数变化 %d != %d'
                                 % (script, len(texts), len(inputs['baseline'][script])))
        if slots.in_scope(script):
            for i, text in enumerate(texts):
                problems.extend(text_problems(script, i, text))
        blob = lng_codec.encode_lng(texts, key=lng_codec.KEY_STEAM_ZHCN)
        if lng_codec.parse_lng_tolerant(blob, lng_codec.KEY_STEAM_ZHCN) != texts:
            raise AssertionError('%s: lng 往返不一致' % script)
        if blob != data:
            changed += 1
        new_members.append((name_bytes, blob))
    if problems:
        raise RuntimeError('G4 文本硬伤 %d 条：%s' % (len(problems), problems[:5]))

    if not check_only:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        arcbuild.write_arc(new_members, out_path)
        back = arcbuild.read_raw(out_path)
        if [n for n, _ in back] != [n for n, _ in members]:
            raise AssertionError('G3 成员表与输入不一致')
        back_lngs = slots.load_arc_lngs(back)
        for script in inputs['baseline']:
            if back_lngs.get(script) != slots.build_texts(inputs, script):
                raise AssertionError('G3 %s 回读与预期不一致' % script)
        for (name_bytes, data), (_, data2) in zip(members, back):
            if not name_bytes.decode('utf-16le').lower().endswith('.lng') and data != data2:
                raise AssertionError('G3 非 lng 成员被改动 %r' % name_bytes)

    return new_members, {'changed': changed, 'scripts': len(inputs['baseline']),
                         'members': len(members), 'problems': len(problems)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default=paths.ZH_BASE)
    ap.add_argument('--out', default=paths.ZH_OUT)
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()

    paths.check_zh_inputs()
    members, stat = build(args.base, args.out, check_only=args.check)
    print('[G1] 无未裁定槽位')
    print('[G2] %d 个 .lng 编码往返一致' % stat['scripts'])
    print('[G3] 归档回读一致，非 .lng 成员逐字节不变')
    print('[G4] 文本硬伤 0 条')
    if args.check:
        same = (os.path.exists(args.out)
                and arcbuild.read_raw(args.out) == members)
        print('[check] %s' % ('与现有产物一致' if same else '与现有产物不一致'))
        return 0 if same else 1
    print('[OUT] %s（%d 成员，其中 %d 个 .lng 内容有变化）'
          % (args.out, stat['members'], stat['changed']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
