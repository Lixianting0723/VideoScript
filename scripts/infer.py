"""Detect course chapter, unit, and knowledge point features with OCR.

Examples:
  python scripts/infer.py -i data/screenshots/example.jpg
  python scripts/infer.py -i data/screenshots/example.jpg --save-json --draw
"""
import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw
# GPU加速：用 gpu_engine（导入时会注入CUDA dll路径），失败回退原版
try:
    from gpu_engine import make_engine as _make_engine
    def _new_engine():
        return _make_engine(gpu=True)
except Exception:
    from rapidocr_onnxruntime import RapidOCR as _Fallback
    def _new_engine():
        return _Fallback()
# 兼容旧代码里直接引用 RapidOCR() 的地方
RapidOCR = _new_engine

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
COLORS = {"主章节": "#4d4d4d", "子章节": "#ffbf00", "子章节内容": "#80d000", "知识点": "#159ff0",
          "已完成": "#6a9e6a", "未学习": "#e53935", "学习进度栏": "#0097a7",
          "EXIT": "#00d0d0", "TYPE_4": "#5b9bf5", "复制链接": "#5b9bf5",
          "学习中": "#1e90ff"}
# 图标类型颜色（用户约定）：TYPE_1=绿书本, TYPE_2=橙P, TYPE_3=紫播放(视频), TYPE_4=蓝链接(文档)
ICON_COLORS = {"TYPE_1": "#22c55e", "TYPE_2": "#ff8c00", "TYPE_3": "#8b5cf6", "TYPE_4": "#5b9bf5"}
FEATURE_COLOR = "#ff4b55"

# 图标模板路径（相对项目根）
TEMPLATES = {
    "TYPE_1": ROOT / "templates" / "type1_book.png",   # 绿色书本图标
    "TYPE_2": ROOT / "templates" / "type2_p.png",      # 橙色 P 图标
    "TYPE_3": ROOT / "templates" / "type3_play.png",   # 紫色播放图标(视频知识点)
    "TYPE_4": ROOT / "templates" / "type4_link.png",   # 蓝色链接图标(文档知识点)
}
ICON_THRESHOLD = 0.80   # 兼容旧调用（match_icons不再直接用它）
ICON_MATCH_TH = 0.60    # 模板匹配阈值：真图标0.91+，误检多在0.5以下
ICON_MIN_BRIGHT = 150   # 图标区域RGB均值下限：真图标明亮(200+)，暗色UI误检被滤

RE_MAIN = re.compile(r"共\s*(\d+)\s*个?知识点.*?已完成\s*(\d+)\s*个?", re.S)
RE_UNIT = re.compile(r"知识\s*单\s*元\s*[:：！!]?\s*(.*)")
RE_PROGRESS = re.compile(r"[进讲尽]\s*度\s*(\d{1,3})\s*%")  # OCR常把"进度"误读成"讲度/尽度"
RE_MASTERY = re.compile(r"掌握度\s*(\d{1,3}\s*%|免考)")
RE_STATUS = re.compile(r"未学习|已完成")
RE_LEARN_PROGRESS = re.compile(r"学习进度\s*(\d{1,3})\s*%")
RE_SEGMENT_TIME = re.compile(r"相关片段\s*[:：]?\s*(\d{1,2}):(\d{1,2})\s*-\s*(\d{1,2}):(\d{1,2})")


def bounds(points):
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]


def merge_lines(raw, y_tol=18, x_gap=200):
    """Merge OCR fragments on the same baseline and retain their union box."""
    items = []
    for polygon, text, score in raw or []:
        x0, y0, x1, y1 = bounds(polygon)
        items.append({"box": [x0, y0, x1, y1], "yc": (y0 + y1) / 2,
                      "text": str(text), "score": float(score)})
    items.sort(key=lambda x: (x["yc"], x["box"][0]))
    lines = []
    for item in items:
        match = next((line for line in reversed(lines)
                      if abs(line["yc"] - item["yc"]) <= y_tol
                      and item["box"][0] - line["box"][2] <= x_gap), None)
        if match:
            match["text"] += item["text"]
            match["box"] = [min(match["box"][0], item["box"][0]),
                            min(match["box"][1], item["box"][1]),
                            max(match["box"][2], item["box"][2]),
                            max(match["box"][3], item["box"][3])]
            match["yc"] = (match["box"][1] + match["box"][3]) / 2
            match["score"] = min(match["score"], item["score"])
        else:
            lines.append(item.copy())
    return sorted(lines, key=lambda x: x["yc"])


# 不框的前置关键词：命中任一个就跳过整行（用户约定 + 消除瞬态红框）
SKIP_KEYWORDS = ("知识点详情", "掌握度", "相关页数", "页数", "未学习", "已完成",
                 "建设中", ".ppt", "pptx")


def detect_expand_triangles(image):
    """检测画面右侧的展开/收起小三角，返回 [{"yc":中心y, "expanded":bool, "box":...}]。

    灰色小三角在章节标题右侧：▲朝上=展开(expanded=True)，▼朝下=收起(False)。
    OCR 读不到这种图形，用像素分析。核心特征（缩放稳定、抗卡片背景干扰）：
    每行取【最右侧一段连续灰像素】，其左边缘 x 随 y 单调移动——
      ▲：上窄下宽 → 左边缘 x 随 y 递增；▼：上宽下窄 → 左边缘 x 递减。
    """
    import numpy as np
    arr = np.array(image.convert("RGB")).astype(int)
    h, w, _ = arr.shape

    def rightmost_run(y):
        """返回该行最右蓝灰三角段的 (左边缘x, 右边缘x)；无则 None。

        三角色偏蓝深灰，但深浅随压缩/缩放变化很大：深的 B-R≈13，浅的只有≈6。
        卡片背景/白底≈(246,250,253)近白(B-R≈4)，纯灰文字 B≈R(≤3)。
        判据 B-R>=6 且 R<238 覆盖浅三角；靠左侧浅色背景 + x比例约束排除背景/文字。
        """
        row = arr[y]
        r, g, b = row[:, 0], row[:, 1], row[:, 2]
        tri = (b.astype(int) - r.astype(int) >= 6) & (r > 150) & (r < 238) & (b > r)
        xs = np.where(tri)[0]
        if len(xs) == 0:
            return None
        # 三角在右侧 1/4 区域；顶部只排除最上方 6%（小图三角可能靠上），
        # 蓝色横幅靠下面的"左侧浅色背景"判据排除，不靠硬切比例。
        xs = xs[(xs >= int(w * 0.75)) & (y > int(h * 0.06))]
        if len(xs) == 0:
            return None
        tx = int(xs.min())
        # 三角左侧应是浅色卡片背景，排除蓝色横幅上的误检
        lx = max(0, tx - 12)
        left = arr[y, lx]
        if left.mean() < 205:
            return None
        return tx, int(xs.max())

    # 逐行取最右灰段的右边缘 x（缺失行记 None），构造数组
    ends = [None] * h
    starts = [None] * h
    for y in range(h):
        seg = rightmost_run(y)
        if seg is not None:
            starts[y], ends[y] = seg

    # 滑动窗口找三角（已验证稳健）：窗内每行都有灰段、右边缘单调变化。
    scale = w / 1256.0
    win_lo = max(5, int(7 * scale))
    win_hi = max(9, int(15 * scale))
    out = []
    seen_ys = set()
    for win in range(win_lo, win_hi):
        half = win // 2
        for yc in range(half, h - half):
            y0, y1 = yc - half, yc + half
            es = ends[y0:y1 + 1]
            ss_ = starts[y0:y1 + 1]
            if any(e is None for e in es):
                continue
            n = len(es)
            ys_ = np.arange(n)
            slope = float(np.polyfit(ys_, es, 1)[0])
            if abs(slope) < 0.2:
                continue
            span = max(es) - min(es)
            span_lo = 2 if scale < 0.6 else 4
            if not (span_lo <= span <= max(16, int(18 * scale))):
                continue
            key = yc // 6
            if key in seen_ys:
                continue
            seen_ys.add(key)
            # 方向用整个三角的宽度峰值位置重判（比窗口斜率稳，避免只覆盖递增段判成▲）：
            # 取该 y 邻域内宽度序列，峰值靠前=▼收起、靠后=▲展开。
            yy = list(range(max(0, y0 - 2), min(h, y1 + 3)))
            wseq = [ends[y] - starts[y] + 1 if ends[y] is not None and starts[y] is not None else 0
                    for y in yy]
            wseq = [v for v in wseq if v > 0]
            if len(wseq) >= 3:
                pi = max(range(len(wseq)), key=lambda i: wseq[i])
                direction = pi >= len(wseq) * 0.6
            else:
                direction = slope > 0
            out.append({"yc": float(yc), "expanded": bool(direction),
                        "box": [min(ss_), y0, max(es), y1]})

    out.sort(key=lambda t: t["yc"])
    merged = []
    for t in out:
        if merged and abs(t["yc"] - merged[-1]["yc"]) < 9 and t["expanded"] == merged[-1]["expanded"]:
            continue
        merged.append(t)

    # ---- 补充：短菱形三角（4-7px高、中间宽两头窄，右边缘非单调）----
    # 滑动窗口靠斜率抓单调三角，抓不到这种"箭头"形（如"全面深化改革"的三角）。
    for yc in range(3, h - 3):
        # 附近已有主检测三角就跳过，避免菱形补充覆盖真三角的方向
        if any(abs(t["yc"] - yc) < 9 for t in merged):
            continue
        ys = [y for y in range(yc - 3, yc + 4) if ends[y] is not None and starts[y] is not None]
        if len(ys) < 5:                   # 至少5行有像素（菱形高5-7）
            continue
        ws = [ends[y] - starts[y] + 1 for y in ys]
        peak = max(ws)
        edge = (ws[0] + ws[-1]) / 2
        if peak < 4 or peak - edge < 2:   # 要明显"中间宽两头窄"
            continue
        # 方向：真三角都是"顶部宽、底部收尖"或"底部宽、顶部收尖"。
        # 用宽度峰值位置判定——峰值靠前(上宽)=▼收起，靠后(下宽)=▲展开。
        # 比"下半总宽"稳：底部的1px尖不会把整体判断带偏。
        peak_idx = max(range(len(ws)), key=lambda i: ws[i])
        expanded = peak_idx >= len(ws) * 0.6
        bx0 = min(starts[y] for y in ys)
        bx1 = max(ends[y] for y in ys)
        merged.append({"yc": float(sum(ys) / len(ys)), "expanded": bool(expanded),
                       "box": [bx0, ys[0], bx1, ys[-1]]})

    merged.sort(key=lambda t: t["yc"])
    final = []
    for t in merged:
        if final and abs(t["yc"] - final[-1]["yc"]) < 9:
            continue
        final.append(t)
    return final


def attach_expand_state(image, found, lines):
    """把展开/收起三角【一对一】绑定给主章节/子章节特征，写入 expanded 属性。

    双向一一对应：每个章节至多认领一个三角，每个三角至多被一个章节认领。
    做法：枚举所有 (章节, 三角) 近邻候选，按 y 距离从小到大贪心分配，
    用 used_ch / used_tri 保证双方都不重复。认领不到的章节 expanded=None，
    没被认领的三角（顶部横幅等干扰）不挂到任何特征上 —— 直接丢弃。
    """
    tris = detect_expand_triangles(image)
    chapters = [it for it in found if it.get("kind") in ("主章节特征", "子章节")]
    if not tris or not chapters:
        return found

    # 章节展开三角位于卡片右边缘内侧，x 比例稳定在 [0.84, 0.93]（多种分辨率实测）：
    # 排除靠左的"更多"按钮(≈0.83)和更靠右的滚动条/边角误检(≈0.94)。
    img_w = image.width
    valid_tri = [ti for ti, t in enumerate(tris)
                 if 0.84 <= ((t["box"][0] + t["box"][2]) / 2) / img_w <= 0.93]

    # 枚举近邻候选 (距离, 章节下标, 三角下标)
    cands = []
    for ci, item in enumerate(chapters):
        fy = (item["box"][1] + item["box"][3]) / 2
        for ti in valid_tri:
            t = tris[ti]
            dy = t["yc"] - fy
            # 主章节标题在特征上方(高清~60px)、子章节"知识单元"与特征同高，
            # 统一放宽到 -85~+18，交给距离排序挑最近的。
            if -85 <= dy <= 18:
                cands.append((abs(dy), ci, ti))
    cands.sort(key=lambda x: x[0])

    used_ch, used_tri = set(), set()
    for _dist, ci, ti in cands:
        if ci in used_ch or ti in used_tri:
            continue
        chapters[ci]["expanded"] = tris[ti]["expanded"]
        chapters[ci]["expand_box"] = tris[ti]["box"]
        used_ch.add(ci)
        used_tri.add(ti)

    # 未认领到三角的章节：标记 None 并清掉旧 box
    for ci, item in enumerate(chapters):
        if ci not in used_ch:
            item["expanded"] = None
            item.pop("expand_box", None)
    return found


def detect_features(lines):
    """从合并后的文本行识别课程特征（供文件推理与实时采集共用）。"""
    found = []
    unit_active = False
    for index, line in enumerate(lines):
        text = line["text"].strip()
        main = RE_MAIN.search(text)
        progress = RE_PROGRESS.search(text)
        # 主章节行("共X个知识点，已完成Y个")优先识别，不受SKIP影响
        if main:
            found.append({"kind": "主章节特征", "total_knowledge_points": int(main.group(1)),
                          "completed": int(main.group(2)), "text": text, "box": line["box"], "score": line["score"]})
            unit_active = False
            continue
        # 进度行("进度X%...")统一识别为子章节内容(绿色)，不受SKIP影响
        # （真实OCR会把"进度0%掌握度免考"合成一行，含"掌握度"但不能因此跳过）
        if progress:
            mastery = RE_MASTERY.search(text)
            found.append({"kind": "子章节内容",
                          "progress": f"{progress.group(1)}%",
                          "mastery": (mastery.group(1) if mastery else None),  # 掌握度X%或"免考"
                          "text": text,
                          "box": line["box"], "score": line["score"]})
            continue
        # 前置跳过：状态/掌握度/页数/知识点详情/ppt文件名 —— 都不算要框的特征
        if any(k in text for k in SKIP_KEYWORDS):
            continue
        unit = RE_UNIT.search(text)
        if unit:
            title = unit.group(1).strip(" ：:！!")
            if not title and index + 1 < len(lines):
                nxt = lines[index + 1]
                if nxt["yc"] - line["yc"] < 150:
                    title = nxt["text"]
            found.append({"kind": "子章节", "title": title, "text": text,
                          "box": line["box"], "score": line["score"]})
            unit_active = True
    return found


def match_icons(image, threshold=None, scales=(0.6, 0.75, 1.0, 1.33, 1.6)):
    """用【彩色模板匹配 + 颜色签名验证】找 TYPE_1(绿书本)/TYPE_2(橙P) 图标。

    两级检测（解决固定阈值跨分辨率失效）：
      1) 模板匹配用宽松阈值(ICON_MATCH_TH=0.42) + 多尺度，保证缩放后也能召回候选；
      2) 颜色签名验证过滤误检：绿书本框内"绿色像素占比"高、橙P框内"橙色占比"高。
    实测：真图标分数0.91-0.99且绿/橙占比0.37/0.59；导航栏等UI误匹配颜色占比≈0被滤除。

    threshold 参数保留兼容：传入时用它替代宽松阈值。
    """
    import cv2
    import numpy as np
    th = ICON_MATCH_TH if threshold is None else threshold
    img_rgb = np.array(image.convert("RGB"))
    img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
    arr = img_rgb.astype(int)
    all_hits = []  # (x, y, w, h, score, kind)
    for type_name, tpl_path in TEMPLATES.items():
        if not tpl_path.exists():
            continue
        tpl = cv2.imread(str(tpl_path), cv2.IMREAD_COLOR)
        if tpl is None:
            continue
        for s in scales:
            tw, th_s = max(8, int(tpl.shape[1] * s)), max(8, int(tpl.shape[0] * s))
            if th_s > img_bgr.shape[0] or tw > img_bgr.shape[1]:
                continue
            scaled = cv2.resize(tpl, (tw, th_s), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(img_bgr, scaled, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(res >= th)
            for y, x in zip(ys, xs):
                all_hits.append((int(x), int(y), tw, th_s, float(res[y, x]), type_name))
    # 跨类型 NMS：按分数排序，同位置只留最高的
    all_hits.sort(key=lambda h: h[4], reverse=True)
    kept = []
    for x, y, w, h, score, kind in all_hits:
        cx, cy = x + w / 2, y + h / 2
        if any(abs(cx - (kx + kw / 2)) < kw * 0.6 and abs(cy - (ky + kh / 2)) < kh * 0.6
               for kx, ky, kw, kh, _, _ in kept):
            continue
        # 颜色签名验证：绿书本框内绿色占比高，橙P框内橙色占比高
        roi = arr[y:y + h, x:x + w]
        if roi.size == 0:
            continue
        rr, gg, bb = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        # 亮度门槛：真图标底色明亮(RGB均值200+)，暗色UI/文字误检均值<150
        if roi.reshape(-1, 3).mean() < ICON_MIN_BRIGHT:
            continue
        green_ratio = ((gg > rr + 10) & (gg > bb)).mean()
        orange_ratio = ((rr > gg + 20) & (gg > bb)).mean()
        # 紫(TYPE_3) vs 蓝(TYPE_4)区分：真紫(162,139,247)g<160,b-g≈106；
        # 蓝(127,179,248)g>160,b-g≈66。用 g 阈值区分。
        purple_ratio = ((bb > rr + 20) & (bb > gg + 40) & (rr > 80) & (gg < 160)).mean()
        blue_ratio = ((bb > rr + 30) & (bb > gg + 15) & (gg > 160) & (rr < 170)).mean()
        if kind == "TYPE_1" and not (green_ratio > 0.20 and green_ratio > orange_ratio * 2):
            continue
        if kind == "TYPE_2" and not (orange_ratio > 0.30 and orange_ratio > green_ratio * 2):
            continue
        if kind == "TYPE_3" and not (purple_ratio > 0.25):
            continue
        if kind == "TYPE_4" and not (blue_ratio > 0.25):
            continue
        kept.append((x, y, w, h, score, kind))
    return [{"kind": kind, "text": kind,
             "box": [float(x), float(y), float(x + w), float(y + h)],
             "score": round(score, 3)}
            for x, y, w, h, score, kind in kept]


def detect_knowledge_status(image, raw):
    """从原始OCR结果里找知识点状态词："已完成"/"未学习"。
    用颜色验证防误读：未学习=红色(250,81,81)，已完成=灰黑(71,71,78)。
    返回 detected 特征列表，box 为状态词位置（采集帧局部坐标）。
    """
    import numpy as np
    arr = np.array(image.convert("RGB")).astype(int)
    out = []
    if not raw:
        return out
    for item in raw:
        try:
            text = item[1].strip()
            box = item[0]  # 4点多边形 [[x,y],[x,y],[x,y],[x,y]]
        except (IndexError, TypeError):
            continue
        # "正在学习中"(蓝字)：TYPE_3点进视频后的状态标记
        if "学习中" in text or "正在学习" in text:
            try:
                xs = [p[0] for p in box]; ys = [p[1] for p in box]
                out.append({"kind": "学习中", "text": text,
                            "box": [float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))],
                            "score": 0.9})
            except (IndexError, TypeError):
                pass
            continue
        # 状态词：OCR 常把✓勾选读成"?"或"07"等前缀，用包含判断而非全等。
        # 只要短文本里含"已完成/未学习"就算（排除长句误匹配）。
        status = None
        if len(text) <= 8:
            if "已完成" in text or "已学完" in text:
                status = "已完成"
            elif "未学习" in text or "未学" in text:
                status = "未学习"
        if status is None:
            continue
        try:
            xs = [p[0] for p in box]; ys = [p[1] for p in box]
        except (IndexError, TypeError):
            continue
        x1, y1, x2, y2 = int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))
        # 颜色验证：取词框内非白像素主色
        roi = arr[max(0, y1):y2, max(0, x1):x2]
        if roi.size == 0:
            continue
        rr, gg, bb = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        nonwhite = (rr < 220) | (gg < 220) | (bb < 220)
        pix = roi[nonwhite]
        if len(pix) < 5:
            continue
        red_ratio = ((pix[:, 0] > pix[:, 1] + 60) & (pix[:, 0] > pix[:, 2] + 40)).mean()
        if status == "未学习" and red_ratio < 0.3:
            continue   # 未学习应是红色，颜色不符→误读
        if status == "已完成" and red_ratio > 0.3:
            continue   # 已完成应是灰黑，偏红→可能是误读
        out.append({"kind": status, "text": status,
                    "box": [float(x1), float(y1), float(x2), float(y2)],
                    "score": 0.9})
    return out


def dialog_visible(raw):
    """检测是否弹出"这是一个外部链接"确认框（用OCR文字，最可靠）。
    raw = OCR 原始结果列表。命中"外部链接"或"复制链接"即判定。
    """
    for item in raw or []:
        try:
            t = item[1]
        except (IndexError, TypeError):
            continue
        if "外部链接" in t or "复制链接" in t:
            return True
    return False


def notification_visible(image, raw=None, threshold=0.20):
    """检测手机顶部是否弹出通知横幅（如QQ消息）。
    通知是半透明深灰横幅，覆盖页面顶部(y约6%-18%)，该区域"暗且灰"像素占比>阈值。
    阈值0.20：实测真通知0.34-0.52，正常页面(课程/知识点/链接)0.00-0.04，余量巨大；
    之前0.35太保守，窄采集框时通知占比被稀释到0.34会漏检，故下调。
    先排除确认弹框：确认框带全屏暗遮罩会让顶部也变暗，但可用OCR文字识别
    （"外部链接/复制链接"）后返回 False，避免把确认框误判成通知而暂停。
    raw: 可选OCR结果，传入则用它精确排除确认框。
    返回 True=有通知应暂停操作。
    """
    import numpy as np
    if raw is not None and dialog_visible(raw):
        return False
    arr = np.array(image.convert("RGB")).astype(int)
    h, w, _ = arr.shape
    roi = arr[int(h * 0.06):int(h * 0.18), :]
    if roi.size == 0:
        return False
    r, g, b = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    dark = (r < 130) & (g < 130) & (b < 130)
    # 关键：通知横幅是"灰色暗"(三通道接近)，课程封面是"彩色暗"(通道差异大)。
    # 用"暗且灰"占比区分，避免把彩色封面误判成通知。
    gray = (np.abs(r - g) < 25) & (np.abs(g - b) < 25) & (np.abs(r - b) < 25)
    dark_gray_ratio = (dark & gray).mean()
    return bool(dark_gray_ratio > threshold)


def detect_exit(image, threshold=0.85):
    """检测左上角的返回箭头"<"（EXIT 特征）。
    深色箭头(58,68,80)不走彩色签名验证，用独立模板匹配 + 多尺度。
    实测详情页返回箭头分数1.0，阈值0.85下无误检。
    """
    import cv2
    import numpy as np
    tpl_path = ROOT / "templates" / "exit_arrow.png"
    if not tpl_path.exists():
        return []
    bgr = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    tpl = cv2.imread(str(tpl_path), cv2.IMREAD_COLOR)
    if tpl is None:
        return []
    # 只在左上角区域搜索（返回箭头固定在左上角，避免全图其它箭头误检）
    H, W = bgr.shape[:2]
    roi_x2, roi_y2 = int(W * 0.25), int(H * 0.20)
    roi = bgr[0:roi_y2, 0:roi_x2]
    hits = []
    for s in (0.7, 0.85, 1.0, 1.2, 1.5, 2.0, 2.5):
        tw, th = int(tpl.shape[1] * s), int(tpl.shape[0] * s)
        if tw < 5 or th < 5 or tw > roi.shape[1] or th > roi.shape[0]:
            continue
        scaled = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(roi, scaled, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= threshold)
        for y, x in zip(ys, xs):
            hits.append((int(x), int(y), tw, th, float(res[y, x])))
    hits.sort(key=lambda h: -h[4])
    kept = []
    for x, y, w, h, score in hits:
        if any(abs(x - kx) < 20 and abs(y - ky) < 20 for kx, ky, _, _, _ in kept):
            continue
        kept.append((x, y, w, h, score))
    return [{"kind": "EXIT", "text": "EXIT",
             "box": [float(x), float(y), float(x + w), float(y + h)],
             "score": round(score, 3)}
            for x, y, w, h, score in kept]


def detect_learning_progress(lines):
    """从 OCR lines 里检测"学习进度X%"和"相关片段 00:00-06:52"栏。
    返回特征 dict：kind=学习进度栏，progress=进度百分比，duration_sec=视频时长秒，
    box=整栏位置。用于判断视频时长 + 播放进度变化。
    """
    import re
    out = []
    for line in lines:
        text = line.get("text", "")
        mp = RE_LEARN_PROGRESS.search(text)
        mt = RE_SEGMENT_TIME.search(text)
        if not (mp or mt):
            continue
        progress = int(mp.group(1)) if mp else None
        duration = None
        if mt:
            end_m, end_s = int(mt.group(3)), int(mt.group(4))
            duration = end_m * 60 + end_s
        out.append({"kind": "学习进度栏", "text": text,
                    "box": line["box"], "score": line.get("score", 0.9),
                    "progress": progress, "duration_sec": duration})
    return out


def infer_pil(image, engine, with_icons=True):
    """对 PIL Image 做 OCR 推理 + 图标匹配（实时采集用）。返回 detected 列表 + lines。"""
    import numpy as np
    raw, elapsed = engine(np.array(image.convert("RGB")))
    lines = merge_lines(raw)
    found = detect_features(lines)
    # 知识点状态词(已完成/未学习)：用原始OCR raw，merge_lines会把它和相邻行合并
    try:
        found.extend(detect_knowledge_status(image, raw))
    except Exception:
        pass
    # 学习进度栏：学习进度X% + 相关片段时长（判断视频播放进度/时长）
    try:
        found.extend(detect_learning_progress(lines))
    except Exception:
        pass
    # EXIT 返回箭头（详情页左上角），青色框
    try:
        found.extend(detect_exit(image))
    except Exception:
        pass
    # 外部链接确认框："复制链接"按钮作为可点击特征（同时用于排除通知误判）
    try:
        if dialog_visible(raw):
            for item in raw:
                if item[1].strip() == "复制链接":
                    found.append({"kind": "复制链接", "text": "复制链接",
                                  "box": bounds(item[0]), "score": 0.9})
    except Exception:
        pass
    # 主章节/子章节右侧的展开▲/收起▼三角是图形，OCR读不到，用像素分析补上
    try:
        found = attach_expand_state(image, found, lines)
    except Exception:
        pass
    if with_icons:
        try:
            found.extend(match_icons(image))
        except Exception:
            pass  # 图标匹配失败不影响 OCR 结果
    try:
        elapsed_out = round(float(elapsed), 3)
    except (TypeError, ValueError):
        elapsed_out = str(elapsed)
    return {"detected": found,
            "lines": [{"text": x["text"], "box": x["box"], "score": x["score"]} for x in lines],
            "elapsed_seconds": elapsed_out}


def infer(image_path, engine):
    raw, elapsed = engine(str(image_path))
    lines = merge_lines(raw)
    found = detect_features(lines)
    # 展开/收起三角（图形，OCR读不到）
    try:
        found = attach_expand_state(Image.open(image_path).convert("RGB"), found, lines)
    except Exception:
        pass
    try:
        elapsed_out = round(float(elapsed), 3)
    except (TypeError, ValueError):
        elapsed_out = str(elapsed)
    return {"image": image_path.name, "image_size": list(Image.open(image_path).size),
            "elapsed_seconds": elapsed_out,
            "lines": [{"text": x["text"], "box": x["box"], "score": x["score"]} for x in lines],
            "detected": found}


def kind_color(kind):
    """按类别取颜色：图标色 > 精确匹配 > 最长key匹配 > 回退红。
    最长key优先避免'子章节'子串抢走'子章节内容'的绿色。"""
    if kind in ICON_COLORS:
        return ICON_COLORS[kind]
    if kind in COLORS:
        return COLORS[kind]
    matches = [k for k in COLORS if k in kind]
    if matches:
        return COLORS[max(matches, key=len)]  # 最长匹配：子章节内容 优先于 子章节
    return FEATURE_COLOR


def draw_boxes(image, detected):
    """在 PIL Image 上按约定颜色画特征框（实时采集复用）。返回画好的 image。"""
    draw = ImageDraw.Draw(image)
    width = max(3, image.width // 250)
    for item in detected:
        x0, y0, x1, y1 = item["box"]
        kind = item["kind"]
        color = kind_color(kind)
        draw.rectangle((x0, y0, x1, y1), outline=color, width=width)
        # 类别标签
        label = kind[:8]
        draw.rectangle((x0, max(0, y0 - 18), x0 + len(label) * 14, y0), fill=color)
        draw.text((x0 + 2, max(0, y0 - 17)), label, fill="#ffffff")
        # 展开/收起三角框：青色=▲展开, 品红=▼收起（三角是图形，单独框出）
        eb = item.get("expand_box")
        if eb:
            ex0, ey0, ex1, ey1 = eb
            ex0 -= 3; ey0 -= 3; ex1 += 3; ey1 += 3  # 三角太小，外扩一点
            tcolor = "#00d0d0" if item.get("expanded") else "#e0009e"
            draw.rectangle((ex0, ey0, ex1, ey1), outline=tcolor, width=width) 
    return image


def draw_result(image_path, result, output_path):
    image = Image.open(image_path).convert("RGB")
    draw_boxes(image, result["detected"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)


def main():
    parser = argparse.ArgumentParser(description="OCR 推理课程章节、知识单元及知识点特征和坐标")
    parser.add_argument("-i", "--input", required=True, help="输入图片路径或图片目录")
    parser.add_argument("--save-json", action="store_true", help="将结构化结果保存到 outputs/infer/")
    parser.add_argument("--draw", action="store_true", help="保存带 OCR 特征框的预览图")
    args = parser.parse_args()
    path = Path(args.input)
    if not path.is_absolute():
        path = ROOT / path
    files = sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXTS) if path.is_dir() else [path]
    if not files or any(not p.is_file() for p in files):
        parser.error(f"找不到输入图片：{path}")
    engine = RapidOCR()
    OUT.mkdir(parents=True, exist_ok=True)
    for image_path in files:
        result = infer(image_path, engine)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.save_json or args.draw:
            target = OUT / "infer" / image_path.stem
            target.mkdir(parents=True, exist_ok=True)
            if args.save_json:
                (target / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            if args.draw:
                draw_result(image_path, result, target / f"{image_path.stem}_infer.jpg")


if __name__ == "__main__":
    main()
