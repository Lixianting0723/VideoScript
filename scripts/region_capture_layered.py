r"""
桌面取景框标注器 —— Win32 分层窗口版（根治 300Hz 透明窗口闪烁）
================================================================
用 WS_EX_LAYERED + UpdateLayeredWindow 逐像素 alpha 渲染，
替代 tkinter transparentcolor（后者在300Hz下有窗口合成闪烁）。

功能同 region_capture_overlay：黄框可拖、框内直接画OCR特征框、颜色复用infer.py。

用法：
  .venv\Scripts\python.exe scripts\region_capture_layered.py --fps 20 --ocr-interval 0.15
  .venv\Scripts\pythonw.exe ... （无控制台，bat用）

交互：拖框边/角调节，拖框内移动，S保存带标注PNG，Esc/关闭退出。
框位置持久化 outputs/capture_box.json。
"""
import argparse
import ctypes
import json
import os
import queue
import threading
import time
from ctypes import wintypes, Structure, POINTER, byref, c_void_p
import tkinter as tk
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageGrab

# DPI 感知
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from infer import RapidOCR, infer_pil, draw_boxes, kind_color

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
WS_EX_LAYERED = 0x80000
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
BI_RGB = 0
DIB_RGB_COLORS = 0

# ---- Win32 结构 ----
class BF(Structure):
    _fields_ = [('BlendOp', ctypes.c_ubyte), ('BlendFlags', ctypes.c_ubyte),
                ('SourceConstantAlpha', ctypes.c_ubyte), ('AlphaFormat', ctypes.c_ubyte)]


class BIH(Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
                ('biClrImportant', wintypes.DWORD)]


class BI(Structure):
    _fields_ = [('bmiHeader', BIH), ('bmiColors', wintypes.DWORD * 3)]


# ---- ctypes 签名（句柄必须声明，否则int溢出） ----
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]; gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, POINTER(BI), wintypes.UINT, POINTER(c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]; gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]; gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]; gdi32.DeleteDC.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]; user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]; user32.ReleaseDC.restype = ctypes.c_int
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, POINTER(wintypes.POINT),
                                       POINTER(wintypes.SIZE), wintypes.HDC, POINTER(wintypes.POINT),
                                       wintypes.DWORD, POINTER(BF), wintypes.DWORD]
user32.UpdateLayeredWindow.restype = wintypes.BOOL

FRAME_COLOR = (255, 215, 0)   # 黄框 RGB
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


class LayeredOverlay:
    """Win32分层窗口：全屏透明，逐像素alpha，无窗口合成闪烁。"""

    def __init__(self, box, ocr_interval, save_dir, fps):
        self.box = list(box)
        self.ocr_interval = ocr_interval
        self.save_dir = save_dir
        self.fps = fps
        self.drag = None
        self.sw = user32.GetSystemMetrics(0)
        self.sh = user32.GetSystemMetrics(1)
        self.W, self.H = self.sw, self.sh

        # 线程共享
        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.detected = []
        self.det_lock = threading.Lock()
        self.result_queue = queue.Queue()
        self.smoothed = []
        self.smooth_alpha = 0.35
        self.empty_streak = 0
        self.last_annotated = None
        self.last_grab = 0
        self.status_text = "初始化OCR..."

        # tkinter 只用来接收鼠标事件（窗口本身透明，由UpdateLayeredWindow绘制）
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.geometry(f"{self.sw}x{self.sh}+0+0")
        self.root.attributes('-topmost', True)
        self.root.update()
        self.hwnd = self.root.winfo_id()
        user32.SetWindowLongW(self.hwnd, -20,
                              user32.GetWindowLongW(self.hwnd, -20) | WS_EX_LAYERED)

        # DIB section（复用，避免每帧创建）
        self.hdc = user32.GetDC(0)
        self.hdc_mem = gdi32.CreateCompatibleDC(self.hdc)
        bmi = BI(); bmi.bmiHeader.biSize = ctypes.sizeof(BIH)
        bmi.bmiHeader.biWidth = self.W; bmi.bmiHeader.biHeight = self.H
        bmi.bmiHeader.biPlanes = 1; bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        self.pbits = c_void_p()
        self.hbmp = gdi32.CreateDIBSection(self.hdc, byref(bmi), DIB_RGB_COLORS, byref(self.pbits), None, 0)
        self.hold = gdi32.SelectObject(self.hdc_mem, self.hbmp)
        self.blend = BF(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

        # 鼠标事件（绑在root上）
        self.root.bind('<ButtonPress-1>', self.on_press)
        self.root.bind('<B1-Motion>', self.on_drag)
        self.root.bind('<ButtonRelease-1>', self.on_release)
        self.root.bind('<Escape>', lambda e: self.quit())
        self.root.bind('<Key>', self.on_key)
        self.root.protocol('WM_DELETE_WINDOW', self.quit)

        try:
            self.font = ImageFont.truetype("consola.ttf", 13)
        except Exception:
            self.font = ImageFont.load_default()

        threading.Thread(target=self._ocr_worker, daemon=True).start()
        self.redraw()
        self.root.after(100, self._poll_results)
        self.grab_tick()

    # ---------- 分层渲染 ----------
    def _push_layer(self, img):
        """把RGBA图预乘alpha→BGRA→DIB→UpdateLayeredWindow。"""
        arr = np.array(img.convert('RGBA'))
        a = arr[:, :, 3:4].astype(np.float32) / 255.0
        arr[:, :, :3] = (arr[:, :, :3].astype(np.float32) * a).astype(np.uint8)
        # RGBA -> BGRA (正确通道顺序)，再垂直翻转(DIB bottom-up)
        bgra = arr[:, :, [2, 1, 0, 3]][::-1]
        ctypes.memmove(self.pbits, bgra.tobytes(), bgra.nbytes)
        pDst = wintypes.POINT(0, 0); pSrc = wintypes.POINT(0, 0)
        sz = wintypes.SIZE(self.W, self.H)
        user32.UpdateLayeredWindow(self.hwnd, self.hdc, byref(pDst), byref(sz),
                                   self.hdc_mem, byref(pSrc), 0, byref(self.blend), ULW_ALPHA)

    def redraw(self):
        img = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        x1, y1, x2, y2 = self.box
        # 黄框（不透明）
        d.rectangle((x1, y1, x2, y2), outline=(*FRAME_COLOR, 255), width=3)
        anchors = [(x1, y1), ((x1 + x2) / 2, y1), (x2, y1),
                   (x2, (y1 + y2) / 2), (x2, y2), ((x1 + x2) / 2, y2),
                   (x1, y2), (x1, (y1 + y2) / 2)]
        for ax, ay in anchors:
            d.rectangle((ax - HANDLE / 2, ay - HANDLE / 2, ax + HANDLE / 2, ay + HANDLE / 2),
                        fill=(*FRAME_COLOR, 255), outline=(255, 255, 255, 255), width=1)
        # 特征框
        with self.det_lock:
            detected = list(self.detected)
        ox, oy = x1, y1
        for item in detected:
            bx0, by0, bx1, by1 = item['box']
            color = kind_color(item['kind'])
            rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
            w = max(2, (bx1 - bx0) // 120)
            d.rectangle((ox + bx0, oy + by0, ox + bx1, oy + by1), outline=(*rgb, 255), width=w)
            label = item['kind'][:8]
            lx, ly = ox + bx0, oy + max(0, by0 - 18)
            bbox = d.textbbox((0, 0), label, font=self.font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            d.rectangle((lx, ly, lx + tw + 4, ly + th + 4), fill=(*rgb, 255))
            d.text((lx + 2, ly + 1), label, fill=(255, 255, 255, 255), font=self.font)
        # 状态栏（固定黑底）
        d.rectangle((4, 4, 354, 26), fill=(0, 0, 0, 255))
        d.text((8, 6), self.status_text, fill=(0, 255, 136, 255), font=self.font)
        self._push_layer(img)

    # ---------- 拖拽 ----------
    def on_press(self, e):
        d = hit_test(e.x, e.y, self.box)
        if d != 'out':
            self.drag = (d, e.x, e.y)

    def on_drag(self, e):
        if not self.drag:
            return
        d, lx, ly = self.drag
        dx, dy = e.x - lx, e.y - ly
        if d == 'move':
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

    def quit(self):
        save_box(self.get_box())
        gdi32.SelectObject(self.hdc_mem, self.hold)
        gdi32.DeleteObject(self.hbmp); gdi32.DeleteDC(self.hdc_mem)
        user32.ReleaseDC(0, self.hdc)
        self.root.destroy()

    def on_key(self, e):
        if e.char.lower() == 's' and self.last_annotated:
            os.makedirs(self.save_dir, exist_ok=True)
            name = f"cap_{time.strftime('%H%M%S')}.png"
            path = os.path.join(self.save_dir, name)
            self.last_annotated.save(path)
            self.status_text = f"已保存 {os.path.basename(path)}"
            self.redraw()

    # ---------- 采集 & OCR ----------
    def grab_tick(self):
        now = time.time()
        if now - self.last_grab >= 1.0 / self.fps:
            self.last_grab = now
            try:
                img = ImageGrab.grab(bbox=self.get_box())
                with self.frame_lock:
                    self.latest_frame = img
            except Exception as ex:
                self.status_text = f"抓帧失败 {str(ex)[:30]}"
        self.root.after(10, self.grab_tick)

    def _smooth_detections(self, detected):
        if not self.smoothed:
            self.smoothed = [dict(x) for x in detected]
            return self.smoothed
        a = self.smooth_alpha
        out = []
        for item in detected:
            x0, y0, x1, y1 = item['box']
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            best, best_d = None, 1e9
            for old in self.smoothed:
                if old['kind'] != item['kind']:
                    continue
                ox0, oy0, ox1, oy1 = old['box']
                dist = ((cx - (ox0 + ox1) / 2) ** 2 + (cy - (oy0 + oy1) / 2) ** 2) ** 0.5
                if dist < best_d:
                    best, best_d = old, dist
            if best is not None and best_d < 40:
                bx = [a * x0 + (1 - a) * best['box'][0], a * y0 + (1 - a) * best['box'][1],
                      a * x1 + (1 - a) * best['box'][2], a * y1 + (1 - a) * best['box'][3]]
                out.append({**item, 'box': bx})
            else:
                out.append(dict(item))
        self.smoothed = [dict(x) for x in out]
        return out

    def _ocr_worker(self):
        try:
            engine = RapidOCR()
        except Exception as ex:
            self.result_queue.put(('error', str(ex), None, None))
            return
        while True:
            time.sleep(self.ocr_interval)
            with self.frame_lock:
                frame = self.latest_frame.copy() if self.latest_frame else None
            if frame is None:
                continue
            try:
                res = infer_pil(frame, engine)
                self.result_queue.put(('ok', res['detected'], res['elapsed_seconds'], frame))
            except Exception as ex:
                self.result_queue.put(('error', str(ex), None, None))

    def _poll_results(self):
        changed = False
        try:
            while True:
                item = self.result_queue.get_nowait()
                if item[0] == 'ok':
                    detected = item[1]
                    if detected:
                        self.empty_streak = 0
                        with self.det_lock:
                            self.detected = self._smooth_detections(detected)
                        changed = True
                        self.last_annotated = draw_boxes(item[3].copy(), detected)
                        ns = f"{len(detected)}特征 | S保存 | Esc退出"
                        if ns != self.status_text:
                            self.status_text = ns; changed = True
                    else:
                        self.empty_streak += 1
                        if self.empty_streak >= 3:
                            with self.det_lock:
                                self.detected = []
                            changed = True
                else:
                    self.status_text = f"OCR错误: {item[1]}"
                    changed = True
        except queue.Empty:
            pass
        if changed:
            self.redraw()
        self.root.after(100, self._poll_results)

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Win32分层窗口取景框标注器")
    ap.add_argument('--fps', type=float, default=20)
    ap.add_argument('--ocr-interval', type=float, default=0.15)
    ap.add_argument('--save-dir', default='outputs/captures')
    ap.add_argument('--box', type=int, nargs=4, default=None)
    ap.add_argument('--reset-box', action='store_true')
    args = ap.parse_args()
    if args.box:
        box = list(args.box)
    elif args.reset_box:
        box = list(DEFAULT_BOX); save_box(box)
    else:
        box = load_box()
    LayeredOverlay(box, args.ocr_interval, args.save_dir, args.fps).run()


if __name__ == '__main__':
    main()
