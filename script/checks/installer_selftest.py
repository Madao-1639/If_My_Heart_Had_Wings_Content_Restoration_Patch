# -*- coding: utf-8 -*-
"""安装器自检：`payload/METADATA.json` ↔ `payload/` 文件 ↔ 安装期校验逻辑三者是否自洽。

    python script/checks/installer_selftest.py

不碰游戏目录：把 `copy` / `loose` 条目按「安装后会得到的样子」铺到临时目录，再跑
`tool/install.py::verify_installed()`。**逐变体各跑一遍**——官方版与羽翼文本共用同一个
交付路径（`zh-CN/Rio.arc`），校验必须以「安装清单里最后一条生效」为准，否则会拿官方版
哈希去比已被覆盖成羽翼版的文件，并把变体键 `zh-CN/Rio.arc#fan` 当成字面文件名。

`merge` 条目跳过一次（需要真实玩家原档才能重放；那条路由 `script/generate_payload.py`
的回读校验覆盖，判据是「重放 == asset 逐字节」）。

任一不过退出码 1。
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tool'), ROOT]

import install  # noqa: E402


def variants_of(metadata):
    """METADATA 里出现的所有变体（`official` 恒有）。"""
    out = {'official'}
    for key, info in metadata.items():
        out.add(install.entry_variant(key, info))
    return sorted(out)


def check_variant(metadata, payload_dir, variant, game_dir):
    """铺出「该变体安装后的样子」，再跑安装期校验。返回 (ok, 输出)。"""
    files = install.build_files_to_process(metadata, payload_dir, game_dir, variant=variant)
    for p in list(game_dir.rglob('*')):
        if p.is_file():
            p.unlink()
    # 只铺 copy / loose：merge 需要玩家原档，本自检不涉及
    for fi in files:
        if fi['kind'] == 'merge':
            continue
        fi['output_path'].parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fi['patch_path'], fi['output_path'])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok = install.verify_installed(
            metadata, [fi for fi in files if fi['kind'] != 'merge'], game_dir)
    return ok, buf.getvalue()


def check_payload_files(metadata, payload_dir):
    """清单引用的每个补丁文件都必须在 `payload/` 里。"""
    miss = []
    for key, info in metadata.items():
        if info.get('optional'):
            path = install.payload_path_for(payload_dir, key, info)
            if not path.exists():
                miss.append(str(path))
            continue
        if install.entry_kind(info) == 'loose':
            for rel in info['files']:
                if not (payload_dir / rel).exists():
                    miss.append(rel)
            continue
        path = install.payload_path_for(payload_dir, key, info)
        if not path.exists():
            miss.append(str(path))
    return miss


def main():
    payload_dir = Path(ROOT) / 'payload'
    metadata_path = payload_dir / 'METADATA.json'
    if not metadata_path.exists():
        print('[FAIL] 缺 %s（先跑 script/generate_payload.py）' % metadata_path)
        return 1
    metadata = json.loads(metadata_path.read_text(encoding='utf-8'))

    fails = []
    miss = check_payload_files(metadata, payload_dir)
    print('[%s] 清单引用的补丁文件全部在位（%d 个条目）'
          % ('PASS' if not miss else 'FAIL', len(metadata)))
    if miss:
        fails.append('补丁文件缺失 %d 个：%s' % (len(miss), miss[:5]))

    game_dir = Path(tempfile.mkdtemp())
    try:
        for variant in variants_of(metadata):
            ok, out = check_variant(metadata, payload_dir, variant, game_dir)
            bad = [ln.strip() for ln in out.splitlines() if ln.strip().startswith('[FAIL]')]
            print('[%s] 变体 %-8s 安装后校验（清单 %d 条）'
                  % ('PASS' if ok else 'FAIL', variant,
                     len(install.build_files_to_process(metadata, payload_dir, game_dir,
                                                       variant=variant))))
            for ln in bad[:5]:
                print('        ' + ln)
            if not ok:
                fails.append('变体 %s 校验未过：%s' % (variant, bad[:3]))
    finally:
        shutil.rmtree(game_dir, ignore_errors=True)

    print()
    if fails:
        print('[FAIL] %d 项' % len(fails))
        for f in fails:
            print('   - ' + f)
        return 1
    print('[PASS] 安装器自检通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
