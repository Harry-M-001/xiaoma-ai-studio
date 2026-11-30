"""本机引擎（批次 9 的地基）：一份**清单** + 一台机器的**体检** + 一句**实话**。

这一层要解决的问题不是「怎么调用模型」，而是「**本机跑这件事在这台机器上值不值**」：

- 项目里已经有两条本机路（`ollama` 本机文本模型、`ComfyUI` 本机出图/工作流），
  但各写了一套「有没有 / 在哪 / 能不能用」。批次 9 要加的是一批**几十到几百 MB 的
  外部程序与权重**，它们只有一个共同点：**大文件不进仓库、不进便携包**——
  仓库里只放清单（名称 / 体积 / sha256 / 授权 / 下载地址），下载由用户触发、校验和必须比对。
- 而这些「本机跑」的引擎**不是每台机器都值得装**：ncnn-vulkan 那几档要 Vulkan 驱动，
  没有独显时纯 CPU 慢一个数量级。所以清单必须带上**按硬件分档的实话**，
  而不是一句「支持本机跑」。

## 四条口径（每条都是踩过才知道要写下来的）

1. **体积与 sha256 只能来自上游，不能来自印象。** 这一版的探针里我凭印象写过期望体积，
   比上游真实值大 5 万字节，于是「永远下不完」。所以每个 `Engine` 都带 `proof`，
   写清这个数是怎么来的：`upstream-digest`（取自 release asset 自带的 `digest`）
   或 `local-download`（本地真下载后自己算的）。**两种都不许是「查到的」**。
2. **收到 416 说明本地那份已经完整。** 断点续传发 `Range: bytes=N-`，起点落到末尾之后时
   服务器回 416——那是「不用下了」，不是「出错」。这一版的探针把它当错误、删掉重下，
   把一份已经下好的 43MB 文件删了。判断逻辑在 `engine_install.py`，口径写在这里。
3. **`sha256` 是我们校验用户下载的唯一依据**：算错就是「下完了几百 MB，然后说校验失败」。
   所以清单里绝不允许出现「大概是这样」的哈希——上游没给就自己下回来算。
4. **装完的落点是用户的数据目录**（`data/engines/<key>/`），不是仓库、不是便携包。
   `make_portable.py` 只拷 `backend/app` 与前端产物，所以升级与搬动都不会把这几百 MB 带上。

## 与「已有的本机能力」的关系

这一层**不重造** Ollama / ComfyUI 的检测，只把结论收在同一页上：
`engine_install.py` 里的 `installed_local_services()` 直接复用 `ollama_service.detect`
与模型服务表，避免出现第二份「本机有没有 Ollama」的判据。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

# 硬件档位的四个结论
LEVEL_OK = "ok"           # 这台机器上推荐用本机跑
LEVEL_SLOW = "slow"       # 能跑，但明显慢（或者要额外装东西）
LEVEL_NO = "no"           # 这台机器上跑不起来
LEVEL_MANUAL = "manual"   # 我们不代装：它是个独立安装程序，要用户自己走一遍

LEVEL_LABELS = {
    LEVEL_OK: "推荐本机跑",
    LEVEL_SLOW: "能跑但慢",
    LEVEL_NO: "这台机器跑不了",
    LEVEL_MANUAL: "要你自己安装",
}

KIND_LABELS = {
    "tts_runtime": "配音运行时",
    "tts_model": "配音模型",
    "clone_model": "音色克隆",
    # 中文合成的必需件：命令行传中文会被 Windows 的 ANSI 编码打坏，改走 Python 接口
    "python_dep": "配音中文支持",
    "upscale": "超分",
    "interpolate": "补帧",
    "subtitle": "去字幕",
}

ARCHIVE_LABELS = {
    "tar.bz2": "tar.bz2",
    "zip": "zip",
    # wheel 就是个 zip：解开就能 import，不需要 pip、不需要联网
    "wheel": "Python 包（wheel）",
    # 上游直接给一个文件（如声码器 .onnx）：下载完放进安装目录即可，没有解压这一步
    "file": "单文件",
    "installer": "安装程序（不代装）",
    # 我们不发这个包：只在门槛够的机器上给个官方地址 + 说清要自己装什么。
    # 与 installer 的区别是**连下载都不给**——权重单独下下来也跑不起来，
    # 它要的是一整套 Python + PyTorch + CUDA 环境，装法在它自己的文档里。
    "external": "要自己装（不给下载）",
}


@dataclass(frozen=True)
class Engine:
    """清单里的一项。字段都是「说给用户听」的，写错一个就是一个坑。"""

    key: str
    label: str
    kind: str
    filename: str
    url: str
    size: int
    sha256: str
    license: str
    homepage: str
    archive: str
    # 装好之后安装目录里应当能匹配到的东西（**文件名级**通配，大小写不敏感）。
    # 用它回答「装好了没有」。特意**不写死上游的目录层级**：上游改一次层级
    # （`bin/x.exe` → `x.exe`）就会让判据失效，而表现是「装完了界面上还说没装」——
    # 所以判据只认文件名。安装程序那一档留空（我们不代装、也不看它的目录）。
    marker: str
    # 这个引擎是干什么的（一句话，说给用户听）
    why: str
    # 代价与限制（必须明说；藏起来的表现是用户装完才发现跑不动）
    note: str
    # 这个数是怎么来的：upstream-digest / local-download
    proof: str
    # 需要哪些显卡能力：vulkan / cpu / any
    gpu: str = "any"
    # 依赖的其它引擎（先装运行时再装模型）
    needs: tuple[str, ...] = field(default_factory=tuple)
    # 装到哪个目录（留空 = 用 key 自己）。几个 wheel 要装进同一个目录时用得上：
    # 拆成几个目录会破坏 Python 的包布局，import 会找不到子模块。
    install_into: str = ""
    # 解锁门槛：显存（GB）。>0 表示「这台机器够门槛才显示这一档」（见 `unlocked`）
    min_vram_gb: float = 0.0

    @property
    def size_text(self) -> str:
        return human_size(self.size)

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def archive_label(self) -> str:
        return ARCHIVE_LABELS.get(self.archive, self.archive)


# --------------------------------------------------------------------------
# 清单
# --------------------------------------------------------------------------
#
# 全部在北京时间 2026-09-21 逐项核对过：
# - 体积与 sha256：有 `digest` 的直接取上游 release asset 的（字节数与哈希同一个来源，
#   不会出现「体积是新的、哈希是旧的」这种错位）；上游没给 digest 的（realesrgan）
#   自己下载回来算。
# - 授权：以项目/模型卡上的声明为准（Kokoro-82M-v1.1-zh 的模型卡写明 Apache-2.0）。
#
# Windows 运行时的选择：sherpa-onnx 有 MT / MD 两档（MT = 静态 CRT，MD = 动态 CRT）。
# 取 **MT**：静态 CRT 不依赖系统里的 VC++ 运行库，才配得上「零环境」。代价是 +33MB——
# 对一个几百 MB 的包来说，用「多 33MB」换「不用让用户去装运行库」是划算的。
#
# `sherpa_tts_runtime` 的 marker（`sherpa-onnx-offline-tts.exe`）为什么可以确定在包里：
# 上游的 `windows-x64.yaml` 构建脚本里写着 `export EXE=sherpa-onnx-offline-tts.exe`，
# 而且**另外**打了个 `-no-tts` 变体——默认包必然带它（bz2 是流式压缩，
# 这个 exe 在 tar 里的位置很靠后，没法只看头部就确认，所以去看了打包它的 workflow）。

ENGINES: tuple[Engine, ...] = (
    Engine(
        key="sherpa_tts_runtime",
        label="sherpa-onnx 运行时（Windows x64）",
        kind="tts_runtime",
        filename="sherpa-onnx-v1.13.8-win-x64-static-MT-Release.tar.bz2",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/"
            "sherpa-onnx-v1.13.8-win-x64-static-MT-Release.tar.bz2"
        ),
        size=249216829,
        sha256="849ea51f860cefbe0ae0074ed01190cd24b91ae3da80c2637261a9e7dabe39c9",
        license="Apache-2.0",
        homepage="https://github.com/k2-fsa/sherpa-onnx",
        archive="tar.bz2",
        marker="sherpa-onnx-offline-tts.exe",
        why="本机配音的执行程序。纯 C++、自带推理引擎，不需要 Python、不需要显卡、不需要联网。",
        note="249MB 里绝大部分是随包一起发布的推理引擎。取的是静态 CRT 那一版，"
        "所以不用先装 VC++ 运行库。包内是「一个顶层目录 + bin/ 下一堆 exe」"
        "（实测是 sherpa-onnx-v1.13.8-win-x64-static-MT-Release/bin/…），"
        "解压时会把这个顶层目录拆平。",
        proof="upstream-digest",
        gpu="cpu",
    ),
    Engine(
        key="kokoro_zh",
        label="Kokoro 中文模型（int8 量化）",
        kind="tts_model",
        filename="kokoro-int8-multi-lang-v1_1.tar.bz2",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "kokoro-int8-multi-lang-v1_1.tar.bz2"
        ),
        size=147031220,
        sha256="a1e94694776049035c4f2c6529f003aaece993c76aae9a78995831c3c4dcafc6",
        license="Apache-2.0（模型卡：hexgrad/Kokoro-82M-v1.1-zh）",
        homepage="https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh",
        archive="tar.bz2",
        marker="*.onnx",
        why="82M 参数的小模型，中英双语、103 个音色。本机跑起来是秒级的，"
        "不用显卡、不用联网，也就没有「每读一句花一次钱」这回事。",
        note="不支持音色克隆——它给的是模型自带的那些音色。要克隆自己的声音得加装"
        "下面那个 ZipVoice 模型。int8 量化版的体积只有 fp32 版的一半不到，"
        "听感上的差别在这个用途里听不出来。",
        proof="upstream-digest",
        gpu="cpu",
        needs=("sherpa_tts_runtime",),
    ),
    Engine(
        key="sherpa_tts_py",
        label="配音中文支持 · sherpa-onnx（Python 接口）",
        kind="python_dep",
        filename="sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl",
        url=(
            "https://files.pythonhosted.org/packages/a8/95/"
            "9325a66149d5a54c53161eba9ba77f8ea7068dc8f921c3d8b75174261211/"
            "sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl"
        ),
        size=2283357,
        sha256="171e6fac715bae20e11829e8dbfc70ed990ede1b35e6332f8121b27691a002de",
        license="Apache-2.0",
        homepage="https://github.com/k2-fsa/sherpa-onnx",
        archive="wheel",
        marker="_sherpa_onnx*.pyd",
        install_into="sherpa_tts_py",
        why="命令行传中文会被 Windows 按系统 ANSI 转一遍，sherpa 又按 UTF-8 解析，"
        "中文于是变成乱码（实测 16 个汉字只念出 1.25 秒）。改用 Python 接口后"
        "字符串按 UTF-8 直接进模型。装上它，本机配音的中文才算能用。",
        note="和上面的 exe 运行时不是二选一：exe 那条路仍留着当回退，这一组只是给中文"
        "换一个入口。两个包要一起装（本项 + 推理内核），解开后约 28 MB，放在数据目录里。",
        proof="upstream-digest",
        gpu="cpu",
    ),
    Engine(
        key="sherpa_tts_py_core",
        label="配音中文支持 · 推理内核（sherpa-onnx-core）",
        kind="python_dep",
        filename="sherpa_onnx_core-1.13.8-py3-none-win_amd64.whl",
        url=(
            "https://files.pythonhosted.org/packages/94/38/"
            "64356ad97f68fffcf01fe7545407ad18a2ea86c1ffae5b0950f7fac73638/"
            "sherpa_onnx_core-1.13.8-py3-none-win_amd64.whl"
        ),
        size=16903581,
        sha256="5579e80196d516e6dae23c8f629292ce3142ab8869925d32b94612fd86f93733",
        license="Apache-2.0",
        homepage="https://github.com/k2-fsa/sherpa-onnx",
        archive="wheel",
        marker="sherpa-onnx-c-api.dll",
        install_into="sherpa_tts_py",
        why="sherpa-onnx 的 Python 接口本身只有一层壳，真正的推理内核在这个包里。",
        note="17 MB。和 exe 运行时里的那份是同一条推理代码，只是以 Python 模块的形式给出来。"
        "它自带 onnxruntime.dll，不用另装 onnxruntime 那个包。",
        proof="upstream-digest",
        gpu="cpu",
        needs=("sherpa_tts_py",),
    ),
    Engine(
        key="zipvoice_vocoder",
        label="ZipVoice 声码器（vocos 24kHz）",
        kind="clone_model",
        filename="vocos_24khz.onnx",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/"
            "vocos_24khz.onnx"
        ),
        size=54157409,
        sha256="bcb3b970e384161c4d634f0bb9e999ff1c471b34c9bc0b1049a5014065ed3cc0",
        license="Apache-2.0",
        homepage="https://github.com/k2-fsa/sherpa-onnx",
        archive="file",
        marker="vocos_24khz.onnx",
        why="ZipVoice 自己不带声码器：没有这个文件，编码器与解码器跑完也出不了声音。",
        note="54 MB 的单文件，和模型包分开发布（在 sherpa-onnx 的 vocoder-models 里）。"
        "清单里单独列一项，是因为「模型下载完了却出不了声」最难排查。",
        proof="upstream-digest",
        gpu="cpu",
    ),
    Engine(
        key="zipvoice_zh",
        label="ZipVoice 音色克隆模型（int8 蒸馏版）",
        kind="clone_model",
        filename="sherpa-onnx-zipvoice-distill-int8-zh-en-emilia.tar.bz2",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "sherpa-onnx-zipvoice-distill-int8-zh-en-emilia.tar.bz2"
        ),
        size=109162785,
        sha256="77219c8b40f4ee8d73a7f902305ff6c1128ef9b54461c41b4ca6ed890b6c2803",
        license="Apache-2.0",
        homepage="https://github.com/k2-fsa/sherpa-onnx",
        archive="tar.bz2",
        marker="*.onnx",
        why="零样本音色克隆：给一段参考音频，就能用那个声音说话。"
        "和 Kokoro 共用同一个运行时，所以不用再下一遍执行程序。",
        note="比 Kokoro 慢得多（蒸馏 int8 版在 CPU 上大约是实时的一点几倍，"
        "读十秒的话要等十几秒），所以界面上要给进度、别让人以为卡死了。"
        "参考音频越干净效果越好；背景有噪声时克隆出来的声音也会带上那个噪声。",
        proof="upstream-digest",
        gpu="cpu",
        # 克隆要模型 + 声码器两样都在：少声码器时命令行拼得出来、却出不了声
        needs=("sherpa_tts_runtime", "zipvoice_vocoder"),
    ),
    Engine(
        key="realesrgan",
        label="Real-ESRGAN 超分（图片 / 视频）",
        kind="upscale",
        filename="realesrgan-ncnn-vulkan-20220424-windows.zip",
        url=(
            "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
            "realesrgan-ncnn-vulkan-20220424-windows.zip"
        ),
        size=45474481,
        sha256="abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d",
        license="BSD-3-Clause",
        homepage="https://github.com/xinntao/Real-ESRGAN",
        archive="zip",
        marker="realesrgan-ncnn-vulkan.exe",
        why="把图片或视频放大：分镜图、角色设定图、成片都能用。免安装、免 Python、免 CUDA，"
        "带上显卡就能跑。",
        note="它走 Vulkan，没有 Vulkan 驱动的机器上跑不起来（上游没给纯 CPU 那一档）。"
        "2022 年的版本号是上游最后一个正式包，社区至今仍在用。",
        proof="local-download",
        gpu="vulkan",
    ),
    Engine(
        key="waifu2x",
        label="waifu2x 超分（插画 / 线稿友好）",
        kind="upscale",
        filename="waifu2x-ncnn-vulkan-20250915-windows.zip",
        url=(
            "https://github.com/nihui/waifu2x-ncnn-vulkan/releases/download/20250915/"
            "waifu2x-ncnn-vulkan-20250915-windows.zip"
        ),
        size=35497352,
        sha256="7425be94b94e4c8f37a1e433ac0e0100c43790e2c37418f4b65d8235adfbdc87",
        license="MIT",
        homepage="https://github.com/nihui/waifu2x-ncnn-vulkan",
        archive="zip",
        marker="waifu2x*.exe",
        why="给插画、线稿、动画截图用的放大与降噪。同一个东西在插画上比通用超分模型干净，"
        "两类都留着让用户自己挑。",
        note="同样走 Vulkan。2025-09 上游仍在发版，是这份清单里维护得最勤的一个。"
        "写实照片请用上面那个 Real-ESRGAN。",
        proof="upstream-digest",
        gpu="vulkan",
    ),
    Engine(
        key="rife",
        label="RIFE 补帧（把 24 帧补顺到 60 帧）",
        kind="interpolate",
        filename="rife-ncnn-vulkan-20221029-windows.zip",
        url=(
            "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/"
            "rife-ncnn-vulkan-20221029-windows.zip"
        ),
        size=431540241,
        # 上游这个 release **没有给摘要**（GitHub API 的 digest 是 null），所以这个是
        # 我们自己下完整包之后算的，算完又与 API 的字节数对过（431540241，一致）。
        sha256="d8e4d772d26cd8006ef0ad0bc82eb191b53c68677d1ae2f42506d74cbbbea606",
        license="MIT",
        homepage="https://github.com/nihui/rife-ncnn-vulkan",
        archive="zip",
        marker="rife-ncnn-vulkan.exe",
        why="把片子补顺：24 帧补成 60 帧之后，镜头横移与人物动作不再一格一格。"
        "它是拿前后两帧算出中间那一帧，所以补出来的是模型猜的画面，不是简单的平均。",
        note="这个包 411MB，是因为上游把 12 个模型全塞进去了（rife / rife-HD / rife-UHD / "
        "rife-anime / rife-v2 ~ v4.6）。常用的其实是 rife-v4.6 与 rife-anime，"
        "但我们不动手删上游的文件：删了之后哪天要用另一个模型就得整包重下。"
        "包里的 vcomp140.dll 是它需要的 VC 运行库，已经随包带着，不用另装。"
        "上游 2022-10 之后没再发版（与 Real-ESRGAN 同一年），社区至今仍在用。",
        proof="local-download",
        gpu="vulkan",
    ),
    Engine(
        key="vsr",
        label="VSR 去字幕（高质量档，AI 补全）",
        kind="subtitle",
        filename="VSR_v1.4.0_windows_x64_cpu_Setup.exe",
        url=(
            "https://github.com/YaoFANGUK/video-subtitle-remover/releases/download/1.4.0/"
            "VSR_v1.4.0_windows_x64_cpu_Setup.exe"
        ),
        size=766975513,
        sha256="458cc84b1d67d199a868e55079034d8be94f8947149efe1e3dedab1cb0231fad",
        license="Apache-2.0",
        homepage="https://github.com/YaoFANGUK/video-subtitle-remover",
        archive="installer",
        marker="",
        why="真正把字幕「补掉」而不是盖掉：它是 AI 补全，字幕那一带会按周围画面重新画出来，"
        "所以不会有抹平、模糊、遮住留下的痕迹。",
        note="这是个 731MB 的独立安装程序，我们不代装、也不代跑：它自带一整套 "
        "Python + Paddle/Torch 运行环境，装完是它自己的界面。导演台里「去字幕」那一版"
        "（四种 ffmpeg 手法）是零成本档、只盖像素；这一档是 AI 补全，字幕那一带按周围"
        "画面重新画，不留痕。真要无痕时才来下——用它自己处理好，成品再拖回导演台接着剪。",
        proof="upstream-digest",
        gpu="cpu",
    ),
    Engine(
        key="voxcpm",
        label="VoxCPM 音色档（要自己装环境）",
        kind="tts_model",
        # **不给下载**（`archive="external"`）：我们不提供包，所以没有文件名与摘要——
        # 单独下一份权重也没用，它要的是一整套 Python + PyTorch + CUDA 环境。
        filename="",
        url="https://github.com/OpenBMB/VoxCPM",
        # 最小那一版的两个权重文件合计（pytorch_model.bin 1304698606 + audiovae.pth 301494192，
        # 取自 HuggingFace 仓库的文件清单）；1.5 与 2 都比它大。
        size=1606192798,
        sha256="",
        license="Apache-2.0",
        homepage="https://github.com/OpenBMB/VoxCPM",
        archive="external",
        marker="",
        why="本机配音的最高一档：语气与音质明显比 Kokoro 那一档自然，3 秒参考音频就能"
        "克隆一个音色，中英都能念。",
        # 界面是纯文本（React 不渲染 markdown），所以这里一个星号、反引号都不能写
        note="要自己装环境（官方给的是 pip install voxcpm）：Python 3.10–3.12 + "
        "PyTorch 2.5 以上 + CUDA 12 以上。三档按显存挑：0.5B 约 5GB、1.5 约 6GB、"
        "2 约 8GB（分别是 16k / 44.1k / 48kHz）。权重在 HuggingFace 与 ModelScope，"
        "我们不代下也不代跑。装好之后用 vLLM-Omni 起一个 OpenAI 兼容的服务"
        "（vllm serve openbmb/VoxCPM2 --omni --port 8000），再到「模型服务」页按 "
        "OpenAI 兼容加一条、地址填 http://127.0.0.1:8000/v1，配音页就能选它。",
        proof="",
        gpu="cpu",
        min_vram_gb=6.0,
    ),
)


_INDEX = {e.key: e for e in ENGINES}


def engines() -> tuple[Engine, ...]:
    return ENGINES


def by_key(key: str) -> Engine | None:
    return _INDEX.get(str(key or "").strip())


def human_size(num: int) -> str:
    """体积说成人话。给用户看的数不要出现 249216829 这种。"""
    value = float(num or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def total_size(keys: list[str] | tuple[str, ...] | None = None) -> int:
    picks = [by_key(k) for k in keys] if keys else list(ENGINES)
    return sum(e.size for e in picks if e is not None)


# --------------------------------------------------------------------------
# 硬件体检：这台机器值不值得本机跑
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Hardware:
    """一台机器的体检结果。字段都是检测出来的，检测不出就是空/False（**不猜**）。"""

    gpu_names: tuple[str, ...] = ()
    nvidia: bool = False
    vulkan: bool = False
    vulkan_device: str = ""
    cores: int = 0
    ram_gb: float = 0.0
    #: 独显显存（GB）。0 = 读不到——**读不到就当没有**，不按型号猜（见 `unlocked`）
    vram_gb: float = 0.0

    @property
    def has_gpu(self) -> bool:
        return bool(self.gpu_names)

    @property
    def gpu_text(self) -> str:
        return " + ".join(self.gpu_names) if self.gpu_names else "没检测到独立显卡"

    @property
    def vram_text(self) -> str:
        return f"{self.vram_gb:g} GB" if self.vram_gb > 0 else ""


def vram_gb_from_bytes(num: object) -> float:
    """字节 → GB（两位小数）。读不到、或者数明显不对（0 / 负数）就回 0。

    注册表里那个 `HardwareInformation.qwMemorySize` 是 **QWORD**，所以 8GB 的卡能读到
    真实的 8546091008，而 WMI 的 `AdapterRAM` 是 32 位、超过 4GB 就溢出成 4095MB 那种假数——
    那条路不能用（会把 8GB 的卡判成 4GB，正好卡在门槛上）。
    """
    try:
        value = float(num or 0)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0:
        return 0.0
    return round(value / (1024 ** 3), 2)


def vram_gb_from_smi(text: str) -> float:
    """`nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits` 的输出 → GB。

    多卡时取**最大**那一块：门槛问的是「这台机器上有没有一块够用的卡」。
    单位按 MiB 算（smi 报的就是 MiB）；`nounits` 时输出只有数字，但也容忍带单位。
    """
    best = 0.0
    for line in str(text or "").splitlines():
        raw = line.split(",")[0].strip().split()[0] if line.strip() else ""
        try:
            mib = float(raw)
        except ValueError:
            continue
        if mib > best:
            best = mib
    if best <= 0:
        return 0.0
    return round(best / 1024, 2)


def unlocked(engine: Engine, hw: Hardware) -> bool:
    """这一档在这台机器上**该不该出现**（`min_vram_gb` 是解锁门槛）。

    为什么不够门槛的是「整行不显示」而不是「灰掉」：灰掉会让人以为「差一点就能用」，
    而这一档差的不是一点——它要用户自己装 Python + PyTorch + CUDA，显存不够的机器上
    连位置都不该占。**但「没显示」这件事本身要在页面上说一句**（见 `lock_reason`），
    否则就成了「别人的界面里有、我这台没有」，那种沉默比灰掉更难解释。
    """
    if engine.min_vram_gb <= 0:
        return True
    if not hw.nvidia or hw.vram_gb <= 0:
        return False
    return hw.vram_gb + 1e-9 >= engine.min_vram_gb


def lock_reason(engine: Engine, hw: Hardware) -> str:
    """为什么这一档没显示——一句能直接放在界面上的话。"""
    need = f"{engine.min_vram_gb:g}GB"
    if not hw.nvidia:
        return f"要 N 卡（它只走 CUDA），这台机器上没检测到；门槛是 ≥{need} 显存"
    if hw.vram_gb <= 0:
        return f"读不到这台机器的显存（门槛是 ≥{need}），所以先不显示"
    return f"这台机器显存 {hw.vram_gb:g}GB，够不上它的门槛 ≥{need}"


# VoxCPM 三个版本各自要多少显存（取自上游 README 的模型对照表，2026-09 核对）。
# 写在这里是为了让「这台机器够跑哪几档」是个**算出来的**结论，而不是让界面抄一份表。
VOXCPM_VERSIONS: tuple[tuple[str, float], ...] = (("0.5B", 5.0), ("1.5", 6.0), ("2", 8.0))


def fits_vram(hw: Hardware) -> list[str]:
    """这台机器够跑上面哪几档（不够一个都不回）。"""
    return [name for name, need in VOXCPM_VERSIONS if hw.vram_gb + 1e-9 >= need]


def verdict(engine: Engine, hw: Hardware) -> tuple[str, str]:
    """这台机器上「这个引擎能不能跑、值不值」——返回 `(档位, 一句实话)`。

    **不许说「支持本机跑」这种没有信息量的话**：跑不了就说跑不了，
    能跑但慢就说慢在哪儿，要让用户看完能自己决定。
    """
    if engine.archive == "installer":
        return (
            LEVEL_MANUAL,
            "它是个独立安装程序（自带一整套运行环境），我们不代装、也不代跑；"
            "真要无痕去字幕时再下它。",
        )

    if engine.archive == "external":
        # 能被问到这里，说明门槛已经过了（不够的整行被 `unlocked` 拦掉了）。
        # 这一档的关键从来不是「跑不跑得动」，而是「要你自己做三件事」：
        # 装环境、起服务、接回「模型服务」页——所以结论里直接把「够跑哪几档」算给它。
        which = "、".join(fits_vram(hw))
        head = f"这台机器显存 {hw.vram_gb:g}GB" if hw.vram_gb > 0 else "这台机器够它的门槛"
        fit = f"，够跑它的 {which} 那一档" if which else ""
        return (
            LEVEL_MANUAL,
            f"{head}{fit}——但它要你自己装 Python + PyTorch + CUDA，我们不代装、也不代跑；"
            "装好之后按下面的办法接到「模型服务」页，配音页就能选它。",
        )

    if engine.gpu == "vulkan":
        if not hw.vulkan:
            return (
                LEVEL_NO,
                "这台机器上没有可用的 Vulkan 运行时，而它是走 Vulkan 的（上游没给纯 CPU 档）。"
                "装显卡驱动（含 Vulkan 运行时）之后再来。",
            )
        if not hw.has_gpu:
            return (
                LEVEL_SLOW,
                "有 Vulkan 运行时但没检测到独立显卡，多半会落在集显上——能跑，"
                "但放大一张图可能要等十几秒。",
            )
        device = f"（{hw.vulkan_device}）" if hw.vulkan_device else ""
        return LEVEL_OK, f"检测到 Vulkan 可用{device}，本机放大是秒级的，比调 API 划算。"

    if engine.gpu == "cpu":
        if engine.kind == "subtitle":
            return LEVEL_MANUAL, "见上面的说明：这一档我们不代装。"
        threads = f"{hw.cores} 线程" if hw.cores else "未知线程数"
        if engine.kind == "python_dep":
            return LEVEL_OK, (
                "这是给中文合成换一个入口的组件：不装它，中文经命令行会被系统编码打坏。"
                "纯 CPU，解开就能用，不需要 pip 也不需要联网。"
            )
        return (
            LEVEL_OK,
            f"纯 CPU 就能跑（这台机器 {threads}），不用显卡；"
            "配音这件事本机跑省下来的就是每次调用那笔钱。",
        )

    return LEVEL_OK, "这台机器上可以跑。"


def row(engine: Engine, hw: Hardware, state: dict) -> dict:
    """给界面一行。**状态与建议分开**：装没装是一件事，值不值得装是另一件事。"""
    level, reason = verdict(engine, hw)
    return {
        "key": engine.key,
        "label": engine.label,
        "kind": engine.kind,
        "kindLabel": engine.kind_label,
        "why": engine.why,
        "note": engine.note,
        "size": engine.size,
        "sizeText": engine.size_text,
        "license": engine.license,
        "homepage": engine.homepage,
        "url": engine.url,
        "filename": engine.filename,
        "archive": engine.archive,
        "archiveLabel": engine.archive_label,
        "marker": engine.marker,
        "proof": engine.proof,
        # 解锁门槛（GB）：>0 的档只在够门槛的机器上下发，界面据此也能把门槛说给用户听
        "minVramGb": engine.min_vram_gb,
        "needs": list(engine.needs),
        "level": level,
        "levelLabel": LEVEL_LABELS.get(level, level),
        "reason": reason,
        **state,
    }


def missing_needs(engine: Engine, installed: set[str]) -> list[str]:
    """还差哪些前置引擎（装模型前要先有运行时）。"""
    return [k for k in engine.needs if k not in installed]


def sha256_file(path: Path, *, chunk: int = 1 << 20) -> str:
    """算一个文件的 sha256。校验是这条链上唯一能证明「下对了」的东西，所以单独拎出来。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def digest_matches(engine: Engine, hexdigest: str) -> bool:
    """大小写不敏感地比一下（上游给的是小写，但别的地方写大写也不该算错）。"""
    return str(hexdigest or "").strip().lower() == engine.sha256.strip().lower()


def marker_hit(engine: Engine, root: Path) -> str:
    """安装目录里有没有符合 `marker` 的文件；命中就返回那个文件的相对路径，否则空串。

    只按**文件名**匹配（`fnmatch`，大小写不敏感），刻意不看目录层级——见 `Engine.marker`
    的注释：判据盯死上游的目录结构，只会在上游改名时变成「装完了还说没装」。
    没有 marker 的（安装程序那一档）永远返回空串：它的目录不归我们管。
    """
    if not engine.marker or not root.exists():
        return ""
    pattern = engine.marker.lower()
    for path in sorted(root.rglob("*")):
        try:
            if path.is_file() and fnmatch(path.name.lower(), pattern):
                return path.relative_to(root).as_posix()
        except OSError:
            continue
    return ""


def assert_consistent() -> None:
    """清单的自检。**清单写错的表现是用户白下几百 MB**，所以这些必须在测试里钉住。"""
    seen_key: set[str] = set()
    seen_file: set[str] = set()
    for e in ENGINES:
        assert e.key and e.key not in seen_key, f"引擎 key 重复：{e.key}"
        seen_key.add(e.key)
        assert e.label and e.why and e.note, f"{e.key} 少了给人看的说明"
        assert e.kind in KIND_LABELS, f"{e.key} 的类别不认识：{e.kind}"
        assert e.size > 0, f"{e.key} 的体积没写"
        assert e.archive in ARCHIVE_LABELS, f"{e.key} 的包类型不认识：{e.archive}"
        assert e.gpu in ("any", "cpu", "vulkan"), f"{e.key} 的 gpu 档不认识：{e.gpu}"
        assert e.license, f"{e.key} 没写授权"
        assert e.min_vram_gb >= 0, f"{e.key} 的显存门槛不该是负数"

        if e.archive == "external":
            # 「不给下载」那一档：我们不提供包，所以「文件名 / 下载地址 / 挂载摘要」这三条
            # 都不适用。**该守的换成另一组**——地址仍在、主页仍在、而且必须写清门槛：
            # 它是解锁式的档，没有门槛就变成人人可见却人人装不动的广告。
            assert not e.filename, f"{e.key} 不给下载，就不该有包名"
            assert not e.sha256, f"{e.key} 不给下载，就不该有 sha256——写了会让人以为我们会校验"
            assert not e.proof, f"{e.key} 不给下载，就没有「这个数怎么来的」可写"
            assert e.marker == "", f"{e.key} 我们不看它的目录，不该有判据"
            assert e.min_vram_gb > 0, f"{e.key} 是解锁式的档，必须写出门槛"
            assert e.url.startswith("https://") and e.homepage.startswith("https://"), (
                f"{e.key} 要给出官方地址"
            )
            assert "自己装" in e.note or "自装" in e.note, (
                f"{e.key} 的说明里要写清「要自己装」——用户会以为下了就能跑"
            )
        else:
            assert e.filename and e.filename not in seen_file, f"文件名重复：{e.filename}"
            seen_file.add(e.filename)
            assert len(e.sha256) == 64 and all(c in "0123456789abcdef" for c in e.sha256), (
                f"{e.key} 的 sha256 不是 64 位十六进制（现在是 {e.sha256!r}）——"
                "这个数是我们校验用户下载的唯一依据，不许含糊"
            )
            assert e.proof in ("upstream-digest", "local-download"), (
                f"{e.key} 的 proof 要写清这个数是怎么来的"
            )
            assert e.url.startswith("https://") and e.filename in e.url, (
                f"{e.key} 的下载地址与文件名对不上：{e.url}"
            )
            if e.archive == "installer":
                assert e.marker == "", f"{e.key} 是安装程序，不该有 marker（我们不看它的目录）"
            else:
                assert e.marker, f"{e.key} 没写装好之后的标志文件"

        for need in e.needs:
            assert need in _INDEX, f"{e.key} 依赖了一个不存在的引擎：{need}"
            assert need != e.key, f"{e.key} 依赖自己"
        if e.install_into:
            assert e.install_into in _INDEX, (
                f"{e.key} 要装进一个不存在的引擎目录：{e.install_into}"
            )


# --------------------------------------------------------------------------
# 界面上的编排：一句总的话
# --------------------------------------------------------------------------


def headline(hw: Hardware, installed: int, total: int) -> str:
    """本机引擎页顶部那句话。用户来这一页最想知道的是「我该不该装」。"""
    if not hw.has_gpu:
        return (
            "这台机器没检测到独立显卡：配音那几档纯 CPU 就能跑、值得装；"
            "超分那两档走 Vulkan，装之前建议先想想这台机器上是不是真的比调 API 划算。"
        )
    if hw.vulkan:
        return (
            f"检测到 {hw.gpu_text} 且 Vulkan 可用：本机配音与超分都值得装，"
            "装完就是零调用成本（几档都很吃显存，跑的时候别同时开大游戏）。"
        )
    return (
        f"检测到 {hw.gpu_text}，但没检测到可用的 Vulkan 运行时："
        "配音那几档纯 CPU 能跑；超分那两档要先去装显卡驱动里的 Vulkan 运行时。"
    )
