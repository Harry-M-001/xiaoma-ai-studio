"""模型供应商适配器基类与统一数据结构。

设计目标：用户只需要填写 Base URL + API Key，
文本 / 图片走 OpenAI 兼容协议，视频走火山方舟风格的异步任务接口。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import AsyncIterator

import httpx

from app.config import settings


class AdapterError(Exception):
    """对上游接口错误的统一包装，消息可直接展示给用户。

    `message` 是给**用户**看的，为了让他能自己排查，会把上游返回的错误正文带上。
    但这份正文不能进日志：上游收到 400 时经常把整个请求体回显回来，而请求体里
    就是用户的提示词（真实踩过的坑，见 `docs/` 与 MEMORY 的记录）。

    所以另给一个 `log_detail`：只有枚举化的安全信息（HTTP 状态、上游错误类型、
    响应体大小）。日志侧优先用它，并且不再打印完整堆栈。
    没给 `log_detail` 的异常仍会打完整堆栈，属于「这段代码还没改造到」。
    """

    def __init__(self, message: str, *, log_detail: str = "") -> None:
        super().__init__(message)
        self.log_detail = log_detail


def summarize_upstream_error(resp: httpx.Response) -> tuple[str, str]:
    """把一次失败的上游响应拆成 (给用户看的详细消息, 只用于日志的安全摘要)。

    安全摘要里没有任何上游正文，只有状态码、枚举类型与响应体字节数——这三样足够
    做聚类（是鉴权挂了还是参数不对、是空响应还是一大段报错），又不带用户内容。
    """
    status = resp.status_code
    hint = ""
    if status == 400:
        hint = "（上游拒绝了这次请求：多半是模型名写错，或该模型不认这组参数）"
    elif status == 401:
        hint = "（API Key 校验失败：确认 Key 复制完整、且与这个服务商的地址配套）"
    elif status == 403:
        hint = "（没有权限：这个 Key 可能没开通该模型，或账号被限制）"
    elif status == 404:
        hint = "（地址或模型不存在：检查 Base URL 是否填到 /v1 这一级，模型名是否写对）"
    elif status == 413:
        hint = "（请求体过大：提示词或参考图超出了上游限制）"
    elif status == 429:
        hint = "（触发限流或额度不足：稍后重试，或到服务商控制台看余额与配额）"
    elif status in (500, 502, 503, 504):
        hint = "（上游服务异常：通常是服务商侧的问题，稍后重试；持续失败可先换一个模型）"
    elif status >= 500:
        hint = "（上游服务异常：稍后重试）"

    err_type = ""
    err_code = ""
    text = ""
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = None

    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            err_type = str(err.get("type") or "")[:64]
            err_code = str(err.get("code") or "")[:64]
            text = str(err.get("message") or err)[:300]
        elif err is not None:
            text = str(err)[:300]
        else:
            text = str(data)[:300]
    else:
        try:
            text = resp.text[:300]
        except Exception:  # noqa: BLE001
            text = ""

    try:
        body_bytes = len(resp.content)
    except Exception:  # noqa: BLE001
        body_bytes = 0

    if text:
        message = f"HTTP {status} {hint}：{text}"
    else:
        # 上游返回空体时别留一个孤零零的冒号（`HTTP 502 ：`），看着像 bug
        message = f"HTTP {status} {hint}".strip()
        message = f"{message}（响应体为空）"
    log_detail = (
        f"HTTP {status} type={err_type or '-'} code={err_code or '-'} body={body_bytes}B"
    )
    return message, log_detail


@dataclass
class VideoStatus:
    status: str  # processing | succeeded | failed
    video_url: str | None = None
    progress: int = 0
    error: str | None = None


@dataclass
class AudioRef:
    """一条**参考音频**（对白/口播）：配音的字节 + 它的容器类型。

    为什么要带着 `content_type` 而不是只给 bytes：上游要的是一段能被识别的
    音频（`wav` / `mp3`），而我们发的是 data URI，MIME 就写在字符串里。
    自己去嗅探容器类型是在猜，而库里那条 `Asset` 本来就把 `content_type`
    记得清清楚楚——能用已知的，就别猜。
    """

    data: bytes
    content_type: str = "audio/mpeg"


@dataclass
class SpeechResult:
    """一段语音合成的产物。

    `content_type` 由上游响应头带回来（OpenAI 兼容服务通常回 `audio/mpeg`，
    也有回 `audio/wav` 的）；扩展名跟着它走，否则存成 `.bin` 之后连
    `<audio>` 都没法可靠地拖动进度——MIME 链断在浏览器那一侧，后端什么都不报。
    """

    audio: bytes
    content_type: str = "audio/mpeg"


def normalize_base_url(url: str) -> str:
    """去掉末尾斜杠与用户误填的完整端点后缀，只保留 API 根路径。"""
    base = (url or "").strip().rstrip("/")
    for suffix in (
        "/chat/completions",
        "/images/generations",
        "/contents/generations/tasks",
        "/audio/speech",
    ):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base.rstrip("/")


def request_timeout() -> float:
    """请求超时取自配置表（可在系统设置中调整），未加载时回落环境变量。"""
    from app.services.config_center_service import runtime_value

    try:
        return float(runtime_value("limits.request_timeout", settings.REQUEST_TIMEOUT))
    except (TypeError, ValueError):
        return float(settings.REQUEST_TIMEOUT)


class BaseAdapter(ABC):
    """所有供应商适配器的统一接口。"""

    kind: str = "base"

    # 这个适配器是否真的实现了 `chat_once`（非流式 + 工具调用）。
    # 只有实现了的才好在需要 usage 的地方用非流式；否则（方舟 / 百炼 / KIE）
    # 必须退回 `chat_stream`——为了统计 token 把生成弄坏是不划算的。
    supports_chat_once: bool = False

    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = normalize_base_url(base_url)
        self.api_key = api_key or ""
        self._client: httpx.AsyncClient | None = None

    async def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(request_timeout(), connect=20.0),
                follow_redirects=True,
            )
        return self._client

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def supports_thinking(self, model: str) -> bool:
        """这个适配器 + 模型认不认「思考模式」的入参与回传要求。默认：不认。

        Agent 靠它决定两件事：要不要下发 thinking 开关，以及重建历史时要不要
        在每个 assistant 消息里带 `reasoning_content`（DeepSeek 在思考模式下
        **要求带**，带空串也行；不带直接 400）。
        """
        return False

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ---- 连接测试 ----

    @abstractmethod
    async def test_connection(self, model: str | None = None) -> None:
        """验证 Base URL / Key 是否可用；失败抛 AdapterError。"""

    # ---- 文本 ----

    @abstractmethod
    def chat_stream(
        self,
        model: str,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """流式对话，逐段 yield 文本增量。必须是 async generator。

        max_tokens 为 None 表示交给上游默认值（长文分块生成时会显式限制单次长度）。
        """

    async def chat_once(
        self,
        model: str,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        thinking: bool | None = None,
    ) -> dict:
        """非流式对话，**支持工具调用**。返回归一化后的结果：

            {"content": str, "tool_calls": [{"id","name","arguments"}], "reasoning": str, "usage": dict}

        `thinking`：True / False = 显式开关思考模式；None = 不表达（交给上游默认）。
        支持它的适配器还会把思维链放进 `reasoning`（DeepSeek 的 `reasoning_content`）；
        不支持的适配器忽略这个参数——**判不出来就别装作能**。

        Agent 的运行循环只能走这条路——流式状态下拼装 tool_calls 各家的增量格式并不统一，
        而 Agent 每一步本来就等得起一次完整响应。默认实现直接拒绝：不是所有服务都支持工具调用，
        **判不出来就别装作能**（与「模型不支持工具时降级成建议卡片」同一条口径）。
        """
        raise unsupported("工具调用")

    # ---- 图片 ----

    @abstractmethod
    async def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        n: int = 1,
        size: str = "1024x1024",
        ref_images: list[bytes] | None = None,
    ) -> list[bytes]:
        """文生图 / 参考图生图，返回各图片的二进制内容。"""

    # ---- 视频 ----

    @abstractmethod
    async def submit_video(
        self,
        *,
        model: str,
        prompt: str,
        first_frame: bytes | None = None,
        duration: int = 5,
        ratio: str = "16:9",
        resolution: str = "720p",
        last_frame: bytes | None = None,
        ref_images: list[bytes] | None = None,
        ref_videos: list[bytes] | None = None,
        ref_audio: AudioRef | None = None,
    ) -> str:
        """提交异步视频任务，返回上游任务 ID。

        - first_frame / last_frame：首尾帧模式
        - ref_images / ref_videos：全能参考模式（多模态参考）
        - ref_audio：**对白/口播**——把一条配音当作参考音随请求附发，
          出来的片子自带声音、口型看着是这句话（数字人那条路）。

        `ref_audio` 给了却实现不了时**必须报错，不许静默丢掉**：
        视频是真金白银的一笔，悄悄出一段没人说话的片子，用户只会以为功能坏了。
        不支持的实现应给出可读错误（raise AdapterError）。
        """

    @abstractmethod
    async def poll_video(self, remote_id: str) -> VideoStatus:
        """查询视频任务状态。"""

    # ---- 语音合成 ----

    @abstractmethod
    async def synthesize_speech(
        self,
        *,
        model: str,
        text: str,
        voice: str = "",
        speed: float = 1.0,
        ref_audio: bytes | None = None,
        ref_audio_name: str = "",
        ref_text: str = "",
    ) -> SpeechResult:
        """把一段文本合成成语音。

        `voice` 是**服务商自己的**音色标识（如 alloy / zh-CN-XiaoxiaoNeural），
        留空表示用该服务的默认音色。各家音色名不通用、也会陆续新增，所以这里
        不做白名单校验，原样透传给上游——校验写死了，用户只能等我们发版。
        不支持的实现应给出可读错误（raise AdapterError）。

        `ref_audio` / `ref_text` 是**音色克隆**的输入（参考音频与它的逐字稿），
        目前只有本机 ZipVoice 用得上；云端实现收到它们时应明确说不支持，
        而不是悄悄忽略——那会让用户以为克隆成功了。
        """


def url_host(url: str) -> str:
    """只取 URL 的 host。日志里要从「打到哪个主机」判断问题，又不该带上 query。"""
    try:
        from urllib.parse import urlsplit

        return urlsplit(url or "").hostname or ""
    except Exception:  # noqa: BLE001
        return ""


def network_error_detail(exc: Exception, url: str = "") -> str:
    """网络类异常的安全日志摘要。

    httpx 的异常字符串里带完整 URL——中转站常把 key 放在 query 上，用户也可能填了
    内网网关地址。日志只要「哪种错 + 打到哪个主机」，所以这里把 host 单独取出来。
    """
    return f"{type(exc).__name__} host={url_host(url) or '-'}"


def network_error_message(exc: Exception) -> str:
    """给「连不上」配一句能照做的下一步。

    只说「网络请求失败」等于没说：用户能做的判断只有「地址写错了 / 服务没启动 / 网络不通」，
    而这三件事的排查动作完全不同。这里按异常类型给一句对应的动作，异常类型名保留在尾部
    （方便他拿这个词去搜），URL 之类的细节留给日志。
    """
    name = type(exc).__name__
    # 先判 ConnectTimeout：它同时是 TimeoutException 与连接类错误，
    # 顺序写反会把「超时」说成「连不上」，两句建议的排查方向恰好相反
    if isinstance(exc, httpx.ConnectTimeout):
        hint = "连接超时：地址可能不可达（本机服务确认已启动，云服务确认网络或代理可用）"
    elif isinstance(exc, httpx.TimeoutException):
        hint = "请求超时：服务没在超时时间内响应，稍后重试"
    elif isinstance(exc, httpx.ConnectError):
        hint = "连不上这个地址：确认地址没写错、服务已启动（本机服务看端口有没有在听）"
    elif isinstance(exc, httpx.ProxyError):
        hint = "代理出错：检查系统代理设置，或把该地址排除在代理之外"
    elif isinstance(exc, httpx.HTTPError):
        hint = "网络层出错，稍后重试"
    else:
        return f"请求失败（{name}）"
    return f"{hint}（{name}）"


#: 网络类错误的特征词。轮询上游结果时遇到这些应当**继续等**，而不是把任务判死：
#: 视频一旦被上游受理就会出片并计费，我们这边一次抖动就标失败，等于把用户已经
#: 付过钱的产物扔掉（2.2.6 实测踩过：KIE 出片成功、本地却显示失败）。
_TRANSIENT_NETWORK_MARKERS = (
    "连接超时",
    "请求超时",
    "连不上这个地址",
    "网络层出错",
    "代理出错",
    "ConnectTimeout",
    "ConnectError",
    "ReadTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "RemoteProtocolError",
    "RemoteDisconnected",
)


def is_transient_network_error(exc: BaseException | str) -> bool:
    """这个错误是不是「只是这一下没连上」——可以等一会儿再问一次。"""
    text = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    return any(marker in text for marker in _TRANSIENT_NETWORK_MARKERS)


def unsupported(modality: str) -> AdapterError:
    return AdapterError(
        f"该类型的模型服务不支持{modality}能力，请检查模型服务类型与模型配置",
        log_detail=f"unsupported modality={modality}",
    )
