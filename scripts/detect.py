"""
检测推理脚本：用训练好的权重检测屏幕截图里的元素，画框 + 输出 JSON。

用法：
  python scripts/detect.py -i outputs/screen.png
  python scripts/detect.py -i data/images/screen_0001.png --conf 0.5 --save-json
  python scripts/detect.py -i data/images --live   #(可选)对目录批量检测

输出：
  outputs/detected_<名字>.jpg   画框结果图
  outputs/detected_<名字>.json  检测结果(类别/置信度/坐标)，--save-json 时生成
"""
import argparse
import json
from pathlib import Path

import cv2
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
WEIGHT = ROOT / "models" / "screen_detector" / "weights" / "best.pt"
OUT = ROOT / "outputs"
NAMES = ["button", "text", "progress", "icon", "card"]


def main():
    ap = argparse.ArgumentParser(description="屏幕元素检测推理")
    ap.add_argument("-i", "--img", required=True, help="输入图片路径")
    ap.add_argument("-w", "--weight", default=str(WEIGHT), help="权重路径")
    ap.add_argument("--conf", type=float, default=0.25, help="置信度阈值")
    ap.add_argument("--save-json", action="store_true", help="是否保存 JSON 结果")
    args = ap.parse_args()

    w = Path(args.weight)
    # 官方模型名(如 yolov8n.pt / yolov8s.pt) ultralytics 会自动下载，不检查本地路径
    OFFICIAL = {"yolov8n.pt", "yolov8s.pt", "yolov8m.pt", "yolov8l.pt", "yolov8x.pt",
                "yolo11n.pt", "yolo11s.pt", "yolo11m.pt"}
    if not w.exists() and args.weight not in OFFICIAL:
        raise FileNotFoundError(
            f"找不到权重: {w}\n请先训练: python scripts/train.py，或用 --weight 指定。\n"
            f"没有权重时也能验证流程：可先用官方权重（--weight yolov8n.pt）"
        )
    weight_arg = args.weight if args.weight in OFFICIAL else str(w)

    model = YOLO(weight_arg)
    results = model.predict(source=args.img, conf=args.conf, device="cpu", verbose=False)

    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    for r in results:
        im = r.orig_img  # BGR
        boxes = r.boxes
        if boxes is not None:
            for b in boxes:
                cls = int(b.cls[0])
                conf = float(b.conf[0])
                x1, y1, x2, y2 = map(int, b.xyxy[0])
                name = r.names.get(cls, NAMES[cls] if cls < len(NAMES) else str(cls))
                records.append({"class": name, "class_id": cls,
                                "confidence": round(conf, 4),
                                "box": [x1, y1, x2, y2]})
                cv2.rectangle(im, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(im, f"{name} {conf:.2f}", (x1, max(20, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        stem = Path(args.img).stem
        dst = OUT / f"detected_{stem}.jpg"
        cv2.imwrite(str(dst), im)
        print(f"结果图: {dst}")

    if args.save_json:
        jp = OUT / f"detected_{Path(args.img).stem}.json"
        jp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"结果 JSON: {jp}")

    print(f"\n检测到 {len(records)} 个目标:")
    for rec in records:
        print(f"  {rec['class']:10s} {rec['confidence']:.2f}  {rec['box']}")


if __name__ == "__main__":
    main()
