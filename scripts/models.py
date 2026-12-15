"""特征对象模型 —— 把 infer 返回的 detected dict 封装成带类型的 Python 对象。

三类文本特征（detect_features 实际产出）：
    MainChapter       主章节特征  -> total_knowledge_points, completed
    SubChapter        子章节      -> title
    SubChapterContent 子章节内容(下拉框进度) -> progress
三类图标（match_icons 产出，即知识点文件类型）：
    KnowledgePointIcon  TYPE_1 绿书本 / TYPE_2 橙P / TYPE_3 紫播放(视频)
两类知识点状态（detect_knowledge_status 产出）：
    已完成(灰) / 未学习(红)

用法：
    from models import to_objects, MainChapter
    objs = to_objects(result["detected"])      # -> List[Feature]
    for o in objs:
        print(type(o).__name__, o.kind, o.center)
    # 仍兼容字典式访问：o["kind"] == o.kind
"""
from dataclasses import dataclass, field, fields
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Feature:
    """所有特征的公共基类：属性即 detect_features 输出的通用字段。"""
    kind: str
    text: str
    box: List[float]
    score: float

    # ---------- 派生属性（方便直接用） ----------
    @property
    def x1(self) -> float: return self.box[0]
    @property
    def y1(self) -> float: return self.box[1]
    @property
    def x2(self) -> float: return self.box[2]
    @property
    def y2(self) -> float: return self.box[3]

    @property
    def center(self) -> Tuple[float, float]:
        """特征框中心（采集帧局部坐标）。"""
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)

    @property
    def width(self) -> float: return self.box[2] - self.box[0]
    @property
    def height(self) -> float: return self.box[3] - self.box[1]

    # ---------- 字典式访问兼容（旧代码用 o["kind"]） ----------
    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def keys(self):
        return [f.name for f in fields(self)]

    def to_dict(self) -> Dict[str, Any]:
        d = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if isinstance(v, ExpandTriangle):
                d[f.name] = v.to_dict()
            elif f.name in ("dropdowns",) and isinstance(v, list):
                d[f.name] = [x.to_dict() if hasattr(x, "to_dict") else x for x in v]
            elif f.name in ("parent",) and v is not None:
                d[f.name] = {"kind": v.kind, "text": v.text}  # 避免循环引用
            else:
                d[f.name] = v
        return d


@dataclass
class ExpandTriangle:
    """章节右侧的小三角标记（对象化），决定章节展开/收起。

    expanded: True=▲朝上(展开) / False=▼朝下(收起) / None=未检出
    box     : 三角在采集帧内的局部坐标 [x1,y1,x2,y2]
    """
    expanded: bool
    box: List[float]

    @property
    def direction(self) -> str:
        """方向符号：'▲' 展开 / '▼' 收起 / '?' 未检出。"""
        if self.expanded is True:
            return "▲"
        if self.expanded is False:
            return "▼"
        return "?"

    @property
    def is_expanded(self) -> bool:
        return bool(self.expanded)

    @property
    def center(self) -> Tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)

    def __getitem__(self, key): return getattr(self, key)
    def get(self, key, default=None): return getattr(self, key, default)

    def to_dict(self) -> Dict[str, Any]:
        return {"expanded": self.expanded, "box": list(self.box)}


@dataclass
class MainChapter(Feature):
    """主章节特征：'共X个知识点，已完成Y个'。triangle=右侧小三角对象。
    dropdowns = 归属它的下拉框列表（无子章节时直接挂这里）。"""
    total_knowledge_points: int
    completed: int
    triangle: ExpandTriangle = None
    dropdowns: List["SubChapterContent"] = field(default_factory=list, repr=False)

    @property
    def completion_rate(self) -> float:
        return self.completed / self.total_knowledge_points if self.total_knowledge_points else 0.0

    # 兼容旧访问：o.expanded / o.expand_box
    @property
    def expanded(self) -> bool:
        return self.triangle.expanded if self.triangle else None

    @property
    def expand_box(self):
        return self.triangle.box if self.triangle else None


@dataclass
class SubChapter(Feature):
    """子章节标题行（'知识单元 ...'），triangle=右侧小三角对象。
    dropdowns = 归属它的下拉框列表。"""
    title: str
    triangle: ExpandTriangle = None
    dropdowns: List["SubChapterContent"] = field(default_factory=list, repr=False)

    @property
    def expanded(self) -> bool:
        return self.triangle.expanded if self.triangle else None

    @property
    def expand_box(self):
        return self.triangle.box if self.triangle else None


@dataclass
class SubChapterContent(Feature):
    """章节下拉框里的进度/掌握度行，progress 如 '0%'。
    mastery 如 '100%'/'免考'/None（掌握度，判断子章节是否已掌握用）。
    parent = 归属的章节（MainChapter 或 SubChapter），由 link_dropdowns 建立。"""
    progress: str
    mastery: Optional[str] = None
    parent: Optional[Feature] = field(default=None, repr=False)


@dataclass
class KnowledgePointIcon(Feature):
    """知识点文件类型图标：TYPE_1=绿书本 / TYPE_2=橙P / TYPE_3=紫播放(视频)。"""
    @property
    def icon_type(self) -> str:
        return self.kind


@dataclass
class KnowledgeStatus(Feature):
    """知识点学习状态：已完成(灰) / 未学习(红)。"""
    @property
    def is_done(self) -> bool:
        return self.kind == "已完成"


@dataclass
class LearningProgress(Feature):
    """学习进度栏：progress=进度%, duration_sec=视频时长秒。"""
    progress: int = None
    duration_sec: int = None


# kind -> 类 映射
_KIND_TO_CLASS = {
    "主章节特征": MainChapter,
    "子章节": SubChapter,
    "子章节内容": SubChapterContent,
    "TYPE_1": KnowledgePointIcon,
    "TYPE_2": KnowledgePointIcon,
    "TYPE_3": KnowledgePointIcon,
    "TYPE_4": KnowledgePointIcon,
    "复制链接": Feature,
    "学习中": Feature,
    "已完成": KnowledgeStatus,
    "未学习": KnowledgeStatus,
    "学习进度栏": LearningProgress,
    "EXIT": Feature,
}


def from_dict(d: Dict[str, Any]) -> Feature:
    """把一个 detected dict 转成对应类型的对象。未知 kind 用基类 Feature。

    章节的 expanded + expand_box 两个散字段会组装成一个 ExpandTriangle 对象，
    挂到 triangle 属性上（同时保留 o.expanded / o.expand_box 兼容读取）。
    """
    cls = _KIND_TO_CLASS.get(d.get("kind", ""), Feature)
    allowed = {f.name for f in fields(cls)}
    kwargs = {k: v for k, v in d.items() if k in allowed}
    # 组装三角对象
    if "triangle" in allowed and d.get("expand_box") is not None:
        kwargs["triangle"] = ExpandTriangle(expanded=d.get("expanded"), box=list(d["expand_box"]))
    return cls(**kwargs)


def link_dropdowns(objs: List[Feature]) -> List[Feature]:
    """建立章节↔下拉框的父子归属。

    规则：每个下拉框(SubChapterContent)归给【它上方最近的章节】
    （MainChapter 或 SubChapter 都算）。所以：
      - 有子章节时，下拉框挂到最近的子章节；
      - 主章节下没有子章节时，下拉框直接挂到主章节。
    同时设置 dropdown.parent 反向引用。返回同一列表（便于链式）。
    """
    chapters = [o for o in objs if isinstance(o, (MainChapter, SubChapter))]
    if not chapters:
        return objs
    for o in objs:
        if not isinstance(o, SubChapterContent):
            continue
        o.parent = None
        cy = o.center[1]
        # 上方最近：章节中心 y <= 下拉框中心 y，取 y 最大（最接近）者
        above = [c for c in chapters if c.center[1] <= cy]
        parent = max(above, key=lambda c: c.center[1]) if above else None
        if parent:
            o.parent = parent
            if o not in parent.dropdowns:
                parent.dropdowns.append(o)
    return objs


def to_objects(detected: List[Dict[str, Any]]) -> List[Feature]:
    """把 detected 列表整体转成对象列表，并建立章节↔下拉框归属。"""
    objs = [from_dict(d) for d in detected]
    return link_dropdowns(objs)


def screen_center(obj: Feature, box=None) -> Tuple[int, int]:
    """把特征框中心反推成屏幕坐标：采样框原点 + 局部中心。

    box 为采样框 [x1,y1,x2,y2]，不传则实时读 outputs/capture_box.json。
    """
    import json
    from pathlib import Path
    if box is None:
        cfg = Path(__file__).resolve().parent.parent / "outputs" / "capture_box.json"
        box = json.loads(cfg.read_text(encoding="utf-8"))
        if isinstance(box, dict):
            box = box.get("box", box.get("bbox"))
    cx, cy = obj.center
    return (int(round(box[0] + cx)), int(round(box[1] + cy)))


if __name__ == "__main__":
    import io
    import contextlib
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gpu_engine import make_engine
    from infer import infer_pil
    from PIL import Image

    # 自测：python scripts/models.py 图片1.png 图片2.png ...
    imgs = sys.argv[1:]
    if not imgs:
        print("用法: python scripts/models.py <图片路径...>")
        sys.exit(0)
    engine = make_engine(gpu=True)
    for p in imgs:
        img = Image.open(p).convert("RGB")
        with contextlib.redirect_stderr(io.StringIO()):
            r = infer_pil(img, engine)
        objs = to_objects(r["detected"])
        print(f"=== {Path(p).name[:24]} ===")
        for o in objs:
            extra = ""
            if isinstance(o, MainChapter):
                extra = f" 共{o.total_knowledge_points}个 已完成{o.completed}个 完成率{o.completion_rate:.0%}"
            elif isinstance(o, SubChapter):
                extra = f" 标题={o.title!r}"
            elif isinstance(o, SubChapterContent):
                extra = f" 进度={o.progress}"
            print(f"  {type(o).__name__:18s} kind={o.kind!r:10s} center={o.center}{extra}")
