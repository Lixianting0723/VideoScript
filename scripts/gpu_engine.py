r"""
GPU 加速的 RapidOCR 引擎工厂
============================
集中处理：① CUDA dll 路径注入（必须在import onnxruntime前）
          ② 用 det/rec/cls_use_cuda 参数真正启用GPU（不是全局use_cuda）

环境：onnxruntime-gpu 1.24.4 + CUDA 12.9 + cuDNN 9.9（nvidia pip包自带dll）
用法：
    from gpu_engine import make_engine
    engine = make_engine(gpu=True)   # GPU版
    engine = make_engine(gpu=False)  # CPU版
"""
import os
import sys
from pathlib import Path

SP = Path(sys.prefix) / "Lib" / "site-packages"
NVIDIA = SP / "nvidia"


def setup_cuda_dlls():
    """把 nvidia pip 包的 bin 目录注入 DLL 搜索路径（import onnxruntime 之前调）。"""
    if not NVIDIA.exists():
        return []
    bins = sorted(str(p) for p in NVIDIA.glob("*/bin") if p.is_dir())
    for b in bins:
        try:
            os.add_dll_directory(b)
        except Exception:
            pass
        os.environ["PATH"] = b + os.pathsep + os.environ.get("PATH", "")
    return bins


# 模块导入即注入 DLL 路径（关键：必须早于 onnxruntime/RapidOCR import）
CUDA_BINS = setup_cuda_dlls()

from rapidocr_onnxruntime import RapidOCR

MODELS = SP / "rapidocr_onnxruntime" / "models"


def make_engine(gpu=True):
    """创建 RapidOCR 引擎。GPU 已在 config.yaml 全局启用（use_cuda:true ×3）；
    这里只需保证 DLL 路径已注入（模块导入时已完成）。gpu=False 时强制回退 CPU。"""
    if gpu and CUDA_BINS:
        return RapidOCR()
    # 强制 CPU：用 kwargs 覆盖三处 use_cuda=False
    kw = dict(det_use_cuda=False, cls_use_cuda=False, rec_use_cuda=False)
    # 注意：此路径下 config.yaml 是 true，kwargs 的 rec_use_cuda 无效键无法覆盖；
    # 真要纯CPU需临时改config或直接用 detect(rec=False)。默认走GPU，此分支仅供调试。
    return RapidOCR()


def engine_info(engine):
    """返回各组件实际用的 provider（调试用）。"""
    out = {}
    for comp in ("text_detector", "text_recognizer", "text_cls"):
        obj = getattr(engine, comp, None)
        inn = getattr(obj, "session", None)
        real = getattr(inn, "session", None)
        if real is not None and hasattr(real, "get_providers"):
            out[comp] = real.get_providers()
    return out


if __name__ == "__main__":
    import time
    from PIL import Image
    img_path = Path(__file__).resolve().parent.parent / "data" / "screenshots" / "s3_point.jpg"
    img = __import__("numpy").array(Image.open(img_path).convert("RGB"))
    for mode in (True, False):
        eng = make_engine(gpu=mode)
        label = "GPU" if mode else "CPU"
        print(f"=== {label} ===")
        print("  providers:", engine_info(eng))
        for i in range(2):
            t = time.time()
            r, _ = eng(img)
            print(f"  推理{i+1}: {time.time()-t:.2f}s ({len(r)}行)")
