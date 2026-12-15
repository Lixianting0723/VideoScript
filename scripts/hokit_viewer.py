r"""
HoKit 投屏画面查看器
==================
读取 HoKit 投屏窗口的画面，在另一个独立 GUI 窗口里实时显示。

用途：通用屏幕采集 + 显示技术 demo（屏幕元素检测流水线的前端）。
原理：ctypes 定位 HoKit 窗口坐标 → PIL.ImageGrab 按区域抓帧 → tkinter 显示。

用法：
  .venv\Scripts\python.exe scripts\hokit_viewer.py
  .venv\Scripts\python.exe scripts\hokit_viewer.py --mode screen   # 抓整个屏幕
  .venv\Scripts\python.exe scripts\hokit_viewer.py --fps 15        # 调刷新率
  .venv\Scripts\python.exe scripts\hokit_viewer.py --scale 1.5     # 放大显示

前提：HoKit 投屏窗口在屏幕上可见（没被最小化/完全遮挡）。
注意：被其他窗口遮挡的部分抓到的是遮挡物——把 HoKit 放前台效果最好。
"""
import argparse
import ctypes
import time
import tkinter as tk
from ctypes import wintypes
from PIL import ImageGrab, ImageTk

user32 = ctypes.windll.user32

# ---------- 窗口定位 ----------
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def find_windows(keyword="HoKit"):
    """枚举可见顶层窗口，返回标题含 keyword 的 [(hwnd, title, (l,t,r,b))]。"""
    found = []

    def cb(hwnd, lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        if keyword.lower() in title.lower():
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            # 过滤掉最小化的隐藏窗口（坐标为负且极小）
            if r.left >= 0 and r.top >= 0 and (r.right - r.left) > 100:
                found.append((hwnd, title, (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


# ---------- GUI ----------
class Viewer:
    def __init__(self, root, mode, fps, scale, keyword):
        self.root = root
        self.mode = mode
        self.interval = 1.0 / fps
        self.scale = scale
        self.keyword = keyword
        self.last = 0
        self.frames = 0
        self.fps_stamp = time.time()
        self.cur_photo = None  # 防止被GC

        root.title("HoKit 投屏查看器")
        root.geometry("520x900+1000+50")

        # 顶部信息栏
        info = tk.Frame(root)
        info.pack(side="top", fill="x", padx=4, pady=4)
        self.status = tk.Label(info, text="初始化...", anchor="w", fg="#333")
        self.status.pack(side="left", fill="x", expand=True)
        tk.Button(info, text="刷新窗口", command=self.pick_window).pack(side="right")

        # 画面显示区
        self.canvas = tk.Label(root, bg="#222")
        self.canvas.pack(fill="both", expand=True, padx=4, pady=4)

        self.bbox = None
        self.pick_window()
        self.tick()

    def pick_window(self):
        """重新定位目标窗口。"""
        if self.mode == "screen":
            self.bbox = None  # None = 全屏
            self.status.config(text="模式：整个屏幕")
            return
        wins = find_windows(self.keyword)
        if wins:
            hwnd, title, (l, t, r, b) = wins[0]
            self.bbox = (l, t, r, b)
            self.status.config(text=f"模式：窗口 '{title}' @ ({l},{t}) {r-l}×{b-t}")
        else:
            self.bbox = None
            self.status.config(text=f"未找到 '{self.keyword}' 窗口 → 退回全屏（请确认HoKit在前台）", fg="#c33")

    def tick(self):
        now = time.time()
        if now - self.last >= self.interval:
            self.last = now
            try:
                img = ImageGrab.grab(bbox=self.bbox)
                if self.scale != 1.0:
                    img = img.resize((int(img.width * self.scale), int(img.height * self.scale)))
                self.cur_photo = ImageTk.PhotoImage(img)
                self.canvas.config(image=self.cur_photo)
            except Exception as e:
                self.status.config(text=f"抓帧失败: {e}", fg="#c33")
            # 统计实际FPS
            self.frames += 1
            if now - self.fps_stamp >= 1.0:
                fps = self.frames / (now - self.fps_stamp)
                base = self.status.cget("text").split(" | ")[0]
                self.status.config(text=f"{base} | {fps:.0f} fps")
                self.frames = 0
                self.fps_stamp = now
        self.root.after(10, self.tick)


def main():
    ap = argparse.ArgumentParser(description="HoKit 投屏画面查看器")
    ap.add_argument("--mode", choices=["window", "screen"], default="window",
                    help="window=只抓HoKit窗口(默认), screen=抓整个屏幕")
    ap.add_argument("--keyword", default="HoKit", help="窗口标题关键词")
    ap.add_argument("--fps", type=float, default=20, help="刷新率(默认20)")
    ap.add_argument("--scale", type=float, default=1.0, help="显示缩放(默认1.0)")
    args = ap.parse_args()

    root = tk.Tk()
    Viewer(root, args.mode, args.fps, args.scale, args.keyword)
    root.mainloop()


if __name__ == "__main__":
    main()
