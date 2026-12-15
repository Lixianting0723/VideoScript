"""
YOLO 训练脚本：在标注好的屏幕截图上训练元素检测器。
基于 ultralytics YOLO（这里用 nano 模型，轻量、CPU 也能跑；有 GPU 更快）。

用法：
  python scripts/train.py                       # 默认 50 epoch，用 data/dataset.yaml
  python scripts/train.py --epochs 100 --model yolov8s.pt --device 0
      # device=0 用 GPU(需 CUDA 版 torch)；当前装的是 CPU 版，用 --device cpu

训练完成后权重在 models/screen_detector/weights/best.pt
"""
import argparse
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "dataset.yaml"


def main():
    ap = argparse.ArgumentParser(description="训练屏幕元素检测器")
    ap.add_argument("--model", default="yolov8n.pt", help="预训练模型(yolov8n/s/m...)或权重路径")
    ap.add_argument("--epochs", type=int, default=50, help="训练轮数")
    ap.add_argument("--imgsz", type=int, default=640, help="输入图像尺寸")
    ap.add_argument("--batch", type=int, default=8, help="批大小(CPU 建议小一点)")
    ap.add_argument("--device", default="cpu", help="训练设备: cpu 或 0(GPU)")
    ap.add_argument("--name", default="screen_detector", help="本次训练名(决定输出目录)")
    args = ap.parse_args()

    if not DATA.exists():
        raise FileNotFoundError(f"找不到数据集配置: {DATA}")

    print(f"数据集: {DATA}")
    print(f"模型: {args.model}  epochs={args.epochs}  imgsz={args.imgsz}  device={args.device}")

    model = YOLO(args.model)
    results = model.train(
        data=str(DATA),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        name=args.name,
        project=str(ROOT / "models"),
        exist_ok=True,
    )
    print("\n训练完成。最佳权重:")
    print(f"  {ROOT / 'models' / args.name / 'weights' / 'best.pt'}")


if __name__ == "__main__":
    main()
