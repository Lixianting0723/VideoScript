r"""
桌面取景框采集器 (Region Capture Overlay)
=====================================
在桌面画一个「中心透明、黄色边框、四边可拖」的取景框，
实时采集框内画面，显示在另一个窗口，可保存图片。

用途：通用屏幕采集 + 可视化技术 demo（屏幕元素检测流水线的前端）。
原理：全屏透明 overlay（transparentcolor）+ 可拖拽矩形框 + ImageGrab 按框抓帧。

用法：
  .venv\Scripts\python.exe scripts\region_capture.py
  .venv\Scripts\python.exe scripts\region_capture.py --fps 20 --save-dir outputs/captures

交互：
  - 拖动黄色框的【四边/四角】小方块 → 调节大小
  - 拖动框【内部】→ 移动整个框
  - 显示窗口按【S】→ 保存当前帧为 PNG
  - 关闭显示窗口 → 退出程序

前提：Windows（transparentcolor 是 Windows 特性）。
"""
import argparse
import ctypes
import json
import os
import time
import tkinter as tk
from PIL import ImageGrab, ImageTk

# 声明 DPI 感知：让 tkinter 坐标与 ImageGrab 物理像素一致（避免缩放错位）
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# 透明色：Windows 下该颜色完全透明（鼠标仍可交互）
TRANSPARENT = "#000001"
FRAME_COLOR = "#FFD700"   # 黄色边框
HANDLE = 10               # 调节手柄大小

# 八个方向手柄的相对位置
DIRECTIONS = ["nw", "n", "ne", "e", "se", "s", "sw", "w"]


def normalize_box(x1, y1, x2, y2):
    """保证 x1<x2, y1<y2。"""
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


# 采样框位置持久化（与OCR版共用同一配置）
BOX_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "outputs", "capture_box.json")
DEFAULT_BOX = [100, 100, 500, 900]


def load_box():
    try:
        with open(BOX_CONFIG, "r", encoding="utf-8") as f:
            box = json.load(f)
        if isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
            return [int(v) for v in box]
    except Exception:
        pass
    return list(DEFAULT_BOX)


def save_box(box):
    try:
        os.makedirs(os.path.dirname(BOX_CONFIG), exist_ok=True)
        with open(BOX_CONFIG, "w", encoding="utf-8") as f:
            json.dump([int(v) for v in box], f)
    except Exception:
        pass


def hit_test(px, py, box, tol=HANDLE + 4):
    """判断鼠标点在框的哪个手柄/区域。返回方向字符串或 'move'/'out'。
    抽成纯函数便于测试。"""
    x1, y1, x2, y2 = box
    # 手柄锚点
    anchors = {
        "nw": (x1, y1), "n": ((x1 + x2) / 2, y1), "ne": (x2, y1),
        "e": (x2, (y1 + y2) / 2), "se": (x2, y2), "s": ((x1 + x2) / 2, y2),
        "sw": (x1, y2), "w": (x1, (y1 + y2) / 2),
    }
    for d, (ax, ay) in anchors.items():
        if abs(px - ax) <= tol and abs(py - ay) <= tol:
            return d
    if x1 <= px <= x2 and y1 <= py <= y2:
        return "move"
    return "out"


def resize_box(box, direction, dx, dy):
    """按拖动方向调整框。dx,dy 为相对上一帧的位移。"""
    x1, y1, x2, y2 = box
    if "w" in direction:
        x1 += dx
    if "e" in direction:
        x2 += dx
    if "n" in direction:
        y1 += dy
    if "s" in direction:
        y2 += dy
    return normalize_box(x1, y1, x2, y2)


class Overlay:
    """全屏透明取景框。"""
    def __init__(self, master, box, on_change):
        self.master = master
        self.box = list(box)
        self.on_change = on_change
        self.drag = None      # 当前拖动状态: (direction, last_x, last_y)
        self.sw = master.winfo_screenwidth()
        self.sh = master.winfo_screenheight()

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)                      # 无边框
        self.win.attributes("-topmost", True)                # 置顶
        self.win.attributes("-transparentcolor", TRANSPARENT)  # 中心透明
        self.win.geometry(f"{self.sw}x{self.sh}+0+0")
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
        # 黄色边框
        self.canvas.create_rectangle(x1, y1, x2, y2, outline=FRAME_COLOR, width=3)
        # 四边四角手柄（小黄方块）
        anchors = {
            "nw": (x1, y1), "n": ((x1 + x2) / 2, y1), "ne": (x2, y1),
            "e": (x2, (y1 + y2) / 2), "se": (x2, y2), "s": ((x1 + x2) / 2, y2),
            "sw": (x1, y2), "w": (x1, (y1 + y2) / 2),
        }
        for (ax, ay) in anchors.values():
            self.canvas.create_rectangle(ax - HANDLE / 2, ay - HANDLE / 2,
                                         ax + HANDLE / 2, ay + HANDLE / 2,
                                         fill=FRAME_COLOR, outline="white", width=1)

    def on_press(self, e):
        d = hit_test(e.x, e.y, self.box)
        if d != "out":
            self.drag = (d, e.x, e.y)

    def on_drag(self, e):
        if not self.drag:
            return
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
        # 限制范围
        self.box[0] = max(0, self.box[0]); self.box[1] = max(0, self.box[1])
        self.box[2] = min(self.sw, self.box[2]); self.box[3] = min(self.sh, self.box[3])
        self.drag = (d, e.x, e.y)
        self.redraw()
        self.on_change(tuple(self.box))

    def on_release(self, e):
        if self.drag:
            save_box(self.get_box())
        self.drag = None

    def get_box(self):
        return tuple(normalize_box(*self.box))

    def save_and_quit(self):
        save_box(self.get_box())
        self.master.destroy()


class CaptureView:
    """显示采集画面的窗口。"""
    def __init__(self, master, fps, save_dir, get_box):
        self.master = master
        self.fps = fps
        self.interval = 1.0 / fps
        self.save_dir = save_dir
        self.get_box = get_box
        self.last = 0
        self.frames = 0
        self.fps_stamp = time.time()
        self.cur_photo = None
        self.last_img = None

        self.win = tk.Toplevel(master)
        self.win.title("采集画面")
        self.win.geometry("480x760+1400+50")
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", lambda: master.destroy())
        self.status = tk.Label(self.win, text="采集中… 按 S 保存", anchor="w", fg="#333")
        self.status.pack(side="top", fill="x", padx=4, pady=4)
        self.label = tk.Label(self.win, bg="#222")
        self.label.pack(fill="both", expand=True, padx=4, pady=4)
        self.label.bind("<Key>", self.on_key)
        self.win.bind("<Key>", self.on_key)
        self.win.focus_set()
        self.tick()

    def on_key(self, e):
        if e.char.lower() == "s" and self.last_img:
            os.makedirs(self.save_dir, exist_ok=True)
            name = f"cap_{time.strftime('%H%M%S')}.png"
            path = os.path.join(self.save_dir, name)
            self.last_img.save(path)
            self.status.config(text=f"已保存 {path}")

    def tick(self):
        now = time.time()
        if now - self.last >= self.interval:
            self.last = now
            box = self.get_box()
            try:
                img = ImageGrab.grab(bbox=box)
                self.last_img = img
                # 缩放适配窗口宽度
                maxw = 460
                if img.width > maxw:
                    ratio = maxw / img.width
                    img = img.resize((maxw, int(img.height * ratio)))
                self.cur_photo = ImageTk.PhotoImage(img)
                self.label.config(image=self.cur_photo)
            except Exception as ex:
                self.status.config(text=f"抓帧失败: {ex}", fg="#c33")
            self.frames += 1
            if now - self.fps_stamp >= 1.0:
                fps = self.frames / (now - self.fps_stamp)
                self.status.config(text=f"采集中 {fps:.0f}fps | 框={self.get_box()} | 按S保存")
                self.frames = 0
                self.fps_stamp = now
        self.win.after(10, self.tick)


def main():
    ap = argparse.ArgumentParser(description="桌面取景框采集器")
    ap.add_argument("--fps", type=float, default=20, help="采集帧率")
    ap.add_argument("--save-dir", default="outputs/captures", help="截图保存目录")
    ap.add_argument("--box", type=int, nargs=4, default=None,
                    metavar=("x1", "y1", "x2", "y2"), help="框位置；不传则读取上次保存的位置")
    ap.add_argument("--reset-box", action="store_true", help="重置为默认框位置")
    args = ap.parse_args()

    if args.box:
        box = list(args.box)
    elif args.reset_box:
        box = list(DEFAULT_BOX); save_box(box)
    else:
        box = load_box()

    root = tk.Tk()
    root.withdraw()  # 隐藏主窗口，只显示 overlay 和采集窗口

    overlay = Overlay(root, box, lambda b: None)
    CaptureView(root, args.fps, args.save_dir, overlay.get_box)
    root.mainloop()


if __name__ == "__main__":
    main()
