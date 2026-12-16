# 屏幕元素检测器（Screen Element Detector）

基于 **RapidOCR + OpenCV + 模板匹配** 的实时屏幕元素识别与取景标注工具：对投屏/截屏画面做 OCR 文字结构提取、图标模板匹配、分类标注，并把检测框实时画在取景窗口上。

全部运行依赖均为 **MIT / Apache-2.0 / BSD** 兼容许可证，无 AGPL/GPL 等强 copyleft 依赖。

## 快速开始（下载后 3 步运行）

本仓库**不含 `.venv`**（体积大且含本机路径，无法跨机器使用）。下载后按下面做：

1. 安装 **Python 3.14**（安装时勾选 “Add Python to PATH”）：https://www.python.org/downloads/
2. 双击 **`1_安装环境.bat`** —— 自动建 `.venv`、装全部依赖（无需 CUDA/torch，约几分钟，需联网）
3. 双击 **`打开取景框OCR标注.bat`** —— 运行

> 国内网络慢的话，脚本已默认用清华源。若某步失败，看窗口报错或手动执行 `python -m venv .venv` 后 `pip install -r requirements.txt`。

## 本地题库自测工具

仓库内还有一个**本地题库自测工具**（`question_bank/`，仅本地使用、已被 `.gitignore` 排除，不随仓库公开）。用于把题库 PDF 提取成结构化题目并自测复习：

- 双击 `question_bank/开始自测.bat` —— 交互式自测（章节筛选 / 随机抽题 / 判分 / 错题回顾）
- 题库数据见 `question_bank/README.md`（223 题、18 章节；题目 OCR、答案从 PDF 文字层提取）
- 重建题库：`python question_bank/build_bank.py`

题库是学习资料，不纳入版本控制。

## 用途声明

本项目是**通用计算机视觉技术练习**，适用于：
- 自己 App 的 UI 自动化测试
- 无障碍辅助（把界面元素转成结构化信息）
- 学习「投屏取帧 → OCR 结构提取 → 模板匹配 → 实时标注」整套 CV 流程

> ⚠️ **使用前请阅读 [免责声明](DISCLAIMER.md)**：本项目仅供合法的技术学习与授权测试，严禁用于违反平台条款或法律法规的用途（如刷课、作弊、绕过正常流程），使用者需自行承担相应责任。

## 目录结构

```
VideoScript/
├── requirements.txt        依赖清单（全部宽松许可证）
├── templates/             图标模板（TYPE_1~4、EXIT 等）
├── outputs/               实时帧与检测结果
├── scripts/
│   ├── region_capture_ocr.py   主程序：取景 + OCR + 标注（双击 bat 启动）
│   ├── infer.py            OCR 推理、图标/状态/进度栏特征检测
│   ├── models.py          特征数据模型
│   ├── execution.py       检测框驱动的状态机
│   ├── gpu_engine.py      OCR 引擎封装
│   └── ...                其余取景/投屏辅助脚本
└── docs/                  补充说明
```

## 环境

Python 3.14 / numpy / Pillow / opencv-python / rapidocr-onnxruntime / onnxruntime（RapidOCR 模型自带，无需额外下载）。

重建环境：
```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

## 运行

双击 `打开取景框OCR标注.bat`，框选取景区域后，程序实时对画面做 OCR 与图标检测并把分类框画出来。图标模板在 `templates/`，需要新增图标时把样本图放进去并在 `infer.py` 注册即可。

## 网络坑记录

- pip 直连 pypi 报 SSL UNEXPECTED_EOF → 用清华源 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

---

## OCR 结构提取模块（2026-12-14 新增，已验证可行）

针对"主章节 → 子章节(知识单元) → 知识点"三层结构，OCR 比 YOLO 更合适（全是规整文字）。

**依赖**：`pip install rapidocr-onnxruntime onnxruntime -i 清华源`（已装：rapidocr 1.2.3 + onnxruntime 1.32，模型自带无需下载）

**脚本**：`scripts/ocr_extract.py`
```bat
.venv\Scripts\python.exe scripts\ocr_extract.py -i data/screenshots --save-json
```

**实测结果**（3张真实截图，3~5秒/张，识别置信度 0.7~0.9）：
- 主章节 `共X个知识点，已完成Y个` → 正确提取
- 子章节 `知识单元：` → 正确识别（连被误识成"知识单元！"的也能容忍）
- 知识点 `进度X% | 掌握度Y%` → 正确提取（进度数字+免考/百分比）

**解决的三坑**（脚本里已处理）：
1. 中文冒号被 OCR 识成感叹号 → 正则容忍 [:：！!]
2. 一行被拆成两个文本框 → 按 y 坐标 + x 邻近合并（x_gap=200）
3. 数字和标签时分时合 → 宽松正则 + 合并后统一匹配


---

## 投屏控制模块（2026-12-14 定稿：HoKit）

需求：边看手机画面边用鼠标操作（纯视觉方案）。目标机：**华为 Pura 80 / HarmonyOS 7.0.0.111**。

### 为什么是 HoKit（血泪史，别再走回头路）
- **ADB / scrcpy 全线不可用**：HarmonyOS 7 连电脑走华为私有 HDC/NDIS 协议，官方明说"不需开 USB 调试、USB 选仅充电"，**不提供标准 ADB 接口**。所以 `adb devices` 永远空，原生 scrcpy、QtScrcpy 全部不兼容。
- **柚坛工具箱**：scrcpy 投屏报"暂不支持鸿蒙设备"，pass。
- **HdcMirror**：专门做鸿蒙 HDC 投屏，能出画面（需手动放 hosScrcpy jar 到 tools/），但**鸿蒙7固件拒绝连续触摸（touchDown 就断链）**，点击/拖拽不跟手——固件硬限制，无解。
- **HoKit（最终方案）**：支持 H.264 120fps、内置 HDC/JRE、**HID 键鼠模式（USB 直发 HID 输入，绕开 touchDown 断链）**，手感最好。

### 用法
1. 开始菜单搜 **HoKit** 打开（已安装到 `D:\HoKit\`，安装包留档在 `tools/`）；
2. USB 线连手机（开发者选项 + USB 调试开），设备列表出现 Pura 80；
3. 点「开始投屏」→ 顶部菜单开 **「HID 键鼠模式」**（手感关键）；
4. 帧率：HoKit 把帧率调节做成了 **Pro 付费功能**。但 Pura 80 本身活跃刷新率就是 60Hz（支持 30~120），投屏通常跟随手机实际刷新率——**默认就接近 60，不必开 Pro**。若确需锁死 60：手机端「设置→显示和亮度→屏幕刷新率→60Hz」源头锁定即可，绕开付费墙。真正决定手感的是 HID 键鼠模式，不是帧率数字。

### 已清理
已删除废弃的 scrcpy / UotanToolbox / HdcMirror / 各种 jar / platform-tools(ADB) / capture.py / 启动投屏.bat。这些对鸿蒙7全无效。

**边界**：投屏+操作是通用技术，用于自己设备的 UI 测试/无障碍辅助。自动刷课那层不做。

---

## HoKit 投屏画面查看器（2026-12-14 新增）

把 HoKit 投屏窗口的画面，实时显示在另一个独立 GUI 窗口里（通用屏幕采集+显示 demo）。

**脚本**：`scripts/hokit_viewer.py`
**启动**：双击根目录 `打开投屏查看器.bat`，或：
```bat
.venv\Scripts\python.exe scripts\hokit_viewer.py --mode window --fps 20
```
- `--mode window`（默认）：只抓 HoKit 窗口（ctypes 定位坐标 → ImageGrab 抓区域）
- `--mode screen`：抓整个屏幕
- `--fps N`：刷新率（默认20）；`--scale N`：显示缩放
- `--keyword`：窗口标题关键词（默认 HoKit）

**已验证**：ctypes 成功定位 HoKit 窗口 `(33,4,445,825)`，抓帧 412×821 有效（能看到手机投屏画面）。

**前提**：HoKit 窗口可见、未被完全遮挡（被遮挡会抓到遮挡物——放前台最佳）。
**用途边界**：纯屏幕采集+显示的通用技术；自动刷课那层不做。

---

## 桌面取景框采集器（2026-12-14 新增，替代固定窗口抓取）

在桌面画一个「中心透明、黄色边框、四边可拖」的取景框，实时采集框内画面。

**脚本**：`scripts/region_capture.py`　**启动**：双击 `打开取景框采集器.bat`
```bat
.venv\Scripts\python.exe scripts\region_capture.py --fps 20
```
- 拖黄框【四边/四角】手柄调节大小，拖框【内部】移动
- 右侧「采集画面」窗口实时显示，按 **S** 保存 PNG 到 `outputs/captures/`
- 关闭采集窗口退出

**关键技术**：
- Windows `transparentcolor` 实现中心完全透明（框内看得穿、抓帧不抓到overlay自己）
- **DPI感知**（`SetProcessDpiAwareness`）：必须声明，否则 tkinter 逻辑坐标与 ImageGrab 物理像素错位（1707 vs 2560）
- `hit_test`/`resize_box` 纯函数处理拖拽，八方向手柄

**已验证**：黄框正确显示、框内透明、采集窗口实时同步、DPI坐标一致(2560×1600)。

---

## 取景框采集 + OCR特征标注（2026-12-14，主推）

在取景框采集基础上，接入 `infer.py` 的 OCR 特征识别，把约定的特征按颜色画到采集画面上。

**脚本**：`scripts/region_capture_ocr.py`　**启动**：双击 `打开取景框OCR标注.bat`
```bat
.venv\Scripts\python.exe scripts\region_capture_ocr.py --fps 20 --ocr-interval 2.0
```
- 拖黄框调节/移动；右侧窗口实时显示 + 彩色特征框；按 **S** 保存带标注 PNG
- 颜色：灰=主章节 / 黄=子章节 / 绿=子章节内容 / 蓝=知识点 / 红=其他特征（同 infer.py 的 COLORS）

**架构**：采集线程 20fps 显示不卡顿；OCR 在后台线程每 2 秒跑一次（infer_pil），结果画到最新帧（draw_boxes）。
**infer.py 新增**：`detect_features()` / `infer_pil(PIL图)` / `draw_boxes()`，原 CLI 功能不变。

**GPU加速状态**：已装 onnxruntime-gpu 1.32（providers 含 CUDAExecutionProvider），但缺 CUDA/cuDNN 运行库，session 实际回退 CPU。实测 OCR 约 0.9~3s/张，后台跑不影响显示。真要 GPU 需再装 `nvidia-cuda-runtime-cu12` 等（约1-2GB），暂未装。

**已验证**：状态栏"OCR完成58特征0.9s"，采集画面上正确画出彩色特征框。

### 更新（2026-12-14 23:40）：排除规则 + 图标模板匹配
- **排除**：单独的"知识点详情"标题行、单独的"掌握度X%/免考"行不再画框（改 `detect_features`）。
- **图标匹配**（`match_icons`，cv2.matchTemplate 多尺度 0.75/1.0/1.33 + NMS 去重，阈值0.82）：
  - TYPE_1 = 绿色书本图标（`templates/type1_book.png`）→ **橙色框** `#ff8c00`
  - TYPE_2 = 橙色P图标（`templates/type2_p.png`）→ **绿色框** `#22c55e`
- 模板自匹配 1.0；课程主页截图无误检（0.79 误检被 0.82 阈值滤除）。
- 实测：知识点详情页状态栏"OCR完成38特征0.7s"，橙框/绿框/蓝框正确画出，排除项不画。

### 更新（2026-12-14 23:45）：修复三处误标
1. **双标修复**：`match_icons` 改用【彩色】模板匹配（原来灰度丢失颜色，绿书本/橙P混淆）+ 跨类型NMS（同位置只留分数最高类型），阈值0.82→0.85。彻底杜绝一个图标被标成TYPE_1又TYPE_2。
2. **.pptx 不框**：移除 `".ppt"/"pptx" → 知识点类型` 规则（如"03第三章….pptx"不框）。
3. **掌握度免考不框**：排除逻辑改为 cleaned 去杂符后 fullmatch `掌握度(\d+%|免考)`，容忍OCR杂字；防"一瞬间红框"。
- 合成图实测：橙P=绿框(TYPE_2)、绿书本=橙框(TYPE_1)，各标一次无双标；pptx/掌握度行不框。

### 更新（2026-12-14 23:55）：红框/图标/关闭残留三修
1. **红框瞬态彻底消除**：重写 `detect_features`，改用前置跳过清单 `SKIP_KEYWORDS`（知识点详情/掌握度/相关页数/页数/未学习/已完成/建设中/.ppt/pptx），命中即 continue。这比分支里的 fullmatch 更彻底——真实OCR把"掌握度 免考"读成带杂字时 fullmatch 会漏，前置关键词不会。红框(FEATURE_COLOR)根源是"学习进度特征/完成状态"行，现已全排除。
2. **橙色P恢复标记**：ICON_THRESHOLD 0.85→0.80（真实画面 TYPE_2 分数0.846，0.85 卡掉了它；彩色匹配+跨类型NMS 已保证不双标，可放心降阈值）。
3. **黄框关闭残留修复**：`region_capture.py` 和 `region_capture_ocr.py` 两个窗口都加 `WM_DELETE_WINDOW → master.destroy()` + Esc 退出。关闭任一窗口整个程序退出，黄框不再残留。实测：关闭后 Tk 窗口列表为空。
- 真实截图验证：detected 只剩 TYPE_1(0.916)+TYPE_2(0.846)，掌握度/页数/未学习/pptx 全排除。

### GPU加速OCR（2026-12-15，已打通，提速~10倍）
折腾记录（避免走回头路）：
- onnxruntime-gpu **1.32** 要 CUDA **13**+cuDNN9，但 CUDA13 的 pip 包**无Windows wheel**（源码构建失败）→ 死路。
- 解法：降 **onnxruntime-gpu 1.24.4**（配 CUDA12+cuDNN9）+ 装 nvidia pip 运行库(cuda-runtime/cublas/cufft/curand 12.x + cudnn 9.9 + nvrtc/nvjitlink)。
- **关键坑1**：nvidia pip 的 dll 在各包 `bin/` 目录，必须 import onnxruntime **前**注入 PATH + os.add_dll_directory → 写在 `scripts/gpu_engine.py` 模块顶部。
- **关键坑2**：RapidOCR 的 `use_cuda` 在 Det/Cls/Rec 各自 config.yaml 里；`RapidOCR(use_cuda=True)` 只改 Global 无效；`det/rec/cls_use_cuda=True` 也有 bug(update_rec_params 不去前缀)。最终**直接改 config.yaml 三处 use_cuda:false→true**（备份 config.yaml.bak）。
- **成果**：`scripts/gpu_engine.py` 统一封装（make_engine 工厂，导入即注入DLL）。infer.py 改用 `from gpu_engine import make_engine`，采集器经 infer.RapidOCR 自动用GPU。
- **实测**：CPU 2.07s → GPU 0.22s（~10倍），后台线程里也正常(0.23s)。首次4.8s是CUDA kernel预热。

### 更新（2026-12-15 11:00）：OCR间隔调到0.3s
GPU加速后单张OCR仅0.22s，把 `打开取景框OCR标注.bat` 和 region_capture_ocr.py 默认 `--ocr-interval` 从 2.0 改成 **0.3** 秒，标注近乎实时。实测连续5轮均0.22s，稳跟0.3s间隔无积压（worker是sleep串行，慢了自然延后不堆积）。

### 更新（2026-12-15 11:10）：间隔0.15s + 修复主章节特征消失
1. OCR间隔 0.3→**0.15s**（bat+脚本默认）。注：GPU单张0.22s>0.15s，实际约0.22s一轮(串行不积压)，已是最快。
2. **修复主章节"共X个知识点，已完成Y个"消失的bug**：根因是 `detect_features` 前置 `SKIP_KEYWORDS` 含"已完成"，把主章节行误跳过。修法：把 `RE_MAIN` 判断提到 SKIP 之前，匹配到主章节直接 append+continue（含"已完成"也保留），其余行才走 SKIP。真实截图实测4个主章节全恢复(共6/共9/共10/共9)。

### 更新（2026-12-15 11:14）：修复"进度/掌握度"子章节内容消失
用户报子章节下拉框"进度0%掌握度免考"不框了。根因同上：SKIP_KEYWORDS含"掌握度"，真实OCR把整行读成"进度0%掌握度免考"被误跳过。修法：把 RE_PROGRESS 判断提到 SKIP 之前——含"进度X%"的行优先识别为子章节内容(unit_active时绿色/否则学习进度特征)，不受SKIP影响；单独"掌握度免考"(无进度)仍被跳过。真实截图实测：知识单元=子章节(黄)、进度0%掌握度免考=子章节内容(绿)，单独掌握度行仍排除。

### 更新（2026-12-15 11:17）：修复进度框红黄不一致
用户报有的进度框红有的黄。根因：draw_boxes 取色用 `next(v for k,v in COLORS if k in kind)` 子串匹配——"子章节" in "子章节内容"先命中把绿抢成黄；而"学习进度特征"匹配不到回退红。
修复：①加 `kind_color()`：图标色>精确匹配>【最长key匹配】>回退红，避免子串抢色；②进度行统一 kind="子章节内容"(不管unit_active)。实测两张真实截图所有进度框统一绿#80d000，主章节灰/子章节黄/知识点蓝/图标橙绿不变。

### 更新（2026-12-15 11:20）：采样框位置持久化
两个采集脚本(region_capture / region_capture_ocr)现在会记住框的位置和大小：
- 配置存 `outputs/capture_box.json`（两脚本共用），拖拽释放(on_release)或关闭窗口时自动保存。
- 启动时自动读取上次的框位置；命令行 `--box x1 y1 x2 y2` 可显式指定；`--reset-box` 重置为默认。
- 实测：保存[100,100,631,1251]→重启→load_box读回一致，持久化生效。

### 更新（2026-12-15 11:28）：框内直接标注版（无独立窗口）
- **备份**：`scripts/region_capture_ocr_window.py` = 原「新开右侧采集窗口」版（备份保留）。
- **新版**：`scripts/region_capture_overlay.py` + `打开框内标注器.bat`——不开右侧窗口，OCR 特征框【直接画在黄色取景框内】的真实画面上（canvas 画框，坐标=框原点+检测局部坐标），所见即所得。
- 颜色/特征匹配完全复用 infer.py（kind_color/infer_pil），与旧版一致。
- 采集帧只抓不显示（透明 overlay 露出下方真实画面）；框内画彩色框+标签；按S保存带标注图；Esc/关闭退出并保存框位置；框位置持久化同前。
- 实测：单窗口(仅黄框overlay)，框内直接画出主章节灰框"共X个知识点已完成X个"，左上角绿色状态字正常。

### 更新（2026-12-15 11:31）：修复框内标注闪烁消失
用户报框内标注一闪一闪会消失。根因：每轮OCR结果都 canvas.delete("all") 重画——透明overlay删除瞬间露出底层，0.15s一次就闪。
修复：①item池机制——黄框1+手柄8固定item，特征框三元组(外框/标签底/文字)池按需增长只增不删，全部用 coords()/itemconfig() 原地更新，多余item移屏幕外隐藏，杜绝delete all；②标注持留——本轮OCR空但上轮有则保留，连续3轮空才清空，防偶发漏检闪没。
实测：连续两帧截图标注稳定存在、位置一致，状态字从5特征→6特征持续更新但不闪。

### 更新（2026-12-15 11:36）：抗闪烁深度优化（300Hz屏）
用户屏幕300Hz，报标注闪+框大小规律变化。高密度采样200帧分析：相邻帧平均差异0.11/峰值2.06(内容稳定)，13个峰值帧=OCR刷新(正常)。改动：
1. 单PIL图层：黄框+特征框+标签+状态字全画在一张RGB图，一个image item显示，itemconfig替换——取代之前的canvas item池，彻底无Label控件重绘。
2. 去掉tk.Label状态栏(它在transparentcolor窗口里每次config黑底会闪)，状态字画进PIL图层，固定黑底宽350px。
3. 状态字去掉每次变化的耗时秒数(只留"N特征|S保存|Esc退出")，避免宽度跳变。
4. 标注平滑_smooth_detections：按中心距离匹配新旧框做指数移动平均(alpha=0.35)，消除OCR坐标1-2px抖动导致的"框大小变化"。
5. 标注持留：连续3轮空结果才清空。
实测：画面内容稳定(相邻帧差异0.11)。剩余闪烁若还有，是tkinter transparentcolor在300Hz下的窗口合成机制问题，根治需换Win32分层窗口(WS_EX_LAYERED+UpdateLayeredWindow)或OpenGL渲染。

### 回滚（2026-12-15 11:45）：放弃分层窗口，回到采样框版本
- Win32分层窗口(UpdateLayeredWindow)方案**失败**：透明区在用户300Hz屏上显示纯白，不可用。已清掉所有进程消除白屏。
- 保留可用版本：`region_capture_ocr.py`（采样框+右侧采集窗口，稳定）+ `region_capture_ocr_window.py`（同版备份）。
- 启动器：`打开取景框OCR标注.bat` → region_capture_ocr.py（已恢复使用）。
- 以下版本**不用**：region_capture_overlay.py(框内标注会闪)、region_capture_layered.py(全白失败)。

### 新增 execution.py（2026-12-15 12:05）：主章节字段访问函数
- `get_total_knowledge_points(source)` -> 总知识点数int；`get_completed(source)` -> 已完成数int；无主章节返回default(None)。source 可传图片路径或PIL.Image。
- 内部 `get_main_chapter()` 跑一次OCR返回完整主章节dict(text/total/completed/box/score)；两函数各自调它(想省一次OCR就直接调get_main_chapter拿两个值)。
- GPU引擎模块级缓存(_ENGINE)只建一次；屏蔽CUDA警告。实测两函数均返回6。

### 术语约定（2026-12-15 12:16）：避免概念混淆
- **采样框** = 桌面上的黄框，框住要采集的屏幕区域（可拖边/角调大小）。代码中 Overlay 类。
- **输出框** = 显示采集结果 + OCR彩色特征框的窗口（右侧那个）。代码中 CaptureView 类，标题"输出框 · OCR特征标注"。
- 已统一 region_capture_ocr.py 的文档字符串/注释/状态栏/窗口标题 和 bat 说明（bat保持纯ASCII，英文用 Sample frame / Output window）。旧叫法"取景框/黄框/采集画面/采集窗口"全部替换。

### 新增 click() 函数（2026-12-15 12:17）：输出框坐标→点击采样框对应屏幕位置
execution.py 加 `click(x, y, *, box=None, delay=0.05, dry_run=False)`：
- 输入 x,y = 输出框里【显示图像】上的像素坐标（缩放后）
- 变换：ratio=min(1,500/采样框宽) → 局部=x/ratio → 屏幕=采样框原点+局部 → SetCursorPos+左键点击
- 采样框位置实时读 capture_box.json；dry_run=True 只返回屏幕坐标不点击
- 实测采样框[100,100,634,1245]宽534→ratio0.936：click(100,50)→屏幕(207,153)
- 待确认：坐标语义是相对图像(A,当前)还是相对输出框窗口(B,需减label边距)

### 交互式点击（2026-12-15 12:20）：点输出框画面→点采样框对应屏幕位置
用户确认坐标语义A(相对显示图像)。region_capture_ocr.py 的 CaptureView：
- label绑定<Button-1>→on_click_image；tick记录disp_img_size(显示图像尺寸)和disp_ratio(相对采集帧缩放)
- on_click_image：点击坐标e.x,e.y 减去label里图像居中偏移 → 图像坐标(A) → ÷disp_ratio → 采集帧局部 → +采样框原点(get_box实时) → SetCursorPos+mouse_event左键点击
- 状态栏加"点图=点击"提示；label光标改crosshair
- execution.py 也有独立 click(x,y,dry_run) 函数供外部调用
- 实测：点输出框窗口(2200,290)→鼠标跳到采样框对应屏幕(270,216)，换算链全对

### 滑动函数 + 滚轮交互（2026-12-15 12:24）
execution.py 加 `scroll(up=True, times=1, *, box=None, center=None, dry_run=False)`：
- up=True上滑/False下滑；滑动幅度=画面高度×10%×times，换算滚轮格数(每格120px)
- 默认在采样框中心滚；center可指定屏幕位置；dry_run只算不滚
- 实测画面高1145→10%=114px≈1格：scroll(True,1)=+120, scroll(False,1)=-120, times2=±240
region_capture_ocr.py：输出框label绑定<MouseWheel>→on_wheel_image，e.delta符号定方向，Shift=2倍，以鼠标在输出框位置反推采样框屏幕位置滚动。状态栏"点图=点击 滚轮=滑动"。实测滚轮触发、鼠标移到采样框对应位置。

### 点击/滑动鼠标归位（2026-12-15 12:28）：视觉上不移动鼠标
用户要"只点击/滑动不移动鼠标"。Win32点击/滚轮只能在鼠标当前位置触发，无隔空API；方案：瞬移到目标→发事件→立刻归位(20-50ms人眼难察)。
- execution.py 加 _cursor_pos()；click()/scroll() 加 restore=True 参数：GetCursorPos记原位→SetCursorPos目标→发事件→SetCursorPos归位。
- region_capture_ocr.py on_click_image 改用 _exec_click(默认归位)；on_wheel_image 用 _exec_scroll(默认归位)。状态栏"已点击屏幕...（鼠标已归位）"。
- 实测：鼠标放输出框(2200,340)点击→点击后仍在(2200,340) 归位=True。
- 代价：极高刷新率可能察觉轻微闪动；归位瞬间若落在投屏窗口内可能触发hover(影响小)。

### 特征对象模型 models.py（2026-12-15 12:40）：detected dict → 类型化对象
用户要把主章节/子章节/下拉框/知识点特征封装成对象，属性=现有提取字段。新建 scripts/models.py：
- Feature 基类(kind/text/box/score) + 派生属性(center/x1y1x2y2/width/height) + 字典式兼容(o["kind"]/o.get/to_dict)
- MainChapter(total_knowledge_points, completed, completion_rate)；SubChapter(title)；SubChapterContent(progress)；KnowledgePointIcon(TYPE_1/TYPE_2, icon_type)
- to_objects(detected)→对象列表；from_dict 单条；screen_center(obj,box=None) 反推屏幕坐标(不传box读capture_box.json)
- 说明：代码实际只产3类文本特征(主章节/子章节/子章节内容)+2类图标；"知识点"kind颜色表有但从未生成，图标TYPE_1/TYPE_2即知识点标记。
- 实测真实截图两类图都正确封装；字典兼容/isinstance/屏幕坐标反推全通过。直接 `python scripts/models.py` 可看演示。

### 修复点击/滑动"没反应"（2026-12-15 13:15）：归位时序
用户报点输出框投屏没反应。排查：坐标映射对(100,50→207,153)、窗口都在、采样框透明区WindowFromPoint返回HoKit(穿透正常)。根因=归位时序：mouse_event(LEFTUP/WHEEL)消息异步派发，原代码发完立刻SetCursorPos归位，抬起/滚轮消息被派发到归位后的输出框→投屏只收到按下收不到抬起，形不成完整点击。
修复：execution.py 的 click()/scroll() 在归位前加 time.sleep(max(delay,0.12))，等消息投递到投屏再归位。实测语法/坐标OK，重启采集器验证窗口正常。教训：Win32 合成鼠标事件后必须等消息派发完才能移鼠标归位。

### 真正修复"点击没反应"（2026-12-15 13:25）：大图居中裁剪导致坐标偏移
上一轮归位时序不是主因。加日志实测抓到真凶：disp_img_size=(500,1072) 但 label=(512,760)——显示图像比label高312px，tkinter Label 对大图是【居中裁剪】(实测：200x300红绿蓝图放进140高label，中央显示绿色=中段)。而 on_click_image 里 off_y=max(0,(lh-ih)//2) 把负偏移(-156)clamp成0 → 图像坐标少算156px → 点击落到目标上方~167px，看着"没反应"。
修复(三步)：
1. 偏移计算去掉 max(0)，允许负值（虽然下一步让图完整显示后偏移恒为非负）。
2. tick 缩放改为【完整缩放进label】：ratio=min(1, avail_w/frame_w, avail_h/frame_h)，图像不再被裁剪，能看到画面全部；记录 disp_ratio。
3. execution.click 加 ratio 参数，handler 传 self.disp_ratio，统一换算(不再假设 OUTPUT_MAXW=500)。scroll 因center由handler算好绝对坐标不受影响。
验证：diag3实测原生mouse_event点击有效(测试窗口收2次)；新换算点击显示图中心→采样框中心(366,671)正确；重启后窗口正常、点击归位正常。已清理_diag*.py诊断脚本。
教训：tkinter Label显示超出尺寸图像是居中裁剪不是顶部对齐；点击换算必须用真实显示的图像坐标和缩放比，不能假设固定宽度。

### 修复"位置对/滑动好/就是点不动"（2026-12-15 13:30）：鼠标按下状态冲突
用户反馈：位置完全正确、滑动好用、但点击点不动。关键区别=点击有down/up状态，滑动没有。根因：on_click_image绑在<Button-1>(按下时)，此时用户真实鼠标处于down状态，回调里立即合成mouse_event(LEFTDOWN)被吞/状态冲突，合成LEFTUP又打乱状态→投屏收到的down/up序列不完整→点不动。
修复：①绑定改<ButtonRelease-1>(抬起后触发)；②点击动作用 self.win.after(30,...) 延后到事件回调之外，确保真实抬起完全处理完再合成点击(_fire_click)。滑动本就正常未动。语法OK，重启窗口正常。

### 提取展开/收起三角为属性（2026-12-15 14:45）
用户要求把主章节/子章节标题右侧的小三角(决定展开/收起)提取成属性。三角是图形OCR读不到，用像素分析：
- infer.py 加 detect_expand_triangles(image)：扫描右侧48px，找灰色(R≈G≈B,130~215)紧凑三角(高5-11/宽7-16)，每行宽度单调递增=▲展开(True)、递减=▼收起(False)，单调比例≥0.8过滤杂点。
- attach_expand_state(image,found,lines)：三角在标题行右侧、标题在特征行上方，按 y 最近邻(-35~45px)匹配给主章节/子章节，写入 expanded 属性 + expand_box。
- infer_pil/infer 都调用；models.py 的 MainChapter/SubChapter 加 expanded:bool=None 属性。
- 实测：图1导论主章节expanded=True、图2知识单元子章节expanded=True；合成▼测得False、▲测得True。三角y匹配范围从-6放宽到-35才匹配上图1(三角在特征上方22px)。

### 三角框可视化（2026-12-15 14:47）
用户要"框出来"：draw_boxes 里若 item 带 expand_box，额外画一个框（三角太小外扩3px）——青色#00d0d0=▲展开、品红#e0009e=▼收起。实测真实截图"知识单元"右侧灰三角被青框框住，主/子章节/进度框正常。已重启采集器。

### 三角检测适配高清截图（2026-12-15 14:55）
用户发高清截图(1256x2760，之前小图460宽)。重写 detect_expand_triangles：
- 关键突破：三角色=(180,184,193)偏蓝深灰(B-R≈13)，卡片背景/白底=(246,250,253)近白，纯灰文字B≈R。用判据 B-R>=8 & 150<R<225 精确定位三角，排除背景/横幅。
- 三角位置：右侧1/4区域、h>30%(排除顶部蓝横幅)、左侧12px应浅色(卡片)。
- 滑动窗口(高7-14)找灰段右边缘线性斜率：▲上窄下宽→右边缘递增→expanded=True；▼递减→False。
- 匹配：主章节三角在特征行上方10-85px(高清~60)，子章节(知识单元)与特征同高±12px。
- 实测高清全对：导论▲/新时代▲/3知识单元▼/以中国化▼。画框：青色=▲品红=▼，位置准确。
- 教训：小图(老截图)三角太模糊检不到，但实际投屏是高清不影响；试过手工模板匹配失败(三角太小对比度低+裁到卡片圆角)，已清理模板。

### 三角与章节严格一对一（2026-12-15 15:08）
用户要双向一一对应（之前是全图扫描+就近认领，三角数>章节数、有干扰三角）。重写 attach_expand_state：枚举所有(章节,三角)近邻候选(按y距离-85~+18)，按距离从小到大贪心分配，used_ch/used_tri 保证每个章节至多认领一个三角、每个三角至多被一个章节认领；认领不到的章节expanded=None并清box；未被认领的三角(顶部横幅干扰y=1008/1020)直接丢弃不挂任何特征。实测：图1章节1/绑定1/丢2干扰，图2章节5/绑定5唯一三角/无重复认领/丢2干扰，expanded状态全对。

### 小三角形对象化为章节属性（2026-12-15 15:09）
用户要"把小三角形作为章节的属性"。models.py 新增 ExpandTriangle 数据类(expanded/box + direction符号▲▼/?、is_expanded、center、字典式访问、to_dict)。MainChapter/SubChapter 把原来的散字段 expanded/expand_box 换成 triangle:ExpandTriangle 属性，并用 property 保留 o.expanded / o.expand_box 兼容读取。from_dict 自动把 detected 的 expanded+expand_box 组装成 ExpandTriangle；to_dict 递归导出可JSON序列化。实测两高清图：每章节 triangle=ExpandTriangle，方向/中心/box全对，旧访问兼容。底层detected dict仍保留散字段(draw_boxes用)。

### 章节↔下拉框父子归属（2026-12-15 15:14）
用户指出：有的主章节下没有子章节，下拉框直接对应主章节；层级不总是"主→子→下拉框"。models.py 建立归属：
- MainChapter/SubChapter 加 dropdowns 列表(field default_factory,repr=False)；SubChapterContent 加 parent 反向引用。
- link_dropdowns()：每个下拉框归给它【上方最近的章节】(Main或Sub都算)，同时设 parent。to_objects() 自动调用。
- to_dict() 处理 dropdowns(递归) / parent(只存kind+text避免循环引用)。
- 实测：图1导论(无子章节)4个下拉框全挂主章节；图2子章节收起无下拉框；合成有子章节的下拉框挂子章节、parent正确；JSON无循环。
- 规则：有子章节挂最近子章节，没有就直接挂主章节——与三角的一对一归属逻辑一致(就近向上)。

### 修复小图倒三角漏检 + "更多"误检（2026-12-15 15:47）
用户报：430x510小图5个▼倒三角一个检不出；放宽后又误检"更多"按钮。
根因：小图三角高仅5-6px、右边缘跨度2-3px、斜率平缓，被原阈值(win7-14/span>=4/slope>=0.55/顶部排除30%)全卡掉。
修复 detect_expand_triangles 自适应：①顶部排除 h*0.30→h*0.06(蓝色横幅靠左侧浅色背景判据排除)；②窗口高/跨度按图宽scale自适应(scale=w/1256, win_lo=max(5,7*scale), span_lo=2当scale<0.6)；③斜率阈值0.55→0.2(小三角跨度2px斜率~0.25)。
修复 attach_expand_state：加 x 约束 tx_center>=w*0.75——"更多"等中间按钮即使被误检成三角也不能认领给章节；配合一对一认领丢弃顶部干扰。
实测：小图5个▼全检出、高清多章节5章节正确绑定(3▼+2▲)、高清导论▲正确、"更多"图0检出。清理了失败的_tri_proto.py原型(行段法在高清图漏检知识单元三角,已弃用)。

### 修复"更多"误检+第6三角漏检（2026-12-15 15:58）
关键教训：之前一直拿用户发的【画框后截图】调试，三角色被品红框污染，白费功夫。给采集器加了 outputs/debug_frame.png 存未画框原始帧(grab_tick里存,需from pathlib import Path)，在干净数据上定位。
真相：原始帧528x1145，"更多"是顶部x415-446(比例0.81)的蓝灰块被误检成▼；真三角x467-476(比例0.89)。5个章节三角y=566/689/811/934/1057。
修复：①attach_expand_state 加 x 比例约束 [0.84,0.93]——排除"更多"(0.81)和右侧滚动条(0.94)，自适应分辨率；②detect_expand_triangles 加菱形补充检测——"全面深化改革"三角是5行菱形(宽5-8-9-8-5,右边缘非单调)，滑动窗口斜率抓不到，用固定窗口按"中间宽两头窄"判，峰靠下=▲靠上=▼，且只在附近无主检测三角时补充(避免覆盖方向)。
实测原始帧5个真三角全绑定、"更多"0误绑、高清图不退化、更多单独图0检出。已存debug_frame.png持续供调试。

### 增强三角特征+方向稳定（2026-12-15 16:02）
用户报：第4个三角瞬间被蓝框(▲青框)闪一下、两个三角没框，建议增强图片特征。
在干净原始帧(debug_frame.png,528x1145)定位：
- "全面深化改革"三角颜色偏浅：核心B-R仅6-9(如181,182,187)，原判据B-R>=8漏检；"推动高质量发展"B-R=10-12够强。
- 方向闪烁：菱形三角方向靠单点峰位置判定，像素抖动会跳▲/▼。
修复：①rightmost_run判据 B-R>=8/R<225 → B-R>=6/R<238(覆盖浅三角;纯灰文字B-R<=3仍排除,靠左侧浅色背景+x比例[0.84,0.93]排除背景/更多)；②菱形方向改用"下半总宽vs上半总宽"(lower>=upper=▲)替代单点峰位置,抗抖动。
实测：当前帧章节绑定3→5(未框的补上)，"更多"0误绑，连续5帧方向完全一致(不再闪蓝框)，高清图/小图不退化。

### 修复两个蓝色▲误判（2026-12-15 16:05）
用户报：三角都框住了但有俩蓝色(青=▲展开)框，建议锐化。
在干净原始帧分析宽度序列：所有真三角都是"上宽下尖"的▼（如y685=[6,9,9,9,9,9,7,3,1]，y1054=[7,9,10,10,9,7,5,5,1]），但被判成▲。
根因：滑动窗口的方向用窗口内线性回归斜率，窗口可能只覆盖递增段(6→9)→斜率正→误判▲；菱形补充用"下半总宽vs上半"也被底部1px尖带偏。
修复：方向统一改用【宽度峰值位置】——峰值靠前(序列前40%)=▼收起，靠后(后40%)=▲展开。滑动窗口产出后用整个box邻域的宽度序列重判，菱形补充也用峰值位置。
实测：当前帧5个全▼(青框消失)、高清导论仍▲(真展开)、高清多章节全▼。未锐化——根因是判据不是清晰度，锐化会放大噪声让"更多"误检复活。

### 输出框右侧控制边栏 + Start/Stop（2026-12-15 16:10）
用户要参考工具条截图在输出框旁加竖排边栏，第一个按钮Start/Stop决定是否执行execute函数(execute逻辑待用户给)。
- region_capture_ocr.py：输出框窗口加宽520→580(实际602)，布局改 主区域(状态/图例/画面)左 + 边栏右(浅灰宽64)。_build_sidebar() 建"控制"标签+蓝色▶Start按钮+OFF状态字；_toggle_execute() 切换 self.executing 并改按钮样式(蓝Start/红Stop、ON/OFF)。
- execute 接口：__init__ 里 duck-typing 读 execution.execute 到 self.execute_fn(不存在也不报错)；_poll_results 里 OCR结果ok且executing时调 execute_fn(detected)，返回值显示状态栏。execute 未定义时按钮仍可切、状态栏提示"execute未定义"。
- 实测：边栏正常显示、按钮/状态字可见，输出框6章节框正常。用户将提供 execute 具体实现。

### OCR刷新速度真相（2026-12-15 16:15）
用户实测6.65s只更新4次(1.6s/次)，质疑之前说的0.22s。
基准测试：纯OCR推理0.189s/三角检测0.016s/infer_pil完整0.307s/抓帧0.045s(离线)。但采集器真实运行日志显示每轮infer=0.42s、间隔≈0.57s(12秒24轮≈2次/秒)。
关键发现：GPU引擎实测与CPU同速(GPU 0.194s vs CPU 0.191s)——之前"GPU提速10倍"是假象(当时对比未预热CPU 2s vs 预热GPU 0.22s,实为预热差异)。ORT能建CUDA session但推理未真正受益(可能图小kernel开销抵消或部分op回退CPU)。
用户测的1.6s/次比实测0.57s慢3倍,可能是首次CUDA预热或数的是标注明显变化次数(画面静止时结果相同看着没更新)。
待办：若要真提速需换更小OCR模型或去掉链路冗余;GPU加速目前实测无效(但环境已装好,留着无害)。

### GPU压榨空间分析（2026-12-15 16:18）
用户问GPU还有无压榨空间。决定性诊断：
- 纯ORT session对比(同一模型)：DET CUDA 5.6ms vs CPU 37.9ms(快6.8x)；REC CUDA 4.3ms vs CPU 7.5ms(快1.7x)。→模型推理GPU确实在起作用且很快。
- RapidOCR组件实测：det 51ms + cls 5.6ms + rec 5.1ms ≈ 62ms。
- 完整e()调用199ms，检测到23行/27框。→中间137ms花在RapidOCR主流程的框后处理(27个框逐个透视裁剪+排序+送rec)，纯Python/CPU开销，GPU帮不上。
结论：GPU推理已充分利用(5-50ms)，没多少空间；瓶颈是CPU侧框后处理(137ms)和前处理。提速要靠：①减少检测框数(调det阈值/NMS)②用DBNet轻量模型③裁剪固定区域只OCR变化部分。单纯堆GPU无效。

### 阈值提速+滚动按钮+stable状态（2026-12-15 16:25）
用户要三件：
1. det阈值实测提速：box_thresh 0.5→0.7(config.yaml,备份config.yaml.bak)。实测高清图0.5/0.6/0.7/0.8特征都不丢(5个)耗时相近，0.85丢1个主章节→选0.7留余量；实时帧0.5→0.85耗时368→174ms。注意config.yaml之前的use_cuda改动仍在。
2. 侧边栏加上滑↑/下滑↓按钮(_sidebar_scroll)：调 execution.scroll(up/down, times=1, box=采样框中心)，restore默认True鼠标归位。dry_run验证上滑+120下滑-120。
3. stable状态栏：状态行右侧加 stable 标签(红#d13438"stable ?" / 绿#2e9e5b"stable ✓")。_update_stable：指纹=所有框四坐标取整tuple，2s内不变→绿✓，变化→重置计时转红?。在_poll_results收到ok结果时调用。单测通过。

### stable判定升级（2026-12-15 16:30）
用户要：stable加"2s内没对输出框操作"且"位置大小不变→改变率<90%(重合度>=90%)"。
- 加 last_interact_ts，四个交互入口(点击/滚轮/侧栏滚动/StartStop)都调 _mark_interact() 刷新时间戳并立即转红。
- _update_stable 改用 IoU：按中心最近邻配对，所有框 IoU>=0.9 视为"基本不变"(允许<10%抖动)，且要求 now-last_interact_ts>=2.0 且已持续2s 才 stable✓。
- 单测4情形全过：完全不变✓、微抖动IoU>0.9✓、2s内有操作False、大变化IoU<0.9 False。

### 下滑5倍+stable改OCR次数（2026-12-15 16:32）
用户要：①侧边栏下滑默认倍数1→5(上滑仍1)。_sidebar_scroll里 times=1 if up else 5。②stable检测时间2s→连续3次OCR。加stable_count计数：框IoU>=0.9连续3次且期间无操作(last_interact_ts<=stable_ref时刻)才stable✓；_mark_interact重置stable_ref=None+count=0强制重新计数。单测6情形全过(第3次转绿/操作归零/微抖动不打断)。

### 上滑也改5倍（2026-12-15 16:33）
用户要上滑倍数与下滑一致。_sidebar_scroll里 times 固定5(不再区分up/down)，两个按钮均滑5格。

### 自动学习状态机 execute()（2026-12-15 16:42）
用户要完整算法。execution.py 新增模块级状态机 _AUTO + execute(detected)/reset_auto()/get_learning_state()/get_auto_status()/click_local(cx,cy采集帧局部坐标)。
- 流程：Start+stable触发→每帧execute推进一步→主章节按y排序,total-completed==0跳过,否则点三角→wait WAIT_FRAMES(6)→有子章节则逐个点子章节三角→等下拉框→检查每个下拉框progress(只看进度),100%跳过,否则点"进度%掌握度%"框中心。
- learning：点进进度框时green,其余red。_match_current按类型+中心最近邻用当前帧更新对象。
- 采集器接线：导入reset/learning/status；侧边栏加learning灯(red/green)；execute仅在 self.executing AND self.stable 时调;Stop时reset_auto;调后_refresh_learning。
- 单测：合成场景全过(点主章节三角→跳过100%下拉框→点50%下拉框green→done red)；真实OCR帧验证识别2主章节正确跳转点击。WAIT_FRAMES=6约3s等待展开。
- 注意：状态机靠"点击后等6帧再观察新画面"推进,静态图不会真展开所以走到got dropdowns 0停,真实投屏画面变化后会继续。

### 修复侧边栏变窄+learning位置（2026-12-15 16:47）
用户报：右边栏突然变窄(按钮文字竖排成"ed"/"lea red")；要求learn移到stable左边、不要red/green文字。
根因：sidebar width=64 但按钮width=6(Consolas9≈60px)+padx=8×2=76px超出→挤压换行。且learning标签两行文字"learn\nred"占宽加剧。
修复：①learning_label移到顶部status_row(stable左边),纯色块无文字(text="  "),_refresh_learning只改bg颜色(#2e9e5b绿/#d13438红);②侧边栏删learning标签,width 64→72,所有按钮padx 8→4。
实测截图：边栏按钮文字完整不再竖排、宽度稳定；状态行右侧stable红块+learning纯色块。

### learning文字+找不到框自动下滑（2026-12-15 16:50）
用户要：①learning标签显示"learning"文字(去掉red/green词)——status_row的learning_label text改"learning"，_refresh只改bg。②找不到要点击的框就下滑直到划不动或找到新框。
- execution.py加 scroll_down_local(times=5)/_frame_fp(画面指纹)/_try_scroll_find/_resume_after_scroll，状态加scroll_wait/no_find/scroll_fp。
- 触发点：idle无主章节、scan_children的children空(子章节展开后没下拉框)。
- 逻辑：_try_scroll_find比较画面指纹，连续相同no_find++；>=MAX_NO_FIND(8)判划到底done；否则scroll_down_local(5)后scroll_find等待WAIT_FRAMES帧→_resume_after_scroll用新画面找下拉框/主章节,找到就重置fp/no_find回scan,没有继续下滑。
- 单测：场景1下滑1次找到主章节✓；场景2空画面连续3次(MOCK MAX_NO_FIND=3)划到底停止✓。

### 修复状态灯消失（2026-12-15 16:53）
用户报：侧边栏的 learning 和 stable 有时消失。根因：状态行里 status 标签expand=True且文字很长(带状态机信息),把右侧pack的stable/learning挤出窗口边界。
修复：①status加wraplength=430限宽不撑破布局；②把learning_label/stable_label从状态行移到边栏顶部,用place绝对定位(learning x4y4 64x20, stable x4y26),不受任何控件挤压绝不消失；③边栏"控制"标签下移pady=52给状态灯让位。状态灯config调用不变(指向新label)。

### 修复录屏bug：误关章节+跳过子项（2026-12-15 17:06）
用户录屏指出：第15s该下滑却关掉了主章节,再开"以中国化..."主章节、关第一个子章节、下滑、直接跳下一个主章节。正确应：下滑观察子章节下拉框有没有看完,没看完点进去,看完找下一个子章节,不关闭任何章节。
根因：①点击三角前不检查expanded——已展开(True)再点就变成关闭；②scan_children的ci>=len直接mi++跳主章节,没有"下滑找更多同属子项"这步。
修复：
1. 加 _open_if_closed(obj)：仅 expanded is False(收起)才点三角,已展开(True)/未检出(None)都不点(绝不误关)。scan_main和scan_children都改用它,已展开直接扫描子项。
2. scan_children的ci>=len(ch)改为 _scroll_for_more()——下滑SCROLL_MORE_STEP(5格)找更多,不直接跳主章节；连续MAX_NO_FIND(8)次画面不变才mi++切下一个主章节。
3. _resume_after_scroll按优先级重新分派：未完成下拉框(只看progress) > 收起子章节 > 未完成主章节 > 继续下滑。
4. 加 _is_progress_100()统一进度判断；子章节已展开但无下拉框也下滑找。
单测：已展开主+子章节场景全程0点击(不再误关)且下滑1次找更多；非100%下拉框点到中心learning绿。

### 空白次数调大+滚动倍数8（2026-12-15 17:13）
用户要：①空白次数调大(避免空白区误判done)；②上滑下滑倍数5→8。
- execution.py: MAX_NO_FIND 8→20(空白区要连滑20次才判划到底); 加统一常量SCROLL_STEP=8,SCROLL_MORE_STEP=SCROLL_STEP; scroll_down_local默认times=8; _try_scroll_find硬编码5→SCROLL_STEP。
- region_capture_ocr.py: 侧边栏_sidebar_scroll times=5→8。
- 注：倍数5→8后单次滑动幅度=画面高×10%×8=80%屏高,接近翻一整屏。

### 修复learning灯闪烁（2026-12-15 17:16）
用户报learning一会绿一会红。根因：_refresh_learning原本只在"executing AND stable"分支内调用，而点进进度框→画面变化→stable转红→execute不再调用→灯卡住；画面稳后execute恢复又刷成别的值→绿红交替闪。
修复：把_refresh_learning()移到execute判断之外，只要executing就每轮OCR独立刷新，读执行器真实状态，不绑stable。
单测：点进进度框设green后，模拟stable=false暂停execute两帧，灯仍稳定读green；直到check_progress等待结束(next dropdown)才转red。符合预期。

### 知识点特征检测完善（2026-12-15 17:30）
用户给真实知识点详情页截图：黑框=TYPE_3紫播放(视频),红框=已完成(灰✓)/未学习(红❗)。
- TYPE_3: 裁剪模板 templates/type3_play.png,加TEMPLATES+ICON_COLORS(紫#8b5cf6),颜色签名紫色判据(b>r+20,b>g+40,r>80)。实测5个播放图标分数0.98-1.0全检出。
- match_icons此前bug：固定阈值0.80跨分辨率失效(高清0.6小图0.48),且宽松阈值0.42在录屏UI上误检14个。修法：阈值0.60+亮度门槛(均值>150排除暗色UI误检)+颜色签名验证。benc帧3真图标保留、录屏0误检。
- 状态检测 detect_knowledge_status(image,raw)：用原始OCR raw(merge_lines会把状态和相邻行合并丢失位置),匹配独立词"已完成/未学习",颜色验证(未学习红占比>0.3,已完成<0.3)。实测已完成红占比0灰黑(181,182,188),未学习红0.58-0.64红橙(224,150,140)。
- infer_pil接入状态检测;COLORS加已完成#6a9e6a/未学习#e53935;models加KnowledgeStatus类+TYPE_3/已完成/未学习映射。
- 实测截图:TYPE_3×5 TYPE_2×1 已完成×4 未学习×2,与画面完全一致。
- TODO.md已建:用知识点图标检测替换learning灯(待接状态机)。

### 修已完成漏检（2026-12-15 17:33）
用户报"已完成"有时检测不到。根因：OCR把灰色的✓勾选读成"?",得到"?已完成",而detect_knowledge_status用clean全等匹配("已完成"),'?已完成'匹配不上→漏检。
修法：改用包含判断——len(text)<=8且含"已完成/已学完"或"未学习/未学"即认定,不再全等(容错OCR前缀误读?/符号)。
实测:状态帧已完成从3个→5个(带?前缀的2个补回);用户截图11特征(已完成5+未学习2+TYPE_2×1+TYPE_3×3)全部检出。

### 视频时长检测+按时长等待（2026-12-15 17:44）
用户思路：进度栏不变,不判断播放,直接拿视频时长等待播完。
- infer.py: RE_LEARN_PROGRESS(学习进度X%)/RE_SEGMENT_TIME(相关片段 00:00-06:52); detect_learning_progress(lines)返回所有时长栏(progress,duration_sec);实测进度栏图读到progress=0,duration_sec=412。COLORS加学习进度栏#0097a7,models加LearningProgress类。
- execution.py: _check_dd点进度框前先从objs读对应时长栏(y最近)存wait_sec,记play_start;check_progress改为按真实时间等待 elapsed>=wait_sec+2 才播完查下一个(未知时长兜底等WAIT_FRAMES*4帧)。reset加wait_sec/play_start。
- 单测: 点击读dur=412,100秒时playing 100/412,420秒时video done next dropdown;真实LearningProgress对象duration_sec=412✓。
- 注意:点进视频页后时长栏消失,所以必须点击前存时长。

### EXIT返回箭头特征（2026-12-15 17:50）
用户要把左上角返回箭头"<"作为EXIT特征,青色框。用户补充：只检测左上角。
- 模板 templates/exit_arrow.png(从40x55截图裁箭头17x28,深色58,68,80)。
- infer.py加 detect_exit(image,threshold=0.85)：独立模板匹配(深色箭头不走颜色签名),多尺度0.7-2.5,只在左上角区域(x<25%宽,y<20%高)搜索避免全图误检。实测详情页返回箭头(33,71)分数1.0,box=[33,71,50,99]。
- COLORS加EXIT=#00d0d0青色;models加EXIT->Feature映射。
- 实测:kind_color('EXIT')=#00d0d0,完整链路检出1个左上角箭头。

### 通知弹窗检测+暂停操作（2026-12-15 17:53）
用户报手机顶部有时弹QQ消息通知横幅(半透明深灰,如"小四SFA2026欢迎..."),需等它消失才操作。
- infer.py加 notification_visible(image,threshold=0.5)：顶部y6%-18%区域暗色像素(RGB<130)占比>0.5=有通知。实测有通知0.80、无通知0.02-0.13,阈值0.5干净区分。
- region_capture_ocr.py导入notification_visible;_poll_results在execute调用前用self.latest_frame检测通知,有通知则extra="⚠通知弹窗,暂停"并跳过状态机推进(不点击),通知消失才继续。

### 修通知暂停不可见（2026-12-15 17:56）
用户报有弹窗时没看到"通知暂停"文字。根因：①通知状态只在OCR结果回来时(0.5s)检查,且被elif not stable抢先显示"等stable";②状态栏文字会被fps/tick覆盖。
修法：①状态行加常驻 notify_label(绿"无通知"/红"⚠有通知"),独立于status文字不被覆盖;②通知检测移到tick()每帧(50ms)独立检测,存self.notif_active并立即更新灯;③_poll_results直接用notif_active,有通知则extra显示暂停并跳过状态机。

### TYPE_4蓝链接+外部链接弹框复制链接（2026-12-15 18:02）
用户：蓝色链接图标设TYPE_4(之前误认TYPE_3);打开TYPE_4弹出"这是一个外部链接"确认框要点"复制链接",且不能和通知预警混。
- templates/type4_link.png(蓝链接图标56x56,主色127,179,248)。
- 颜色区分紫vs蓝：真紫(162,139,247)g<160 b-g106;蓝(127,179,248)g>160 b-g66。TYPE_3紫色判据加gg<160,TYPE_4判据gg>160&rr<170。实测:链接图TYPE_4×2无TYPE_3;播放图TYPE_3×5无TYPE_4✓。
- dialog_visible(raw)：OCR含"外部链接/复制链接"=确认框。notification_visible(image,raw)先排除确认框避免暗遮罩误判。实测:弹框dialog=True通知False;QQ通知dialogFalse通知True✓。
- infer_pil:弹框出现时把"复制链接"按钮作为特征(dialog_visible且text=="复制链接")。COLORS TYPE_4/复制链接=#5b9bf5,models加映射。
- 采集器：导入_exec_click_local;_poll_results检测到"复制链接"特征且executing时点它中心,4秒内同位置不重复点;通知检测排除有复制链接特征的情况。

### 详情页逐知识点检查状态机（2026-12-15 18:25）
用户重设流程。改动：
- progress布尔(默认False),MAX_NO_FIND 20→8,VIDEO_TAIL_SEC=5。新增phase: learn_scan/learn_scroll_wait/learn_exit_wait/learn_process。
- 流程:点进度框→check_progress等检测到知识点图标→learn_scan(learning绿)→_knowledge_rows按y配对图标+状态(已完成/未学习)+时长。未学习→点图标中心progress=True cur_type=TYPE→learn_process。
- TYPE_1/2:等1秒(2帧)→点EXIT中心。TYPE_3:检测"学习中"蓝字(新特征,infer.py detect_knowledge_status加,COLORS#1e90ff)或时长栏→等时长+5秒缓冲自动出结果不点EXIT。TYPE_4:优先点"复制链接"特征中心否则屏幕中心,不点EXIT。处理完progress=False回learn_scan。
- 本页无未学习→下滑(SCROLL_STEP)找更多;连续8次画面不变(划到底且全完成)→点一次EXIT(learn_done防重复)→learning红回主列表。
- learning灯:进详情页绿,TYPE处理中保持绿,EXIT退出后红。禁用采集器旧复制链接自动点击(交状态机)。
- 单测:进详情页绿→点未学习TYPE_3→检测学习中→等412s→back learn_scan;TYPE_2/4处理正常。

### 修learning红bug:详情页图标直接触发（2026-12-15 18:27）
用户给已学完知识点截图查bug：画面有4个TYPE图标(青框)但learning是红的,状态栏scroll_find m0/0 c0/0。根因：状态机idle只看主章节,详情页没主章节→一直scroll_find下滑找主章节,永不进learn_scan。
修复：①idle开头检测知识点图标→直接enter detail(learning绿)；②scroll_find等待期间每帧检测图标→立即进详情页；③_resume_after_scroll开头也检测图标。三处都设phase=learn_scan,learning=green,learn_done=False,no_find=0,scroll_fp=None。
实测：详情页detected(4图标)在idle/scroll_find两种卡住状态都能enter detail→learning=green✓。

### 修划到底不点EXIT（2026-12-15 18:31）
用户报：全学完且在最底端(划超8遍)没点EXIT。根因：用_frame_fp画面指纹判划到底，但详情页到底后画面微动(时间/滚动条)让指纹每帧不同，no_find一直归零到不了8。
修复：learn_scan改用scroll_count累计下滑次数判划到底(不靠指纹)。本页无未学习项→scroll_count++并下滑；>=MAX_NO_FIND(8)→点EXIT一次(learn_done防重复)→learn_exit_wait。有未学习项要处理时重置scroll_count=0。
实测：全完成页累计3次(MOCK MAX_NO_FIND=3)后all done click EXIT,点EXIT中心(42,85)仅1次。

### 修通知误判+划到底3次等2秒+退出learning红（2026-12-15 18:34）
用户报：划到底检测改3次每次等2秒；BUG退出后learning没红且卡在"有通知"。
根因：①通知检测用"顶部暗色占比>0.5",而彩色课程封面图暗占比0.8→误判有通知→execute被跳过→learning卡绿。②其实真通知是"灰色暗"(RGB接近),封面是"彩色暗"(通道差异大)。
修复：
1. notification_visible改用"暗且灰"占比(三通道差<25且暗),阈值0.35。实测QQ通知True,彩色封面/课程页False。
2. MAX_NO_FIND 8→3,加LEARN_SCROLL_SEC=2,learn_scroll_wait按真实时间等2秒(scroll_start)。
3. 退出learning红：是通知误判连锁(execute被跳过),通知修好后learn_exit_wait正常执行设red。
实测:3次下滑后all done click EXIT(42,85);learn_exit_wait→learning=red。

### learning分流两套状态机+滚动时间1s（2026-12-15 18:40）
用户：主章节划1s、知识点划1s；BUG主章节页不走旧状态机。根因：之前在idle/scroll_find加的"检测图标进详情页"抢先触发,主章节页有图标残留就误进新状态机。
修复：
1. 时间：WAIT_FRAMES 6→2(≈1s),LEARN_SCROLL_SEC 2→1,MAIN_SCROLL_SEC=1(旧状态机scroll_find按真实时间等1s,用main_scroll_start)。
2. 分流：加OLD_PHASES(idle/scan_main/wait_main_expand/scan_children/wait_sub_expand/check_progress/scroll_find)和NEW_PHASES(learn_scan/learn_scroll_wait/learn_exit_wait/learn_process)。execute开头按learning分流：red时phase在新组→强制idle；green时phase在旧组(除check_progress)→强制learn_scan。
3. 旧状态机入口idle/scroll_find的图标检测加"无主章节"条件(mains_now空),有主章节就走旧逻辑。check_progress作为切换点检测到图标设green+phase=learn_scan。EXIT退出设red回旧。
实测：learning红主章节页走start/scan_main;红但卡新组→拉回;绿但卡旧组→切新并点未学习TYPE;新状态机各TYPE+划到底EXIT回归通过。

### 修跳过没看完的主章节（2026-12-15 18:47）
用户报：状态机有时继续下翻,跳过之前没看完的主章节。
根因：_resume_after_scroll下滑后看到任何未完成下拉框/主章节就全盘接收,且todo_mains分支把mains重置为当前画面的、mi=0→跳过前面章节;_scroll_for_more靠画面指纹判划到底也不稳。
修复：
1. _scroll_for_more改累计more_count判划到底,下滑时设finding_more=True标记。
2. _resume_after_scroll：finding_more时按文字(cur.text前12字)匹配当前章节是否还在画面;在→只接受当前章节标题y下方、下一章节标题y上方的未完成下拉框(过滤掉下一章节的框);不在→phase=more_exhausted→mi++切下一个。
3. todo_mains分支加not finding_more条件(finding_more时不重置mains/mi)。
4. 加more_exhausted phase(OLD_PHASES)处理章节看完切mi++。
5. _scroll_for_more画面指纹判定删除,直接more_count++。
实测：当前章节未完成下拉框+下一章标题→只收当前1个框mi=0不跳;当前章节文字滚出→more_exhausted。分流/新状态机/EXIT全回归通过。

### 修滑动画面窗口大小变化（2026-12-15 18:59）
用户报：每次滑动画面窗口大小都会变。根因：display每帧用self.label.winfo_width/height算disp_ratio,而status文字长短变化(每帧变)+legend长文本wraplength换行行数变化→Tk重算布局→label可用尺寸抖动→disp_ratio变→画面resize忽大忽小。
修复：画面区改用固定尺寸view_frame,place绝对定位(x4,y112,490x736),不受status/legend文字影响;label填满它;disp_ratio基于view_frame.winfo(固定490x736)。点击换算也用稳定disp_ratio。

### 修切到已做完子章节（2026-12-15 19:08）
用户报：有时会切到已经做完的子章节。根因：_resume_after_scroll的closed_subs收集所有收起子章节,没排除已展开处理过的。
修复：加done_subs列表+current_sub追踪。①展开子章节时(scan_children点三角/wait_sub_expand/已展开收集dds)设current_sub=title。②该子章节下拉框全处理完(ci>=len且child_kind==dd)时把current_sub移入done_subs。③收集子章节的3处(scan_main展开/wait_main_expand/_resume的closed_subs)过滤done_subs里的title。④切主章节4处(mi++或重建)调_clear_sub_records()清空记录(不同章节子项不共享)。
实测：done_subs含某子章节→不再选中;空→正常选。skipmain/分流/新状态机/EXIT全回归通过。

---

## 仓库地址

https://github.com/Lixianting0723/VideoScript （公开，MIT License）

详见 [免责声明](DISCLAIMER.md)。

### 修没跑完就提前done（2026-12-15 21:58）
用户报：脚本突然显示done但没跑完。根因两处：①MAX_NO_FIND=3(详情页划到底阈值)被旧状态机_try_scroll_find/_scroll_for_more复用,主章节页画面连续3次不变就误判划到底→done;②scan_main的mi>=len(mains)直接done,而mains是启动时可见快照,下方未滚到的章节永不处理。
修复：①加MAIN_MAX_NO_FIND=12,旧状态机划到底用它(详情页仍用MAX_NO_FIND=3不变);②scan_main的mi超出时改为下滑找更多章节(_try_scroll_find),由_resume的todo_mains分支重建列表继续,真滑到底才done。
实测：可见章节处理完→scroll_find不done;滑到底12次才done;详情页3次点EXIT不变。全回归通过。

### 修选中已完成下拉框（2026-12-15 22:08）
用户报：老是选中已做完(进度100%)的下拉框,不往下翻。根因：只有_resume_after_scroll收集dds时用_is_progress_100过滤,而主章节展开/子章节展开等4处初次收集直接用全部dds(含100%),导致状态机逐个点已完成框空转(虽然_check_dd会跳过但一屏多个就慢)。
修复：加_todo_dds(objs)只收进度<100%的下拉框并按y排序,替换4处收集点(scan_main后/wait_main_expand/子章节已展开/wait_sub_expand);全100%的子章节记入done_subs再下滑找下一个。
实测：3个框(2个100%+1个50%)只收50%那个;全100%不选中;全回归通过。

### 修选中100%框真因：OCR误读"讲度100%"（2026-12-15 22:20）
用户给录屏(22-18-07.mp4)报还是选中100%框。逐帧OCR分析发现真因：OCR把"进度100%"误读成"讲度100%",而RE_PROGRESS正则严格要求"进度"两字→匹配不到→progress=None→_is_progress_100返回False→100%框被当未完成点进去。真实帧3个框读到['进度100%','进度100%','讲度100%'],第三个提取不到progress。
修复：①RE_PROGRESS改为[进讲尽]度兼容误读;②_is_progress_100加text兜底(归一化O→0后搜100%)即使progress字段缺失也能判完成;③_resume_after_scroll的"见TYPE图标进详情页"加not mains条件(主章节列表页有已完成知识点图标,不能误入详情页点EXIT空转)。
实测:真实帧3个框全部progress=100%被排除;讲度/1OO%兜底判定对,50%不误判;全回归通过。

### 记录已完成子章节(按进度)+修进度判定bug（2026-12-15 23:30）
用户：点到已做完的子章节下拉框。需求：记录进度全100%的子章节,下次打开跳过(按进度不是掌握度)。
修progress判定bug：旧_is_progress_100的text兜底"100% in text"会把"进度0%掌握度100%"误判成完成。改_progress_value只提取[进讲尽]度后面的数字,不被掌握度干扰。
实现：models/infer加mastery字段(信息用,不参与判定);execution加_progress_value/_is_dd_progress_100/_record_mastered_sub/_is_sub_mastered,字段mastered_subs(切主章节清空);scan_children遇到已记录子章节直接ci++跳过不点;展开后下拉框全进度100%则记录。
实测:进度0%掌握度100%不误判;讲度100%兜底对;全进度100%记入,有<100%不记;已记录子章节skip不点;全回归通过。

### 加速A+B：签名容差判定+事件驱动下滑（2026-12-15 23:36）
用户嫌等待长。实测瓶颈：划到底12次~12s/章(上次为修提前done从3提到12),下滑固定等1s。
A方案：_frame_fp改为(kind,cx,cy)签名+_fp_equal容差比较(tol=6px)。OCR抖动几px不算画面变化→划到底计数不归零,MAIN_MAX_NO_FIND 12→4。真滚动(远超6px)仍识别。
B方案：scroll_find改事件驱动——下滑前存scroll_sig_before,画面签名变了(NewFrame到位)立即resume不等固定1s;没变则等SCROLL_MAX_WAIT=1.5s兜底防卡死。下滑发起处(_scroll_for_more/_try_scroll_find)存下滑前签名。加字段scroll_sig_before。
详情页learn_scroll_wait仍固定LEARN_SCROLL_SEC=1s(保守,视频页要稳),未动。VIDEO_TAIL_SEC=5未动。
实测:抖动3px签名不变、真滚动识别;画面变立即推进不等、没变等待、超时推进不卡死;全回归通过(划到底EXIT/分流/skipmain/子章节/进度判定)。

### 修顽固100%框bug真凶：_check_dd没用OCR容错函数（2026-12-15 23:42）
用户反复报点进100%框。全局排查所有click_local路径,发现真凶：_check_dd(实际点击下拉框的地方)里用裸float(prog)解析进度,而O混淆"1OO%"→float失败→except设pv=0.0→当成0%点进去!之前写的_progress_value(O→0归一化)根本没被_check_dd调用,所以修了N次都没用。
修复：_check_dd改用_progress_value(cur);读不出进度时保守跳过不盲点;日志pv用:.0f。_progress_value结构化字段也补上全角O归一化。
实测(关键回归checkdd_test)：正常100%/O混淆1OO%/全角１ＯＯ%全部不点;98%/50%正常点;乱码进度保守跳过。全回归通过。
教训：修复要顺着"实际执行路径"查,不能只改辅助函数——之前改了_progress_value/_is_progress_100/_todo_dds但真正点击的_check_dd没用上。

### 主章节已完成则折叠关掉（2026-12-15 23:50）
用户：主章节已完成(knowledge_points-completed=0)就关掉它。
实现：加_close_if_open(obj)(明确expanded=True才点三角折叠,与_open_if_closed对称);scan_main的remaining==0分支先_close_if_open(m),若折叠了则进wait_main_close等WAIT_FRAMES帧再回scan_main,已收起则直接mi++跳过。wait_main_close加入OLD_PHASES。
实测:已完成且展开→点三角1次进wait_main_close;已收起→直接跳过不点;等待后回scan_main;未完成章节不折叠。全回归通过。

### 修TYPE_3视频没看完就退出（2026-12-16 08:14）
用户回OCR主程序报：视频没等看完就退出,因为时长没第一时间加载。根因：TYPE_3检测"学习中"时若时长栏(相关片段00:00-06:52)还没被OCR读到,wait_sec=None,下一帧dur=None or 0→只等VIDEO_TAIL_SEC=5s就完成,视频根本没播完。
修复：video_waiting=True但wait_sec=None时,不再用dur=0倒计时,而是持续尝试重读时长栏(bars出现就更新wait_sec);最多等VIDEO_MAX_WAIT=120s兜底防卡死。拿到时长后仍按"时长+VIDEO_TAIL_SEC缓冲"等。时长正则RE_SEGMENT_TIME实测标准格式00:00-06:52正确读出412s。
实测:没时长不退出继续等;时长延迟加载被捕获;10/412s继续等;播完正常退;超时兜底不卡死。全回归通过。

### 修视频没看完退出的真凶：learn_scan把"学习中"当没项划走（2026-12-16 13:25）
用户给录屏(13-24-53.mp4)报还没修好。逐帧扒状态栏发现真流程：click progress box(dur=None)→enter detail→learn_scan显示"no todo,scroll#2/#3"→EXIT退出。根本没进TYPE_3!
根因：视频点进去后状态是"学习中"(蓝字kind=学习中),而_knowledge_rows的todo只认KnowledgeStatus的"未学习",状态为None→todo空→当没未学习项划到底退出。之前的时长修复根本没被调用。
修复：learn_scan在判定no todo划走之前,先检测"学习中"标记或时长栏,有则直接进TYPE_3等待流程(复用_process_knowledge),不划走。视频播完靠_process_knowledge的时长+缓冲逻辑。
实测:见学习中/时长栏→进TYPE_3不退出;未学习项仍优先点;真空没项才正常划到底退出。全回归通过。
教训同前：要顺着录屏里实际走的状态路径查,别只盯一个分支修。

### 修TYPE_3点图标没生效却干等（2026-12-16 13:44）
用户：程序正在等但没点视频播放；点TYPE_3图标中心就可以播放。根因：learn_scan点图标后进learn_process,若首次点击没命中(页面加载慢/坐标偏),就只检测"学习中/时长栏",没检测到就短等跳过——从不补点图标。且旧逻辑把"时长栏存在"当在播,但暂停时详情页也有时长栏→误判在播→干等。
修复：①TYPE_3的learning_now只认"学习中"蓝字,去掉bars兜底(暂停也有bars);②点图标时存last_icon_center+click_retry;③learn_process没检测到学习中且有图标坐标时,补点图标中心1次(只1次,防把正在播的视频点暂停),补点后才播放则正常进入等时长。
实测:暂停态补点图标;补点后播放进等待;补点1次后停止不死点;learn_scan见时长栏进TYPE_3。全回归通过。

### 修视频看完一直等不退出（2026-12-16 13:56）
用户：现在看完一直等不退出；建议检测"已完成"特征更方便。根因：旧退出只看时间elapsed<dur+5,时长读偏大/页面早播完都不退,且完全不看画面。
修复(用户建议为主)：TYPE_3等待时按优先级判完成：①检测当前知识点变"已完成"(KnowledgeStatus kind=已完成,位置须在当前图标下方0-130px,排除别的已完成知识点;没坐标就不认,防误判);②学习进度100%;③"学习中"连续LEARNING_GONE_FRAMES=6帧消失(防OCR抖动);④时间兜底elapsed≥dur+缓冲。去掉了旧的纯时间唯一判据。
实测7项:已完成状态退出;进度100%退出;单帧消失不退(防抖);连续6帧消失退;播放中继续等;时间兜底退;远处已完成不误退。全回归通过。

### 检查状态机EXIT判断:全完成+划到底才点EXIT（2026-12-16 13:59）
用户：learning绿且所有知识点都已完成,划到底端时可以点EXIT。排查发现learn_scan里"if learning_blue or has_video_bar→进TYPE_3"有bug:has_video_bar在详情页一直有(每个已完成的视频知识点下方都有"相关片段"时长栏)→全完成后仍被误判在播进TYPE_3干等,永不EXIT。
修复：进TYPE_3只认明确的"学习中"蓝字,去掉has_video_bar判据;没有未学习也没有学习中=都已完成→按scroll_count划到底点EXIT(learning绿+全完成+划到底→EXIT)。旧的"见时长栏进TYPE_3"两个测试改为"不误进TYPE_3"。
实测5项:全完成划到底点EXIT;学习中进TYPE_3不EXIT;有未完成点它;已完成视频带时长栏仍点EXIT;没划到底继续滑。全回归通过。
