"""
《在这苍穹展翅》Steam 版内容恢复补丁安装器
If My Heart Had Wings Steam Edition - Content Restoration Patch Installer

安装说明：
1. 运行安装器，自动检测游戏路径
2. 或手动选择游戏根目录（包含 AdvHD.exe）
3. 确认安装

Installation:
1. Run the installer to auto-detect game path
2. Or manually select the game root directory (contains AdvHD.exe)
3. Confirm installation

交付条目形态（`payload/METADATA.json`，键 = 相对游戏根目录的交付路径，一律正斜杠）：
- merge：资源级合并。补丁档 = 交付名 + `_patch.arc`，按 `members` 记录的 **asset 成员
  顺序**重组「玩家原档 + 补丁档」⇒ 与 asset 逐字节一致。
- copy：整档覆盖。补丁档与交付路径同名（含玩家目录原本不存在的新档）。
- loose：裸文件目录（键 `RIO`），`files` = {相对路径: sha256}，逐个复制。

除键 `RIO` 外，每个键都当游戏根目录下的一个文件处理，所以 METADATA 只放可校验的交付
条目；非交付元信息（指纹、出处等）会让校验环节报「文件不存在」。
"""

import os
import sys
import shutil
import json
import hashlib
from pathlib import Path
import arcbuild

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass


def get_version():
    packed = Path(__file__).parent / 'VERSION'
    if packed.exists():
        return packed.read_text(encoding='utf-8').strip()
    dev = Path(__file__).parent.parent / 'VERSION'
    if dev.exists():
        return dev.read_text(encoding='utf-8').strip()
    return 'dev'


CURRENT_VERSION = get_version()
TARGET_APPID = '326480'
GAME_FOLDER_NAME = 'If My Heart Had Wings'
GAME_EXE = 'AdvHD.exe'

# 待处理清单的显示名（未列出的键按形态名显示）
LABELS = {
    'Rio.arc': '脚本还原+中文文本',
    'zh-CN/Rio.arc': '中文覆盖层(.lng+名牌表)',
    'Script.arc': '引擎 lua(门控与归档路由)',
    'GRAPHIC.arc': '分层立绘/图形',
    'SE.arc': '音效',
    'VOICE.arc': '语音',
    'CHIP2.arc': 'CG/立绘块',
    'CHIP3.arc': 'CG/立绘块',
    'CHIP4.arc': 'CG/立绘块',
    'CHIP5.arc': 'CG/立绘块',
    'CHIP6.arc': 'CG/立绘块',
    'PVOICE.arc': '后日谈语音(新增整档)',
    'PCHIP.arc': '后日谈图形(新增整档)',
}
KIND_LABELS = {'copy': '整档覆盖', 'merge': '资源级合并', 'loose': '裸文件'}
VARIANT_SEP = '#'
VARIANT_LABELS = {'fan': '羽翼汉化组译文'}


def split_variant(key):
    """METADATA 键 → (交付路径, 变体名)；无 `#` 即默认变体。"""
    if VARIANT_SEP in key:
        target, variant = key.split(VARIANT_SEP, 1)
        return target, variant
    return key, 'official'


def entry_target(key, info):
    return info.get('target') or split_variant(key)[0]


def entry_variant(key, info):
    return info.get('variant') or split_variant(key)[1]


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def entry_kind(info):
    return info.get('kind', 'merge')


def payload_path_for(payload_dir, key, info):
    """METADATA 键 → payload 内的补丁文件路径（与打包侧同一口径）。

    变体条目（`zh-CN/Rio.arc#fan`）的补丁文件名为 `<交付路径>.<变体名>`。
    """
    payload_dir = Path(payload_dir)
    target, variant = split_variant(key)
    if entry_kind(info) == 'merge':
        return payload_dir / (target[:-4] + '_patch.arc')
    if variant != 'official':
        return payload_dir / (target + '.' + variant)
    return payload_dir / target


def parse_vdf(vdf_path):
    """
    解析 Steam libraryfolders.vdf 文件
    VDF 格式类似 JSON，使用递归下降解析

    Returns:
        list: [(library_path, {appid: size, ...}), ...]
    """
    try:
        with open(vdf_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception:
        return []

    def tokenize(text):
        tokens = []
        i = 0
        while i < len(text):
            if text[i].isspace():
                i += 1
                continue
            if text[i] == '"':
                i += 1
                start = i
                while i < len(text) and text[i] != '"':
                    if text[i] == '\\' and i + 1 < len(text):
                        i += 2
                    else:
                        i += 1
                tokens.append(('STRING', text[start:i]))
                i += 1
            elif text[i] == '{':
                tokens.append(('LBRACE', '{'))
                i += 1
            elif text[i] == '}':
                tokens.append(('RBRACE', '}'))
                i += 1
            elif text[i:i + 2] == '//':
                while i < len(text) and text[i] != '\n':
                    i += 1
            else:
                i += 1
        return tokens

    def parse_dict(tokens, pos):
        result = {}
        while pos < len(tokens):
            token_type, token_value = tokens[pos]

            if token_type == 'RBRACE':
                return result, pos + 1
            elif token_type == 'STRING':
                key = token_value
                pos += 1

                if pos >= len(tokens):
                    break

                next_type, next_value = tokens[pos]

                if next_type == 'LBRACE':
                    pos += 1
                    value, pos = parse_dict(tokens, pos)
                    result[key] = value
                elif next_type == 'STRING':
                    result[key] = next_value
                    pos += 1
                else:
                    pos += 1
            else:
                pos += 1

        return result, pos

    tokens = tokenize(content)
    data, _ = parse_dict(tokens, 0)

    libraries = []
    if 'libraryfolders' not in data:
        return []

    libraryfolders = data['libraryfolders']
    for key, value in libraryfolders.items():
        if not isinstance(value, dict):
            continue
        if 'path' not in value or 'apps' not in value:
            continue

        library_path = value['path'].replace('\\\\', '\\')
        apps = value['apps'] if isinstance(value['apps'], dict) else {}
        libraries.append((library_path, apps))

    return libraries


def find_steam_game_path():
    """
    自动检测 Steam 游戏路径（仅 Windows）

    Returns:
        Path or None: 游戏路径，如果找不到则返回 None
    """
    if sys.platform != 'win32':
        return None

    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
        winreg.CloseKey(key)

        steam_path = Path(steam_path)
        libraryfolders_vdf = steam_path / "steamapps" / "libraryfolders.vdf"

        if not libraryfolders_vdf.exists():
            return None

        libraries = parse_vdf(libraryfolders_vdf)

        for library_path, apps in libraries:
            if TARGET_APPID in apps:
                game_path = Path(library_path) / "steamapps" / "common" / GAME_FOLDER_NAME
                if (game_path / GAME_EXE).exists():
                    return game_path

        return None

    except Exception as e:
        print(f"自动检测失败: {e}")
        return None


def merge_arc(game_arc_path, patch_arc_path, output_path, metadata_path=None, asset_name=None):
    """
    合并游戏原有的 arc 文件和补丁 arc 文件（资源级替换，按元数据指定的顺序）

    Args:
        game_arc_path: 游戏原有的 arc 文件路径
        patch_arc_path: 补丁 arc 文件路径
        output_path: 输出文件路径
        metadata_path: 元数据文件路径（JSON，包含成员顺序和变化信息）
        asset_name: asset 文件名（如 'CHIP2.arc'，用于查找元数据中对应的条目）
    """
    # 玩家原档不存在（补丁新增的整档）按空表处理
    if Path(game_arc_path).exists():
        game_members = {nb.decode('utf-16le'): (nb, d)
                        for nb, d in arcbuild.read_raw(str(game_arc_path))}
    else:
        game_members = {}

    patch_members = {nb.decode('utf-16le'): (nb, d)
                     for nb, d in arcbuild.read_raw(str(patch_arc_path))}

    metadata = {}
    if metadata_path and Path(metadata_path).exists() and asset_name:
        try:
            with open(metadata_path, 'r', encoding='utf-8') as f:
                all_metadata = json.load(f)
            metadata = all_metadata.get(asset_name, {})
        except Exception as e:
            print(f"    警告：无法读取元数据 {metadata_path}: {e}")

    merged = []
    target_members = metadata.get('members', [])
    deleted_count = sum(1 for m in target_members if isinstance(m, dict) and m.get('type') == 'deleted')

    if target_members:
        # 按元数据中的目标顺序重组
        # target_members 中的每个元素是 {"name": "...", "type": "keep|added|modified|deleted"}
        missing_members = []
        for member_info in target_members:
            if isinstance(member_info, dict):
                name = member_info.get('name')
                member_type = member_info.get('type', 'keep')
            else:
                # 兼容旧格式（直接是字符串）
                name = member_info
                member_type = 'keep'

            if not name:
                continue

            if member_type == 'deleted':
                # 已删除：不写入输出
                continue

            if member_type in ('added', 'modified'):
                # 新增或修改：优先用补丁版本，找不到则降级用原版
                if name in patch_members:
                    merged.append(patch_members[name])
                elif name in game_members:
                    merged.append(game_members[name])
                    missing_members.append((name, member_type, 'patch'))
                else:
                    missing_members.append((name, member_type, 'both'))
            else:  # 'keep'
                # 保持原版：优先用原版，找不到则用补丁版本
                if name in game_members:
                    merged.append(game_members[name])
                elif name in patch_members:
                    merged.append(patch_members[name])
                    missing_members.append((name, member_type, 'game'))
                else:
                    missing_members.append((name, member_type, 'both'))

        if missing_members:
            print(f"    警告：{len(missing_members)} 个成员未能在预期位置找到")
            for name, mtype, missing_from in missing_members:
                print(f"      - {name} (type={mtype}): {missing_from} 中不存在")
    else:
        # 降级方案：如果没有元数据，按游戏原顺序处理
        for name, (name_bytes, data) in game_members.items():
            if name in patch_members:
                merged.append(patch_members[name])
            else:
                merged.append((name_bytes, data))

        for name, (name_bytes, data) in patch_members.items():
            if name not in game_members:
                merged.append((name_bytes, data))

    arcbuild.write_arc(merged, str(output_path))

    return len(game_members), len(patch_members), deleted_count, len(merged)


def select_game_directory():
    """
    选择游戏目录

    Returns:
        Path or None: 游戏路径
    """
    print("=" * 60)
    print(f"《在这苍穹展翅》内容恢复补丁 {CURRENT_VERSION}")
    print("If My Heart Had Wings - Content Restoration Patch")
    print("=" * 60)
    print()

    print("正在检测游戏路径...")
    print("Detecting game path...")
    print()

    auto_path = find_steam_game_path()

    if auto_path:
        print(f"检测到游戏路径：")
        print(f"  {auto_path}")
        print()
        use_auto = input("使用此路径? (Y/n): ").strip().lower()
        if use_auto not in ['n', 'no']:
            return auto_path
        print()
    else:
        print("未能自动检测到游戏路径")
        print()

    print(f"请输入游戏根目录路径（包含 {GAME_EXE} 的目录）：")
    print(f"Please enter the game root directory path (contains {GAME_EXE}):")
    print()
    print("提示：")
    print(r"  1. 直接输入路径（如 E:\SteamLibrary\steamapps\common\If My Heart Had Wings）")
    print("  2. 输入 '.' 使用安装器所在目录")
    print("  3. 留空取消安装")
    print()

    user_input = input("路径 / Path: ").strip()

    if not user_input:
        return None

    if user_input == '.':
        return Path.cwd()

    user_input = user_input.strip('"').strip("'")

    game_path = Path(user_input)

    if not game_path.exists():
        print(f"错误：路径不存在 / Path does not exist: {game_path}")
        return None

    if not (game_path / GAME_EXE).exists():
        print(f"错误：该目录下未找到 {GAME_EXE}")
        print(f"Error: {GAME_EXE} not found in this directory")
        return None

    return game_path


def select_variant(metadata, preset=None):
    """询问要安装哪一版文本。无变体条目时直接返回 official。

    `preset` 给定时不询问（供 `--fan-text` 非交互使用）。
    """
    variants = sorted({entry_variant(k, i) for k, i in metadata.items() if i.get('optional')})
    if not variants:
        return 'official'
    if preset and preset in variants:
        return preset
    print()
    print("=" * 60)
    print("中文文本版本 / Chinese text variant")
    print("=" * 60)
    print("  1. 官方简体中文（默认）/ Official Simplified Chinese")
    for idx, name in enumerate(variants, start=2):
        print("  %d. %s" % (idx, VARIANT_LABELS.get(name, name)))
    ans = input("请选择 [1]: ").strip() or "1"
    if ans.isdigit() and 2 <= int(ans) < 2 + len(variants):
        return variants[int(ans) - 2]
    return 'official'


def find_payload_dir():
    """定位 `payload/`（含 METADATA.json 的那个）。

    顺序：exe 同级 → exe 同级 `_internal/`（PyInstaller 6 onedir）→
    `sys._MEIPASS`（旧版单文件安装器）→ 源码树的 `payload/`。
    返回 None 表示找不到，由调用方报错。
    """
    candidates = []
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates += [exe_dir / "payload", exe_dir / "_internal" / "payload"]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "payload")
    else:
        candidates.append(Path(__file__).resolve().parent.parent / "payload")
    for c in candidates:
        if (c / "METADATA.json").exists():
            return c
    return candidates[0] if candidates else None


def build_files_to_process(metadata, payload_dir, game_path, variant='official'):
    """METADATA → 待处理清单（name / game_path / patch_path / output_path / kind）。

    交付面由打包侧决定，不在此写死归档名单；loose 条目展开为逐文件。
    `variant` 选择可选变体（默认 `official` 官方中文，`fan` 为羽翼译文）。
    变体一律排在默认条目之后，保证「先写官方版、再覆盖成羽翼版」的顺序。
    """
    files_to_process = []
    order = sorted(metadata.items(),
                   key=lambda kv: (entry_variant(*kv) != 'official',
                                   kv[0].split(VARIANT_SEP)[0]))
    for key, info in order:
        kind = entry_kind(info)
        if info.get('optional') and entry_variant(key, info) != variant:
            continue
        if kind == 'loose':
            for rel in sorted(info['files']):
                files_to_process.append({
                    "name": f"{rel} (裸文件)",
                    "kind": kind,
                    "asset_name": key,
                    "game_path": game_path / rel,
                    "patch_path": payload_dir / rel,
                    "output_path": game_path / rel,
                })
            continue
        target = entry_target(key, info)
        label = LABELS.get(target, KIND_LABELS.get(kind, kind))
        if entry_variant(key, info) != 'official':
            label = VARIANT_LABELS.get(entry_variant(key, info), entry_variant(key, info))
        files_to_process.append({
            "name": f"{key} ({label})",
            "kind": kind,
            "asset_name": key,
            "game_path": game_path / target,
            "patch_path": payload_path_for(payload_dir, key, info),
            "output_path": game_path / target,
        })
    return files_to_process


def verify_installed(metadata, files_to_process, game_path):
    """按**实际安装清单**逐条校验，返回是否全部一致。

    同一目标可能有多条交付条目（官方版 + 可选变体）：以清单里**最后一条**为准——那才是
    真正写进去的那一版；变体未选中时清单里本来就没有它。因此不能直接遍历 METADATA，
    否则会拿官中哈希去比已被覆盖成羽翼版的文件，并把变体键当成字面文件名。
    """
    all_verified = True

    # 同一 output_path 只保留最后一条生效条目
    effective = {}
    for fi in files_to_process:
        if entry_kind(metadata[fi['asset_name']]) == 'loose':
            continue
        effective[str(fi['output_path'])] = fi

    # 裸文件不受变体影响，按 METADATA 逐条校验
    for asset_name, asset_info in metadata.items():
        if entry_kind(asset_info) != 'loose':
            continue
        for rel, expected_hash in sorted(asset_info['files'].items()):
            installed_path = game_path / rel
            if not installed_path.exists():
                print(f"  [FAIL] {rel}: 文件不存在")
                all_verified = False
                continue
            file_hash = file_sha256(installed_path)
            if file_hash == expected_hash:
                print(f"  [OK] {rel}")
            else:
                print(f"  [FAIL] {rel}: 哈希不匹配")
                print(f"    预期: {expected_hash}")
                print(f"    实际: {file_hash}")
                all_verified = False

    for path_str, fi in effective.items():
        asset_name = fi['asset_name']
        expected_hash = metadata[asset_name].get('checksum')
        installed_path = Path(path_str)
        label = path_str.replace('\\', '/')
        if installed_path.parts:
            try:
                label = str(installed_path.relative_to(game_path)).replace('\\', '/')
            except ValueError:
                pass
        variant = entry_variant(asset_name, metadata[asset_name])
        if variant != 'official':
            label = '%s（%s）' % (label, VARIANT_LABELS.get(variant, variant))

        if not installed_path.exists():
            print(f"  [FAIL] {label}: 文件不存在")
            all_verified = False
            continue
        file_hash = file_sha256(installed_path)
        if file_hash == expected_hash:
            print(f"  [OK] {label}")
        else:
            print(f"  [FAIL] {label}: 哈希不匹配")
            print(f"    预期: {expected_hash}")
            print(f"    实际: {file_hash}")
            all_verified = False
    return all_verified


def install():
    """执行安装"""

    game_path = select_game_directory()

    if not game_path:
        print("安装已取消")
        print("Installation cancelled")
        return False

    print()
    print("=" * 60)
    print(f"游戏目录: {game_path}")
    print("=" * 60)
    print()

    payload_dir = find_payload_dir()

    if payload_dir is None:
        print("错误：找不到 payload 目录 / payload directory not found")
        print("请把 exe 与 payload 目录放在同一层后重试")
        print("Keep the exe and the payload directory side by side, then retry.")
        return False

    metadata_path = payload_dir / "METADATA.json"
    if not metadata_path.exists():
        print(f"错误：找不到元数据文件")
        print(f"Error: METADATA.json not found")
        print(f"预期位置：{metadata_path}")
        return False

    with open(metadata_path, 'r', encoding='utf-8') as f:
        metadata = json.load(f)

    print("检测到补丁文件")
    print()

    variant = select_variant(metadata, preset=os.environ.get('IFMH_TEXT_VARIANT'))
    if variant != 'official':
        print()
        print("文本版本：%s" % VARIANT_LABELS.get(variant, variant))

    files_to_process = build_files_to_process(metadata, payload_dir, game_path, variant=variant)

    print("检查补丁文件...")
    for file_info in files_to_process:
        if not file_info["patch_path"].exists():
            print(f"错误：缺失补丁文件 {file_info['patch_path']}")
            print(f"Error: Missing patch file {file_info['patch_path']}")
            return False

        # 资源级合并要在玩家原档上重组，原档必须在位；
        # 整档覆盖（Rio.arc / zh-CN/Rio.arc / Script.arc）与新增档（PVOICE / PCHIP）不要求
        if file_info["kind"] == "merge" and not file_info["game_path"].exists():
            print(f"错误：游戏文件不存在 {file_info['game_path']}")
            print(f"Error: Game file not found {file_info['game_path']}")
            return False

    print("所有文件检查通过")
    print()

    print("即将安装内容恢复补丁，这将修改以下文件：")
    print("About to install the content restoration patch. The following files will be modified:")
    for file_info in files_to_process:
        print(f"  - {file_info['name']}")
    print()
    print("建议：安装前通过 Steam 验证游戏完整性以创建备份")
    print("Recommendation: Verify game integrity via Steam before installation to create a backup")
    print()

    confirm = input("确认安装? (Y/n): ").strip().lower()
    if confirm in ['n', 'no']:
        print("安装已取消")
        print("Installation cancelled")
        return False

    print()
    print("开始安装...")
    print()

    try:
        for file_info in files_to_process:
            print(f"处理 {file_info['name']}...")

            if file_info["kind"] == "merge":
                game_count, patch_count, deleted_count, merged_count = merge_arc(
                    file_info["game_path"],
                    file_info["patch_path"],
                    file_info["output_path"],
                    metadata_path,
                    file_info["asset_name"]
                )
                print(f"  原文件成员: {game_count}")
                print(f"  补丁成员: {patch_count}")
                print(f"  删除成员: {deleted_count}")
                print(f"  合并后成员: {merged_count}")
            else:
                file_info["output_path"].parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file_info["patch_path"], file_info["output_path"])
                print(f"  已覆盖: {file_info['output_path'].relative_to(game_path)}")

            print(f"{file_info['name']} 完成")
            print()

        print("验证安装文件...")

        all_verified = verify_installed(metadata, files_to_process, game_path)

        if not all_verified:
            print()
            print("=" * 60)
            print("验证失败：部分文件不正确")
            print("Verification failed: some files are incorrect")
            print("=" * 60)
            print()
            print("请按以下步骤恢复后重新安装：")
            print("Please follow these steps to recover and reinstall:")
            print()
            print("1. 打开 Steam，找到《在这苍穹展翅》(If My Heart Had Wings)")
            print("   Open Steam and find 'If My Heart Had Wings'")
            print()
            print("2. 右键点击游戏 -> 属性 -> 已安装文件 -> 校验游戏文件完整性")
            print("   Right-click game -> Properties -> Installed Files -> Verify integrity")
            print()
            print("3. 等待 Steam 完成验证和修复")
            print("   Wait for Steam to complete verification")
            print()
            print("4. 重新运行本安装程序")
            print("   Run this installer again")
            return False

        print()
        print("=" * 60)
        print("安装完成！")
        print("Installation completed!")
        print("=" * 60)
        print()
        print("现在可以启动游戏体验还原内容")
        print("You can now launch the game to experience the restored content")
        print()

        return True

    except Exception as e:
        print()
        print("=" * 60)
        print(f"安装失败：{e}")
        print(f"Installation failed: {e}")
        print("=" * 60)
        print()
        print("请通过 Steam 验证游戏完整性恢复原始文件")
        print("Please verify game integrity via Steam to restore original files")
        return False


if __name__ == "__main__":
    try:
        success = install()
        input("\n按任意键退出...")
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\n安装已取消")
        print("Installation cancelled")
        input("\n按任意键退出...")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n未预期的错误：{e}")
        print(f"Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        input("\n按任意键退出...")
        sys.exit(1)
