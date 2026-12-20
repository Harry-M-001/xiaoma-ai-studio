"""SQLAlchemy ORM 模型。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProviderService(Base):
    """用户自行配置的模型服务（BYOK：Base URL + API Key）。"""

    __tablename__ = "provider_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # openai = OpenAI 兼容协议；ark = 火山引擎方舟（含异步视频任务）
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="openai")
    base_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    api_key_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # [{"name": "gpt-4o", "modality": "text|image|video", "label": "展示名"}]
    models_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ChatSession(Base):
    """对话会话。"""

    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="新对话")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ChatMessage(Base):
    """对话消息。"""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # user/assistant
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Task(Base):
    """生成任务（图片 / 视频）。"""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # image|video|text|workflow|upscale|interpolate
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    service_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    remote_job_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 画布节点执行时记录归属，便于画布查询节点状态（普通任务为空）
    canvas_project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    canvas_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 「重新生成」出来的任务记下原任务 id，便于在任务中心区分是重跑还是首次
    retry_of_task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 「一次运行」的标识：整图运行 / 单节点运行各生成一个，把这一跑派出的任务串起来，
    # 事后才能算出「这一次实际派了多少、成了几条」（见 canvas_runner.run_summary）
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Asset(Base):
    """资产（生成或上传的图片 / 视频），文件保存在本地数据目录。"""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # image|video|document
    # 相对存储根目录的路径，如 2026-09/xxxx.png
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    original_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    content_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="generated")
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 资产链身份：资产名（如「暮光闪闪」）与类型（角色/场景/道具）。
    # 有了稳定业务名，下游提示词提到即可自动挂参考图（见 canvas_runner._inject_asset_refs）。
    name: Mapped[str] = mapped_column(String(80), nullable=False, default="", index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class AssetCard(Base):
    """资产卡：跨项目复用的角色 / 场景 / 道具设定。

    资产库里的 `Asset` 是「一张图」；资产卡是「一个设定」——它把名字、类型、
    英文视觉描述、设定图与音色绑在一起，而且**不属于某一个项目**（`project_id`
    为空 = 全局卡）。换一集时新画布提到同一个名字，按名解析会回退到这里取设定图，
    不必重新生成一张；「锁版本」之后卡片指向的设定图不允许被换掉，下游拿到的
    永远是同一张脸。

    `version` 是卡片的版本号：内容每改一次 +1。锁版本锁的就是「这一版」，
    与配置域的乐观锁是同一个字段口径（见 `registry/schema_registry.py`）。
    """

    __tablename__ = "asset_cards"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_asset_cards_project_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 资产名（如「暮光闪闪」）：按名解析靠它，与 Asset.name 同一套叫法
    name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    # 角色 / 场景 / 道具（归一规则见 services/asset_sheet.normalize_category）
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    # 英文视觉描述：需要重出设定图时用它，保证跨集形象一致
    visual: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 归属项目；空 = 全局卡，任意项目都能复用
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 设定图（资产库里的图片）
    image_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 绑定的音色：一条音频资产 + 展示名
    voice_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    voice_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    # 锁版本：锁定后不允许换设定图（要换先解锁），下游始终拿到同一张
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


# ============================================================
# 配置域：以下表由「schema 注册制」统一管理，
# 新增一行 = 新增一个可配置项，核心框架零改动。
# 注册信息见 app/registry/schema_registry.py
# ============================================================


class ConfigItem(Base):
    """系统配置项（KV 行式）。设置页可直接读改，改完即生效。"""

    __tablename__ = "config_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    group_name: Mapped[str] = mapped_column(String(50), nullable=False, default="basic")
    label: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # string | int | float | bool | json
    value_type: Mapped[str] = mapped_column(String(20), nullable=False, default="string")
    value_json: Mapped[str] = mapped_column(Text, nullable=False, default='""')
    is_secret: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ParamOption(Base):
    """创作参数可选项（图片尺寸 / 视频时长 / 比例 / 清晰度 / 数量…）。

    新增一个参数档位 = 插一行，前后端自动生效，无需发版。
    """

    __tablename__ = "param_options"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    value: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # 附加信息：比例、宽高、说明等
    meta_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Modality(Base):
    """模型能力类型（文本 / 图片 / 视频 / …）。取代写死的枚举。"""

    __tablename__ = "modalities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(30), nullable=False, unique=True, index=True)
    label: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    icon: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class NavItem(Base):
    """导航项。加模块 / 隐藏模块 = 插一行或改 enabled，界面无需改代码。"""

    __tablename__ = "nav_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    label: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    icon: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    route: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    group_name: Mapped[str] = mapped_column(String(50), nullable=False, default="main")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 预留：标记为需要登录后才可见（社区/发布类）
    requires_auth: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Prompt(Base):
    """提示词模板。内容中的 {占位符} 由使用者替换；key 用于导入导出与分享。"""

    __tablename__ = "prompts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # 适用场景：text（对话）/ image（图片）/ video（视频）
    modality: Mapped[str] = mapped_column(String(30), nullable=False, default="image", index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 逗号分隔，如：人像,摄影,电影感
    tags: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class AgentPrompt(Base):
    """创作 Agent 提示词（自动链：每个阶段一个 Agent）。

    自动链的思路是「内容层全是 Markdown 文本，只让 LLM 写正文」，
    所以每个阶段只需要一份系统提示词 + 用户侧拼装模板：
    - system_prompt：角色设定与硬性规则（输出必须遵守）
    - user_template：用户消息模板，占位符 {content} = 上游全文，{params} = 节点参数
    - var_hint：告诉用户这个节点上「补充要求」框填什么（仅展示用）
    """

    __tablename__ = "agent_prompts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # idea / novel / script / storyboard …（同时是画布节点类型）
    key: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    label: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    stage: Mapped[str] = mapped_column(String(30), nullable=False, default="document")
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    user_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    var_hint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # ---- 长文本分块（单次调用输出上限 ≈ 2000 字，超长内容必须分块续写）----
    # plan_prompt：首次调用，产出「大纲/场次清单」，占位符见 user_template
    # chunk_prompt：逐块调用，占位符 {index} {total} {plan} {content} {params}
    # chunk_param：节点上控制块数的参数名（chapterCount / shotCount…）
    plan_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    chunk_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    chunk_param: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # 留空则用节点上选择的模型 / 系统默认文本模型
    model_key: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.8)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2000)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ConfigAuditLog(Base):
    """配置变更审计：所有注册表的新增/修改/删除都会留痕，支持回滚。"""

    __tablename__ = "config_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_name: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    row_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)  # create|update|delete|rollback
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(String(50), nullable=False, default="local")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class ProviderPreset(Base):
    """服务商预设（一键填充地址与常用模型）。新增预设 = 插一行，界面自动出现。"""

    __tablename__ = "provider_presets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 对应已注册的协议名（见 app/registry/adapters.py）
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="openai")
    base_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # [{"name": "...", "modality": "text|image|video", "label": "..."}]
    models_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    hint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 「粘贴一个 Key 自动接入」用来认归属：「|」分隔的若干正则，命中任意一条即算认出来。
    # 留空表示这个服务商不从 Key 形状上认（例如本地 Ollama 压根不需要 Key）。
    key_pattern: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class DirectorStyle(Base):
    """导演风格卡（风格库）。

    本质是「一套可复用的镜头语言 + 光影色调 + 提示词片段」，分三个注入点：

    - `agent_prompt`：给**创作 Agent**（分镜/剧本/小说）的风格要求，中文，**可以出现导演名**
      （它的作用是帮 LLM 理解技法）；
    - `image_prompt` / `video_prompt`：拼进**生图 / 生视频提示词**的英文片段，
      **一律只写技法特征，不出现导演名字**——规避肖像与版权风险，也避免平台审核误伤；
    - `negative_prompt`：约束词，同样只给模型侧用。

    拆成不同字段就是为了让这条合规边界在数据层就固定下来，改内容时不会越界。
    """

    __tablename__ = "director_styles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    agent_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    video_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Project(Base):
    """创作项目：一次完整作品的容器（画布 / 素材 / 任务的归属单位）。

    画布数据结构等画布模块重做后再挂接（预留接口）；
    目前提供名称 / 描述 / 状态的 CRUD，前端可创建并管理项目。
    """

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # draft | active | archived
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # 画布文档（JSON），画布模块重做后启用；v1 恒为空
    canvas_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 画布修订号：每次保存 +1。前端保存时带上自己看到的版本，落后了就拒绝覆盖——
    # 两个标签页同时开着时，晚到的那次保存不该悄悄盖掉别人刚改的内容。
    canvas_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ProjectShot(Base):
    """项目里的一个镜头（镜头工作台的身份与审核状态）。

    `shot_id` 是**稳定身份**：第一次在分镜表里见到「镜头 N」时分配，之后一直跟着它，
    任务参数里也带着它——这样按镜补跑、按镜审核不会因为任务重新生成而换号。
    老项目不迁移内容：第一次列工作台或第一次出片时按镜号补号。
    """

    __tablename__ = "project_shots"
    __table_args__ = (UniqueConstraint("project_id", "shot_no", name="uq_project_shots_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 分镜表里的镜号（字符串：可能是 "1"、"12"、"2A"）
    shot_no: Mapped[str] = mapped_column(String(16), nullable=False)
    # 稳定身份：uuid 短串，任务参数与审核记录都用它
    shot_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    heading: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dialogue: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 台词是「人改的」：重解析分镜表时不再覆盖它，直到用户点「复原」
    dialogue_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # pending | approved | rejected
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ComfyWorkflow(Base):
    """ComfyUI 工作流（workflow_api.json 上传后存档）。

    graph_json 是 ComfyUI API 格式的原始图；param_map_json 是解析出的
    可调参数表（浮框按此动态渲染表单），output_kind 预判产物类型。
    """

    __tablename__ = "comfy_workflows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    provider_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    graph_json: Mapped[str] = mapped_column(Text, nullable=False)
    param_map_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # image | video | mixed（按输出节点预判，仅展示用）
    output_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="image")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class WorkflowTemplate(Base):
    """可复用的画布片段（工作流模板）。

    **一个模板就是一小段画布**：节点 + 连线 + 输入说明。插进别的项目时重新分配节点 id、
    整体往右让开已有内容，再把 `{{输入名}}` 替换成用户填的值——复用一条成熟工作流，
    不用从零搭一遍。内置的三份（图文广告 / 漫剧分镜 / 逐镜成片）由代码提供，不占这张表。
    """

    __tablename__ = "workflow_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # {"nodes": [...], "edges": [...]}
    doc_json: Mapped[str] = mapped_column(Text, nullable=False)
    # [{"key": "prompt", "label": "你的想法", "hint": "..."}]
    inputs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # {"modalities": ["text","image"], "workflows": [1]}
    requirements_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


# ============================================================
# Agent 工作台（2.0）：项目 → 会话（任务）→ 步骤
# ============================================================


class AgentProject(Base):
    """Agent 项目：一组会话（任务）的归属。

    **这一层存在的唯一理由是把上下文分开**：同一个画布上「选角」和「剪片」是两件事，
    它们的会话不该互相看见对方的步骤；而同一件事的多次会话（任务）又该归在一起。

    `canvas_project_id` 是「这个项目在动哪张自由画布」——会话不单独绑定，统一继承项目的，
    少一个可填错的字段。它**不是**本机文件夹；文件夹形态（读/写/命令）是路线图 `#61/#62`。
    """

    __tablename__ = "agent_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    canvas_project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class AgentSession(Base):
    """一次 Agent 会话（= 一次任务），归属于一个项目。

    `agent_project_id` 为空的是历史数据（v2.0.0 之前建的会话）：界面上单独列在「未归档」，
    不强行塞进某个项目——把别人的会话挪进一个他没建过的项目，比留个「未归档」更糟。
    """

    __tablename__ = "agent_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="新会话")
    # 用户选的大脑（service_id:model_name）；空 = 交给后端挑一个可用的文本模型
    model_key: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # 画布绑定的**兜底值**：正常情况下从项目继承；会话上留一份是为了未归档会话也能用
    canvas_project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 审批方式：False = 手动（跑整图/跑节点前停下来等人点）；True = 自动（直接执行）。
    # 默认手动：花钱的操作不该因为「上次开过自动」而悄悄继续自动。
    auto_approve: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 思考模式：True = 先出思维链再回答（DeepSeek V4 默认就是开着）；False = 直接答。
    # 默认开：Agent 每轮都要决定「调哪个工具、参数对不对」，思考带来的质量差很明显；
    # 嫌慢/嫌贵可以在会话上关掉（关掉时对 DeepSeek 显式下发 disabled，不靠上游默认值）。
    thinking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class AgentStep(Base):
    """会话里的一步：用户说的、模型说的、或一次工具调用。

    **存的是可回放的最小集**：参数、结果摘要、耗时、状态。不存完整上下文——
    那会让这张表变成一份没人敢删的日志。工具结果里的大内容（比如整张画布）只存
    摘要，需要全文时按 id 现读。
    """

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # user | assistant | tool
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="assistant")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    tool_args: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tool_result: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # read | write | irreversible
    tier: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    # ok | error | pending | rejected | skipped
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ok")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 模型这一步用的 token（上游给了才记，没给就是 0）
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 这一步的思维链（思考模式下上游返回的 reasoning_content）。
    # **必须落库**：带 tools 的请求要求把历史 reasoning_content 原样回传，否则上游直接 400
    # （实测 DeepSeek：round 2 报 "`reasoning_content` ... must be passed back to the API"）。
    reasoning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


# ============================================================
# 整图运行检查点：进程重启后能接着跑、已完成节点不重复花钱
# ============================================================


class CanvasRun(Base):
    """一次整图运行。

    以前「这一跑还在不在」只存在进程内存里（`canvas_runner._ACTIVE_RUNS`），
    服务一重启就无从得知。落到库里之后，重启时才知道「有哪些跑没跑完」，
    进而按 `RunStep` 接着走，而不是让用户从头再点一次、把已经出过的图重新付一遍钱。
    """

    __tablename__ = "canvas_runs"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 受理时的预估调用次数；重启后仍要能告诉前端「这一跑本来估了多少」
    expected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # running | finished
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running", index=True)
    # 这一跑是不是「增量」：增量只派输入变过的节点。要落库是因为重启续跑时
    # 必须沿用当时的模式，否则「全量重跑」跑到一半重启会变成增量，少跑一半。
    incremental: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class RunStep(Base):
    """一次运行里的一个节点：**提交上游之前**落库的检查点。

    为什么必须有它：整图是边跑边派任务的，进程一死，内存里的「跑到第几个节点」就没了；
    再点一次运行会把所有节点重派一遍——已经出过图的也照付。这里记下每个节点这一跑的
    输入指纹（`input_hash`）与它派出的任务，重启后：

    - `succeeded`：直接复用，不再派任务（不重复付费）；
    - `submitted` 且任务还 pending：补入队（上游从没收到过，安全）；
    - `submitted` 但任务已在处理却拿不到远程 ID：标 `unknown`，**不自动重发**，
      因为那种情况下上游可能已经受理并计费，只能由人确认；
    - `unknown` / `failed`：下游按「上游没成」处理，不拿半成品继续花下游的钱。
    """

    __tablename__ = "run_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "node_id", "input_hash", name="uq_run_steps_run_node_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    project_id: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # 输入指纹：节点数据 + 上游产物 id。同一个 run 里同节点同输入 = 同一件事
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # submitted | succeeded | failed | unknown
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="submitted")
    # 这一跑给这个节点派了哪些任务（JSON 数组）：恢复时按它找回来，不重新派
    task_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

