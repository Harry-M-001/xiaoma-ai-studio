"""Pydantic API 模型。

注意：能力类型（modality）与协议类型（kind）**不用枚举写死**——
能力由 `modalities` 表驱动，协议由 `ADAPTERS` 注册表驱动，
参数档位（尺寸 / 时长 / 比例 / 清晰度）由 `param_options` 表驱动。
新增能力、协议或档位都不需要改动本文件。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, PlainSerializer

from app.clock import utc_iso

# 运行期字符串，具体取值范围来自配置表 / 注册表
Modality = str
ProviderKind = str

# 所有返回给前端的时间字段都用这个类型：库里存的是不带时区标记的 UTC，
# 出口统一标上 `+00:00`，由浏览器换算成本地时间（细节见 app.clock）。
UtcDateTime = Annotated[
    datetime, PlainSerializer(utc_iso, return_type=str, when_used="json")
]


# ---------- 模型服务 ----------

class ModelSpec(BaseModel):
    name: str = Field(..., description="模型名，如 gpt-4o / doubao-seedream-4-0-250828")
    modality: Modality
    label: str = ""
    # 兼容别名：仍可用于解析（老会话 / 老画布 / 重跑任务），但不出现在模型下拉里
    hidden: bool = False


class ProviderIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    kind: ProviderKind = "openai"
    base_url: str = Field(..., min_length=1)
    api_key: str | None = Field(None, description="新增/修改时填写；留空表示不改动已有 Key")
    enabled: bool = True
    sort_order: int = 0
    models: list[ModelSpec] = []


class ProviderOut(BaseModel):
    id: int
    name: str
    kind: ProviderKind
    base_url: str
    enabled: bool
    sort_order: int
    models: list[ModelSpec]
    has_api_key: bool
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ProviderTestIn(BaseModel):
    kind: ProviderKind = "openai"
    base_url: str
    api_key: str | None = None  # 为空时使用已保存的 Key
    service_id: int | None = None
    model: str | None = None


class QuickSetupIn(BaseModel):
    """粘贴一个 Key 就接入。"""

    api_key: str = Field(..., min_length=1, description="用户粘贴的 API Key")
    provider_key: str = Field("", description="指定服务商预设的 key；留空表示自动识别")
    force: bool = Field(False, description="连通测试没过也照样保存（给测试方式不适配的服务商留的出口）")


class ModelOption(BaseModel):
    key: str  # "service_id:model_name"，前端选择后原样回传
    service_id: int
    service_name: str
    name: str
    label: str
    modality: Modality
    # 这个模型能不能开「思考模式」（目前只对 DeepSeek 的 OpenAI 兼容端点成立）。
    # 界面据此决定开关能不能点，不让人对着一个不生效的开关点来点去。
    thinking: bool = False
    # 视频模型可选的时长区间（秒）。前端据此限制输入范围，不自己猜模型名；
    # 非视频模型为 None。
    min_duration: int | None = None
    max_duration: int | None = None


# ---------- 对话 ----------

class ChatMessageIn(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


class ChatRequest(BaseModel):
    model_key: str
    messages: list[ChatMessageIn]
    session_id: int | None = None
    temperature: float = 0.7


class ChatSessionOut(BaseModel):
    id: int
    title: str
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    model: str = ""
    created_at: UtcDateTime


# ---------- 生成任务 ----------

class ImageGenerateIn(BaseModel):
    model_key: str
    prompt: str = Field(..., min_length=1)
    size: str = "1024x1024"
    n: int = Field(1, ge=1, le=16)
    ref_asset_ids: list[int] = []


class ImageBatchGenerateIn(BaseModel):
    """批量生图：每行提示词 × 每个选中模型 = 一个任务。"""

    prompts: list[str] = Field(..., min_length=1)
    model_keys: list[str] = Field(..., min_length=1)
    size: str = "1024x1024"
    n: int = Field(1, ge=1, le=16)
    ref_asset_ids: list[int] = []


# ---------- 生成前软校验 ----------
#
# 预检的输入**故意不做硬校验**：字段全给默认值，不设 min_length / 范围。
# 理由：预检的职责是「照实告警」，而不是「挡住你」——挡人的活在正式生成接口那边。
# 如果这里也 422，用户点一次生成会先收到一个格式错误，而不是一句「首帧会被裁掉」。


class ImagePreflightIn(BaseModel):
    model_key: str = ""
    prompt: str = ""
    n: int = 1
    ref_asset_ids: list[int] = []


class ImageBatchPreflightIn(BaseModel):
    prompts: list[str] = []
    model_keys: list[str] = []
    n: int = 1


class VideoPreflightIn(BaseModel):
    model_key: str = ""
    prompt: str = ""
    first_frame_asset_id: int | None = None
    ratio: str = ""
    resolution: str = ""
    audio_ref_asset_id: int | None = None


class PreflightWarningOut(BaseModel):
    code: str
    level: str = "warn"
    message: str
    suggestion: str = ""


class PreflightOut(BaseModel):
    warnings: list[PreflightWarningOut] = []
    # 恒为 False。留着是为了让前端不必去猜「这类接口会不会挡我」——
    # 将来真要做硬校验，也应该新增 blocking=true 而另开接口，而不是改动这里的语义。
    blocking: bool = False


# ---- 导演台 ----


class DirectorProbeIn(BaseModel):
    asset_id: int


class DirectorExportClipIn(BaseModel):
    """导演台时间线上的一段。

    `asset_id` 是资产库里的视频；`start` / `end` 是这段在**源视频**里的入点与出点
    （不传 = 整段）。前端时间线本来存的就是 `clips: Asset[]`，接的时候把每段的
    id 与用户拖过的入出点填进来即可。
    """

    asset_id: int
    start: float | None = Field(default=None, ge=0)
    end: float | None = Field(default=None, gt=0)


class DirectorExportIn(BaseModel):
    """把导演台时间线导出成可被达芬奇 / PR / 剪映导入的时间线文件。

    `format` 取 `fcpxml`（优先，FCPXML 1.9）或 `otio`（OpenTimelineIO JSON）。
    `fps` 只影响时间线的时间基（帧率），不改变素材本身。
    """

    format: str = "fcpxml"
    clips: list[DirectorExportClipIn] = Field(default_factory=list)
    fps: int = Field(default=30, ge=1, le=120)
    name: str = Field(default="导演台时间线", max_length=120)


class DirectorSilenceDetectIn(BaseModel):
    """静音检测参数：阈值越低越「不认为是静音」，最短时长用来跳过换气声。"""

    asset_id: int
    threshold_db: float = Field(default=-30.0, ge=-80.0, le=-5.0)
    min_seconds: float = Field(default=0.5, ge=0.1, le=10.0)


class DirectorSilenceRangeIn(BaseModel):
    """要剪掉的一段（秒）。与检测结果同一套坐标，前端直接回传勾选的区间。"""

    start: float = Field(..., ge=0)
    end: float = Field(..., gt=0)


class DirectorSilenceApplyIn(BaseModel):
    """按勾选的静音区间剪一版新片。

    `padding` 是每段两端的保守留白：检测按能量阈值判静音，卡得太死会切掉
    字头的气声。0.05 秒是实测比较稳的默认值。
    """

    asset_id: int
    ranges: list[DirectorSilenceRangeIn] = Field(..., min_length=1)
    padding: float = Field(default=0.05, ge=0, le=1.0)


class DirectorExtractIn(BaseModel):
    asset_id: int
    start: float = Field(..., ge=0)
    end: float = Field(..., gt=0)


class DirectorThumbnailIn(BaseModel):
    asset_id: int
    t: float = Field(..., ge=0)


class DirectorMergeIn(BaseModel):
    asset_ids: list[int] = Field(..., min_length=2)
    # 转场：cut（默认，不加滤镜、走原来的流拷贝）/ dissolve / fade / flash / wipe / circle
    transition: str = "cut"
    # 转场时长（秒）。不传用默认；超范围由服务端夹到边界
    transition_seconds: float | None = None
    # 转场音效：内置合成音效的 key（whoosh / riser / impact / tick）
    sfx: str = ""
    # 或者直接用资产库里的一条音频当音效；给了它就以它为准（内置 key 忽略）
    sfx_asset_id: int | None = None
    # ---- 字幕（v1.1.25）----
    # 版式 key。**空 = 没选过**，用默认版式；非空 = 用户选的，谁都不许改
    subtitle_style: str = ""
    # 字号缩放，1.0 为版式自带大小；超范围由服务端夹到边界
    subtitle_scale: float | None = None
    # 逐段一句字幕，按下标与 asset_ids 对齐；空串 / 缺位 = 这一段不出字幕。
    # 时间轴由**成片**里各段的区间算（`transitions.clip_spans`）——
    # 配了转场之后成片会变短，用「各段时长累加」会让字幕一段比一段提前。
    subtitles: list[str] = Field(default_factory=list)


class SubtitlePreviewIn(BaseModel):
    """字幕版式预览：真渲染一帧，让用户看到最终效果。"""

    style: str = ""
    scale: float | None = None
    # 留空则用内置示例文本（带繁体与生僻字，用来暴露缺字与字体回退）
    text: str = ""
    width: int = 1280
    height: int = 720


class RemovalBoxIn(BaseModel):
    """要处理的那一块字幕区域。坐标是**源视频像素**（前端按显示尺寸缩放换算）。

    四项都可省：服务端会把框夹进画面、并把宽高拉齐到偶数——用户拖到边界差一两像素
    不该报错。
    """

    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0


class RemovalFrameIn(BaseModel):
    """取一帧来框选（加 `t` 就是「换一帧看看」）。"""

    asset_id: int
    t: float = Field(default=0.0, ge=0)


class RemovalPreviewIn(BaseModel):
    """把去字幕真渲一帧出来看。"""

    asset_id: int
    t: float = Field(default=0.0, ge=0)
    box: RemovalBoxIn = RemovalBoxIn()
    # 空 = 没选过 → 用推荐手法（抹平）
    method: str = ""


class RemovalCheckIn(BaseModel):
    """只问「这个框上四种手法各能不能用」。

    单开一个接口是因为**拖动之后可选项会变**（框挪到画面中间时「裁掉」就不能用了），
    而算这个只用到几何、不碰 ffmpeg，值得在每次松手后立刻问一次：
    否则界面会显示「能选」，等用户点了才报错——「界面说行、后端说不行」最难解释。
    """

    asset_id: int
    box: RemovalBoxIn = RemovalBoxIn()


class RemovalApplyIn(BaseModel):
    """按这个框与手法处理整段视频，产物落资产库。"""

    asset_id: int
    box: RemovalBoxIn = RemovalBoxIn()
    method: str = ""


class UpscaleIn(BaseModel):
    """放大一张图或一段视频。

    `route` 是路线 key：`local:realesrgan` / `local:waifu2x` / `comfyui`
    （可选项与各自能用的模型、倍数由 `GET /api/upscale/options` 给，界面不写死）。

    `gpu` 是 `-1`（交给引擎自己挑）或具体设备号。**这个字段存在的理由**：
    实测同一张图换块卡差好几倍（waifu2x 集显比独显慢 22 倍），
    而「自动挑哪一块」是上游的行为、不是我们的——所以要把选择权交出来。

    `tta` 是引擎的 `-x` 开关（更慢但略好），界面上没有暴露，留着给以后；
    `workflow_id` / `param_values` 只有 `route=comfyui` 时用。
    """

    asset_id: int
    route: str
    model: str = ""
    scale: int = Field(default=2, ge=1, le=4)
    gpu: int = -1
    tta: bool = False
    workflow_id: int = 0
    param_values: dict = {}


class InterpolateIn(BaseModel):
    """给一段视频补帧。

    `target` 是**目标帧率**（不是「补几倍」）：用户想的是「把 24 帧的片子变成 60 帧的」，
    而引擎要的是总帧数——那一步换算由 `services/interpolate.out_frames` 做，
    不把这个算术摆到界面上让用户自己乘。

    `model` / `gpu` 的含义与放大那边一致：可选项都由 `/api/interpolate/options` 给。
    """

    asset_id: int
    model: str = ""
    target: int = Field(default=60, ge=1, le=480)
    gpu: int = -1


class VideoGenerateIn(BaseModel):
    model_key: str
    prompt: str = Field(..., min_length=1)
    first_frame_asset_id: int | None = None
    # 对白音轨（数字人/口播）：一条音频资产的 id，随请求作为参考音频附发。
    # 只有支持参考音频的视频模型（如 Seedance 1.5 pro / 2.0 / 2.5）才认它。
    audio_ref_asset_id: int | None = None
    # 以下值的可选范围由 param_options 表决定，接口层不写死
    duration: int = 5
    ratio: str = "16:9"
    resolution: str = "720p"


class AssetBrief(BaseModel):
    id: int
    kind: str
    url: str
    width: int | None = None
    height: int | None = None


class TaskOut(BaseModel):
    id: int
    kind: str
    status: str
    service_id: int | None
    model: str
    prompt: str
    params: dict = {}
    error: str | None = None
    progress: int = 0
    assets: list[AssetBrief] = []
    created_at: UtcDateTime
    completed_at: UtcDateTime | None = None
    # 重跑出来的任务记着原任务 id，便于在任务中心区分首次与重跑
    retry_of_task_id: int | None = None


class TaskRetryIn(BaseModel):
    """重新生成时的参数覆盖。

    这几个字段**不传就完整沿用原任务的参数快照**（型号 / 提示词 / params_json
    一个都不丢）。只想调其中一两项时才传——这比让用户把参数重填一遍可靠得多，
    也是原参数快照真正的用处。
    """

    prompt: str | None = None
    n: int | None = None
    size: str | None = None
    duration: int | None = None
    ratio: str | None = None
    resolution: str | None = None


# ---------- 资产 ----------

class AssetOut(BaseModel):
    id: int
    kind: str
    url: str
    original_name: str
    content_type: str
    size: int
    source: str
    # 资产链身份：资产名（角色/场景/道具名）与类型；非资产链产物为空串
    name: str = ""
    category: str = ""
    prompt: str | None = None
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    task_id: int | None = None
    created_at: UtcDateTime


def asset_to_out(a: Any) -> AssetOut:
    """把 `Asset` 行转成对外的形状。

    放在这里（而不是某个路由里）是因为它现在有两个调用方：生成/资产库接口，以及配音接口。
    复制一份必然漂移——新增一个字段就会有一处漏掉，而漏掉的表现是「某个页面看不到时长」
    这种查起来最费劲的一类问题。
    """
    return AssetOut(
        id=a.id,
        kind=a.kind,
        url=f"/media/{a.filename}",
        original_name=a.original_name,
        content_type=a.content_type,
        size=a.size,
        source=a.source,
        name=a.name or "",
        category=a.category or "",
        prompt=a.prompt,
        width=a.width,
        height=a.height,
        # ffprobe 给的是浮点秒（6.1875）；对外统一成整数秒。
        # 这里兜一下历史数据：列是整数列，但 SQLite 不拦浮点，旧行里真有 6.1875。
        duration=int(round(float(a.duration))) if a.duration is not None else None,
        task_id=a.task_id,
        created_at=a.created_at,
    )


class AssetList(BaseModel):
    items: list[AssetOut]
    total: int


# ---------- 资产卡（跨项目设定） ----------

class AssetCardIn(BaseModel):
    """新建一张资产卡。

    `project_id` 留空 = 全局卡（任意项目都能按名取到设定图），填项目 id =
    只在这一张画布里生效。`visual` 是英文视觉描述，重出设定图时用。
    """

    name: str = Field(..., min_length=1, max_length=80)
    category: str = "角色"
    visual: str = ""
    project_id: int | None = None
    image_asset_id: int | None = None
    voice_asset_id: int | None = None
    voice_name: str = ""
    locked: bool = False


class AssetCardPatchIn(BaseModel):
    """改资产卡：只改传上来的字段（`null` 也算显式传，用来清空图片 / 音色）。

    `version` 传了就做乐观锁校验（与配置域同一口径）；`locked` 为 true 时
    不允许更换设定图，要换得先在本请求里一起传 `locked=false`。
    """

    name: str | None = Field(default=None, min_length=1, max_length=80)
    category: str | None = None
    visual: str | None = None
    project_id: int | None = None
    image_asset_id: int | None = None
    voice_asset_id: int | None = None
    voice_name: str | None = None
    locked: bool | None = None
    version: int | None = None


class AssetCardImportIn(BaseModel):
    """把一张画布里「出过设定图的角色 / 场景 / 道具」一次性升级成资产卡。

    `scope="global"`（默认）= 升级成全局卡，之后换一集也能按名取到；
    `scope="project"` = 只在这一张画布里生效。同名卡已存在就跳过，不覆盖。
    """

    project_id: int = Field(..., ge=1)
    scope: str = "global"


class AssetCardOut(BaseModel):
    """对外形状：引用资产的地方同时回 `url`，前端不用再查一次资产库。"""

    id: int
    name: str
    category: str
    visual: str
    projectId: int | None = None
    imageAssetId: int | None = None
    imageUrl: str = ""
    voiceAssetId: int | None = None
    voiceUrl: str = ""
    voiceName: str = ""
    locked: bool
    version: int
    createdAt: UtcDateTime
    updatedAt: UtcDateTime


class AssetCardImportOut(BaseModel):
    created: list[AssetCardOut] = []
    skipped: int = 0
    total: int = 0



# ---------- 系统 ----------

class LoginIn(BaseModel):
    password: str


class LoginOut(BaseModel):
    token: str


class AppInfo(BaseModel):
    name: str
    version: str
    auth_required: bool
