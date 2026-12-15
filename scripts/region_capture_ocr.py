r"""
采样框采集器 + OCR 特征标注（实时版）
=====================================
在桌面画「中心透明、可拖」的采样框，实时采集框内画面，
后台线程用 infer.py 做 OCR，把约定的特征按颜色画到输出框上。

术语（避免混淆）：
  - 采样框 = 桌面上的黄框，框住要采集的屏幕区域
  - 输出框 = 显示采集结果 + OCR特征框的窗口

用途：通用屏幕采集 + OCR 特征可视化（屏幕元素检测流水线前端）。
原理：region_capture 的采样框 + infer.infer_pil/draw_boxes + 后台线程低频 OCR。

用法：
  .venv\Scripts\python.exe scripts/region_capture_ocr.py --fps 20 --ocr-interval 0.15

交互：
  - 拖采样框四边/四角调节，拖框内移动
  - 输出框实时显示 + OCR 特征框；按 S 保存 PNG
  - 【点击输出框画面】→ 自动点击采样框里对应屏幕位置（交互式定位）
  - 关闭输出框退出

性能：OCR 在 CPU 上约 3~5s/张，后台线程跑，不阻塞采集显示（显示仍 20fps）。
"""
import argparse
import ctypes
import json
import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from PIL import ImageGrab, ImageTk

# DPI 感知：tkinter 坐标与 ImageGrab 物理像素一致
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from infer import RapidOCR, infer_pil, draw_boxes, COLORS, notification_visible

# 交互式点击：把输出框里的点击映射到采样框对应的屏幕位置
try:
    from execution import (click as _exec_click, scroll as _exec_scroll,
                           reset_auto as _exec_reset, get_learning_state as _exec_learning,
                           get_auto_status as _exec_status, click_local as _exec_click_local)
except Exception:
    _exec_click = None
    _exec_scroll = None
    _exec_reset = _exec_learning = _exec_status = None
    _exec_click_local = None
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

TRANSPARENT = "#000001"
FRAME_COLOR = "#FFD700"
HANDLE = 10
DIRECTIONS = ["nw", "n", "ne", "e", "se", "s", "sw", "w"]


def normalize_box(x1, y1, x2, y2):
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


# 采样框位置持久化（两个采集脚本共用同一配置）
BOX_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "outputs", "capture_box.json")
DEFAULT_BOX = [100, 100, 500, 900]


def load_box():
    """读取上次的框位置；无配置/损坏则回退默认。"""
    try:
        with open(BOX_CONFIG, "r", encoding="utf-8") as f:
            box = json.load(f)
        if (isinstance(box, list) and len(box) == 4
                and all(isinstance(v, (int, float)) for v in box)):
            return [int(v) for v in box]
    except Exception:
        pass
    return list(DEFAULT_BOX)


def save_box(box):
    """保存框位置到配置（拖拽释放时调用）。"""
    try:
        os.makedirs(os.path.dirname(BOX_CONFIG), exist_ok=True)
        with open(BOX_CONFIG, "w", encoding="utf-8") as f:
            json.dump([int(v) for v in box], f)
    except Exception:
        pass


def hit_test(px, py, box, tol=HANDLE + 4):
    x1, y1, x2, y2 = box
    anchors = {"nw": (x1, y1), "n": ((x1 + x2) / 2, y1), "ne": (x2, y1),
               "e": (x2, (y1 + y2) / 2), "se": (x2, y2), "s": ((x1 + x2) / 2, y2),
               "sw": (x1, y2), "w": (x1, (y1 + y2) / 2)}
    for d, (ax, ay) in anchors.items():
        if abs(px - ax) <= tol and abs(py - ay) <= tol:
            return d
    if x1 <= px <= x2 and y1 <= py <= y2:
        return "move"
    return "out"


def resize_box(box, direction, dx, dy):
    x1, y1, x2, y2 = box
    if "w" in direction: x1 += dx
    if "e" in direction: x2 += dx
    if "n" in direction: y1 += dy
    if "s" in direction: y2 += dy
    return normalize_box(x1, y1, x2, y2)


class Overlay:
    def __init__(self, master, box):
        self.box = list(box)
        self.drag = None
        self.sw = master.winfo_screenwidth()
        self.sh = master.winfo_screenheight()
        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT)
        self.win.geometry(f"{self.sw}x{self.sh}+0+0")
        # 关闭采样框 → 保存位置并销毁整个程序（连带输出框）；Esc 同理
        self.win.protocol("WM_DELETE_WINDOW", self.save_and_quit)
        self.win.bind("<Escape>", lambda e: self.save_and_quit())
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.redraw()

    def redraw(self):
        self.canvas.delete("all")
        x1, y1, x2, y2 = self.box
        self.canvas.create_rectangle(x1, y1, x2, y2, outline=FRAME_COLOR, width=3)
        anchors = {"nw": (x1, y1), "n": ((x1 + x2) / 2, y1), "ne": (x2, y1),
                   "e": (x2, (y1 + y2) / 2), "se": (x2, y2), "s": ((x1 + x2) / 2, y2),
                   "sw": (x1, y2), "w": (x1, (y1 + y2) / 2)}
        for ax, ay in anchors.values():
            self.canvas.create_rectangle(ax - HANDLE / 2, ay - HANDLE / 2,
                                         ax + HANDLE / 2, ay + HANDLE / 2,
                                         fill=FRAME_COLOR, outline="white", width=1)

    def on_press(self, e):
        d = hit_test(e.x, e.y, self.box)
        if d != "out":
            self.drag = (d, e.x, e.y)

    def on_drag(self, e):
        if not self.drag: return
        d, lx, ly = self.drag
        dx, dy = e.x - lx, e.y - ly
        if d == "move":
            x1, y1, x2, y2 = self.box
            w, h = x2 - x1, y2 - y1
            nx1 = max(0, min(self.sw - w, x1 + dx))
            ny1 = max(0, min(self.sh - h, y1 + dy))
            self.box = [nx1, ny1, nx1 + w, ny1 + h]
        else:
            self.box = list(resize_box(self.box, d, dx, dy))
        self.box[0] = max(0, self.box[0]); self.box[1] = max(0, self.box[1])
        self.box[2] = min(self.sw, self.box[2]); self.box[3] = min(self.sh, self.box[3])
        self.drag = (d, e.x, e.y)
        self.redraw()

    def on_release(self, e):
        if self.drag:  # 拖拽结束 → 保存框位置
            save_box(self.get_box())
        self.drag = None

    def get_box(self):
        return tuple(normalize_box(*self.box))

    def save_and_quit(self):
        save_box(self.get_box())
        self.master.destroy()


class CaptureView:
    def __init__(self, master, fps, save_dir, ocr_interval, get_box):
        self.master = master
        self.interval = 1.0 / fps
        self.save_dir = save_dir
        self.ocr_interval = ocr_interval
        self.get_box = get_box
        self.last = 0
        self.frames = 0
        self.fps_stamp = time.time()
        self.cur_photo = None
        self.last_annotated = None
        self.disp_img_size = None  # 当前显示图像尺寸(宽,高)，用于点击坐标换算
        self.disp_ratio = 1.0      # 图像相对采集帧的缩放比

        # 线程共享状态
        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.detected = []
        self.det_lock = threading.Lock()
        self.result_queue = queue.Queue()
        self.ocr_running = False
        self.ocr_stamp = 0

        # stable 判定：连续3次OCR框重合度>=90% 且期间无操作 则稳定
        self.stable_ref = None       # 参考标注框列表 (t, boxes)
        self.stable = False          # 当前是否稳定
        self.stable_count = 0        # 连续"框不变"的OCR次数
        self.last_interact_ts = 0    # 最后一次对输出框操作的时间戳

        # execute 开关状态：Start/Stop 按钮控制，决定是否执行 execution.execute()
        self.executing = False
        self.execute_fn = None
        try:
            import execution as _ex
            self.execute_fn = getattr(_ex, "execute", None)
        except Exception:
            pass

        self.win = tk.Toplevel(master)
        self.win.title("输出框 · OCR特征标注")
        # 放在屏幕右侧（DPI物理坐标），避开默认采样框位置
        sw = master.winfo_screenwidth()
        self.win.geometry(f"580x860+{sw - 600}+40")
        self.win.attributes("-topmost", True)

        # ---- 主区域(左)：状态 + 图例 + 画面 ----
        main = tk.Frame(self.win)
        main.pack(side="left", fill="both", expand=True)
        # 状态行：左边 OCR 状态（限宽不撑破布局）；状态灯用 place 绝对定位在窗口右上角，
        # 不受状态文字长度影响，绝不消失。
        status_row = tk.Frame(main)
        status_row.pack(side="top", fill="x", padx=4, pady=4)
        self.status = tk.Label(status_row, text="初始化OCR...", anchor="w", fg="#333",
                               wraplength=360, justify="left")
        self.status.pack(side="left", fill="x", expand=True)
        # 通知状态灯（常驻，独立于status文字不被覆盖）：绿=无通知 / 橙红=有通知暂停
        self.notify_label = tk.Label(status_row, text="无通知", fg="#fff", bg="#2e9e5b",
                                     font=("Consolas", 9, "bold"), padx=6)
        self.notify_label.pack(side="right", padx=(0, 4))
        legend = " | ".join(f"{k}:{v}" for k, v in COLORS.items())
        self.legend = tk.Label(main, text=legend, anchor="w", fg="#888", wraplength=500)
        self.legend.pack(side="top", fill="x", padx=4)
        # 画面区固定尺寸：place 绝对定位，完全不受 status/legend 文字长短影响。
        # 窗口580x860，边栏在右约76px，主区域约500宽；顶部状态+图例约110px。
        self.view_frame = tk.Frame(main, bg="#222")
        self.view_frame.place(x=4, y=112, width=490, height=736)
        self.label = tk.Label(self.view_frame, bg="#222", cursor="crosshair")
        self.label.pack(fill="both", expand=True)

        # ---- 边栏(右)：竖排控制按钮 ----
        self._build_sidebar()
        # 点击输出框画面 → 点击采样框对应的屏幕位置（交互式）
        # 绑抬起(ButtonRelease)而非按下：按下时用户鼠标处于down状态，回调里合成
        # 的LEFTDOWN会被吞/状态冲突导致"点不动"。抬起后系统状态干净再合成点击。
        self.label.bind("<ButtonRelease-1>", self.on_click_image)
        # 在输出框画面上滚动 → 采样框对应位置滑动（上/下滑，Shift加速2倍）
        self.label.bind("<MouseWheel>", self.on_wheel_image)
        self.win.bind("<Key>", self.on_key)
        self.win.bind("<Button-1>", lambda e: self.win.focus_set())
        # 关闭输出框 → 销毁整个程序（连带采样框overlay）
        self.win.protocol("WM_DELETE_WINDOW", lambda: self.master.destroy())

        # 后台OCR线程
        self.ocr_thread = threading.Thread(target=self._ocr_worker, daemon=True)
        self.ocr_thread.start()
        self.win.after(200, self._poll_results)
        self.tick()

    def _build_sidebar(self):
        """右侧竖排控制边栏（参考工具条样式）。第一个按钮 Start/Stop 控制 execute。"""
        bar = tk.Frame(self.win, bg="#eef0f3", width=72)
        bar.pack(side="right", fill="y")
        bar.pack_propagate(False)

        # 状态灯放边栏顶部（place 绝对定位在 bar 内，不受其它控件挤压）
        self.learning_label = tk.Label(bar, text="learning", fg="#fff", bg="#d13438",
                                       font=("Consolas", 8, "bold"))
        self.learning_label.place(x=4, y=4, width=64, height=20)
        self.stable_label = tk.Label(bar, text="stable ?", fg="#fff", bg="#d13438",
                                     font=("Consolas", 8, "bold"))
        self.stable_label.place(x=4, y=26, width=64, height=20)

        tk.Label(bar, text="控制", bg="#eef0f3", fg="#888",
                 font=("Consolas", 9)).pack(side="top", pady=(52, 4))

        self.exec_btn = tk.Button(
            bar, text="▶\nStart", width=6, height=2,
            font=("Consolas", 9, "bold"), relief="flat",
            bg="#2e75b6", fg="#ffffff", activebackground="#1f4e79",
            command=self._toggle_execute)
        self.exec_btn.pack(side="top", pady=6, padx=4)

        self.exec_hint = tk.Label(bar, text="OFF", bg="#eef0f3", fg="#999",
                                  font=("Consolas", 8))
        self.exec_hint.pack(side="top")

        tk.Label(bar, text="—", bg="#eef0f3", fg="#ccc").pack(side="top", pady=4)
        # 上滑/下滑按钮：调用 execution.scroll(up/down, times=1)
        self.scroll_up_btn = tk.Button(
            bar, text="↑\n上滑", width=6, height=2,
            font=("Consolas", 9, "bold"), relief="flat",
            bg="#5b9bd5", fg="#ffffff", activebackground="#2e75b6",
            command=lambda: self._sidebar_scroll(True))
        self.scroll_up_btn.pack(side="top", pady=4, padx=4)
        self.scroll_dn_btn = tk.Button(
            bar, text="↓\n下滑", width=6, height=2,
            font=("Consolas", 9, "bold"), relief="flat",
            bg="#5b9bd5", fg="#ffffff", activebackground="#2e75b6",
            command=lambda: self._sidebar_scroll(False))
        self.scroll_dn_btn.pack(side="top", pady=4, padx=4)

    def _sidebar_scroll(self, up):
        """侧边栏滚动按钮：上滑/下滑均8倍，位置用采样框中心。"""
        self._mark_interact()
        if not _exec_scroll:
            self.status.config(text="scroll 未定义", fg="#c33")
            return
        times = 8
        try:
            _exec_scroll(up, times, box=self.get_box())  # restore 默认 True：鼠标归位
            self.status.config(text=f"{'上' if up else '下'}滑{times}格", fg="#085041")
        except Exception as ex:
            self.status.config(text=f"scroll错: {str(ex)[:30]}", fg="#c33")

    def _toggle_execute(self):
        """Start/Stop 切换：决定每轮 OCR 结果是否调用 execution.execute()。"""
        self._mark_interact()
        self.executing = not self.executing
        if self.executing:
            self.exec_btn.config(text="■\nStop", bg="#d13438",
                                 activebackground="#a4262c")
            self.exec_hint.config(text="ON", fg="#0a6")
            self.status.config(text="execute 已启动", fg="#0a6")
        else:
            if _exec_reset:
                _exec_reset()  # 重置自动学习状态机
            self.exec_btn.config(text="▶\nStart", bg="#2e75b6",
                                 activebackground="#1f4e79")
            self.exec_hint.config(text="OFF", fg="#999")
            self.learning_label.config(bg="#d13438")
            self.status.config(text="execute 已停止", fg="#333")

    def _refresh_learning(self):
        """从 execution 读 learning 状态，更新状态行的 learning 色块（只变色不写字）。"""
        if not _exec_learning:
            return
        state = _exec_learning()
        self.learning_label.config(bg="#2e9e5b" if state == "green" else "#d13438")

    def _ocr_worker(self):
        try:
            engine = RapidOCR()  # GPU加速引擎(gpu_engine)，线程内创建避免阻塞GUI
        except Exception as ex:
            self.result_queue.put(("error", f"OCR引擎失败: {ex}"))
            return
        while True:
            time.sleep(self.ocr_interval)
            with self.frame_lock:
                frame = self.latest_frame.copy() if self.latest_frame else None
            if frame is None:
                continue
            self.ocr_running = True
            try:
                res = infer_pil(frame, engine)
                self.result_queue.put(("ok", res["detected"], res["elapsed_seconds"]))
            except Exception as ex:
                self.result_queue.put(("error", str(ex)))
            finally:
                self.ocr_running = False

    STABLE_OCR_COUNT = 3  # 连续3次OCR框不变才算稳定

    def _update_stable(self, detected):
        """stable：连续3次OCR框重合度>=90% 且期间无操作 则稳定。"""
        boxes = [[float(v) for v in x["box"]] for x in detected]
        changed = True
        if self.stable_ref is not None:
            ref_boxes = self.stable_ref[1]
            if len(ref_boxes) == len(boxes) and boxes:
                # 按中心最近邻配对，算每个框的 IoU，要求全部 >=0.9
                ious = []
                for b in boxes:
                    bc = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
                    best = max(ref_boxes, key=lambda r: -((r[0]+r[2])/2 - bc[0])**2 - ((r[1]+r[3])/2 - bc[1])**2)
                    ix0, iy0 = max(b[0], best[0]), max(b[1], best[1])
                    ix1, iy1 = min(b[2], best[2]), min(b[3], best[3])
                    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
                    area_b = max(1, (b[2]-b[0]) * (b[3]-b[1]))
                    area_r = max(1, (best[2]-best[0]) * (best[3]-best[1]))
                    iou = inter / (area_b + area_r - inter)
                    ious.append(iou)
                changed = min(ious) < 0.9
            elif len(ref_boxes) != len(boxes):
                changed = True

        if changed:
            self.stable_ref = (time.time(), boxes)
            self.stable_count = 1
            if self.stable:
                self.stable = False
                self.stable_label.config(text="stable ?", bg="#d13438")
        else:
            self.stable_count += 1
            # 连续3次不变 且 最近一次操作早于本轮参考时间 → 稳定
            no_op = (self.last_interact_ts <= self.stable_ref[0]) if self.last_interact_ts else True
            if self.stable_count >= self.STABLE_OCR_COUNT and no_op and not self.stable:
                self.stable = True
                self.stable_label.config(text="stable ✓", bg="#2e9e5b")

    def _mark_interact(self):
        """标记一次对输出框的操作（点击/滑动/按按钮），打断 stable 连续计数。"""
        self.last_interact_ts = time.time()
        self.stable_ref = None       # 强制下一轮OCR重新开始计数
        self.stable_count = 0
        if self.stable:
            self.stable = False
            self.stable_label.config(text="stable ?", bg="#d13438")

    def _poll_results(self):
        try:
            while True:
                item = self.result_queue.get_nowait()
                if item[0] == "ok":
                    with self.det_lock:
                        self.detected = item[1]
                    # ---- stable 判定：2s 内框的位置+大小完全不变 ----
                    self._update_stable(item[1])
                    try:
                        elapsed = float(item[2])
                        etxt = f"{elapsed:.1f}s"
                    except (TypeError, ValueError):
                        etxt = "?s"
                    extra = ""
                    # 复制链接点击已交给状态机(TYPE_4)处理，这里不重复点。
                    # 仅检测存在与否供通知误判排除用（下方 has_copy_link）。
                    # 通知弹窗：用 tick 每帧算好的 notif_active，有通知暂停一切操作
                    notif = getattr(self, "notif_active", False)
                    if self.executing and notif:
                        extra = " | ⚠通知弹窗,暂停"
                    # Start 开启 且 stable 且无通知 才推进一步状态机
                    elif self.executing and self.stable and self.execute_fn:
                        try:
                            ret = self.execute_fn(item[1])
                            st = _exec_status() if _exec_status else ""
                            extra = f" | {st}:{ret}"
                        except Exception as ex:
                            extra = f" | execute错:{str(ex)[:30]}"
                    elif self.executing and not self.stable:
                        extra = " | 等stable"
                    elif self.executing and not self.execute_fn:
                        extra = " | execute未定义"
                    # learning 灯独立刷新：每轮OCR都读执行器真实状态，不绑在execute上，
                    # 避免 stable=false 时灯卡住/闪烁。
                    if self.executing:
                        self._refresh_learning()
                    self.status.config(text=f"OCR完成 {len(item[1])}特征 {etxt} | 按S保存{extra}", fg="#085041")
                else:
                    self.status.config(text=f"OCR错误: {item[1]}", fg="#c33")
        except queue.Empty:
            pass
        self.win.after(200, self._poll_results)

    def on_click_image(self, e):
        """点击输出框画面 → 换算到采样框对应屏幕位置 → 鼠标点击。"""
        self._mark_interact()
        if not self.disp_img_size:
            return
        # label 里图像居中显示：图像可能比 label 大（被居中裁剪），也可能是空白区。
        # 偏移可为负：图像居中时可见区左上角对应图像坐标 = -off。
        lw, lh = self.label.winfo_width(), self.label.winfo_height()
        iw, ih = self.disp_img_size
        off_x, off_y = (lw - iw) / 2, (lh - ih) / 2  # 允许负数（大图居中裁剪）
        img_x, img_y = e.x - off_x, e.y - off_y
        if not (0 <= img_x < iw and 0 <= img_y < ih):
            return  # 点在图像外的空白区，忽略
        # 延后到事件回调之外执行：tkinter 处理 ButtonRelease 回调期间，
        # 立即合成 SetCursorPos+mouse_event 可能与真实鼠标状态/消息队列冲突。
        # 用 after 排到下一个事件循环，确保真实抬起已完全处理完。
        self.win.after(30, lambda: self._fire_click(img_x, img_y))

    def _fire_click(self, img_x, img_y):
        """真正合成点击（在事件循环外调用，鼠标状态已干净）。"""
        box = self.get_box()
        if _exec_click:
            pos = _exec_click(img_x, img_y, box=box, ratio=self.disp_ratio)
        else:  # 兜底：老逻辑（不归位）
            local_x, local_y = img_x / self.disp_ratio, img_y / self.disp_ratio
            pos = (int(round(box[0] + local_x)), int(round(box[1] + local_y)))
            u = ctypes.windll.user32
            u.SetCursorPos(*pos); time.sleep(0.05)
            u.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0); time.sleep(0.05)
            u.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        self.status.config(text=f"已点击屏幕{pos}（鼠标已归位）", fg="#0a6")

    def on_wheel_image(self, e):
        """在输出框画面滚动 → 在采样框对应屏幕位置滑动。Shift=2倍。"""
        self._mark_interact()
        if _exec_scroll is None or not self.disp_img_size:
            return
        up = e.delta > 0
        times = 2 if (e.state & 0x0001) else 1  # Shift修饰键加速
        # 以鼠标在输出框的位置反推采样框屏幕位置作为滚动点
        lw, lh = self.label.winfo_width(), self.label.winfo_height()
        iw, ih = self.disp_img_size
        off_x, off_y = (lw - iw) / 2, (lh - ih) / 2  # 允许负数（大图居中裁剪）
        img_x, img_y = e.x - off_x, e.y - off_y
        box = self.get_box()
        cx = box[0] + (img_x / self.disp_ratio) if 0 <= img_x < iw else (box[0] + box[2]) / 2
        cy = box[1] + (img_y / self.disp_ratio) if 0 <= img_y < ih else (box[1] + box[3]) / 2
        _exec_scroll(up, times, box=box, center=(cx, cy))
        self.status.config(text=f"{'上滑' if up else '下滑'} ×{times}", fg="#0a6")

    def on_key(self, e):
        if e.char.lower() == "s" and self.last_annotated:
            os.makedirs(self.save_dir, exist_ok=True)
            name = f"cap_{time.strftime('%H%M%S')}.png"
            path = os.path.join(self.save_dir, name)
            self.last_annotated.save(path)
            self.status.config(text=f"已保存 {path}")

    def tick(self):
        now = time.time()
        if now - self.last >= self.interval:
            self.last = now
            box = self.get_box()
            try:
                img = ImageGrab.grab(bbox=box)
                with self.frame_lock:
                    self.latest_frame = img
                # 通知弹窗检测：每帧独立检测，立即更新常驻灯（不依赖OCR周期）
                # 排除"复制链接"确认框：它带暗遮罩会让顶部变暗，但不是通知
                try:
                    is_notif = notification_visible(img)
                    with self.det_lock:
                        has_copy_link = any(x.get("kind") == "复制链接" for x in self.detected)
                    if has_copy_link:
                        is_notif = False
                    if is_notif != getattr(self, "notif_active", None):
                        self.notif_active = is_notif
                        if is_notif:
                            self.notify_label.config(text="⚠有通知", bg="#d13438")
                        else:
                            self.notify_label.config(text="无通知", bg="#2e9e5b")
                except Exception:
                    pass
                # 调试：存一份未画框的原始帧，供三角检测调试
                try:
                    dbg = Path(__file__).resolve().parent.parent / "outputs" / "debug_frame.png"
                    img.save(dbg)
                except Exception:
                    pass
                # 用最新检测结果画框
                with self.det_lock:
                    detected = list(self.detected)
                display = draw_boxes(img.copy(), detected)
                self.last_annotated = display
                frame_w, frame_h = display.size  # 采集帧原始尺寸
                # 完整缩放进 label（保持宽高比），避免大图被居中裁剪导致看不到顶部/底部、
                # 以及点击坐标偏移算错。按 label 实际可用尺寸取最小缩放比。
                # 用固定 view_frame 尺寸(不是会随文字抖动的 label)，保证缩放比稳定
                avail_w = max(100, self.view_frame.winfo_width())
                avail_h = max(100, self.view_frame.winfo_height())
                self.disp_ratio = min(1.0, avail_w / frame_w, avail_h / frame_h)
                if self.disp_ratio < 1.0:
                    display = display.resize((int(frame_w * self.disp_ratio),
                                              int(frame_h * self.disp_ratio)))
                self.disp_img_size = display.size  # 显示图像尺寸(用于点击换算)
                self.cur_photo = ImageTk.PhotoImage(display)
                self.label.config(image=self.cur_photo)
            except Exception as ex:
                self.status.config(text=f"抓帧失败: {ex}", fg="#c33")
            self.frames += 1
            if now - self.fps_stamp >= 1.0:
                fps = self.frames / (now - self.fps_stamp)
                with self.det_lock:
                    n = len(self.detected)
                if not self.ocr_running and "OCR" not in self.status.cget("text"):
                    self.status.config(text=f"{fps:.0f}fps | {n}特征 | 点图=点击 滚轮=滑动 | S保存")
                self.frames = 0
                self.fps_stamp = now
        self.win.after(10, self.tick)


def main():
    ap = argparse.ArgumentParser(description="采样框采集 + 输出框标注 + OCR特征")
    ap.add_argument("--fps", type=float, default=20)
    ap.add_argument("--ocr-interval", type=float, default=0.15, help="OCR间隔秒(GPU约0.22s/张)")
    ap.add_argument("--save-dir", default="outputs/captures")
    ap.add_argument("--box", type=int, nargs=4, default=None,
                    help="框位置 x1 y1 x2 y2；不传则读取上次保存的位置")
    ap.add_argument("--reset-box", action="store_true", help="重置为默认框位置")
    args = ap.parse_args()
    # 框位置：显式指定 > 重置默认 > 读取上次保存 > 默认
    if args.box:
        box = list(args.box)
    elif args.reset_box:
        box = list(DEFAULT_BOX)
        save_box(box)
    else:
        box = load_box()
    root = tk.Tk()
    root.withdraw()
    overlay = Overlay(root, box)
    CaptureView(root, args.fps, args.save_dir, args.ocr_interval, overlay.get_box)
    root.mainloop()


if __name__ == "__main__":
    main()
