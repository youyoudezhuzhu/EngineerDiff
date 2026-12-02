# EngineerDiff 项目交接文件

> 面向后续接手人：读完本文件应能独立运行、测试、构建、发布本项目，并理解关键设计约定与历史踩坑。
>
> 最后更新：2026-12-02 · 当前版本：**桌面 / 网页统一 1.3.2**（已发布 v1.3.2）

---

## 1. 项目一句话

EngineerDiff 是一个**纯本地、不上传文件**的工程文件差异比较工具，有两条产品线：

| 产品线 | 入口 | 地址 / 产物 | 说明 |
|---|---|---|---|
| **桌面版** | Python + PySide6（Windows x64） | [GitHub Releases](https://github.com/youyoudezhuzhu/EngineerDiff/releases/latest) | TXT/CSV/Excel/图片 OCR，功能最全 |
| **网页版** | 静态站点（无构建步骤） | <https://youyoudezhuzhu.github.io/EngineerDiff/> | TXT/CSV/Excel + 批量，手机可看、PWA 离线，无 OCR |

两者共用同一套比较语义（差异 id、标题、详情、字符区间一致），网页版由桌面版引擎逐行移植而来，并用自动化测试保证结果一致。

---

## 2. 仓库与线上地址

- GitHub 仓库：<https://github.com/youyoudezhuzhu/EngineerDiff>（public，账号 `youyoudezhuzhu`）
- 默认分支：`master`（历史原因不是 main；CI 两个分支都覆盖）
- GitHub Pages：<https://youyoudezhuzhu.github.io/EngineerDiff/>（`build_type: workflow`，由 `.github/workflows/pages.yml` 部署）
- 本地仓库路径：`/vol1/@appdata/deepseek.harness/home/定值版本号对比工具/engineerdiff`

**发布凭据**：令牌在 `/root/.gh_token`（classic token，需 `repo` + `workflow` 作用域）。推送统一用 skill 脚本，不要手写带 token 的 URL：

```bash
/vol1/@appdata/deepseek.harness/dsh-data/skills/github-publish/bin/gh-publish.sh \
  --repo youyoudezhuzhu/EngineerDiff --dir "<本地仓库路径>"
```

> 硬性约定：令牌绝不回显、不写入 `.git/config`、不进命令行参数；仓库里 `.gitignore` 已覆盖敏感文件。

---

## 3. 当前状态

- 1.3.2 已发布：`master` HEAD = `0d5a60c`，tag `v1.3.2`；Windows CI 构建、便携 ZIP
  解压自检与 Release 发布均成功。
- 最新已发布 Release：`v1.3.2`，资产为 `EngineerDiff-1.3.2-portable-win64.zip` 与
  `sha256sums.txt`；发布流程只产便携版。
- 桌面版已加入检查更新 / 下载 / 校验 SHA-256 / 原地替换的在线更新链路，并新增更新测试。
- 网页版线上已部署 1.3.2（`WEB_VERSION = '1.3.2'`，`sw.js` 缓存 `engineerdiff-web-v4`）。
- 已知未完成项见第 10 节。

---

## 4. 目录结构导览

```
engineerdiff/
├── README.md                 # 项目主页（含网页版入口）
├── HANDOVER.md               # 本文件
├── LICENSE                   # MIT
├── pyproject.toml            # 桌面版元数据/依赖/入口，version=1.3.2
├── requirements*.txt         # 锁定依赖（PySide6 6.8.1 / Pillow 11.1.0 / OCR 等）
├── src/engineerdiff/
│   ├── version.py            # 版本号与标题（唯一真源）
│   ├── app.py                # CLI / --self-test / 启动
│   ├── models.py             # 统一差异模型（DiffItem/Sheet/Workbook...）
│   ├── compare.py            # 总调度
│   ├── file_loader.py        # 文件类型分派
│   ├── batch.py              # 批量比较（或语义合并）
│   ├── textdiff/engine.py    # 文本行/字符级差异引擎
│   ├── spreadsheet/          # loader.py / engine.py / csv_parser.py
│   ├── ocr/                  # engine.py / cache.py（RapidOCR）
│   ├── image/                # engine.py / matcher.py（ORB + 文字锚点）
│   ├── ui/                   # main_window / grid_view / text_view / batch_dialog 等
│   └── resources/            # 图标 png/ico
├── web/                      # 网页版（见第 6 节）
├── tests/                    # 桌面 pytest（含 OCR/GUI/更新逻辑）
├── docs/                     # 用户手册/架构/限制/UI 契约/OCR 性能/网页版说明
├── scripts/                  # 构建、图标、许可、OCR 基准、自检
├── packaging/                # PyInstaller spec / 版本资源 / 内置许可证
├── samples/                  # 文本/CSV/Excel/图片 示例文件
├── release/                  # 构建产物（.gitignore 忽略，不入库）
└── .github/workflows/
    ├── build-windows.yml     # Windows x64 便携包构建 + 解压冒烟 + Release
    └── pages.yml             # 网页测试 + Pages 部署
```

---

## 5. 桌面版

### 5.1 功能范围

- TXT / CSV：编码自动识别（UTF-8/BOM、UTF-16、GB18030），行级对齐 + 字符级标红；
- XLS / XLSX：按 Sheet 名称精确配对、严格坐标比较、公式表达式/缓存值两种模式、数值容差、合并单元格、仅单侧 Sheet；
- PNG / JPG / JPEG / BMP：内置 RapidOCR + ONNX Runtime，跨尺寸/位置/缩放匹配文字，在原截图叠加红/橙框；
- 批量比较：一个基准 + 多候选，“任意文件不同即标红”的矩阵（或语义），Excel 按 Sheet 分组折叠；
- Fluent 2 界面：单文件/批量顶部导航、浅色/深色/跟随系统、原生标题栏；
- 交互：拖入即比较、滚轮横向滚动、列宽行高拖动、Sheet 标签滚动/拖动、F7/F8 差异导航、Ctrl+V 粘贴截图。

### 5.2 环境与运行

需要 Python 3.11 + Windows（GUI）。开发机器 Linux 上用 `QT_QPA_PLATFORM=offscreen` 跑测试。

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pip install -e . --no-deps
.venv/bin/python -m engineerdiff              # 启动 GUI
.venv/bin/python -m engineerdiff --self-test  # 无界面自检
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

CLI 参数见 `src/engineerdiff/app.py`：`--version`、`--self-test`、`--self-test-report <path>`、`--left`、`--right`。

### 5.3 构建与产物

在 Windows 上执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

产物在 `release/`：`EngineerDiff-<version>-portable-win64.zip`，并生成 `sha256sums.txt`、自检报告、`verify-bundle.json`。桌面版**不再构建安装包**。

**发布流程**：打 tag `v<version>`（必须与 `version.py` / `pyproject.toml` / `version_info.txt` / `web/js/app.js` 完全一致）推送后 CI 自动发 Release。注意：普通 push 触发的 tag 流水线若与手动 tag 流水线重复，需取消其中一个，避免重复 Release。

### 5.4 版本同步清单（改版本号时逐项更新）

1. `src/engineerdiff/version.py` → `__version__`
2. `pyproject.toml` → `[project].version`
3. `packaging/version_info.txt` → `filevers` / `prodvers` / `StringStruct` 版本串
4. `web/js/app.js` → `WEB_VERSION`（`scripts/check_spec.py` 会校验一致）
5. `README.md` / `docs/user-guide.md` 里的下载文件名
6. 改动 `web/` 资源后提升 `web/sw.js` 的 `CACHE`

### 5.5 检查更新与在线更新

- 核心：`src/engineerdiff/update.py`；UI：`ui/update_dialog.py`，入口在设置对话框、关于对话框和标题栏更新提示。
- 版本检查：优先读取 `https://github.com/<repo>/releases/latest` 的 302 `Location` 得到 tag（不占 API 限额），失败再走 GitHub API。
- 资产约定：`EngineerDiff-<version>-portable-win64.zip` + `sha256sums.txt`。
- 安全：下载后校验 SHA-256；`safe_extract` 拒绝路径穿越、符号链接与超限文件；解压后必须存在 `EngineerDiff.exe` 与 `_internal`。
- 安装：仅打包版（`sys.frozen`）可用；启动 PowerShell 等待当前 PID 退出 → 备份 exe 与 `_internal` → 复制 → 失败回滚 → 重启；便携包为扁平结构，可原地替换。
- 设置项：`general/auto_check_updates`，默认开；启动后 1.5 秒检查一次（仅打包版）。

---

## 6. 网页版

### 6.1 范围与限制

移植了桌面版的 TXT/CSV/Excel + 批量比较与界面操作；**刻意不做 OCR/图片**（浏览器 WASM 慢 3–8 倍且 GitHub Pages 无法设置 COOP/COEP 头）。完整对照表见 `docs/web-version.md`。

### 6.2 本地运行与测试

```bash
python -m http.server 8765 --directory web     # 打开 http://localhost:8765/
node --test web/tests/*.test.mjs               # 需要 Node 20+ 与 python3
```

网页测试依赖桌面版 Python 引擎做“黄金对照”：`web/tests/reference/*.py` 调用 `src/engineerdiff`，表格用例另需 `openpyxl`、`xlrd`（`python3 -m pip install openpyxl xlrd`）。测试要求两边的差异 id / 标题 / 详情 / 字符 span 完全一致。

### 6.3 关键实现映射

| 网页模块 | 对应桌面实现 | 说明 |
|---|---|---|
| `js/seqmatcher.js` | Python `difflib.SequenceMatcher` | autojunk 阈值、opcode 序列一致 |
| `js/textdiff.js` | `textdiff/engine.py` | 编码探测、替换块 DP（相似度 −0.30）、字符 span |
| `js/workbook.js` | `spreadsheet/loader.py` + `csv_parser.py` | SheetJS 读 XLS/XLSX + CSV 解析；XML 补救无缓存公式 |
| `js/sheetcompare.js` | `spreadsheet/engine.py` | 严格坐标、公式/值、容差、合并单元格 |
| `js/batch.js` | `batch.py` | 差异键、或语义合并、基准填充 |
| `js/gridview.js` / `textview.js` | `ui/grid_view.py` / `text_view.py` | Canvas 自绘 / 窗口化渲染 |

第三方：`web/vendor/xlsx.full.min.js` 为 SheetJS 0.20.3（Apache-2.0，许可证在 `vendor/LICENSE.sheetjs`），原样内置供离线使用。

### 6.4 部署

- `.github/workflows/pages.yml`：push 到 `master`/`main` 且改动 `web/**` 时，先跑 8 项一致性测试，再把 `web/` 发布到 Pages。
- 手动改了前端资源后，**必须同步提升 `web/sw.js` 的 `CACHE` 版本号**（当前 `engineerdiff-web-v4`），否则用户命中旧缓存。
- Pages URL：<https://youyoudezhuzhu.github.io/EngineerDiff/>（若 404，用 GitHub API `POST /repos/{owner}/{repo}/pages` 以 `build_type: workflow` 启用）。

### 6.5 手机适配要点（1.3.1 修复）

手机端不能固定视口：`body` 必须允许纵向滚动，结果区给固定高度（`68dvh`），工具栏单行横向滚动，顶栏/状态栏 sticky。历史 bug：早期 `body{height:100dvh;overflow:hidden}` 导致 20:9/21:9 上结果表格只剩 246px 且无法下拉。改动这块 CSS 后务必用 360×800 与 400×933 视口实测滚动到底。

### 6.6 1.3.2 网页版 UI 修复

- 交换按钮改为位于 A/B 两卡之间的居中胶囊（带“交换左右”文字），不再悬浮在卡片角落；
- 禁用主按钮改为灰底深字，不再出现浅蓝底白字难读；
- 批量页标题操作区允许换行，按钮高度提升到 36px；触屏逐项移除按钮常显；
- 批量页空列表收缩为内容高度，避免手机上空占大半屏；
- 状态栏版本号更新为 `网页版 1.3.2`；`sw.js` 缓存升到 `engineerdiff-web-v4`。

---

## 7. CI / 测试要点

| 工作流 | 触发 | 关键步骤 |
|---|---|---|
| `build-windows.yml` | push/PR/tag v*/手动 | 依赖断言 → check_spec → pytest(123) → PyInstaller onedir → bundle 自检 → **便携 zip 解压/自检冒烟** → artifact → (tag 时) Release |
| `pages.yml` | push master/main（改 web） | node 一致性测试 → Pages 部署 |

- Windows runner 固定 `windows-2022`；不再依赖 Inno Setup。
- OCR 模型必须随包内置（3 个 ONNX），禁止运行时联网下载；`scripts/check_deps.py` 强制单一 OpenCV 发行包（只装 `opencv-python==4.10.0.84`，不要装 headless）。
- 自检报告必须来自打包产物（`frozen=true`）且检查项 ≥5。

---

## 8. 关键约定与踩坑（不要重复试错）

1. **标题栏**：`version.WINDOW_TITLE` + `theme.set_native_title()`（Win32 `SetWindowTextW`）在 `showEvent` 强制刷新；不要调用 `setApplicationDisplayName`，否则标题被追加成 “EngineerDiff by jzh - ...”。
2. **品牌文案**：用户要求 README / Release Notes **不要写 “by jzh”**；桌面原生窗口标题保留 `by jzh`。About 页只显示图标 + GitHub 链接，不显示 “ED” 文字。
3. **CSV/OCR 缓存键**：Windows 路径不能含 `:`，缓存键用 `f"{profile}-{digest}"`。
4. **QEvent 导入**：`grid_view.py` / `text_view.py` 的 `viewportEvent` 需要 `from PySide6.QtCore import QEvent`，曾因此 CI 失败。
5. **模态对话框**：自动化/offscreen 环境避免弹出 `QMessageBox`，否则 pytest 挂起。
6. **GitHub 下载大文件**：artifact 下载易截断，用 `curl -L --fail --retry 10 --retry-delay 3 --retry-all-errors --max-time 900`。
7. **git push**：必须用 `gh-publish.sh`，直接 push 无凭据会失败。
8. **仓库改名**：旧名 `engineerdiff` 仍会 301 重定向到 `EngineerDiff`，API 用 `curl -L`，并以响应 `full_name` 为准。
9. **图标生成**：`scripts/make_icons.py` 从 `assets/engineerdiff-icon-source.png` 方块居中裁剪 + 20% 圆角，ICO 用 `base.save(format="ICO", sizes=...)`（不要用 `append_images`，否则只有 16×16）。
10. **批量 baseline 拖拽**：用应用级事件过滤器 + `_inside_zone` 判定，BaselineCombo 隐藏。
11. **SheetJS 无缓存公式**：SheetJS 会丢弃“有公式但 `<v/>` 为空”的单元格，`web/js/workbook.js` 的 `recoverFormulaOnlyCells()` 从 `bookFiles` 原始 XML（含 `s:` 命名空间）补救，否则公式模式下漏报。
12. **在线更新只针对便携包**：zip 根目录必须保持 `EngineerDiff.exe` + `_internal` 扁平结构；若改为套一层目录或换 onefile，替换逻辑需同步修改。自更新仅允许 `sys.frozen` 的 Windows 打包版，源码运行会拒绝。
13. **GitHub Release 资产命名**：更新器按 `EngineerDiff-<version>-portable-win64.zip` 与 `sha256sums.txt` 拼接 URL；改名会导致“发现新版本但下载 404”。
14. **更新替换期间文件锁**：Windows 下 exe/`_internal` 被进程占用时无法覆盖；必须先退出应用，PowerShell 脚本会等待 PID 消失再复制。

---

## 9. 日常操作速查

```bash
# 桌面测试
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q

# 网页测试
node --test web/tests/*.test.mjs

# 本地看网页
python -m http.server 8765 --directory web

# 打包校验（不构建）
.venv/bin/python scripts/check_spec.py

# 推送
/vol1/@appdata/deepseek.harness/dsh-data/skills/github-publish/bin/gh-publish.sh \
  --repo youyoudezhuzhu/EngineerDiff --dir "$(pwd)"

# 查看 CI
TOK=$(cat /root/.gh_token)
curl -sS -H "Authorization: Bearer $TOK" \
  https://api.github.com/repos/youyoudezhuzhu/EngineerDiff/actions/runs
```

---

## 10. 待办 / 已知未完成

- [ ] **网页版 OCR / 图片**：按用户决定暂不做；若未来要做，需评估 WASM 性能与 COOP/COEP（GitHub Pages 无法设置，需改托管方案）。
- [ ] **网页版大文件**：建议单文件 ≤50 MB / 5 万行；超大 Excel 会截断并提示（与桌面版上限一致）。
- [x] **发布 1.3.2**：已提交 `0d5a60c`、打 tag `v1.3.2`；Windows CI 便携包构建、解压自检与 Release 发布均成功。
- [ ] **代码签名**：便携 exe 未做 EV 签名，`docs/code-signing.md` / `docs/windows-defender.md` 记录了 SmartScreen/Defender 处理办法。
- [ ] **Release Notes**：历史 v1.2.0–v1.2.3 的 “by jzh” 已移除；新建 Release 时沿用无 “by jzh” 的文案风格。
- [ ] **网页缓存**：每次改 `web/` 资源记得提升 `sw.js` 的 `CACHE` 版本（本次已升至 v4）。
- [x] **版本同步**：桌面与网页统一为 1.3.2，`scripts/check_spec.py` 会校验不一致。

---

## 11. 参考文档索引

- 用户手册：`docs/user-guide.md`
- 架构：`docs/architecture.md`
- UI 契约：`docs/ui-contracts.md`
- 已知限制：`docs/known-limitations.md`
- 网页版说明：`docs/web-version.md`
- OCR 性能：`docs/ocr-performance.md`
- Defender / 签名：`docs/windows-defender.md`、`docs/code-signing.md`
- 第三方许可：`docs/third-party-licenses.md`、`web/vendor/LICENSE.sheetjs`
- 技术选型与研究笔记：`docs/technical-selection.md`、`docs/research-notes.md`

> 接手确认清单：能跑通两套测试 → 能本地启动桌面 GUI 与网页 → 能打包并推送 → 理解第 8 节踩坑 → 确认第 10 节待办状态。
