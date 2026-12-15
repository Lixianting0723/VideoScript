"""
OCR 结构提取器：从学习界面截图中读出"主章节 / 子章节 / 知识点"层级和进度。
用途：把截图里的结构化文字提取成 JSON（读文字，属识别层；不做任何自动点击）。

技术：RapidOCR（中文识别）+ 同行框合并 + 宽松正则，应对三个坑：
  ① 中文冒号被识成感叹号   ② 同一行拆成两个文本框   ③ 数字和标签时分时合

用法：
  python scripts/ocr_extract.py -i data/screenshots/s1_main.jpg
  python scripts/ocr_extract.py -i data/screenshots/s3_point.jpg --save-json
  python scripts/ocr_extract.py -i data/screenshots            # 整个目录
"""
import argparse
import json
import re
from pathlib import Path

from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"

# 宽松正则：容忍空格/断行/冒号或感叹号
RE_MAIN = re.compile(r"共\s*(\d+)\s*个知识点.*?已完成\s*(\d+)", re.S)
RE_UNIT = re.compile(r"知识单元\s*[:：！!]?")
RE_PROGRESS = re.compile(r"进度\s*(\d+)\s*%")
RE_MASTERY = re.compile(r"掌握度\s*(\d+\s*%|免考)")


def merge_same_line(result, y_tol=18, x_gap=200):
    """把同一行的相邻文本框合并（OCR 有时把一行拆成两块）。
    result: [(box, text, score), ...]
    返回按 y 排序的 [(y_center, x_min, merged_text), ...]
    """
    items = []
    for box, text, score in result:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({"x0": min(xs), "x1": max(xs),
                      "yc": sum(ys) / len(ys), "text": text, "score": float(score)})
    items.sort(key=lambda d: (d["yc"], d["x0"]))

    lines = []
    for it in items:
        placed = False
        for ln in lines:
            # 同一行：y 中心接近，且 x 紧邻（不重叠或小幅重叠）
            if abs(ln["yc"] - it["yc"]) <= y_tol and it["x0"] - ln["x1"] < x_gap:
                ln["text"] += it["text"]
                ln["x1"] = max(ln["x1"], it["x1"])
                ln["yc"] = (ln["yc"] + it["yc"]) / 2
                placed = True
                break
        if not placed:
            lines.append(dict(it))
    lines.sort(key=lambda d: d["yc"])
    return lines


def extract(image_path, engine):
    result, _ = engine(str(image_path))
    if not result:
        return {"image": image_path.name, "lines": [], "detected": []}
    lines = merge_same_line(result)
    detected = []
    for ln in lines:
        t = ln["text"]
        rec = None
        m = RE_MAIN.search(t)
        if m:
            rec = {"kind": "主章节", "总知识点": int(m.group(1)), "已完成": int(m.group(2)), "text": t}
        elif RE_UNIT.search(t):
            # "知识单元：" 后面可能跟标题（同一行或下一行由 UI 决定）
            title = RE_UNIT.sub("", t).strip(" :：！!，,、")
            rec = {"kind": "子章节", "标题": title, "text": t}
        else:
            pm = RE_PROGRESS.search(t)
            mm = RE_MASTERY.search(t)
            if pm or mm:
                rec = {"kind": "知识点",
                       "进度": (pm.group(1) + "%") if pm else None,
                       "掌握度": mm.group(1) if mm else None,
                       "text": t}
        if rec:
            rec["y"] = round(ln["yc"], 1)
            detected.append(rec)
    return {"image": image_path.name, "line_count": len(lines),
            "lines": [ln["text"] for ln in lines], "detected": detected}


def main():
    ap = argparse.ArgumentParser(description="OCR 结构提取")
    ap.add_argument("-i", "--input", required=True, help="图片路径或目录")
    ap.add_argument("--save-json", action="store_true", help="保存 JSON 到 outputs/")
    args = ap.parse_args()

    p = Path(args.input)
    if not p.is_absolute():
        p = ROOT / p
    files = sorted(p.glob("*.jpg")) + sorted(p.glob("*.png")) if p.is_dir() else [p]

    engine = RapidOCR()
    all_results = []
    for f in files:
        print(f"\n=== {f.name} ===")
        r = extract(f, engine)
        all_results.append(r)
        print(f"识别 {r.get('line_count', 0)} 行，命中 {len(r['detected'])} 条结构：")
        for d in r["detected"]:
            print("  ", d)

    if args.save_json:
        OUT.mkdir(parents=True, exist_ok=True)
        dst = OUT / "ocr_result.json"
        dst.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 已保存: {dst}")


if __name__ == "__main__":
    main()
