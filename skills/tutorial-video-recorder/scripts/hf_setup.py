#!/usr/bin/env python3
"""HuggingFace 模型下载设置 —— 让 AST / CLAP 能拉到模型。

为什么需要这个模块
  `HF_ENDPOINT` 是 `huggingface_hub.constants` **导入时**读一次的常量, 之后再改环境
  变量不生效。所以必须在 `import huggingface_hub` **之前**把端点定好。
  直接改 `huggingface_hub.constants.ENDPOINT` 最精确: 只影响 hub 本身, 不影响进程里
  其他读环境变量的代码。

端点策略 —— **默认官方端点, 镜像必须显式启用**

    hf_setup.configure()                                    # 官方端点
    hf_setup.configure(endpoint="https://<你信任的镜像>")    # 显式指定
    HF_ENDPOINT=https://<你信任的镜像> python ...             # 或用环境变量

  🚨 非官方镜像没有强制摘要校验, 而下载下来的模型会被 transformers / faster-whisper
  **加载执行**。只用你信任的镜像, 下载后核对文件哈希。本模块在走非官方端点时会打印警告。

用法:
    import hf_setup
    hf_setup.configure()      # 必须在 import huggingface_hub / transformers 之前调
"""
import os
import sys

OFFICIAL_ENDPOINT = "https://huggingface.co"
DEFAULT_ENDPOINT = OFFICIAL_ENDPOINT   # 向后兼容别名


def configure(endpoint=None, disable_telemetry=True):
    """配置 HF 下载端点。**必须在 import huggingface_hub / transformers 之前调用。**

    endpoint: 端点地址。优先级 = 显式参数 > HF_ENDPOINT 环境变量 > 官方端点。
    disable_telemetry: 关掉遥测(默认关 —— 下载模型不该上报使用数据)。
    """
    ep = (endpoint or os.getenv("HF_ENDPOINT") or OFFICIAL_ENDPOINT).rstrip("/")
    if ep != OFFICIAL_ENDPOINT:
        print(f"⚠️  使用非官方模型端点: {ep}\n"
              "    该端点没有强制摘要校验, 下载的模型会被加载执行 —— "
              "只用你信任的镜像, 下载后建议核对文件哈希。", file=sys.stderr)

    try:
        import huggingface_hub.constants as _c
        if disable_telemetry and not os.getenv("HF_HUB_DISABLE_TELEMETRY"):
            for attr in ("HF_HUB_DISABLE_TELEMETRY", "HF_HUB_DISABLE_TELEMETRY_WARNING"):
                if hasattr(_c, attr):
                    try:
                        setattr(_c, attr, True)
                    except Exception:
                        pass
        _c.ENDPOINT = ep
        # 老版本常量名不同 → 一起改
        for attr in ("HF_ENDPOINT", "HUGGINGFACE_CO_URL"):
            if hasattr(_c, attr):
                try:
                    setattr(_c, attr, ep)
                except Exception:
                    pass
    except ImportError:
        print("⚠️  没装 huggingface_hub —— 端点设置跳过", file=sys.stderr)
        return ep
    return ep


def describe():
    """打印当前端点设置(排查下载失败用)。"""
    print(f"HF_ENDPOINT env    : {os.getenv('HF_ENDPOINT') or '(未设)'}")
    try:
        import huggingface_hub.constants as _c
        print(f"hub constants.ENDPOINT: {_c.ENDPOINT}")
    except ImportError:
        print("hub constants.ENDPOINT: (huggingface_hub 未安装)")
    print(f"官方端点            : {OFFICIAL_ENDPOINT}")


if __name__ == "__main__":
    describe()
