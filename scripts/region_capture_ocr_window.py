r"""
桌面取景框采集器 + OCR 特征标注（实时版）
=========================================
在桌面画「中心透明、黄框可拖」的取景框，实时采集框内画面，
后台线程用 infer.py 做 OCR，把约定的特征按颜色画到采集画面上。

用途：通用屏幕采集 + OCR 特征可视化（屏幕元素检测流水线前端）。
原理：region_capture 的取景框 + infer.infer_pil/draw_boxes + 后台线程低频 OCR。

用法：
  .venv\Scripts\python.exe scripts\region_capture_ocr.py --fps 20 --ocr-interval 0.15

交互：
  - 拖黄框四边/四角调节，拖框内移动
  - 右侧「采集画面」实时显示 + OCR 特征框；按 S 保存 PNG
  - 关闭采集窗口退出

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
from PIL import ImageGrab, ImageTk

# DPI 感知：tkinter 坐标与 ImageGrab 物理像素一致
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from infer import RapidOCR, infer_pil, draw_boxes, COLORS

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
        # 关闭黄框 → 保存位置并销毁整个程序（连带采集窗口）；Esc 同理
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

        # 线程共享状态
        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.detected = []
        self.det_lock = threading.Lock()
        self.result_queue = queue.Queue()
        self.ocr_running = False
        self.ocr_stamp = 0

        self.win = tk.Toplevel(master)
        self.win.title("采集画面 + OCR特征")
        # 放在屏幕右侧（DPI物理坐标），避开默认取景框位置
        sw = master.winfo_screenwidth()
        self.win.geometry(f"520x860+{sw - 540}+40")
        self.win.attributes("-topmost", True)
        self.status = tk.Label(self.win, text="初始化OCR...", anchor="w", fg="#333")
        self.status.pack(side="top", fill="x", padx=4, pady=4)
        # 图例
        legend = " | ".join(f"{k}:{v}" for k, v in COLORS.items())
        self.legend = tk.Label(self.win, text=legend, anchor="w", fg="#888", wraplength=500)
        self.legend.pack(side="top", fill="x", padx=4)
        self.label = tk.Label(self.win, bg="#222")
        self.label.pack(fill="both", expand=True, padx=4, pady=4)
        self.win.bind("<Key>", self.on_key)
        self.win.bind("<Button-1>", lambda e: self.win.focus_set())
        # 关闭采集窗口 → 销毁整个程序（连带黄框overlay）
        self.win.protocol("WM_DELETE_WINDOW", lambda: self.master.destroy())

        # 后台OCR线程
        self.ocr_thread = threading.Thread(target=self._ocr_worker, daemon=True)
        self.ocr_thread.start()
        self.win.after(200, self._poll_results)
        self.tick()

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

    def _poll_results(self):
        try:
            while True:
                item = self.result_queue.get_nowait()
                if item[0] == "ok":
                    with self.det_lock:
                        self.detected = item[1]
                    try:
                        elapsed = float(item[2])
                        etxt = f"{elapsed:.1f}s"
                    except (TypeError, ValueError):
                        etxt = "?s"
                    self.status.config(text=f"OCR完成 {len(item[1])}特征 {etxt} | 按S保存", fg="#085041")
                else:
                    self.status.config(text=f"OCR错误: {item[1]}", fg="#c33")
        except queue.Empty:
            pass
        self.win.after(200, self._poll_results)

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
                # 用最新检测结果画框
                with self.det_lock:
                    detected = list(self.detected)
                display = draw_boxes(img.copy(), detected)
                self.last_annotated = display
                maxw = 500
                if display.width > maxw:
                    ratio = maxw / display.width
                    display = display.resize((maxw, int(display.height * ratio)))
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
                    self.status.config(text=f"采集 {fps:.0f}fps | {n}特征 | 框{box} | 按S保存")
                self.frames = 0
                self.fps_stamp = now
        self.win.after(10, self.tick)


def main():
    ap = argparse.ArgumentParser(description="取景框采集 + OCR特征标注")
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
