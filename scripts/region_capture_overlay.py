r"""
桌面取景框采集器 + 框内直接标注（无独立采集窗口版）
==================================================
在桌面画「中心透明、黄框可拖」的取景框，实时采集框内画面，
后台线程用 infer.py 做 OCR + 图标匹配，把特征【直接画在黄色取景框内】
（不再开右侧采集窗口——标注浮在黄框内，所见即所得）。

颜色/特征匹配完全复用 infer.py（kind_color / infer_pil / detect_features / match_icons）。
原「新开窗口版」已备份为 region_capture_ocr_window.py。

用法：
  .venv\Scripts\python.exe scripts\region_capture_overlay.py --fps 20 --ocr-interval 0.15

交互：
  - 拖黄框四边/四角调节，拖框内移动
  - 框内直接显示 OCR 彩色特征框
  - 按 S 保存当前带标注截图到 outputs/captures/
  - 关闭窗口 / Esc 退出（自动保存框位置）

框位置自动持久化到 outputs/capture_box.json。
"""
import argparse
import ctypes
import json
import os
import queue
import threading
import time
import tkinter as tk
from PIL import Image, ImageGrab, ImageTk

# DPI 感知：tkinter 坐标与 ImageGrab 物理像素一致
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from infer import RapidOCR, infer_pil, kind_color, COLORS, ICON_COLORS

TRANSPARENT = "#000001"
FRAME_COLOR = "#FFD700"
HANDLE = 10

BOX_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "outputs", "capture_box.json")
DEFAULT_BOX = [100, 100, 500, 900]


def normalize_box(x1, y1, x2, y2):
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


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


class OverlayViewer:
    """全屏透明 overlay：黄框 + 框内直接画特征框 + 后台 OCR。"""

    def __init__(self, master, box, ocr_interval, save_dir, fps):
        self.master = master
        self.box = list(box)
        self.ocr_interval = ocr_interval
        self.save_dir = save_dir
        self.fps = fps
        self.drag = None
        self.sw = master.winfo_screenwidth()
        self.sh = master.winfo_screenheight()

        # 线程共享
        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.detected = []
        self.det_lock = threading.Lock()
        self.result_queue = queue.Queue()
        self.ocr_running = False
        self.last_annotated = None
        self.last_grab = 0
        self.empty_streak = 0  # 标注持留：连续空结果计数
        self.smoothed = []     # 标注平滑：上一帧的框坐标
        self.smooth_alpha = 0.35  # 平滑系数(越小越稳)

        # 全屏透明窗口
        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT)
        self.win.geometry(f"{self.sw}x{self.sh}+0+0")
        self.win.protocol("WM_DELETE_WINDOW", self.save_and_quit)
        self.win.bind("<Escape>", lambda e: self.save_and_quit())
        self.win.bind("<Key>", self.on_key)
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-1>", lambda e: self.canvas.focus_set())

        # 状态文字画进PIL图层（不用tk.Label——它在transparentcolor窗口里每次config都会闪）
        self.status_text = "初始化OCR..."

        # 后台 OCR 线程
        threading.Thread(target=self._ocr_worker, daemon=True).start()
        self.win.after(200, self._poll_results)
        self.redraw()
        self.grab_tick()

    def _smooth_detections(self, detected):
        """按中心距离匹配新旧框，做指数移动平均，消除OCR坐标抖动。"""
        if not self.smoothed:
            self.smoothed = [dict(x) for x in detected]
            return self.smoothed
        a = self.smooth_alpha
        out = []
        for item in detected:
            x0, y0, x1, y1 = item["box"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            # 找上一帧同类型且中心最近的框
            best, best_d = None, 1e9
            for old in self.smoothed:
                if old["kind"] != item["kind"]:
                    continue
                ox0, oy0, ox1, oy1 = old["box"]
                ocx, ocy = (ox0 + ox1) / 2, (oy0 + oy1) / 2
                dist = ((cx - ocx) ** 2 + (cy - ocy) ** 2) ** 0.5
                if dist < best_d:
                    best, best_d = old, dist
            if best is not None and best_d < 40:  # 40px内认为是同一框
                bx = [a * x0 + (1 - a) * best["box"][0],
                      a * y0 + (1 - a) * best["box"][1],
                      a * x1 + (1 - a) * best["box"][2],
                      a * y1 + (1 - a) * best["box"][3]]
                out.append({**item, "box": bx})
            else:
                out.append(dict(item))
        self.smoothed = [dict(x) for x in out]
        return out

    # ---------- 绘制（单图层 PIL→PhotoImage，杜绝闪烁和重影） ----------
    def _build_items(self):
        """建一个全屏透明底图 + 单个 image item；黄框/特征框/标签全画在底图上。"""
        self.base = Image.new("RGB", (self.sw, self.sh), TRANSPARENT)
        self.cur_photo = ImageTk.PhotoImage(self.base)
        self.img_item = self.canvas.create_image(0, 0, anchor="nw", image=self.cur_photo)

    def redraw(self):
        """在离屏PIL图上重画一切，再一次性贴到canvas——单一image item，无重影无闪烁。"""
        if not hasattr(self, "img_item"):
            self._build_items()
        from PIL import ImageDraw, ImageFont
        img = Image.new("RGB", (self.sw, self.sh), TRANSPARENT)
        draw = ImageDraw.Draw(img)
        x1, y1, x2, y2 = self.box
        # 黄框 + 8手柄
        draw.rectangle((x1, y1, x2, y2), outline=FRAME_COLOR, width=3)
        anchors = [(x1, y1), ((x1 + x2) / 2, y1), (x2, y1),
                   (x2, (y1 + y2) / 2), (x2, y2), ((x1 + x2) / 2, y2),
                   (x1, y2), (x1, (y1 + y2) / 2)]
        for ax, ay in anchors:
            draw.rectangle((ax - HANDLE / 2, ay - HANDLE / 2,
                            ax + HANDLE / 2, ay + HANDLE / 2),
                           fill=FRAME_COLOR, outline="white", width=1)
        # 特征框（坐标=框原点+检测局部坐标）
        with self.det_lock:
            detected = list(self.detected)
        ox, oy = x1, y1
        try:
            font = ImageFont.truetype("consola.ttf", 13)
        except Exception:
            font = ImageFont.load_default()
        for item in detected:
            bx0, by0, bx1, by1 = item["box"]
            color = kind_color(item["kind"])
            w = max(2, (bx1 - bx0) // 120)
            draw.rectangle((ox + bx0, oy + by0, ox + bx1, oy + by1), outline=color, width=w)
            label = item["kind"][:8]
            lx, ly = ox + bx0, oy + max(0, by0 - 18)
            # 用PIL精确测量文字宽度做底色（不估算，杜绝重影）
            bbox = draw.textbbox((0, 0), label, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.rectangle((lx, ly, lx + tw + 4, ly + th + 4), fill=color)
            draw.text((lx + 2, ly + 1), label, fill="#ffffff", font=font)
        # 状态文字一起画进图层（固定黑底宽350，避免宽度跳变）
        st = getattr(self, "status_text", "")
        draw.rectangle((4, 4, 354, 26), fill="#000000")
        draw.text((8, 6), st, fill="#00ff88", font=font)
        # 一次性替换 image
        self.cur_photo = ImageTk.PhotoImage(img)
        self.canvas.itemconfig(self.img_item, image=self.cur_photo)

    # ---------- 拖拽 ----------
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
        self.box[0] = max(0, self.box[0]); self.box[1] = max(0, self.box[1])
        self.box[2] = min(self.sw, self.box[2]); self.box[3] = min(self.sh, self.box[3])
        self.drag = (d, e.x, e.y)
        self.redraw()

    def on_release(self, e):
        if self.drag:
            save_box(self.get_box())
        self.drag = None

    def get_box(self):
        return tuple(normalize_box(*self.box))

    def save_and_quit(self):
        save_box(self.get_box())
        self.master.destroy()

    def on_key(self, e):
        if e.char.lower() == "s" and self.last_annotated:
            os.makedirs(self.save_dir, exist_ok=True)
            name = f"cap_{time.strftime('%H%M%S')}.png"
            path = os.path.join(self.save_dir, name)
            self.last_annotated.save(path)
            self.status_text = f"已保存 {os.path.basename(path)}"
            self.redraw()

    # ---------- 采集 & OCR ----------
    def grab_tick(self):
        """主线程定时抓框内画面供OCR（只抓不显示，显示交给透明overlay）。"""
        now = time.time()
        if now - self.last_grab >= 1.0 / self.fps:
            self.last_grab = now
            box = self.get_box()
            try:
                img = ImageGrab.grab(bbox=box)
                with self.frame_lock:
                    self.latest_frame = img
            except Exception as ex:
                self.status_text = f"抓帧失败 {ex}"
                self.redraw()
        self.win.after(10, self.grab_tick)

    def _ocr_worker(self):
        try:
            engine = RapidOCR()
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
                self.result_queue.put(("ok", res["detected"], res["elapsed_seconds"], frame))
            except Exception as ex:
                self.result_queue.put(("error", str(ex), None, None))
            finally:
                self.ocr_running = False

    def _poll_results(self):
        changed = False
        try:
            while True:
                item = self.result_queue.get_nowait()
                if item[0] == "ok":
                    detected = item[1]
                    # 标注持留：本轮空但上一轮有 → 先保留，连续3轮空才清空
                    if detected:
                        self.empty_streak = 0
                        # 平滑坐标后再画（消除框大小抖动）
                        smoothed = self._smooth_detections(detected)
                        with self.det_lock:
                            self.detected = smoothed
                        changed = True
                        from infer import draw_boxes
                        self.last_annotated = draw_boxes(item[3].copy(), detected)
                    else:
                        self.empty_streak = getattr(self, "empty_streak", 0) + 1
                        if self.empty_streak >= 3:
                            with self.det_lock:
                                self.detected = []
                            changed = True
                    # 固定宽度格式：不显示每次都变的耗时数字，避免黑框宽度跳变闪烁
                    new_status = f"{len(detected)}特征 | S保存 | Esc退出"
                    if new_status != self.status_text:
                        self.status_text = new_status
                        changed = True
                else:
                    self.status_text = f"OCR错误: {item[1]}"
                    changed = True
        except queue.Empty:
            pass
        if changed:
            self.redraw()  # 检测/状态更新 → 单次redraw贴图层
        self.win.after(100, self._poll_results)


def main():
    ap = argparse.ArgumentParser(description="取景框内直接标注（无独立窗口）")
    ap.add_argument("--fps", type=float, default=20)
    ap.add_argument("--ocr-interval", type=float, default=0.15, help="OCR间隔秒(GPU约0.22s/张)")
    ap.add_argument("--save-dir", default="outputs/captures")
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
    root.withdraw()
    OverlayViewer(root, box, args.ocr_interval, args.save_dir, args.fps)
    root.mainloop()


if __name__ == "__main__":
    main()
