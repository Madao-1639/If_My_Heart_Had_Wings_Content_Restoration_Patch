"""逐脚本中文语料的读取口径（`resource/fan_cn/{SCRIPT}.json`，idx → 中文文本）。

正式语料直接以 `resource/fan_cn/` 的逐脚本 JSON 入库维护；`.lng` 在构建时从这些
JSON 现做（`tool/lng.encode_lng`），不在仓库留档。

`load_texts` 刻意与 `tool.lng.parse_lng` 同形（按 idx 展开的列表，空洞为空串），
复检脚本换读取源不必改判定逻辑。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / 'resource' / 'fan_cn'
NOT_SCRIPT_FILES = {'NameTable'}


def script_names(root=DEFAULT_DIR):
    return sorted(p.stem for p in Path(root).glob('*.json')
                  if p.stem not in NOT_SCRIPT_FILES)


def load_map(name, root=DEFAULT_DIR):
    """单脚本 → {idx: 文本}。"""
    d = json.loads((Path(root) / f'{name}.json').read_text('utf-8'))
    return {int(k): v for k, v in d.items()}


def load_texts(name, root=DEFAULT_DIR):
    """单脚本 → 按 idx 展开的文本列表，空洞为空串。"""
    m = load_map(name, root)
    size = (max(m) + 1) if m else 0
    return [m.get(i, '') for i in range(size)]


def load_name_table(root=DEFAULT_DIR):
    """%LC<日文名> → 中文显示名。"""
    return json.loads((Path(root) / 'NameTable.json').read_text('utf-8'))
