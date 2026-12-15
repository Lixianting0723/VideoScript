"""Capture the visible HoKit projection window and run the project's OCR inference.

This reads pixels from the Windows desktop window; it does not connect to the phone
through ADB/HDC or control HoKit. Keep the projection window visible and unminimized.

Examples:
  python scripts/read_hokit.py --list-windows
  python scripts/read_hokit.py --once --save-image --save-json
  python scripts/read_hokit.py --watch --interval 2
  python scripts/read_hokit.py --window-id 123456 --once
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from infer import infer  # noqa: E402


def list_windows(title_filter="HoKit"):
    """Return visible top-level windows whose titles contain title_filter."""
    user32 = ctypes.windll.user32
    found = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    @enum_proc
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value
        if title_filter.casefold() not in title.casefold():
            return True
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width > 0 and height > 0:
            found.append({"id": int(hwnd), "title": title,
                          "rect": [rect.left, rect.top, rect.right, rect.bottom],
                          "width": width, "height": height, "area": width * height})
        return True

    user32.EnumWindows(callback, 0)
    return sorted(found, key=lambda w: w["area"], reverse=True)


def capture(window):
    left, top, right, bottom = window["rect"]
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    if image.width < 100 or image.height < 100:
        raise RuntimeError("捕获到的窗口区域过小；请确认 HoKit 投屏窗口已打开并未最小化。")
    return image


def make_preview(image, result):
    """Return a BGR frame with colored OCR feature boxes for OpenCV preview."""
    preview = image.copy()
    from PIL import ImageDraw
    draw = ImageDraw.Draw(preview)
    colors = {"主章节": "#4d4d4d", "子章节": "#ffbf00", "子章节内容": "#80d000",
              "知识点": "#159ff0", "学习进度": "#80d000", "知识点完成状态": "#ff4b55"}
    for item in result["detected"]:
        x0, y0, x1, y1 = item["box"]
        color = next((value for key, value in colors.items() if key in item["kind"]), "#ff4b55")
        draw.rectangle((x0, y0, x1, y1), outline=color, width=max(3, image.width // 300))
    return cv2.cvtColor(np.asarray(preview), cv2.COLOR_RGB2BGR)


def main():
    parser = argparse.ArgumentParser(description="读取 HoKit 投屏窗口画面并执行 OCR 特征推理")
    parser.add_argument("--title", default="HoKit", help="窗口标题包含的文字，默认 HoKit")
    parser.add_argument("--window-id", type=int, help="指定 Windows 窗口句柄；可先用 --list-windows 查看")
    parser.add_argument("--list-windows", action="store_true", help="列出匹配窗口及其窗口句柄")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="只捕获并识别一帧（默认）")
    mode.add_argument("--watch", action="store_true", help="持续捕获并识别")
    parser.add_argument("--interval", type=float, default=2.0, help="连续识别间隔秒数，默认 2")
    parser.add_argument("--save-image", action="store_true", help="保存捕获的原始窗口图像")
    parser.add_argument("--save-json", action="store_true", help="保存每帧 OCR JSON")
    parser.add_argument("--gui", action="store_true", help="打开实时 GUI 预览（按 q 退出）")
    args = parser.parse_args()

    windows = list_windows(args.title)
    if args.list_windows:
        print(json.dumps(windows, ensure_ascii=False, indent=2))
        return
    if args.interval <= 0:
        parser.error("--interval 必须大于 0")
    if args.window_id:
        candidates = [w for w in windows if w["id"] == args.window_id]
    else:
        candidates = windows[:1]  # largest visible HoKit window by default
    if len(candidates) != 1:
        raise SystemExit("未找到唯一 HoKit 窗口。请确认投屏窗口可见，或用 --list-windows / --window-id 指定。")
    window = candidates[0]
    engine = RapidOCR()
    output_dir = ROOT / "outputs" / "hokit_capture"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"正在读取窗口：{window['title']} (HWND={window['id']}, {window['width']}x{window['height']})")
    if args.gui:
        print("实时预览窗口已启用；按 q 退出。")
    try:
        while True:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            image = capture(window)
            image_path = output_dir / f"hokit_{stamp}.png"
            image.save(image_path)
            result = infer(image_path, engine)
            if args.gui:
                cv2.imshow("HoKit Live OCR - press q to quit", make_preview(image, result))
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    if not args.save_image:
                        image_path.unlink(missing_ok=True)
                    break
            print(json.dumps({"captured_at": stamp, "window_id": window["id"],
                              "image_size": result["image_size"], "detected": result["detected"]},
                             ensure_ascii=False, indent=2))
            if args.save_json:
                (output_dir / f"hokit_{stamp}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            if not args.save_image:
                image_path.unlink(missing_ok=True)
            if args.watch or args.gui:
                time.sleep(args.interval)
            else:
                break
    except KeyboardInterrupt:
        print("\n已停止连续读取。")
    finally:
        if args.gui:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
