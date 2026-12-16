r"""
主章节特征访问函数
==================
提供两个函数，从图片里提取主章节("共X个知识点，已完成Y个")的：
  - get_total_knowledge_points()  -> 总知识点数 X
  - get_completed()               -> 已完成数 Y

输入可以是图片路径(str/Path)或 PIL.Image；OCR 复用 GPU 引擎并缓存，避免重复加载。

用法：
    from execution import get_total_knowledge_points, get_completed
    total = get_total_knowledge_points("data/screenshots/xxx.png")
    done  = get_completed("data/screenshots/xxx.png")

或一次跑完拿两个值（省一次 OCR）：
    from execution import get_main_chapter
    m = get_main_chapter(img)
    if m: print(m["total_knowledge_points"], m["completed"])
"""
import io
import json
import os
import ctypes
from ctypes import wintypes
import contextlib
import time
from pathlib import Path

from PIL import Image

from infer import infer_pil
from gpu_engine import make_engine

# 采样框位置配置（与采集脚本共用）
BOX_CONFIG = Path(__file__).resolve().parent.parent / "outputs" / "capture_box.json"
OUTPUT_MAXW = 500  # 输出框画面最大显示宽度（与 region_capture_ocr.py 的 maxw 一致）

# 引擎缓存（进程内只建一次，GPU初始化约4-5s）
_ENGINE = None


def _get_engine():
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = make_engine(gpu=True)
    return _ENGINE


def _as_image(source):
    """接受路径/PIL Image，统一返回 PIL.Image（RGB）。"""
    if isinstance(source, Image.Image):
        return source.convert("RGB")
    return Image.open(str(source)).convert("RGB")


def get_main_chapter(source, engine=None):
    """返回主章节特征dict（含 total_knowledge_points / completed / text / box），无则None。"""
    img = _as_image(source)
    eng = engine or _get_engine()
    with contextlib.redirect_stderr(io.StringIO()):  # 屏蔽onnxruntime的CUDA警告
        result = infer_pil(img, eng)
    for item in result["detected"]:
        if item["kind"] == "主章节特征":
            return item
    return None


def get_total_knowledge_points(source, *, default=None):
    """返回主章节的总知识点数(int)；没检测到返回 default。"""
    m = get_main_chapter(source)
    if m is None:
        return default
    return m["total_knowledge_points"]


def get_completed(source, *, default=None):
    """返回主章节的已完成知识点数(int)；没检测到返回 default。"""
    m = get_main_chapter(source)
    if m is None:
        return default
    return m["completed"]


def _load_sample_box():
    """读取采样框在屏幕上的位置 (x1,y1,x2,y2)。"""
    try:
        with open(BOX_CONFIG, "r", encoding="utf-8") as f:
            box = json.load(f)
        if isinstance(box, list) and len(box) == 4:
            return [float(v) for v in box]
    except Exception:
        pass
    return None


# Win32 鼠标事件（物理像素，与 DPI 感知的采样框坐标一致）
try:
    ctypes.windll.user32.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120  # 滚轮一格
SCROLL_RATIO = 0.10  # 单次滑动 = 画面高度的10%


def _cursor_pos():
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def click(x, y, *, box=None, ratio=None, delay=0.05, dry_run=False, restore=True):
    """点击【输出框】图像坐标 (x,y) 在【采样框】里对应的屏幕位置。

    坐标语义：x,y 是输出框里那张显示图像上的像素坐标（缩放后的图）。
    变换：输出框坐标 ÷ ratio → 采集帧局部坐标 → +采样框原点 → 屏幕坐标 → 点击。

    参数：
      box      : 可选，采样框屏幕位置 (x1,y1,x2,y2)；不传则从配置读实时值
      ratio    : 可选，显示图像相对采集帧的缩放比；不传则按 OUTPUT_MAXW 估算
      delay    : 按下/抬起间隔秒
      dry_run  : True 只返回坐标不真的点击（调试用）
    返回：(screen_x, screen_y)；无法获取采样框时返回 None。
    """
    sample_box = box or _load_sample_box()
    if sample_box is None:
        return None
    x1, y1, x2, y2 = sample_box
    fw, fh = x2 - x1, y2 - y1  # 采集帧 = 采样框大小
    # 显示缩放比：优先用调用方传入的实时值，否则按 OUTPUT_MAXW 估算
    if ratio is None:
        ratio = min(1.0, OUTPUT_MAXW / fw) if fw > 0 else 1.0
    # 反推：显示坐标 → 采集帧局部坐标 → 屏幕坐标
    local_x = x / ratio
    local_y = y / ratio
    screen_x = int(round(x1 + local_x))
    screen_y = int(round(y1 + local_y))

    if not dry_run:
        u = ctypes.windll.user32
        origin = _cursor_pos() if restore else None
        u.SetCursorPos(screen_x, screen_y)
        time.sleep(delay)
        u.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(delay)
        u.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        # 关键：抬起消息是异步派发的，必须等它真正投递到目标窗口再归位，
        # 否则抬起会被派发到归位后的输出框 → 投屏只收到按下收不到抬起 → 点击无效。
        if restore:
            time.sleep(max(delay, 0.12))
            u.SetCursorPos(*origin)  # 消息派发完再归位，视觉上鼠标几乎没动
    return (screen_x, screen_y)


def scroll(up=True, times=1, *, box=None, center=None, delay=0.03, dry_run=False, restore=True):
    """在采样框中心滑动滚轮：up=True上滑，up=False下滑。

    滑动幅度 = 输出框画面高度 × 10% × times，换算成滚轮格数(每格≈120px)。
      times=1(默认) 约滑画面高度的10%；times=2 约20%，以此类推。

    参数：
      up     : True 上滑 / False 下滑
      times  : 倍数(int，默认1)
      box    : 可选采样框屏幕位置；不传从配置读
      center : 可选滑动位置(屏幕坐标x,y)；不传用采样框中心
      dry_run: True 只计算不真滚动
    返回：(screen_x, screen_y, wheel_delta)；无采样框返回 None。
    """
    sample_box = box or _load_sample_box()
    if sample_box is None:
        return None
    x1, y1, x2, y2 = sample_box
    fw, fh = x2 - x1, y2 - y1
    # 滑动像素 = 画面高度 × 10% × 倍数 → 滚轮格数(每格120px)
    pixels = fh * SCROLL_RATIO * times
    notches = max(1, int(round(pixels / WHEEL_DELTA)))
    wheel_delta = notches * WHEEL_DELTA * (1 if up else -1)
    cx, cy = center or ((x1 + x2) / 2, (y1 + y2) / 2)
    sx, sy = int(round(cx)), int(round(cy))

    if not dry_run:
        u = ctypes.windll.user32
        origin = _cursor_pos() if restore else None
        u.SetCursorPos(sx, sy)
        time.sleep(delay)
        u.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)
        if restore:
            time.sleep(max(delay, 0.12))  # 等滚轮消息派发到投屏再归位，否则滚的是输出框
            u.SetCursorPos(*origin)
    return (sx, sy, wheel_delta)


# ============================================================================
# 自动学习状态机
# ============================================================================
# 由采集器 Start 按钮 + stable 触发，每帧 OCR 调 execute(detected) 推进一步。
# detected 是采集帧局部坐标的特征 dict 列表；用 click_local 直接点采样框对应屏幕位置。

from models import to_objects, MainChapter, SubChapter, SubChapterContent

# 模块级状态（跨 OCR 帧保持）
_AUTO = {
    "phase": "idle",        # idle/scan_main/wait_main_expand/scan_children/wait_sub_expand/check_progress/done
    "mains": [],            # 本轮主章节对象列表（按y排序）
    "mi": 0,                # 当前主章节索引
    "children": [],         # 当前主章节下的待检查项（子章节 或 下拉框）
    "ci": 0,                # 当前子项索引
    "wait": 0,              # 等待帧计数
    "learning": "red",      # green=点进进度框 / red=其他
    "log": [],              # 最近动作日志（供状态栏显示）
    "scroll_wait": 0,       # 下滑后等待OCR帧数
    "no_find": 0,           # 连续找不到目标框的下滑次数
    "scroll_fp": None,      # 上次下滑前的画面指纹(检测框坐标)，判断是否划到底
    "more_count": 0,        # 当前主章节下连续下滑找更多子项的次数
    "wait_sec": None,       # 当前视频时长(秒)，点进进度框时记录
    "play_start": None,     # 点击进度框时刻，用于按真实时间等待
    "progress": False,      # 详情页处理单个知识点动作中(True=正在处理,防重复)
    "learn_done": False,    # 本页EXIT是否已点过(划到底且全完成时才点一次)
    "cur_type": None,       # 当前正在处理的知识点TYPE
    "video_waiting": False, # TYPE_3是否已进入视频等待阶段
    "scroll_count": 0,      # 详情页无未学习项时的连续下滑次数(划到底判定)
    "scroll_start": None,   # 详情页下滑时刻(等待LEARN_SCROLL_SEC秒用)
    "main_scroll_start": 0, # 主章节页下滑时刻(等待MAIN_SCROLL_SEC秒用)
    "finding_more": False,  # 下滑是在找当前主章节更多子项(恢复时不要跳主章节)
    "done_subs": [],        # 已展开处理过的子章节标题(避免又切回做完的子章节)
    "current_sub": None,    # 当前正在处理的子章节标题
    "mastered_subs": [],    # 已完成子章节标题(其下所有下拉框进度100%)，下次遇到跳过
    "scroll_sig_before": None,  # B方案：下滑前画面签名，用于事件驱动判断新画面是否到位
    "last_icon_center": None,   # 刚点的TYPE图标坐标，TYPE_3未播放时重试点击用
    "click_retry": 0,           # TYPE_3重试点击次数(防无限点)
    "learning_gone_count": 0,   # TYPE_3"学习中"连续消失帧数(判断视频结束)
}

WAIT_FRAMES = 2             # 点击后等待的OCR帧数（约2×0.5s=1s）
MAX_NO_FIND = 3             # 详情页(新状态机)划到底阈值：连续3次无未学习项
MAIN_MAX_NO_FIND = 4        # 主章节列表划到底阈值：签名抗抖动后降到4(原12太慢)
LEARN_SCROLL_SEC = 1        # 详情页(新状态机)每次下滑后等待秒数
MAIN_SCROLL_SEC = 0.3       # 主章节下滑后"事件驱动"等待：画面变了立即走；这是没变化时的超时上限
SCROLL_MAX_WAIT = 1.5       # 下滑等待硬上限(秒)：防止画面一直判不变卡死
VIDEO_TAIL_SEC = 5          # TYPE_3视频等完后的额外缓冲秒数(保守多等几秒)
VIDEO_MAX_WAIT = 120        # 时长栏迟迟读不到时的最大等待(秒)，兜底防卡死(按最长视频估)
LEARNING_GONE_FRAMES = 6    # "学习中"连续消失多少帧才认定视频结束(防OCR抖动误判提前退出)

# 状态机组：learning=red走旧状态机(主章节遍历)，green走新状态机(详情页逐知识点)
OLD_PHASES = ("idle", "scan_main", "wait_main_expand", "wait_main_close", "scan_children",
              "wait_sub_expand", "check_progress", "scroll_find", "more_exhausted")
NEW_PHASES = ("learn_scan", "learn_scroll_wait", "learn_exit_wait", "learn_process")
SCROLL_STEP = 8             # 上滑/下滑默认倍数（统一）
SCROLL_MORE_STEP = SCROLL_STEP  # "下滑继续找"的单次格数


def _clear_sub_records():
    """切换到新主章节时清空子章节记录（不同章节的子章节同名不共享）。"""
    _AUTO["done_subs"] = []
    _AUTO["current_sub"] = None
    _AUTO["mastered_subs"] = []


def _alog(msg):
    _AUTO["log"].append(msg)
    if len(_AUTO["log"]) > 12:
        _AUTO["log"].pop(0)


def reset_auto():
    """重置自动学习状态（Stop时调用）。"""
    _AUTO.update(phase="idle", mains=[], mi=0, children=[], ci=0,
                 wait=0, learning="red", log=[], scroll_wait=0, no_find=0,
                 scroll_fp=None, more_count=0, wait_sec=None, play_start=None,
                 progress=False, learn_done=False, cur_type=None, video_waiting=False,
                 scroll_count=0, scroll_start=None, main_scroll_start=0, finding_more=False,
                 done_subs=[], current_sub=None, mastered_subs=[], scroll_sig_before=None,
                 last_icon_center=None, click_retry=0, learning_gone_count=0)


def get_learning_state():
    """返回当前 learning 状态：'green'(点进进度框) / 'red'(其他)。"""
    return _AUTO["learning"]


def get_auto_status():
    """返回状态机简要状态（供状态栏显示）。"""
    return f"{_AUTO['phase']} m{_AUTO['mi']}/{len(_AUTO['mains'])} c{_AUTO['ci']}/{len(_AUTO['children'])}"


def click_local(cx, cy, *, box=None):
    """点击【采集帧局部坐标】(cx,cy) 在屏幕上的对应位置。
    采集帧 = 采样框内容，所以 屏幕 = 采样框原点 + 局部坐标。
    """
    sample_box = box or _load_sample_box()
    if sample_box is None:
        return None
    sx = int(round(sample_box[0] + cx))
    sy = int(round(sample_box[1] + cy))
    u = ctypes.windll.user32
    origin = _cursor_pos()
    u.SetCursorPos(sx, sy)
    time.sleep(0.05)
    u.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.12)        # 等消息派发到投屏
    u.SetCursorPos(*origin)  # 归位
    return (sx, sy)


def _frame_fp(objs):
    """画面签名：每个特征(kind, cx, cy)，按y排序。配合_fp_equal做容差比较。"""
    sig = []
    for o in sorted(objs, key=lambda x: (x.box[1], x.box[0])):
        cx = (o.box[0] + o.box[2]) / 2
        cy = (o.box[1] + o.box[3]) / 2
        sig.append((getattr(o, "kind", ""), cx, cy))
    return tuple(sig)


def _fp_equal(fp1, fp2, tol=6):
    """两个签名是否"同一画面"：框数量和kind一致，且每个中心点坐标差<tol像素。
    A方案核心：用容差比较代替精确坐标相等，OCR抖动几px不算变化→划到底计数不归零。
    """
    if fp1 is None or fp2 is None:
        return fp1 == fp2
    if len(fp1) != len(fp2):
        return False
    for (k1, x1, y1), (k2, x2, y2) in zip(fp1, fp2):
        if k1 != k2 or abs(x1 - x2) > tol or abs(y1 - y2) > tol:
            return False
    return True


def scroll_down_local(times=SCROLL_STEP):
    """在采样框中心下滑滚轮（借 execution.scroll），用于寻找画面下方的框。"""
    return scroll(False, times=times)


def _box_center(obj):
    b = obj.box
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _open_if_closed(obj):
    """若章节三角形是收起(False)则点开返回True；已展开(True)或无三角返回False。
    关键：绝不点击已展开的章节——那会把它关掉（录屏bug根因）。"""
    tri = getattr(obj, "triangle", None)
    if tri is None:
        return False
    if tri.expanded is False:   # 明确收起才点
        click_local(*tri.center)
        return True
    return False                # 已展开(True)或未检出(None)都不点


def _close_if_open(obj):
    """若章节三角形是展开(True)则点它折叠返回True；已收起(False)或无三角返回False。
    用于主章节已完成时主动折叠，保持列表整洁、避免下方内容被撑开干扰下滑。"""
    tri = getattr(obj, "triangle", None)
    if tri is None:
        return False
    if tri.expanded is True:    # 明确展开才点(折叠它)
        click_local(*tri.center)
        return True
    return False


def _knowledge_rows(objs):
    """把当前画面按 y 配对成知识点行：每个 TYPE 图标 + 它下方最近的状态词。
    返回 [(icon_obj, status_str, duration_sec), ...] 按 y 排序。
    status_str: '已完成'/'未学习'/None。
    """
    from models import KnowledgePointIcon, KnowledgeStatus, LearningProgress
    icons = sorted([o for o in objs if isinstance(o, KnowledgePointIcon)
                    and o.kind in ("TYPE_1", "TYPE_2", "TYPE_3", "TYPE_4")],
                   key=lambda o: o.center[1])
    statuses = [o for o in objs if isinstance(o, KnowledgeStatus)]
    bars = [o for o in objs if getattr(o, "duration_sec", None)]
    rows = []
    for ic in icons:
        iy = ic.center[1]
        # 状态词：图标下方最近(允许图标行下方0-120px)
        below = [s for s in statuses if 0 <= s.center[1] - iy < 120]
        status = min(below, key=lambda s: s.center[1] - iy).kind if below else None
        # 时长栏：图标下方最近
        below_b = [b for b in bars if 0 <= b.center[1] - iy < 120]
        dur = min(below_b, key=lambda b: b.center[1] - iy).duration_sec if below_b else None
        rows.append((ic, status, dur))
    return rows


def execute(detected):
    """自动学习状态机：每次 OCR 帧调用一次，推进一步。

    流程：遍历主章节(total-completed≠0) → 点三角展开 → 若有子章节逐个点开
          → 检查下拉框 progress，非100%点"进度%掌握度%"框中心。
    learning：点进进度框时 green，其余 red。
    返回：状态字符串（供采集器状态栏显示）。
    """
    objs = to_objects(detected)
    phase = _AUTO["phase"]
    is_green = _AUTO.get("learning") == "green"

    # ===== 按 learning 分流两套状态机 =====
    # learning=red(旧状态机)：phase 若落在新状态机组，强制拉回旧入口
    if not is_green and phase in NEW_PHASES:
        _AUTO["phase"] = "idle"
        phase = "idle"
        _alog("learning红→回旧状态机")
    # learning=green(新状态机)：phase 若落在旧状态机组(除check_progress切换点外)，拉到 learn_scan
    if is_green and phase in OLD_PHASES and phase != "check_progress":
        _AUTO["phase"] = "learn_scan"
        phase = "learn_scan"
        _alog("learning绿→切新状态机")

    # 每次进入先按当前画面刷新主章节列表（画面可能滚动/变化）
    mains_now = sorted([o for o in objs if isinstance(o, MainChapter)],
                       key=lambda o: o.center[1])

    if phase == "idle":
        # 分流：无主章节但有知识点图标 → 详情页(learning绿)；有主章节 → 旧状态机遍历
        if not mains_now:
            icons_now = [o for o in objs if o.kind in ("TYPE_1", "TYPE_2", "TYPE_3", "TYPE_4")]
            if icons_now:
                _AUTO["phase"] = "learn_scan"
                _AUTO["learning"] = "green"
                _AUTO["learn_done"] = False
                _AUTO["no_find"] = 0
                _AUTO["scroll_fp"] = None
                _alog(f"idle检测到详情页图标×{len(icons_now)}")
                return f"enter detail ({len(icons_now)} icons)"
            # 画面没有主章节也没图标：可能目标在下方，下滑找
            return _try_scroll_find(objs, "无主章节,下滑找")
        # 有主章节 → 走旧状态机
        _AUTO["mains"] = mains_now
        _AUTO["mi"] = 0
        _AUTO["phase"] = "scan_main"
        _alog("启动")
        _AUTO["learning"] = "red"
        return "start"

    # 扫描主章节
    if phase == "scan_main":
        mains = _AUTO["mains"]
        if _AUTO["mi"] >= len(mains):
            # 当前可见主章节都处理完了，但下方可能还有未滚到的章节——先下滑找，别急着done
            # 由 _resume_after_scroll 的 todo_mains 分支重建列表继续；真滑到底才 done
            _AUTO["finding_more"] = False   # 明确：这次是找新主章节，允许重建列表
            return _try_scroll_find(objs, "可见主章节处理完,下滑找更多")
        m = mains[_AUTO["mi"]]
        # 用当前画面同名主章节更新对象（拿到最新 triangle/dropdowns）
        m = _match_current(m, mains_now) or m
        remaining = m.total_knowledge_points - m.completed
        if remaining == 0:
            # 主章节已完成(knowledge_points - completed = 0) → 先折叠关掉它，再跳过
            closed = _close_if_open(m)
            _AUTO["mi"] += 1
            _clear_sub_records()
            _AUTO["learning"] = "red"
            if closed:
                _AUTO["phase"] = "wait_main_close"
                _AUTO["wait"] = 0
                _alog(f"主章节{_AUTO['mi']}已完成,折叠关掉")
                return f"close done main {_AUTO['mi']}"
            _alog(f"主章节{_AUTO['mi']}已完成(已收起),跳过")
            return f"skip main {_AUTO['mi']}"
        # 未完成：只有收起才点三角展开；已展开直接进子项扫描（绝不误关）
        if _open_if_closed(m):
            _AUTO["phase"] = "wait_main_expand"
            _AUTO["wait"] = 0
            _AUTO["learning"] = "red"
            _alog(f"点主章节{_AUTO['mi']}三角展开")
            return "click main triangle"
        # 已展开 或 无三角 → 直接收集子项（不点、不关）
        _AUTO["phase"] = "scan_children"
        _AUTO["ci"] = 0
        subs = sorted([o for o in objs if isinstance(o, SubChapter)], key=lambda o: o.center[1])
        dds = _todo_dds(objs)   # 只收未完成(进度<100%)的下拉框
        done = _AUTO.get("done_subs", [])
        subs = [s for s in subs if (getattr(s, "title", "") or "") not in done]
        _AUTO["children"] = subs if subs else dds
        _AUTO["child_kind"] = "sub" if subs else "dd"
        _alog(f"主章节已展开/无需点,直接扫描{_AUTO['child_kind']}×{len(_AUTO['children'])}")
        return "main ready, scan"

    # 等已完成主章节折叠生效 → 回scan_main处理下一个
    if phase == "wait_main_close":
        _AUTO["wait"] += 1
        if _AUTO["wait"] < WAIT_FRAMES:
            _AUTO["learning"] = "red"
            return f"wait close {_AUTO['wait']}"
        _AUTO["phase"] = "scan_main"
        _AUTO["learning"] = "red"
        return "main closed, next"

    # 等主章节展开
    if phase == "wait_main_expand":
        _AUTO["wait"] += 1
        if _AUTO["wait"] < WAIT_FRAMES:
            _AUTO["learning"] = "red"
            return f"wait expand {_AUTO['wait']}"
        _AUTO["phase"] = "scan_children"
        _AUTO["ci"] = 0
        # 当前主章节展开后，收集它的子章节(若有)和下拉框
        m = _AUTO["mains"][_AUTO["mi"]]
        subs = [o for o in objs if isinstance(o, SubChapter)]
        dds = _todo_dds(objs)   # 只收未完成下拉框
        done = _AUTO.get("done_subs", [])
        subs = [s for s in subs if (getattr(s, "title", "") or "") not in done]
        if subs:
            _AUTO["children"] = sorted(subs, key=lambda o: o.center[1])
            _AUTO["child_kind"] = "sub"
        else:
            _AUTO["children"] = dds
            _AUTO["child_kind"] = "dd"
        _alog(f"展开后 children={_AUTO['child_kind']}×{len(_AUTO['children'])}")
        return f"got {_AUTO['child_kind']}"

    # 当前主章节下滑看完(标题滚出画面) → mi++ 切下一个主章节
    if phase == "more_exhausted":
        _AUTO["mi"] += 1
        _clear_sub_records()
        _AUTO["phase"] = "scan_main"
        _AUTO["ci"] = 0
        _AUTO["more_count"] = 0
        _AUTO["scroll_fp"] = None
        _AUTO["learning"] = "red"
        _alog(f"当前主章节看完,切mi={_AUTO['mi']}")
        return f"main exhausted, next mi={_AUTO['mi']}"

    # 扫描子项（子章节 或 下拉框）
    if phase == "scan_children":
        ch = _AUTO["children"]
        if not ch:
            # 展开后没找到任何子项 → 下滑继续找
            return _try_scroll_find(objs, "无子项,下滑找")
        if _AUTO["ci"] >= len(ch):
            # 当前可见子项处理完 —— 若正在处理子章节的下拉框，标记该子章节已做完
            if _AUTO.get("child_kind") == "dd" and _AUTO.get("current_sub"):
                done = _AUTO.setdefault("done_subs", [])
                if _AUTO["current_sub"] not in done:
                    done.append(_AUTO["current_sub"])
                _alog(f"子章节[{_AUTO['current_sub'][:8]}]做完,记录")
            # 不直接跳主章节！先下滑看有没有更多同属子项
            return _scroll_for_more(objs, "子项看完,下滑找更多")
        item = ch[_AUTO["ci"]]
        kind = _AUTO.get("child_kind", "dd")
        if kind == "sub":
            # 用当前画面同名子章节更新
            sub_now = [o for o in objs if isinstance(o, SubChapter)]
            item = _match_current(item, sub_now) or item
            # 查询是否已记录为完成(之前记录过)→ 直接跳过，不点开
            if _is_sub_mastered(item):
                _alog(f"子章节[{getattr(item,'title','')[:10]}]进度全100%,跳过")
                _AUTO["ci"] += 1
                return f"skip done sub {_AUTO['ci']}"
            # 只有收起才点开；已展开直接检查它下面的下拉框（绝不误关）
            if _open_if_closed(item):
                _AUTO["phase"] = "wait_sub_expand"
                _AUTO["wait"] = 0
                _AUTO["current_sub"] = getattr(item, "title", "")  # 记住当前子章节
                _AUTO["learning"] = "red"
                _alog(f"点子章节{_AUTO['ci']}三角展开")
                return "click sub triangle"
            # 已展开 → 先看当前画面的下拉框是否全部掌握，是则记录并跳过
            all_dds = [o for o in objs if isinstance(o, SubChapterContent)]
            if all_dds and all(_is_dd_progress_100(d) for d in all_dds):
                _record_mastered_sub(objs, item)
                _AUTO["ci"] += 1
                return f"skip done sub {_AUTO['ci']}"
            dds = _todo_dds(objs)
            if dds:
                _AUTO["children"] = dds
                _AUTO["child_kind"] = "dd"
                _AUTO["ci"] = 0
                _AUTO["current_sub"] = getattr(item, "title", "")  # 记住当前子章节
                _alog(f"子章节已展开,检查下拉框×{len(dds)}")
                return f"sub ready, {len(dds)} dd"
            # 展开但没有未完成下拉框 → 该子章节做完，记录后下滑找下一个
            sub_title = getattr(item, "title", "")
            if sub_title:
                done = _AUTO.setdefault("done_subs", [])
                if sub_title not in done:
                    done.append(sub_title)
            return _scroll_for_more(objs, "子章节已全完成,下滑找下一个")
        else:
            # 直接是下拉框：检查进度
            return _check_dd(item, objs)

    # 等子章节展开
    if phase == "wait_sub_expand":
        _AUTO["wait"] += 1
        if _AUTO["wait"] < WAIT_FRAMES:
            _AUTO["learning"] = "red"
            return f"wait sub {_AUTO['wait']}"
        # 子章节展开后，先判断是否全部掌握（记录之，下次跳过）
        all_dds = [o for o in objs if isinstance(o, SubChapterContent)]
        if all_dds and all(_is_dd_progress_100(d) for d in all_dds):
            # 用current_sub标题直接记入完成集合（不依赖对象匹配）
            sub_title = _AUTO.get("current_sub") or ""
            if sub_title:
                ms = _AUTO.setdefault("mastered_subs", [])
                if sub_title not in ms:
                    ms.append(sub_title)
                    _alog(f"子章节[{sub_title[:10]}]进度全100%,记录跳过")
            _AUTO["ci"] += 1
            _AUTO["phase"] = "scan_children"
            return f"skip done sub {_AUTO['ci']}"
        dds = _todo_dds(objs)   # 只收未完成下拉框
        if not dds:
            return _scroll_for_more(objs, "子章节展开但无未完成下拉框")
        _AUTO["children"] = dds
        _AUTO["child_kind"] = "dd"
        _AUTO["ci"] = 0
        _AUTO["phase"] = "scan_children"
        _alog(f"子章节展开, 下拉框×{len(dds)}")
        return f"got dropdowns {len(dds)}"

    # 点进进度框后的等待：等详情页加载出知识点图标 → 进入逐知识点检查
    if phase == "check_progress":
        _AUTO["wait"] += 1
        icons = [o for o in objs if o.kind in ("TYPE_1", "TYPE_2", "TYPE_3", "TYPE_4")]
        if icons:
            # 检测到知识点图标 → 确认进入详情页，learning变绿，开始逐知识点检查
            _AUTO["phase"] = "learn_scan"
            _AUTO["learning"] = "green"
            _AUTO["learn_done"] = False
            _AUTO["no_find"] = 0
            _AUTO["scroll_fp"] = None
            _alog(f"进入详情页,检测到知识点图标×{len(icons)}")
            return f"enter detail ({len(icons)} icons)"
        # 还没加载出图标：等几帧，超时则退回(避免死等)
        if _AUTO["wait"] >= WAIT_FRAMES * 3:
            _AUTO["ci"] += 1
            _AUTO["phase"] = "scan_children"
            _AUTO["learning"] = "red"
            _alog("详情页未出现图标,跳过")
            return "no icons, skip"
        return f"wait detail {_AUTO['wait']}"

    # 详情页逐知识点检查：从上往下，已完成跳过，未学习点进去处理
    if phase == "learn_scan":
        _AUTO["learning"] = "green"   # 详情页内保持绿
        rows = _knowledge_rows(objs)
        # 防止同一时刻重复处理：progress=True时不重复扫描
        if _AUTO.get("progress"):
            return "busy processing"
        # 找本页第一个未学习的知识点
        todo = [(ic, st, dur) for ic, st, dur in rows if st == "未学习"]
        if todo:
            ic, st, dur = todo[0]
            # 有未学习项要处理 → 说明还没到底，重置下滑计数
            _AUTO["scroll_count"] = 0
            # 点图标中心，进入处理；保存坐标供TYPE_3未播放时重试点击
            click_local(*ic.center)
            _AUTO["progress"] = True
            _AUTO["cur_type"] = ic.kind
            _AUTO["last_icon_center"] = ic.center  # TYPE_3重试点用
            _AUTO["wait_sec"] = dur
            _AUTO["wait"] = 0
            _AUTO["play_start"] = time.time()
            _AUTO["video_waiting"] = False
            _AUTO["click_retry"] = 0   # TYPE_3重试点计数
            _AUTO["phase"] = "learn_process"
            _alog(f"点{ic.kind}(未学习) y={ic.center[1]:.0f}")
            return f"click {ic.kind} (未学习)"
        # 关键：视频点进去后状态是"学习中"(蓝字)，不是"未学习"，上面的todo抓不到。
        # 只认明确的"学习中"蓝字才算在播放——不能用"时长栏存在"判断！
        # 因为每个已完成的视频知识点下方也显示"相关片段"时长栏，用它会导致全完成后还进TYPE_3干等、永不EXIT。
        learning_blue = [o for o in objs if o.kind == "学习中"]
        if learning_blue:
            bars_now = [o for o in objs if getattr(o, "duration_sec", None)]
            _AUTO["cur_type"] = "TYPE_3"
            _AUTO["progress"] = True
            _AUTO["video_waiting"] = False   # 让_process_knowledge重新初始化等待
            _AUTO["wait_sec"] = bars_now[0].duration_sec if bars_now else None
            _AUTO["wait"] = 0
            _AUTO["phase"] = "learn_process"
            _alog(f"learn_scan检测到学习中,进TYPE_3等待(时长{_AUTO['wait_sec']})")
            return "enter TYPE_3 from learning state"

        # 走到这里：没有"未学习"也没有"学习中" → 本页知识点都已完成(或没检测到未完成项)。
        # 按累计下滑次数判定划到底(不靠画面指纹，详情到底后微动会让指纹变化)，划到底点EXIT。
        # 这正是需求：learning绿 + 全部完成 + 划到底 → 点EXIT图标。
        if _AUTO["scroll_count"] >= MAX_NO_FIND:
            if not _AUTO.get("learn_done"):
                exits = [o for o in objs if o.kind == "EXIT"]
                if exits:
                    ex = min(exits, key=lambda o: o.center[0])  # 最左=左上角
                    click_local(*ex.center)
                    _alog("划到底全完成,点EXIT退出")
                else:
                    _alog("划到底但没检测到EXIT图标")
                _AUTO["learn_done"] = True
                _AUTO["phase"] = "learn_exit_wait"
                _AUTO["wait"] = 0
                _AUTO["scroll_count"] = 0
                return "all done, click EXIT"
        _AUTO["scroll_count"] += 1
        scroll_down_local(times=SCROLL_STEP)
        _AUTO["phase"] = "learn_scroll_wait"
        _AUTO["scroll_start"] = time.time()   # 下滑时刻，等待2秒
        return f"learn scan, no todo, scroll#{_AUTO['scroll_count']}"

    # 详情页内下滑后等待2秒 → 回到 learn_scan
    if phase == "learn_scroll_wait":
        _AUTO["learning"] = "green"
        started = _AUTO.get("scroll_start") or time.time()
        if time.time() - started < LEARN_SCROLL_SEC:
            return f"learn scroll wait {time.time() - started:.1f}s"
        _AUTO["phase"] = "learn_scan"
        return "resume learn scan"

    # 点EXIT后等待退出 → 回主章节列表, learning变红
    if phase == "learn_exit_wait":
        _AUTO["wait"] += 1
        if _AUTO["wait"] < WAIT_FRAMES:
            return f"exit wait {_AUTO['wait']}"
        _AUTO["phase"] = "scan_children"   # 退回主列表继续(下一个下拉框)
        _AUTO["learning"] = "red"
        _AUTO["ci"] += 1
        _AUTO["no_find"] = 0
        _AUTO["scroll_fp"] = None
        _alog("EXIT后回主列表,learning红")
        return "exited detail, red"

    # TYPE处理中：根据知识点类型分别处理
    if phase == "learn_process":
        _AUTO["learning"] = "green"   # TYPE处理中保持绿
        return _process_knowledge(objs)

    # 下滑找框：发滚轮 → 等待OCR刷新 → 重新观察(等待MAIN_SCROLL_SEC秒)
    if phase == "scroll_find":
        # 等待期间检测：无主章节且有图标 → 滑到了详情页，切新状态机
        icons_now = [o for o in objs if o.kind in ("TYPE_1", "TYPE_2", "TYPE_3", "TYPE_4")]
        if icons_now and not mains_now:
            _AUTO["phase"] = "learn_scan"
            _AUTO["learning"] = "green"
            _AUTO["learn_done"] = False
            _AUTO["no_find"] = 0
            _AUTO["scroll_fp"] = None
            _alog(f"scroll_find滑到详情页图标×{len(icons_now)}")
            return f"enter detail ({len(icons_now)} icons)"
        # B方案：事件驱动等待——画面签名变了(新内容已渲染)立即推进，不再盲等固定1s。
        # 签名没变则最多等SCROLL_MAX_WAIT兜底(防OCR一直判不变卡死)。
        now_sig = _frame_fp(objs)
        before = _AUTO.get("scroll_sig_before")
        elapsed = time.time() - _AUTO.get("main_scroll_start", 0)
        if before is not None and not _fp_equal(now_sig, before):
            # 画面已变化 → 新内容到位，立即处理
            _AUTO["scroll_sig_before"] = None
            return _resume_after_scroll(objs)
        if elapsed < SCROLL_MAX_WAIT:
            return f"main scroll wait {elapsed:.1f}s"
        # 超时(画面确实到底没变化) → 也推进，让_resume判断
        _AUTO["scroll_sig_before"] = None
        return _resume_after_scroll(objs)

    _AUTO["learning"] = "red"
    return phase


def _scroll_for_more(objs, reason):
    """当前可见子项看完后：下滑找同一主章节下的更多子项/下拉框。
    不关闭任何章节、不直接跳主章节。连续下滑无新目标才切下一个主章节/结束。
    """
    # 用累计下滑次数判定(不靠画面指纹，主章节页底部微动会让指纹变化致计数归零)
    _AUTO["more_count"] += 1
    if _AUTO["more_count"] >= MAIN_MAX_NO_FIND:
        # 连续下滑多次无新目标 = 这个主章节看完了 → 下一个主章节
        _AUTO["scroll_fp"] = None
        _AUTO["more_count"] = 0
        _AUTO["mi"] += 1
        _clear_sub_records()
        _AUTO["phase"] = "scan_main"
        _AUTO["ci"] = 0
        _AUTO["learning"] = "red"
        _alog("下滑到底,切下一个主章节")
        return "chapter done, next main"
    _AUTO["scroll_sig_before"] = _frame_fp(objs)  # B方案：记下滑前签名，用于判断新画面是否到达
    scroll_down_local(times=SCROLL_MORE_STEP)
    _AUTO["phase"] = "scroll_find"
    _AUTO["main_scroll_start"] = time.time()
    _AUTO["learning"] = "red"
    _AUTO["finding_more"] = True   # 标记：这次下滑是在"找当前主章节更多子项"，恢复时不要跳主章节
    _alog(f"{reason},下滑#{_AUTO['more_count']}")
    return f"scroll for more ({reason})"


def _try_scroll_find(objs, reason):
    """找不到目标框时：检查画面是否变化→下滑→进入等待。划到底则done。"""
    fp = _frame_fp(objs)
    # 连续多次且画面没变 → 判定划到底
    if _fp_equal(fp, _AUTO["scroll_fp"]):
        _AUTO["no_find"] += 1
    else:
        _AUTO["no_find"] = 0
    _AUTO["scroll_fp"] = fp
    if _AUTO["no_find"] >= MAIN_MAX_NO_FIND:
        _AUTO["phase"] = "done"
        _AUTO["learning"] = "red"
        _alog("划到底,停止")
        return "bottom reached, done"
    _AUTO["scroll_sig_before"] = fp  # B方案：下滑前签名
    scroll_down_local(times=SCROLL_STEP)
    _AUTO["phase"] = "scroll_find"
    _AUTO["main_scroll_start"] = time.time()
    _AUTO["learning"] = "red"
    _alog(f"{reason},下滑#{_AUTO['no_find']}")
    return f"scroll find ({reason})"


def _resume_after_scroll(objs):
    """下滑等待后：重新检测目标框，决定下一步。
    finding_more=True(正在找当前主章节的更多子项)时：保守处理——只接受当前主章节范围内的框，
    绝不因看到别的主章节而切 mi(避免跳过没看完的主章节)。
    """
    finding_more = _AUTO.get("finding_more", False)
    _AUTO["finding_more"] = False
    mains = sorted([o for o in objs if isinstance(o, MainChapter)], key=lambda o: o.center[1])
    dds = sorted([o for o in objs if isinstance(o, SubChapterContent)], key=lambda o: o.center[1])
    subs = sorted([o for o in objs if isinstance(o, SubChapter)], key=lambda o: o.center[1])
    # 下滑中滑到了详情页(知识点图标) → 直接进学习状态。
    # 关键：必须无主章节标题才认定详情页。主章节列表页里已学完的知识点行也有TYPE图标，
    # 若只看图标就进详情页，会把100%已完成列表误当详情页处理(点EXIT空转)。
    icons = [o for o in objs if o.kind in ("TYPE_1", "TYPE_2", "TYPE_3", "TYPE_4")]
    if icons and not mains:
        _AUTO["phase"] = "learn_scan"
        _AUTO["learning"] = "green"
        _AUTO["learn_done"] = False
        _AUTO["no_find"] = 0
        _AUTO["scroll_fp"] = None
        _alog(f"下滑后检测到知识点图标×{len(icons)},进详情页")
        return f"enter detail ({len(icons)} icons)"

    # 只看未完成的进度（100%的跳过）——只检测progress
    todo_dd = [d for d in dds if not _is_progress_100(d)]
    if finding_more:
        # 找当前主章节对象(按名字/位置匹配)，只接受它下方的下拉框，避免切到下一个主章节
        cur = _AUTO["mains"][_AUTO["mi"]] if _AUTO["mi"] < len(_AUTO["mains"]) else None
        # 按文字找当前章节(滚动后位置会变，位置最近邻会误匹配到下一章节)
        cur_now = None
        if cur is not None:
            cur_text = (getattr(cur, "text", "") or "")[:12]
            for m in mains:
                if cur_text and cur_text in (getattr(m, "text", "") or ""):
                    cur_now = m
                    break
        if cur_now is None:
            # 当前主章节已滚出画面 → 本章节看完，交回扫描走 mi++ 流程
            _AUTO["phase"] = "more_exhausted"
            return "current main scrolled off, check exhausted"
        cur_top = cur_now.box[1]
        # 下一个主章节(画面里 y 更大的)顶部作为下界：过滤掉属于下一个章节的框
        next_tops = [m.box[1] for m in mains if m.box[1] > cur_top]
        lower = min(next_tops) if next_tops else float("inf")
        todo_dd = [d for d in todo_dd if cur_top - 30 <= d.box[1] < lower]
    if todo_dd:
        _AUTO["children"] = todo_dd
        _AUTO["child_kind"] = "dd"
        _AUTO["ci"] = 0
        _AUTO["phase"] = "scan_children"
        _AUTO["scroll_fp"] = None
        _AUTO["more_count"] = 0
        _alog(f"下滑后找到未完成下拉框×{len(todo_dd)}")
        return f"found {len(todo_dd)} todo dropdowns"

    # 有收起的子章节 → 展开它（排除已做过的，避免又切回完成章节）
    done = _AUTO.get("done_subs", [])
    closed_subs = [s for s in subs
                   if getattr(s, "triangle", None) and s.triangle.expanded is False
                   and (getattr(s, "title", "") or "") not in done]
    if closed_subs:
        _AUTO["children"] = closed_subs
        _AUTO["child_kind"] = "sub"
        _AUTO["ci"] = 0
        _AUTO["phase"] = "scan_children"
        _AUTO["scroll_fp"] = None
        _AUTO["more_count"] = 0
        _alog(f"下滑后找到收起子章节×{len(closed_subs)}")
        return f"found {len(closed_subs)} closed subs"

    # 有未完成的主章节
    todo_mains = [m for m in mains if m.total_knowledge_points - m.completed != 0]
    if todo_mains and not finding_more:
        # 非finding_more(初次下滑找章节)：按画面重建章节列表
        _AUTO["mains"] = todo_mains
        _AUTO["mi"] = 0
        _clear_sub_records()
        _AUTO["phase"] = "scan_main"
        _AUTO["scroll_fp"] = None
        _AUTO["more_count"] = 0
        _alog(f"下滑后找到未完成主章节×{len(todo_mains)}")
        return f"found {len(todo_mains)} todo mains"
    # finding_more 时若还有下拉框/子章节(属于当前章节) → 上面已处理；
    # 走到这说明当前章节范围无更多目标 → 视作看完，继续原 mi++ 流程

    # 还有可见下拉框但都是100%、或有已展开子章节（其下拉框可能要再下滑）
    if dds or subs:
        _AUTO["scroll_fp"] = None
        return _scroll_for_more(objs, "下滑后目标都已完成,继续找")

    # 画面空白：继续下滑（用 try_scroll_find 的划到底计数）
    return _try_scroll_find(objs, "下滑后仍无框")


def _progress_value(obj):
    """提取下拉框的"进度X%"数值(只看进度，绝不能被"掌握度100%"干扰)。
    ①结构化progress字段优先；②text里正则匹配[进讲尽]度后面的数字(OCR误读容错)。
    返回 float 进度值，提取不到返回 None。
    """
    prog = (getattr(obj, "progress", "") or "")
    if prog:
        try:
            p = str(prog).replace("%", "")
            for ch in ("O", "o", "Ｏ", "ｏ", "〇", "○"):  # 半角/全角O混淆
                p = p.replace(ch, "0")
            return float(p.strip())
        except (ValueError, TypeError):
            pass
    text = (getattr(obj, "text", "") or "")
    normalized = text.replace("Ｏ", "0").replace("O", "0").replace("ｏ", "0").replace("○", "0")
    import re
    # 只匹配"进度/讲度/尽度"后面的数字，不匹配"掌握度100%"
    m = re.search(r"[进讲尽]\s*度\s*(\d{1,3})\s*%", normalized)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            pass
    return None


def _is_progress_100(obj):
    """下拉框进度是否100%——只认"进度X%"里的X，不看掌握度。"""
    v = _progress_value(obj)
    return v is not None and v >= 100.0


def _todo_dds(objs):
    """收集未完成(进度<100%)的下拉框，按y排序。已完成的直接排除，避免逐个空转。"""
    dds = [o for o in objs if isinstance(o, SubChapterContent) and not _is_progress_100(o)]
    return sorted(dds, key=lambda o: o.center[1])


def _is_dd_progress_100(dd):
    """单个下拉框是否"进度100%"（用进度判，不看掌握度）。"""
    return _is_progress_100(dd)


def _record_mastered_sub(objs, sub):
    """记录已完成子章节：其下所有下拉框"进度"都100%→记入mastered_subs。
    子章节无下拉框时不记（数据不足，保守处理）。返回 True=本次新记录。
    """
    title = (getattr(sub, "title", "") or "").strip()
    if not title:
        return False
    dds = [o for o in objs if isinstance(o, SubChapterContent)]
    if not dds:
        return False
    if all(_is_dd_progress_100(d) for d in dds):
        ms = _AUTO.setdefault("mastered_subs", [])
        if title not in ms:
            ms.append(title)
            _alog(f"子章节[{title[:10]}]进度全100%,记录跳过")
            return True
    return False


def _is_sub_mastered(sub):
    """查询子章节是否已记录为完成（按标题匹配）。"""
    title = (getattr(sub, "title", "") or "").strip()
    return bool(title) and title in _AUTO.get("mastered_subs", [])


def _process_knowledge(objs):
    """详情页里点进一个未学习知识点后，按TYPE分派处理。处理完progress=False，回learn_scan。"""
    typ = _AUTO.get("cur_type")
    waited = _AUTO["wait"]
    started = _AUTO.get("play_start") or time.time()
    elapsed = time.time() - started

    if typ in ("TYPE_1", "TYPE_2"):
        # 点进图标后等1秒 → 点EXIT中心 → progress=False
        if waited < 2:   # 约1秒(2帧)
            _AUTO["wait"] += 1
            return f"{typ} wait 1s ({waited})"
        exits = [o for o in objs if o.kind == "EXIT"]
        if exits:
            click_local(*min(exits, key=lambda o: o.center[0]).center)
        _alog(f"{typ}处理完,点EXIT")
        progress = False

    elif typ == "TYPE_3":
        # 判断"正在学习中"：只认明确的"学习中"蓝字。
        # 不能用时长栏(bars)兜底——暂停时详情页也显示"相关片段 00:00-06:52"，会误判成在播→干等不点播放。
        learning_blue = [o for o in objs if o.kind == "学习中"]
        bars = [o for o in objs if getattr(o, "duration_sec", None)]
        learning_now = bool(learning_blue)
        if learning_blue:
            _AUTO["learning_gone_count"] = 0   # 看到学习中就重置消失计数
        if learning_now and not _AUTO.get("video_waiting"):
            _AUTO["video_waiting"] = True
            _AUTO["play_start"] = time.time()
            _AUTO["wait_sec"] = bars[0].duration_sec if bars else None
            _AUTO["learning_gone_count"] = 0
            _alog(f"TYPE_3正在学习中,等时长{_AUTO['wait_sec']}s")
            return "TYPE_3 learning, start wait"

        if _AUTO.get("video_waiting"):
            dur = _AUTO.get("wait_sec")
            # 画面真实反馈优先（用户建议）：检测当前知识点是否变成"已完成" —— 最直接可靠。
            # 视频看完后状态从"学习中"→"已完成"，用位置匹配确认是当前视频对应的那个。
            from models import KnowledgeStatus
            done_status = [o for o in objs if isinstance(o, KnowledgeStatus) and o.kind == "已完成"]
            center = _AUTO.get("last_icon_center")
            cur_done = False
            if done_status and center:
                # 只认图标下方0-130px的"已完成"(当前视频那行)，排除别的已完成知识点。
                # 没坐标时绝不算——否则随便一个已完成知识点都会误判当前视频看完。
                near = [s for s in done_status if 0 <= s.center[1] - center[1] < 130]
                cur_done = bool(near)
            prog_vals = [b.progress for b in bars if getattr(b, "progress", None) is not None]
            if cur_done:
                _alog("TYPE_3检测到已完成状态,视频看完")
                progress = False
            elif prog_vals and max(prog_vals) >= 100:
                _alog("TYPE_3学习进度100%,视频看完")
                progress = False
            elif not learning_blue:
                # "学习中"消失可能只是OCR抖动，需连续多帧消失才算结束(防误判提前退出)
                gone = _AUTO.get("learning_gone_count", 0) + 1
                _AUTO["learning_gone_count"] = gone
                if gone >= LEARNING_GONE_FRAMES:
                    _alog(f"TYPE_3学习中连续{gone}帧消失,视频结束")
                    progress = False
                else:
                    return f"TYPE_3 learning gone {gone}/{LEARNING_GONE_FRAMES}"
            elif dur is None:
                # 时长还没读到：继续重读，最多VIDEO_MAX_WAIT兜底
                if bars and any(getattr(b, "duration_sec", None) for b in bars):
                    _AUTO["wait_sec"] = next(b.duration_sec for b in bars if b.duration_sec)
                    _alog(f"TYPE_3时长延迟加载:{_AUTO['wait_sec']}s")
                    return "TYPE_3 duration loaded late"
                if elapsed < VIDEO_MAX_WAIT:
                    return f"TYPE_3 waiting for duration {elapsed:.0f}s"
                _alog("TYPE_3超时没读到时长,完成")
                progress = False
            elif elapsed >= dur + VIDEO_TAIL_SEC:
                # 时间兜底：超过时长+缓冲也完成(防进度/状态OCR一直读不到卡死)
                _alog(f"TYPE_3超时{elapsed:.0f}s≥{dur}+{VIDEO_TAIL_SEC},完成")
                progress = False
            else:
                return f"TYPE_3 playing {elapsed:.0f}/{dur}s (prog{max(prog_vals) if prog_vals else 0}%)"
        else:
            # 没检测到"正在学习中"：视频可能没开始播(首次点击没命中)。
            # 关键：重试点TYPE图标中心(用户确认点图标中心即可播放)，而不是干等或跳过。
            center = _AUTO.get("last_icon_center")
            retry = _AUTO.get("click_retry", 0)
            # 用当前画面的同名TYPE_3图标更新坐标(页面滚动后位置会变)
            icons_now = [o for o in objs if o.kind == "TYPE_3"]
            if icons_now:
                center = min(icons_now, key=lambda o: abs(o.center[1] - (center[1] if center else 0))).center
            # 只补点1次：首次点击偶尔没命中，补一次即可；连点多次会把正在播放的视频点暂停。
            if center and retry < 1:
                click_local(*center)
                _AUTO["click_retry"] = retry + 1
                _AUTO["wait"] = 0
                _alog(f"TYPE_3未播放,补点图标中心1次")
                return f"TYPE_3 retry click icon ({retry+1})"
            # 重试点尽仍未播放 → 短等几帧再判(避免误判)
            if waited < WAIT_FRAMES * 3:
                _AUTO["wait"] += 1
                return f"TYPE_3 not learning, wait {waited}"
        progress = False
        _AUTO["video_waiting"] = False
        _alog("TYPE_3视频完成(自动出结果)")

    elif typ == "TYPE_4":
        # 点进去后点"复制链接"即可,不点EXIT
        if waited < 2:
            _AUTO["wait"] += 1
            return f"TYPE_4 wait ({waited})"
        # 优先点"复制链接"按钮特征中心；没有则点屏幕中心(采样框中心)
        links = [o for o in objs if o.kind == "复制链接"]
        if links:
            click_local(*links[0].center)
            _alog("TYPE_4点复制链接按钮")
        else:
            box = _load_sample_box()
            if box:
                cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                click_local(cx, cy, box=box)
            _alog("TYPE_4点屏幕中心(复制链接)")
        progress = False

    else:
        progress = False

    # 处理完：progress=False，回详情页继续检查
    _AUTO["progress"] = False
    _AUTO["cur_type"] = None
    _AUTO["video_waiting"] = False
    _AUTO["phase"] = "learn_scan"
    _AUTO["wait"] = 0
    return f"{typ} done, back to learn_scan"


def _check_dd(item, objs):
    """检查一个下拉框：progress==100% 跳过；否则点它中心，learning=green。"""
    # 用当前画面同名下拉框更新
    dds = [o for o in objs if isinstance(o, SubChapterContent)]
    cur = _match_current(item, dds) or item
    # 关键：必须用_progress_value(OCR容错+只认进度)，不能用裸float(prog)——
    # 否则OCR把100%读成"1OO%"时float失败→pv=0→误点100%框(这个bug反复出现的真凶)
    pv = _progress_value(cur)
    if pv is None:
        # 连进度都读不出来 → 保守跳过，不盲点(宁可漏也别点进已完成框)
        _AUTO["ci"] += 1
        _AUTO["learning"] = "red"
        _alog(f"下拉框{_AUTO['ci']}进度读不出,保守跳过")
        return f"dd {_AUTO['ci']} skip (unreadable)"
    if pv >= 100.0:
        _AUTO["ci"] += 1
        _AUTO["learning"] = "red"
        _alog(f"下拉框{_AUTO['ci']}进度100%,跳过")
        return f"dd {_AUTO['ci']} done"
    # 非100%：点"进度%掌握度%"框中心
    # 点进视频页后时长栏会消失，所以点击前先从当前帧读取对应视频的时长存下来。
    bars = [o for o in objs if getattr(o, "duration_sec", None)]
    dur = None
    if bars:
        # 取 y 最接近被点进度框的时长栏（同一行附近）
        cy = cur.center[1]
        bar = min(bars, key=lambda b: abs(b.center[1] - cy))
        dur = bar.duration_sec
    click_local(*cur.center)
    _AUTO["learning"] = "green"
    _AUTO["phase"] = "check_progress"
    _AUTO["wait"] = 0
    _AUTO["wait_sec"] = dur            # 视频时长(秒)，None表示未知
    _AUTO["play_start"] = time.time()  # 点击时刻，按真实时间等待
    _alog(f"点下拉框{_AUTO['ci']} (进度{pv:.0f}%, 时长{dur}s)")
    return f"click progress box (dur={dur}s)"


def _match_current(obj, candidates):
    """按 kind + box中心最近邻，从当前画面候选里找 obj 对应的最新对象。"""
    if not candidates:
        return None
    cx, cy = _box_center(obj)
    # 同类型优先
    same = [c for c in candidates if type(c) is type(obj)] or candidates
    return min(same, key=lambda c: (_box_center(c)[0] - cx) ** 2 + (_box_center(c)[1] - cy) ** 2)


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else (
        str(Path(__file__).resolve().parent.parent / "data" / "screenshots" / "s3_point.jpg"))
    # 一次OCR拿两个值（推荐用法）
    m = get_main_chapter(path)
    if m:
        print(f"text={m['text']}")
        print(f"total_knowledge_points={m['total_knowledge_points']}")
        print(f"completed={m['completed']}")
    else:
        print("未检测到主章节特征")
    # click 演示（dry_run 只算坐标不点击）
    if len(sys.argv) > 3 and sys.argv[2] == "click":
        px, py = float(sys.argv[3]), float(sys.argv[4])
        print(f"click({px},{py}) -> 屏幕坐标 {click(px, py, dry_run=True)}")
