# 在这苍穹展翅 内容恢复补丁项目

## 项目目的

为 Steam 版游戏《在这苍穹展翅》（If My Heart Had Wings）制作内容恢复补丁，恢复被 Steam 版删除的原版内容，同时：

1. 保留 Steam 成就系统
2. 恢复完整被删内容
3. 改动面收敛（只改写**还原范围内**的内容；同名素材的内容差**一律整名覆盖**回原版，不保留 Steam 的和谐版画面，重编码噪声不动；Steam 那张实为原版另一帧副本（顶包）时**也不隔离改名**，只把**还原后仍保留的那一个显示调用点**改写成那一帧的原版名，判据见 `doc/resource-naming.md` §1–§3）

## 项目背景

### 已确认的技术挑战

- **同名不同内容冲突**：Steam 版与原版部分同名图片资源内容不同（已用 SHA256 验证），不能假设同名文件内容相同；处置**一律整名覆盖**（噪声不动，**没有隔离改名这条路线**），判定走五步图像比对，**尺寸差与体积差都不能作分类判据**，**「全库最近邻命中别的帧」也不构成号位复用**（放大裁切式和谐同样如此），**引用点数不作判据**（见 `doc/resource-naming.md` §2）
- **画面和谐改画不体现在文本差分里**：Steam 除删文本外，还在**保留下来的** CG 原图上改画以减少裸露——形态有两种：叠加遮挡重画（如给温泉场景人物补上浴巾）、**放大后裁掉裸露区域**（取景变化）。这类改动的两侧行数、跳转、语音 token 全一致，差分扫描完全看不见，只能靠图像比对（内容哈希筛 → 全分辨率逐像素 → 全库最近邻 → 放大裁切匹配 → 顶包确认与存活格核对）审计（见 `doc/resource-naming.md` §2）
- **内容删减不止表现为文件缺失**：除了 5 个脚本文件被完全移除外，至少 10 个仍存在的脚本文件内部被原地删减了大段对白，脚本首尾跳转结构未变——仅比较文件是否存在会严重低估删减范围
- **成就触发点与内容显示耦合**：Steam 版在几乎每一处 CG 显示指令后都插入了成就调用（已验证覆盖率 100%），还原内容时不能整体替换脚本，必须原样保留这些触发指令及其成就 id（保留纪律见 `doc/restoration-route.md` §2，验收项见 `doc/acceptance-criteria.md`「成就触发点完整性」）

以上均为直接对比 Steam 版归档（`backup/`）与原版发行版归档得出的实测结论，详见 `doc/` 目录。

## 素材来源

- Steam 版基线（只读参考）：`backup/`
- 原版发行版素材：见 `doc/restoration-targets.md` 中记录的路径
- 第三方补丁参考：见 `doc/restoration-targets.md`

## 文本变体（可选交付）

除官方中文版外，本补丁还交付一个**可选的羽翼汉化组译文变体**，安装时勾选：

- 产物：`asset/zh-CN/Rio.arc`（官方中文，默认）/ `asset/zh-CN/Rio.arc.fan`（羽翼译文）
- 构建：`script/build/build_patch.py` 阶段 A 产出官方版，阶段 B（`script/build/build_zh_fan.py`）只读阶段 A 产物派生羽翼版；
  构建时断言**两版差异只出现在 `.lng` 成员**
- 打包：`script/generate_payload.py` 多出一条 `zh-CN/Rio.arc#fan`（`optional` + `variant` + `target`）
- 安装：`tool/install.py` 按变体过滤交付清单；变体条目排在默认条目之后，先写官方版再覆盖成羽翼版
- 源码：`tool/zhslots.py`（槽位计划）、`tool/zhplanmap.py`（计划派生映射）；工单与合并脚本在 `script/zh/`；
  体检与闸在 `script/checks/zh_*.py`；6 张裁定表在 `resource/zh_align/`（[resource/README.md](resource/README.md)）；对齐口径与注音层在 [doc/script-text-extraction.md](doc/script-text-extraction.md) §6，验收在 [doc/acceptance-criteria.md](doc/acceptance-criteria.md)「羽翼文本变体」
- **文本层闸门失败只阻断羽翼变体，不阻断官方版发布**

## 工程约定

### 1. 文档同步要求

**任何大型修改都必须同步到对应专题文档**；同一知识以专题文档为唯一去处，不在别处复制正文：

| 改动内容 | 同步目标 |
|---|---|
| 文件格式、编解码与尾表 | `doc/file-formats.md` |
| 引擎机制认知（裸目录覆盖语义、`LAYER_ORDER` 行为等） | `doc/engine-mechanics.md` |
| PNA 图层命名与层序 | `doc/pna-resources.md` |
| 资源命名规则、同名冲突分类判据与处置方针 | `doc/resource-naming.md`（判定表字段口径同步 `resource/README.md`） |
| 还原范围、目标与判定标准 | `doc/restoration-targets.md` |
| 还原技术方案、调用链、流水线、交付打包与安装 | `doc/restoration-route.md`（交付打包安装另同步本文 §3「测试与发布流程」） |
| 脚本文本提取与语料流水线 | `doc/script-text-extraction.md` |
| 羽翼文本变体：产物侧对齐、拆格/注音层、工单流程 | `doc/script-text-extraction.md` §4.1–§4.2、§6 |
| 羽翼文本变体的裁定表结构与生产者/消费方 | `resource/README.md`「`resource/zh_align/`」 |
| 羽翼文本变体的验收闸与读数 | `doc/acceptance-criteria.md`「羽翼文本变体」 |
| 全量逐行通读的评审判据 | `doc/sem-review-protocol.md` |
| 验收标准 | `doc/acceptance-criteria.md` |
| 后日谈机制或改动点 | `doc/afterstory-mechanics.md` |
| 成就机制 | `doc/achievement-mechanics.md` |
| `resource/` 输入表、判定表生成脚本与人工定案表 | `resource/README.md`（表结构 + 生产者／消费方） |
| 新发现的问题与遗留项 | `doc/lessons-learned.md`（已沉淀进专题文档的结论不再写入条目） |

文档中标注了状态图例（✅ 已确认 / ⚠️ 部分确认 / ❓ 未知），修改前应先确认相关内容的当前状态，已确认的事实可直接使用，未确认的假设需要先验证再依赖。

**方针改动必须三处同步**：处置方针（怎么处置、名单从哪来、谁消费）改动时，**产出端脚本**（判据／生成脚本）、**入库表**（`resource/*.json`）、**消费端脚本**（计划器／写盘器）三处必须一起改；共用判据放单一公共模块，禁止各脚本各写一份。只改文档、或只改其中一两处，缺口是**静默**的（跳过不报错、产物照样生成），唯一能拦住的是**端到端断言**（如「覆盖名单数 ＝ 实际替换数」）。

**闸门要能验内容**：条数／长度／区间这类**结构量**对「内容被整体替换成占位符」结构性沉默。凡「产物要被玩家读到」的字段，闸门必须落在**内容面**（逐条非空、不含纯数字占位、无假名残留）。

**文档纪律**：

- 只写**最新结论、工作范围、目标、标准/方针/原则、分层与工程约定**；不写问题历史（时间、状态沿革、发现与裁决经过）与动态定位点（轮次、批次、行号、日期、脚本名）——结论被推翻时直接改写为新结论并删除旧表述，不留「上一版如何」。
- 不写过程叙述（逐轮进展、实测方法、一次性读数）；过程证据与逐轮记录一律放 `tmp/`（草稿区，不提交）；入库文档只保留可复用的判定规则。
- 落地状态只报现行：已落地的写成现行机制；未落地的以一句话标注「未落地」充当待办，不逐批记批次号与日期。
- 文档必须整行成段，**禁止按固定字符数自动换行**，不得拆散一个逻辑行。
- 条目过期即删，不迁就旧文字；`doc/lessons-learned.md` 的定位是**遗留问题台账 ＋ 零散结论**（性质类似 to-do），与各文档「待办」部分随定案及时清理——遗留项定案即删，结论沉淀进专题文档即从留档删除，同一遗留项不在多处重复登记。

### 2. 临时文件管理

**生成的临时文件存放在 `tmp/` 目录下，任务结束后清除**

临时文件包括但不限于：解码后的 WS2 脚本、提取的资源文件、中间处理结果、调试输出文件、一次性使用的工具脚本。

**清理原则**：

- 任务完成后立即清理 `tmp/` 目录
- 重要的中间结果应移动到 `releases/` 或其他持久化目录
- 不将临时文件提交到版本控制

**脚本存放规则**：

- **长期复用的工具**：放入 `tool/`（如 `arcbuild.py`、`ws2.py`、`pna.py`）
- **项目流程脚本**：放入 `script/`
- **一次性/临时脚本**：放入 `tmp/`（任务结束后删除）

### 3. 测试与发布流程

**测试阶段**：`asset/` 只含相对 `backup/` **有差异**的交付文件（无差异归档不进这里，测试时沿用游戏目录里 Steam 自带的那份）；**「有差异」含同名成员只换内容**（画面和谐覆盖不新增成员，只看字节是否等于原版）；测试时直接把 `asset/` 下的文件覆盖到游戏目录。

**发布阶段**：从 `asset/` 生成增量补丁到 `payload/`，三种交付形态＝**整档覆盖**（打包侧 `OVERWRITE` 名单里体量小的归档 + 玩家目录原本不存在的新档，补丁档与交付路径同名）、**资源级合并**（其余归档按成员表重组玩家原档；成员类型 `added`／`modified`／`keep`／`deleted`，其中 `modified` 就是**同名成员换内容**，安装期与 `added` 一样取补丁字节）、**裸文件**（`RIO/`）；制作安装器打包 `payload/` 内容。

**原则**：开发和测试使用完整文件（`asset/`），发布时才制作增量包（`payload/`）。

### 4. 脚本开发规范

**幂等性**：所有工具脚本必须支持重复运行；运行前检查"已满足则跳过"；不因重复运行产生错误结果。

**回读校验**：改写资源引用后必须回读验证；修改偏移指针后必须验证指向正确；生成归档后必须验证成员完整性（`tool/arcbuild.verify()`）。

**编码规范**：

- 归档成员名、脚本内资源名/对白：Shift-JIS 或 UTF-16LE（视具体字段，见 `doc/file-formats.md`）
- 控制台输出使用 ASCII，或对 stdout 做 UTF-8 reconfigure；解码出的日文/中文文本不要直接 print，先写入 UTF-8 文件再用文件查看工具核对，凡涉及原文的判读必须从 UTF-8 文件读，不得凭控制台乱码推测下结论
- 使用 NUL 前缀的精确替换模式改写脚本内的资源引用，不要用朴素字符串替换

### 5. 验收流程

每次重大修改后按 `doc/acceptance-criteria.md` 执行验收：归档完整性、调用链完整性、成就触发点完整性、资源配对正确性、改动面收敛核实、实机测试。

### 6. 备份策略

重要修改前必须备份归档（如 `X.arc.before_xxx`），记录备份时间和修改原因，验证备份文件完整性。

### 7. 版本控制

**不提交的文件**：`tmp/` 目录下的所有文件、备份文件（`*.before_*`）、临时输出文件（见 `.gitignore`）。

**必须提交的文件**：所有 Python 脚本、文档文件（`README.md` 和 `doc/` 下所有文件）、配置文件。

**发布链的入库边界**：二进制交付物（`asset/`、`payload/` 里的归档与裸脚本、`releases/` 安装器）**不进版本库**，一律由脚本按 `backup/` + `resource/` + 原版目录重建；安装器要可在版本库里复原，最小集合是 `VERSION`（版本号唯一来源，`script/pack.sh` 与 `tool/install.py` 都读它）、`resource/icon.ico`（安装包图标）、`payload/METADATA.json`（交付成员表与校验和，发布内容的唯一可读记录，也是可复现性闸比对的产物指纹）。

### 8. 安全要求

- 不修改 Steam 原版文件（仅读取用于对比），`backup/` 目录全程只读
- 验证所有输入文件的完整性
- 谨慎处理用户路径输入

## 技术栈

- **语言**：Python
- **编码**：Shift-JIS/UTF-16LE（游戏文件）、UTF-8（文档）
- **归档格式**：自定义 Arc 格式（8 字节头部 + 条目表，详见 `doc/file-formats.md`）
- **脚本格式**：WS2 二进制格式（rotate-6 混淆，详见 `doc/file-formats.md`）
- **资源格式**：PNA（图层容器）、PNG（背景/CG/立绘）、OGG（语音/音效/音乐）、Lua（引擎 UI 逻辑）

## 参考文档

- [README.md](README.md) - 项目概述
- [doc/file-formats.md](doc/file-formats.md) - 文件格式规范
- [doc/engine-mechanics.md](doc/engine-mechanics.md) - 引擎运行时机制
- [doc/achievement-mechanics.md](doc/achievement-mechanics.md) - 成就系统完整机制（背景资料）
- [doc/afterstory-mechanics.md](doc/afterstory-mechanics.md) - 后日谈机制
- [doc/resource-naming.md](doc/resource-naming.md) - 资源命名与号段规范（同名冲突的分类判据与处置）
- [doc/pna-resources.md](doc/pna-resources.md) - PNA 图层资源与命名规则
- [doc/restoration-targets.md](doc/restoration-targets.md) - 还原目标、范围分层、判定标准与工作范围
- [doc/restoration-route.md](doc/restoration-route.md) - 还原路线、差分标准、流水线与验收
- [doc/script-text-extraction.md](doc/script-text-extraction.md) - 脚本文本提取、民汉匹配，以及产物侧槽位对齐与注音层
- [doc/sem-review-protocol.md](doc/sem-review-protocol.md) - 全量逐行通读的评审判据与交付格式
- [doc/lessons-learned.md](doc/lessons-learned.md) - 问题记录
- [doc/acceptance-criteria.md](doc/acceptance-criteria.md) - 验收标准（含羽翼文本变体的 15 项闸与读数）
