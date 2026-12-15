"""
标注辅助脚本：把"像素坐标的框"转成 YOLO 格式(归一化)，或反向转换。
用途：
  - 你用任意看图工具量出框的像素坐标后，用它生成 labels/*.txt
  - 校验已有标注是否正确（画出框来肉眼检查）

标注工具推荐（任选）：
  1. Label Studio（网页，功能全）：pip install label-studio
  2. LabelImg（桌面，老牌）：pip install labelImg，标签存 YOLO 格式
  3. CVAT（在线/自部署，专业）
本脚本不依赖它们，只做格式转换与可视化校验。

用法：
  python scripts/label_helper.py add -i img.png -c 0 -b 100 50 200 90
      → 在 data/labels/img.txt 追加一行: 0 0.156 0.35 0.078 0.2
  python scripts/label_helper.py show -i img.png
      → 用 cv2 画出 data/labels/img.txt 里的框，存到 outputs/label_check.png
"""
import argparse
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "data" / "labels"
OUT = ROOT / "outputs"
NAMES = ["button", "text", "progress", "icon", "card"]  # 与 dataset.yaml 一致


def label_path(img: Path) -> Path:
    return LABELS / (img.stem + ".txt")


def add_box(img: Path, cls: int, box, append=True):
    im = cv2.imread(str(img))
    if im is None:
        raise ValueError(f"读不到图片: {img}")
    h, w = im.shape[:2]
    x1, y1, x2, y2 = map(float, box)
    xc = ((x1 + x2) / 2) / w
    yc = ((y1 + y2) / 2) / h
    bw = (x2 - x1) / w
    bh = (y2 - y1) / h
    line = f"{cls} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}"
    LABELS.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with open(label_path(img), mode, encoding="utf-8") as f:
        f.write(line + "\n")
    print(f"已写入 {label_path(img)}: {line}  (类别={NAMES[cls] if cls < len(NAMES) else cls})")


def show_boxes(img: Path):
    im = cv2.imread(str(img))
    if im is None:
        raise ValueError(f"读不到图片: {img}")
    h, w = im.shape[:2]
    lp = label_path(img)
    if not lp.exists():
        print(f"无标注文件: {lp}")
        return
    colors = [(0, 0, 255), (255, 0, 0), (0, 255, 0), (0, 255, 255), (255, 0, 255)]
    for ln in lp.read_text(encoding="utf-8").splitlines():
        parts = ln.split()
        if len(parts) != 5:
            continue
        cls = int(parts[0])
        xc, yc, bw, bh = map(float, parts[1:])
        x1 = int((xc - bw / 2) * w); y1 = int((yc - bh / 2) * h)
        x2 = int((xc + bw / 2) * w); y2 = int((yc + bh / 2) * h)
        col = colors[cls % len(colors)]
        cv2.rectangle(im, (x1, y1), (x2, y2), col, 2)
        cv2.putText(im, NAMES[cls] if cls < len(NAMES) else str(cls),
                    (x1, max(20, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
    OUT.mkdir(parents=True, exist_ok=True)
    dst = OUT / "label_check.png"
    cv2.imwrite(str(dst), im)
    print(f"校验图已保存: {dst}")


def main():
    ap = argparse.ArgumentParser(description="YOLO 标注辅助")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="添加一个框(像素坐标)")
    p_add.add_argument("-i", "--img", required=True, help="图片路径")
    p_add.add_argument("-c", "--cls", type=int, required=True, help="类别id")
    p_add.add_argument("-b", "--box", type=float, nargs=4, required=True,
                       metavar=("x1", "y1", "x2", "y2"), help="框的像素坐标")

    p_show = sub.add_parser("show", help="可视化已有标注")
    p_show.add_argument("-i", "--img", required=True, help="图片路径")

    args = ap.parse_args()
    img = Path(args.img)
    if not img.is_absolute():
        img = ROOT / img

    if args.cmd == "add":
        add_box(img, args.cls, args.box)
    elif args.cmd == "show":
        show_boxes(img)


if __name__ == "__main__":
    main()
