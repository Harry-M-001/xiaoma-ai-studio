export type Modality = "text" | "image" | "video";
export type ProviderKind = "openai" | "ark" | "dashscope" | "comfyui";

export interface AppInfo {
  name: string;
  version: string;
  auth_required: boolean;
}

export interface ModelSpec {
  name: string;
  modality: Modality;
  label: string;
  /** 兼容别名：解析仍认，但不出现在模型下拉里（老会话 / 老画布用得上） */
  hidden?: boolean;
}

export interface Provider {
  id: number;
  name: string;
  kind: ProviderKind;
  base_url: string;
  enabled: boolean;
  sort_order: number;
  models: ModelSpec[];
  has_api_key: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderInput {
  name: string;
  kind: ProviderKind;
  base_url: string;
  api_key?: string | null;
  enabled: boolean;
  sort_order?: number;
  models: ModelSpec[];
}

export interface ModelOption {
  key: string;
  service_id: number;
  service_name: string;
  name: string;
  label: string;
  modality: Modality;
  /** 这个模型能不能开「思考模式」（后端给判据，前端不自己猜模型名） */
  thinking?: boolean;
  /** 视频模型可选的时长区间（秒）；非视频模型为空 */
  min_duration?: number | null;
  max_duration?: number | null;
}

export interface ChatSession {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id?: number;
  role: "user" | "assistant" | "system";
  content: string;
  model?: string;
  created_at?: string;
}

export interface AssetBrief {
  id: number;
  kind: string;
  url: string;
  width?: number | null;
  height?: number | null;
}

/**
 * 任务状态。
 *
 * 后端实际写入的是 `completed`（见 backend 的 runner / models），
 * `succeeded` 只是早期约定的历史别名（provider 层查上游任务时用它），
 * 这里两者都收，展示层统一按「已完成」处理——不然查不到就会回落成「排队中」。
 */
export type TaskStatus =
  | "pending"
  | "processing"
  | "completed"
  | "succeeded"
  | "failed"
  | "cancelled";

/** 重新生成时的参数覆盖；留空即完整沿用原任务的参数快照 */
export interface TaskRetryIn {
  prompt?: string;
  n?: number;
  size?: string;
  duration?: number;
  ratio?: string;
  resolution?: string;
}

export interface Task {
  id: number;
  kind: string;
  status: TaskStatus;
  service_id: number | null;
  model: string;
  prompt: string;
  params: Record<string, unknown>;
  error: string | null;
  progress: number;
  assets: AssetBrief[];
  created_at: string;
  completed_at: string | null;
  /** 若是「重新生成」出来的，这里是原任务 id */
  retry_of_task_id?: number | null;
}

/* ---------------- 生成前软校验 ---------------- */

/** 一条软告警。`code` 是稳定标识，文案可以改而前端不受影响。 */
export interface PreflightWarning {
  code: string;
  /** warn = 大概率不是你想要的；info = 只是提醒一下 */
  level: "warn" | "info";
  message: string;
  suggestion: string;
}

export interface PreflightResult {
  warnings: PreflightWarning[];
  /** 恒为 false：预检只告警不阻断。留着是为了前端不必去猜这类接口会不会挡人 */
  blocking: boolean;
}

export interface Asset {
  id: number;
  kind: string;
  url: string;
  original_name: string;
  content_type: string;
  size: number;
  source: string;
  /** 资产链身份：资产名（角色/场景/道具名）与类型；非资产链产物为空串 */
  name?: string;
  category?: string;
  prompt: string | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  task_id: number | null;
  created_at: string;
}

// ---------- Agent 工作台（2.0）----------

export interface AgentToolMeta {
  name: string;
  label: string;
  tier: "read" | "write" | "irreversible";
  tierLabel: string;
  description: string;
}

export interface AgentSessionInfo {
  id: number;
  title: string;
  modelKey: string;
  projectId: number | null;
  /** 归属的 Agent 项目；旧会话为空（界面列在「未归档」） */
  agentProjectId: number | null;
  /** 审批方式：false = 手动（跑整图/跑节点前停下等人点）；true = 自动（直接执行） */
  autoApprove: boolean;
  /**
   * 思考模式：true = 先出思维链再回答（DeepSeek V4 默认如此）；false = 直接答。
   * 关掉时后端会显式下发 thinking=disabled，不依赖上游默认值。
   */
  thinking: boolean;
  /** 实际生效的自由画布 id（项目绑定优先） */
  canvasId?: number | null;
  /** `/goal` 正在服务端持续监测；刷新或换标签页后靠它恢复「监测中」与停止按钮 */
  goalRunning?: boolean;
  createdAt: string;
  updatedAt: string;
}

/** Agent 项目：一组会话（任务）的容器，用来把上下文分开 */
export interface AgentProjectInfo {
  id: number;
  name: string;
  description: string;
  canvasProjectId: number | null;
  sessions: number;
  createdAt: string;
  updatedAt: string;
}

/**
 * 一步 = 用户说的 / 模型说的 / 或一次工具调用。
 *
 * `toolArgs` / `toolResult` 是后端解析过的对象（解析失败时是原始字符串）——
 * 界面上要能展开看，所以不在这里再定型成任何业务结构。
 */
export interface AgentStepInfo {
  id: number;
  seq: number;
  role: "user" | "assistant" | "tool";
  content: string;
  toolName: string;
  toolArgs: unknown;
  toolResult: unknown;
  tier: string;
  tierLabel: string;
  status: "ok" | "error" | "pending" | "rejected" | "skipped";
  durationMs: number;
  tokens: number;
  /** 思考模式下的思维链（上游的 reasoning_content）；没开或上游没给就是空串 */
  reasoning: string;
  createdAt: string;
}

export interface AgentRunResult {
  status: "done" | "need_confirm" | "max_rounds";
  reply?: string;
  step?: number;
  tool?: string;
  tierLabel?: string;
  preview?: Record<string, unknown>;
  model?: string;
  rounds?: number;
}

export interface AgentPayload {
  session: AgentSessionInfo;
  agentProject: AgentProjectInfo | null;
  steps: AgentStepInfo[];
  pending: AgentStepInfo | null;
  run?: AgentRunResult;
}

export interface AgentWorkspaceMeta {
  models: ModelOption[];
  tools: AgentToolMeta[];
  /** 内置技能：只有名字与描述常驻，正文由 load_skill 按需取 */
  skills: { key: string; name: string; description: string }[];
  tiers: Record<string, string>;
  projects: AgentProjectInfo[];
  sessions: AgentSessionInfo[];
  ready: boolean;
  problem: string;
}

/**
 * Agent 的本机能力档位（默认关闭）。
 *
 * 三个档 + 一个「关」：关着的时候后端连工具都不下发，所以这里的 `mode` 也决定了
 * `AgentWorkspaceMeta.tools` 里有没有那四个本机工具。
 */
export interface AgentLocalMode {
  key: string;
  label: string;
  hint: string;
}

export interface AgentLocalStatus {
  mode: string;
  modeLabel: string;
  modes: AgentLocalMode[];
  /** 工作区绝对路径；没设或设坏了是空串，原因在 `workspaceError` */
  workspace: string;
  workspaceError: string;
  /** 「命令不是沙箱」这句话，界面必须原样显示 */
  commandWarn: string;
}

/**
 * dsh sidecar 发起的「跑整图」确认。
 *
 * 它不是在聊天里回的 `need_confirm`，而是 MCP 工具调用挂起后由界面轮询到的；
 * `remaining` 是后端算好的剩余等待秒数，到 0 就按「没执行」返回给 dsh。
 */
// ---------- 导演台：转场与转场音效 ----------

/**
 * 转场预设。`xfade` 是发给 ffmpeg 的滤镜名，与 `key` **不一定同名**
 * （「过黑」的 key 是 `fade`、滤镜名是 `fadeblack`），所以两个都留着。
 */
export interface TransitionPreset {
  key: string;
  label: string;
  xfade: string;
  hint: string;
}

/** 转场音效预设。key 为空表示不加音效（`hint` 里说明） */
export interface TransitionSfxPreset {
  key: string;
  label: string;
  hint: string;
}

export interface TransitionOptions {
  presets: TransitionPreset[];
  sfx: TransitionSfxPreset[];
  seconds: { min: number; max: number; default: number };
}

/**
 * 合并前的算账结果。**成片会比硬切短**（转场是把相邻两段交叠，不是插一段新的），
 * 所以这两个数必须摆出来，而不是等用户拿到片子发现短了再去猜。
 */
export interface MergePreview {
  transition: string;
  sfx: string;
  transitionSeconds: number;
  /** 逐段时长；读不出来的那一段是 null */
  clipSeconds: (number | null)[];
  hardCutSeconds: number;
  totalSeconds: number;
  shortfallSeconds: number;
  /** 非空 = 这样接不行，里面是一句可直接展示的理由 */
  problem: string;
}

export interface MergeArgs {
  assetIds: number[];
  transition?: string;
  transitionSeconds?: number;
  /** 内置配方（与 `sfxAssetId` 二选一） */
  sfx?: string;
  /** 用资产库里自己的一条音频当音效（优先于 `sfx`） */
  sfxAssetId?: number | null;
  /**
   * 字幕版式 key。**空 = 没选过**（用默认版式）；非空 = 用户选的，谁都不许改。
   * 与产物回滚、候选定稿同一个口径。
   */
  subtitleStyle?: string;
  subtitleScale?: number;
  /** 逐段一句字幕，按下标与片段对齐；空串 = 这一段不出字幕 */
  subtitles?: string[];
}

// ---------- 字幕（版式与字体） ----------

/**
 * 字幕版式。**这是用户直接选的**，画风只提供默认值——一旦用户选过，
 * 换画风不许动它（与产物回滚、候选定稿同一个口径）。
 */
export interface SubtitleStyle {
  key: string;
  label: string;
  hint: string;
  /** 用哪款字体（字体清单里的 key） */
  font: string;
  /** 那款字体的显示名，界面直接用，不自己查表 */
  fontLabel: string;
  /** 这款版式要的字体在本机能不能用 */
  fontReady: boolean;
  size: number;
  align: number;
  outline_w: number;
  shadow: number;
}

/** 一款字体。`status`：ok（能用）/ missing（没下过）/ corrupt（下了但校验和不符） */
export interface SubtitleFont {
  key: string;
  label: string;
  family: string;
  files: string[];
  style: string;
  hint: string;
  coverage: string;
  bundled: boolean;
  bytes: number;
  downloadBytes: number;
  status: "ok" | "missing" | "corrupt";
  present: boolean;
}

export interface SubtitleOptions {
  styles: SubtitleStyle[];
  fonts: SubtitleFont[];
  defaultStyle: string;
  /** 画风 key → 推荐版式 key。只在用户没选过时用来给默认值 */
  recommended: Record<string, string>;
  scale: { min: number; max: number; default: number };
  /** 这台机器上的 ffmpeg 有没有 libass */
  filterAvailable: boolean;
  usableFonts: string[];
  /** 空串 = 能烧；非空是一句可直接展示的理由 */
  problem: string;
  previewText: string;
}

export interface SubtitlePreviewResult {
  style: string;
  font: string;
  /** 真渲染出来的那帧，JPEG 的 data URI */
  image: string;
}

// ---------- 配音（语音合成） ----------

/** 音色快捷选项。只是快捷选项、不是白名单：界面允许直接手填别家的音色 id */
export interface SpeechVoicePreset {
  id: string;
  label: string;
}

export interface SpeechVoices {
  presets: SpeechVoicePreset[];
  maxChars: number;
  speedRange: [number, number];
  speedDefault: number;
  /** 把配音挂到一次视频生成上时那句提示（唯一副本在后端，两个入口共用） */
  videoRefHint: string;
  /** 这一段是「本机跑」的模型吗（音色清单换成模型自带的那些） */
  local: boolean;
  /** 音色克隆模式（本机 ZipVoice）：声音来自参考音频，没有可选音色 */
  clone?: boolean;
  /** 本机模型的音色提示（自带多少个、怎么填）；云端模型是空串 */
  voiceHint: string;
  voiceCount?: number;
}

export interface SpeechResult {
  asset: Asset;
  chars: number;
  seconds: number | null;
  modelKey: string;
  model: string;
  voice: string;
  speed: number;
}

/* ---------------- 本机引擎（批次 9） ----------------
 *
 * 形状与 `/api/engines` 一一对应：清单（体积 / sha256 / 授权 / 下载地址）、
 * 这台机器的体检、以及每一项此刻装没装上、下到哪儿了。
 * 前端**不抄任何一份表**：档位建议、能不能装、为什么，都是后端算好给的。
 */

export interface EngineHardware {
  gpuNames: string[];
  gpuText: string;
  hasGpu: boolean;
  nvidia: boolean;
  vulkan: boolean;
  vulkanDevice: string;
  cores: number;
  ramGb: number;
  /** 独显显存（GB）。0 = 读不到（不猜，见后端 `unlocked`）——它也是解锁门槛的依据 */
  vramGb: number;
  /** 显存说成人话（读不到就是空串） */
  vramText: string;
}

export interface EngineJob {
  key: string;
  label: string;
  phase: string;
  done: number;
  total: number;
  error: string;
  note: string;
}

export interface EngineItem {
  key: string;
  label: string;
  kind: string;
  kindLabel: string;
  why: string;
  note: string;
  size: number;
  sizeText: string;
  license: string;
  homepage: string;
  url: string;
  filename: string;
  archive: string;
  archiveLabel: string;
  marker: string;
  /** 清单里的数是怎么来的：upstream-digest / local-download（「不给下载」那一档是空串） */
  proof: string;
  /** 解锁门槛（GB）：>0 的档只在够门槛的机器上下发 */
  minVramGb: number;
  needs: string[];
  missingNeeds: string[];
  needsLabel: string;
  level: string;
  levelLabel: string;
  reason: string;
  installed: boolean;
  installedMarker: string;
  archiveBytes: number;
  archiveComplete: boolean;
  archivePath: string;
  /** 安装包随程序一起附带（便携包 / 桌面版内置）：点一下就是装，不用联网 */
  bundled: boolean;
  downloading: boolean;
  job: EngineJob | null;
}

export interface EngineLocalService {
  key: string;
  label: string;
  running: boolean;
  detail: string;
  route: string;
}

/** 本机配音这条线：引擎装好没有 / 接成模型服务没有 / 有哪些音色 */
export interface EngineVoice {
  id: string;
  label: string;
  sid: number;
}

export interface EngineLocalTts {
  ready: boolean;
  problem: string;
  missingEngines: string[];
  connected: boolean;
  disabled: boolean;
  serviceId: number | null;
  serviceName: string;
  modelKey: string;
  voices: EngineVoice[];
  voiceCount: number;
  /** 音色有没有名字：没有时界面上只能按号选（示例文案要跟着变） */
  named: boolean;
  /** 中文合成组件（Python 接口）：缺了中文会被命令行编码打坏 */
  chinese?: {
    ready: boolean;
    problem: string;
  };
  /** 音色克隆（ZipVoice）：装没装好、接没接上，与自带音色分开说 */
  clone?: {
    ready: boolean;
    problem: string;
    connected: boolean;
    disabled: boolean;
    serviceId: number | null;
    serviceName: string;
    modelKey: string;
    hint: string;
  };
}

/**
 * 门槛没过、这一版**没显示**的一档（`#45`）。
 *
 * 为什么要回给界面：不够门槛的档是整行不下发的，于是用户会看到「别人的界面里有一档、
 * 我这台没有」。页面末尾拿这条说一句「还有一档：要 ≥6GB 的 N 卡，这台机器显存 4GB」——
 * 隐藏这件事本身也得有交代。
 */
export interface EngineLockedTier {
  key: string;
  label: string;
  why: string;
  minVramGb: number;
  /** 为什么没显示（带上门槛与这台机器的实数） */
  reason: string;
}

export interface EnginePageData {
  hardware: EngineHardware;
  headline: string;
  engines: EngineItem[];
  /** 被硬件门槛拦下的那几档（够门槛时是空数组） */
  lockedTiers: EngineLockedTier[];
  job: EngineJob | null;
  phaseLabels: Record<string, string>;
  installedCount: number;
  installedServices: EngineLocalService[];
  localTts: EngineLocalTts;
  totalSizeText: string;
}

/* ---------------- 配置域（后端注册表驱动，前端不写死清单） ---------------- */

/** 公开配置：键 → 值。如 app.name / defaults.temperature / limits.upload_max_mb */
export type ConfigMap = Record<string, unknown>;

export interface ModalityMeta {
  key: string;
  label: string;
  icon: string;
  sort_order: number;
}

export interface ParamOptionItem {
  id: number;
  value: string;
  label: string;
  meta: Record<string, unknown>;
  sort_order: number;
}

export interface NavMeta {
  key: string;
  label: string;
  icon: string;
  route: string;
  group: string;
  requires_auth: boolean;
}

/** 创作项目（画布重做后挂接画布数据，当前 canvas_ready 恒 false） */
export interface Project {
  id: number;
  name: string;
  description: string;
  status: string;
  canvas_ready: boolean;
  created_at: string;
  updated_at: string;
}

// ---- 画布（契约对齐星云创 TapCanvas） ----

export interface CanvasHandle {
  id: string;
  type: "text" | "image" | "video" | "any";
}

export interface CanvasNodeSchema {
  kind: string;
  category: string;
  label: string;
  description: string;
  features: string[];
  handles: { targets?: CanvasHandle[]; sources?: CanvasHandle[] };
  /** 文档节点可自定义「输入框」标题与占位文案（如「你的想法」/「补充要求」） */
  promptLabel?: string;
  promptPlaceholder?: string;
  /** 已收成配方的旧节点：不再出现在新建入口，只为存量画布兼容 */
  hidden?: boolean;
  /** 只是不在「添加节点」里出现，Agent / 自动链仍可使用（如资产表、创意策划） */
  menuHidden?: boolean;
  /** 内部原语由哪个对外节点承载（如 imageGroup → storyboardImage） */
  presetOf?: string;
}

export interface CanvasNodeData {
  prompt?: string;
  model_key?: string;
  size?: string;
  n?: number;
  duration?: number;
  ratio?: string;
  mode?: string;
  workflowId?: number;
  paramValues?: Record<string, unknown>;
  refImages?: { id: number; url: string }[];
  /** 自动链文档节点：块数（章数 / 场数 / 镜头数） */
  chapterCount?: number;
  sceneCount?: number;
  shotCount?: number;
  /** 资产设定图：生成范围（"" 全部 / character 角色 / scene 场景 / prop 道具） */
  assetScope?: string;
  /** 分镜图：本次最多生成几个镜头（0 = 全部） */
  shotLimit?: number;
  /** 静图样片：画幅（source = 跟随图片，其余为固定比例，会裁切填满） */
  sampleRatio?: string;
  /** 静图样片：成片长边像素（1280 / 1920；跟随图片时不会超过原图，避免糊） */
  sampleRes?: number;
  /** 静图样片：分镜表没写时长时，每镜按几秒算 */
  sampleShotSeconds?: number;
  /** 静图样片：分镜表没写运镜时怎么办（空 = 轻微推近 / static = 固定不动） */
  sampleDefaultMove?: string;
  /** 静图样片：把分镜表的「台词」读成旁白合进片子（会额外用掉一次语音合成） */
  sampleNarration?: boolean;
  /** 静图样片旁白的音色；留空 = 用语音服务的默认音色 */
  sampleVoice?: string;
  /**
   * 视频节点的「对白音轨」：一条**音频资产**的 id（配音产物）。
   * 挂上它这次出片会自带声音（数字人 / 口播那条路）；不挂就是无声片子。
   */
  audioRefAssetId?: number | null;
  /**
   * 最近一次出的样片。存在节点上（不是临时状态）——
   * 刷新页面后那条片子还在，不用为了再看一眼重新渲染一次。
   */
  sampleAssetId?: number;
  sampleAssetUrl?: string;
  /** 逐镜出视频：off（整段一个）/ each（每镜一段）/ chain（每镜一段并首尾相连） */
  shotVideo?: string;
  /**
   * 逐镜对白（数字人）：每一镜的「台词」先合成成配音，再作为参考音附给这一镜的视频。
   * 只在逐镜出片时有意义（「整段一个视频」没有「这一镜的台词」这个概念）。
   */
  shotDialogue?: boolean;
  /** 逐镜对白的默认音色；留空 = 用语音服务的默认音色 */
  shotVoice?: string;
  /** 逐镜对白的角色音色表：每行一条 `角色=音色`（认不出格式的行会报错，不静默忽略） */
  shotVoices?: string;
  /** 同场景串联：每镜额外带上同场景上一镜的分镜图当参考 */
  sceneRefs?: boolean;
  /**
   * 回滚到的那一版（产物版本栈）。空 = 跟最新那一版。
   *
   * 只有用户显式点「设为当前」才会写这个字段；生成新产物**不会**动它。
   * 所以「回滚到第 2 版、又生成了第 4 版」之后，节点交付的仍然是第 2 版——
   * 节点上会把这件事标出来（不然就成了静默行为）。
   */
  versionKey?: string | null;
  /**
   * 每一组候选里定稿的那一张（`{组键: 资产 id}`）。组键由后端给（镜号 / 资产名 / 整节点）；
   * 空对象 = 还没定过稿，下游按老行为取（一组全给）。
   *
   * 与 `versionKey` 一样：只有用户点了「定稿」才写，生成新产物不会动它。
   */
  picks?: Record<string, number> | null;
  /** 导演风格卡标识（空 = 不注入风格） */
  styleKey?: string;
  /**
   * 文档节点的「手改正文」：在画布上直接编辑过的内容。
   * 有它就优先给下游用（后端 `_node_inputs` 的覆盖链：手改 > 生成结果 > 节点输入），
   * 所以改几个字不必重跑整条链。清空即恢复用生成结果。
   */
  docText?: string;
  /** 是否自动挂载提示词里提到的资产设定图（false = 关闭，默认开） */
  mentionRefs?: boolean;
  [k: string]: unknown;
}

/* ---------------- 一句话搭画布（草稿） ---------------- */

/**
 * 一句话搭画布：一份**未落库**的草稿。
 *
 * `status` 是机器可读的结果（不是给人看的文案），前端据此决定给什么下一步：
 * ok 有草稿可落 / need_input 需求太短 / need_credentials 没有可用的文本模型 /
 * unparsable 模型没给合法 JSON / upstream_error 上游调用失败。
 *
 * 这份类型与 Agent 的 `draft_canvas` 工具共用同一个后端 planner，
 * 前端只是多了一个「就在画布上说一句话」的快捷入口，**不许另写一套拓扑逻辑**。
 */
export interface CanvasAgentNode {
  id: string;
  kind: string;
  data: CanvasNodeData;
  /** 后端按拓扑算好的落位（不问模型要坐标，所以它一定是整齐的） */
  position: { x: number; y: number };
}

export interface CanvasAgentDraft {
  status: "ok" | "need_input" | "need_credentials" | "unparsable" | "upstream_error";
  summary: string;
  nodes: CanvasAgentNode[];
  edges: { from: string; to: string }[];
  /** 后端在修复模型输出时做的改动（丢掉的节点/连线、被改回默认的参数） */
  notes: string[];
  /** 下手之前就该知道的事（缺模型、批量节点的花费、视频慢且贵） */
  warnings: string[];
  /** 这份草稿需要哪些能力 */
  requires: string[];
  /** requires 里本机没有的 */
  missing: string[];
  nextAction: string;
}

/* ---------------- 社区分享 ---------------- */

export interface ShareLicense {
  key: string;
  label: string;
}

export interface ShareExportResult {
  snapshot: Record<string, unknown>;
  /** 压缩后的分享码，可以直接贴进聊天窗口 */
  code: string;
  /** 太长就别用分享码了（聊天窗口贴不下、还容易被截断），改用 .json 文件 */
  codeTooLong: boolean;
  codeLength: number;
}

export interface ShareImportResult {
  ok: boolean;
  errors: string[];
  warnings: string[];
  title: string;
  description: string;
  license: string;
  /** 授权范围的人话解释（后端给的，前端不自己维护一份） */
  licenseText: string;
  author: string;
  createdAt: string;
  appVersion: string;
  requires: { nodeKinds?: string[]; modalities?: string[] };
  missingNodeKinds: string[];
  missingModalities: string[];
  doc: CanvasDoc;
}

/** 日志与诊断报告 */
export interface LogFileInfo {
  name: string;
  size: number;
  modifiedAt: string;
}

export interface LogsStatus {
  dir: string;
  files: LogFileInfo[];
  totalBytes: number;
  maxBytesPerFile: number;
  backupCount: number;
}

export interface LogExport {
  text: string;
  generatedAt: string;
  errorLines: number;
  files: LogFileInfo[];
  bytes: number;
}

export interface TaskLogs {
  taskId: number;
  count: number;
  lines: string[];
}

/** 导演风格卡（画布节点的风格下拉用；具体内容存在后端配置表里） */
export interface StyleOption {
  key: string;
  name: string;
}

/** 快速接入的一个候选服务商 */
export interface QuickSetupCandidate {
  key: string;
  name: string;
  kind: string;
  baseUrl: string;
  hint: string;
  models: ModelSpec[];
}

/** 快速接入时对某个候选做过的一次连通试探 */
export interface QuickSetupAttempt {
  key: string;
  name: string;
  baseUrl: string;
  ok: boolean;
  message: string;
}

export interface QuickSetupResult {
  ok: boolean;
  /** true = 从 Key 形状认出了归属；false = 没认出来，candidates 是全量候选 */
  recognized: boolean;
  /** true = 连通测试没过但用户坚持保存 */
  forced: boolean;
  service: Provider | null;
  tried: QuickSetupAttempt[];
  candidates: QuickSetupCandidate[];
}

export interface OllamaStatus {
  running: boolean;
  baseUrl: string;
  models: string[];
  /** 探测失败的原因（没装 / 没启动都算正常，这里只是给个说法） */
  error: string;
  connected: boolean;
}

/** 首屏引导状态 */
export interface SetupStatus {
  services: number;
  enabledServices: number;
  modelCounts: Record<string, number>;
  ready: boolean;
  missing: string[];
  servicesDetail: { id: number; name: string; enabled: boolean; models: number }[];
  ollama: OllamaStatus;
}

export interface CanvasNode {
  id: string;
  type: string;
  position: { x: number; y: number };
  data: CanvasNodeData;
}

export interface CanvasEdge {
  id: string;
  source: string;
  sourceHandle: string | null;
  target: string;
  targetHandle: string | null;
}

export interface CanvasDoc {
  schemaVersion: number;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  viewport: { x?: number; y?: number; zoom?: number };
  /** 服务端修订号：保存时带回去，落后了就拒绝覆盖（409） */
  revision?: number;
}

/** 整图执行前的预估（「运行整图」二次确认弹窗用） */
export interface CanvasPreviewNode {
  id: string;
  type: string;
  label: string;
  /** 这一跑会派几个任务；null = 此刻算不出来（要等上游先跑） */
  count: number | null;
  kinds: Record<string, number>;
  /** 已经有产物（整图会把它们重做一遍） */
  hasOutput: boolean;
  outputCount: number;
  /** 条数待定：这些上游节点这次才会产出 */
  waiting: string[];
  /** 已经能判定必挂的原因 */
  error: string;
  /** 增量模式：输入没变，这一跑直接复用、不会重新调用 */
  skipped?: boolean;
}

export interface CanvasPreviewNote {
  level: "blocker" | "warning" | "info";
  text: string;
}

export interface CanvasPreview {
  nodes: CanvasPreviewNode[];
  totals: {
    tasks: number;
    /** 调用次数（= 任务数；语义不同，文案要说「次」） */
    calls: number;
    steps: number;
    byKind: Record<string, number>;
    pendingNodes: number;
    rerunNodes: number;
    blockedNodes: number;
    /** 增量模式下输入没变、直接复用的节点数 */
    skippedNodes?: number;
    /** 逐镜对白会额外做几次语音合成（不计在 calls 里，但那是真花钱的调用） */
    dialogueCalls?: number;
  };
  /** 预算闸：整图运行是否超过「调用上限」（超了要在弹窗里再确认一次） */
  gate: CanvasRunGate;
  reused: { assetId: number; name: string; count: number }[];
  notes: CanvasPreviewNote[];
  /** 这一跑会不会真调外部模型（全本机 ComfyUI 时为 false） */
  billable: boolean;
}

/**
 * 预算闸状态。
 *
 * `exceeds` 与 `uncertain` 必须分开看：前者是**已经确定**超了（要求再确认一次），
 * 后者只是「还有节点的次数要等上游跑完」。把后者也当成超限，会让一个还没跑过的
 * 项目永远点不动「运行整图」。
 */
export interface CanvasRunGate {
  limit: number;
  calls: number;
  pendingNodes: number;
  exceeds: boolean;
  uncertain: boolean;
  /** 超限时要回传给接口的确认值（就是调用次数） */
  ack: number;
}

/** 跑完之后的对账：这一跑实际调用几次、成了几条、失败几条、出了多少产物 */
export interface CanvasRunSummary {
  runId: string;
  calls: number;
  byKind: Record<string, number>;
  completed: number;
  failed: number;
  running: number;
  /** 只有「已有任务都结束」且「整图本身走完了」才为 true：整图是边跑边派任务的 */
  finished: boolean;
  /** 这一跑还在进行中（含「第一个节点跑完了、后面的还没派」这段空档） */
  active: boolean;
  /** 服务端受理时算出的预估调用次数；刷新页面后靠它把预估带回来 */
  expected: number;
  products: { images: number; videos: number; documents: number; videoSeconds: number };
  nodes: { id: string; label: string; calls: number; failed: number }[];
  startedAt: string | null;
  endedAt: string | null;
  elapsedSec: number | null;
}

/** 分镜静态体检查出的一个问题（形状与生成前的 preflight 告警一致，可复用同一个组件画） */
export interface CanvasLintFinding {
  code: string;
  level: "warn" | "info";
  message: string;
  suggestion: string;
  /** 涉及的镜号（「镜头3」这种），供定位 */
  shots: string[];
}

export interface CanvasLintNode {
  id: string;
  type: string;
  label: string;
  summary: {
    shots: number;
    sizes: Record<string, number>;
    moves: Record<string, number>;
    scenes: number;
    totalSeconds: number;
  };
  findings: CanvasLintFinding[];
}

/** 分镜静态体检结果（零成本：不建任务、不写库、不调模型） */
export interface CanvasLint {
  /** 恒为 false：体检只给建议，不拦你往下走 */
  blocking: boolean;
  /** 拍平后的告警，可直接喂 PreflightNotice */
  warnings: PreflightWarning[];
  nodes: CanvasLintNode[];
  /** 没内容的分镜节点（如实说明，而不是当成「没问题」） */
  skipped: { id: string; label: string; reason: string }[];
  shotTotal: number;
}

/**
 * 运镜词表里的一条。
 *
 * `hint` 是这一条运镜**是干什么用的**（「固定：对话戏与情绪停顿的底子」）——用户看到
 * 「不在词表里」时最缺的就是这个：知道有哪些词，还得知道什么时候用哪个。
 */
export interface CameraMove {
  key: string;
  label: string;
  en: string;
  group: string;
  groupLabel: string;
  hint: string;
  /** 静图样片用哪一种缓动近似表现它 */
  animatic: string;
  /** 样片做不出这一条的效果时，这里写清近似成了什么（可能为空串） */
  note: string;
}

/**
 * 运镜词表（`GET /api/meta/camera-moves`）。
 *
 * `notMoves` 是**看着像运镜其实不是**的写法（「主观镜头」「过肩」之类）：那些是机位 /
 * 镜头类型，该写在画面描述里。体检会把它们单独点名，这里列出来是为了让用户对得上。
 */
export interface CameraMoveTable {
  groups: { key: string; label: string }[];
  moves: CameraMove[];
  notMoves: string[];
}

/**
 * 去字幕（v1.1.27）：要处理的那一块区域 + 四种手法的取舍。
 *
 * 坐标是**源视频像素**（不是显示尺寸）：界面按显示尺寸换算去画框，
 * 后端也按源视频像素去裁。混用这两种坐标的表现是「看着框住了、结果处理的是别处」。
 */
export interface RemovalBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * 一种手法在当前这个框上能不能用。
 *
 * `available` 为 false 时 `reason` 一定非空——**不能用的要说明为什么**，
 * 静默从列表里消失会让用户以为是程序坏了。
 */
export interface RemovalMethod {
  key: string;
  label: string;
  /** 一句话说这个手法做什么（「把紧邻的一条画面拉过来盖住」） */
  short: string;
  /** 这一手法的取舍：什么时候看着自然、什么时候会留痕 */
  hint: string;
  available: boolean;
  reason: string;
}

/**
 * 「高质量档」：要真无痕时该走的那一档（本机 VSR）。
 *
 * 它**不是**我们的一条去字幕手法——上面四种是拿画面盖掉像素，这一档是 AI 补全。
 * 它是个自带一整套运行环境的独立安装程序，装完是它自己的界面，**我们只给下载地址、
 * 不代装也不代跑**，所以这里回的全是「手上这个安装包」的事实（下没下、在哪儿），
 * 没有任何「装好了」的结论——那个我们判不出来。
 */
export interface RemovalLocalTier {
  key: string;
  label: string;
  size: number;
  sizeText: string;
  license: string;
  homepage: string;
  url: string;
  filename: string;
  why: string;
  note: string;
  /** 安装包会落在哪（还没下也回，界面照实说） */
  installerPath: string;
  /** 安装包下完整了 */
  downloaded: boolean;
  /** 下了一半的字节数与数值（下完整了就是 0 / 空） */
  partialBytes: number;
  partialText: string;
  downloading: boolean;
}

export interface RemovalFrame {
  /** 真帧（JPEG data URI），框就画在这上面 */
  image: string;
  /** 源视频尺寸（框的坐标系） */
  width: number;
  height: number;
  /** 这一帧的时间点（可能被夹过）与片长 */
  seconds: number;
  duration: number;
  /** 推荐框：底部一条 */
  box: RemovalBox;
  methods: RemovalMethod[];
  defaultMethod: string;
  /** 高质量档此刻的状态（清单里没有这一项时是 undefined，界面就不显示那块） */
  localTier?: RemovalLocalTier;
}

export interface RemovalPreview {
  /** 处理后的同一帧 */
  image: string;
  /** 后端实际用的框（会把越界的夹回来、宽高取偶数） */
  box: RemovalBox;
  method: string;
  label: string;
  /** 这一手法的代价，跟着预览一起回来 */
  note: string;
  methods: RemovalMethod[];
}

/* ---------------- 超分 / 放大（v1.1.31） ----------------
 *
 * 「能不能放大、有哪几条路、每条路有什么模型与倍数、用哪块显卡、上限是多少」全由后端
 * 一次性算好（`GET /api/upscale/options`）——本机引擎装没装、卡能不能用只有后端知道。
 * 前端只做两件事：显示，以及把宽高乘出目标尺寸（**不为这个再发请求**）。
 */

/** 待放大的素材。尺寸 / 帧数 / 时长都以这里的为准，前端不自己 probe */
export interface UpscaleSource {
  id: number;
  name: string;
  width: number;
  height: number;
  /** 视频才有，图片为 0 */
  frames: number;
  fps: number;
  /** 秒（整数）；图片为 0 */
  duration: number;
  size: number;
}

export interface UpscaleModel {
  key: string;
  label: string;
  /** 一句话说这一款适合什么（「真实照片、AI 生成图都行，最通用的一档」） */
  note: string;
  scales: number[];
  /** 这一款支不支持视频 */
  video: boolean;
}

/**
 * 一条放大路线。
 *
 * `available=false` 的**照样要显示**：不能用就得把 `reason` 摆出来，
 * 能跳的再按 `actionRoute` 给个入口。静默藏掉会让人以为这个软件不会放大
 * ——与去字幕的 `RemovalMethod` 同一个口径。
 */
export interface UpscaleRoute {
  key: string;
  label: string;
  engine: string;
  engineLabel: string;
  /** 短标签：这条是「本机跑」还是别的 */
  kindLabel: string;
  available: boolean;
  /** available=false 时必有：一句用户能照做的话 */
  reason: string;
  action: string;
  /** "engines" = 可跳本机引擎页；空串 = 没有可跳的 */
  actionRoute: string;
  /** 这条路线支不支持视频 */
  videoOk: boolean;
  models: UpscaleModel[];
  defaultModel: string;
  defaultScale: number;
  note: string;
  /**
   * 走 ComfyUI 那条路线才有：这台机器上已经传上来的**出图**工作流。
   *
   * 我们不替用户造放大工作流（那需要他自己装 ESRGAN 模型），只把已有的列出来跑。
   * 列表为空时 `available` 一定是 false，并给出「去传一份」的入口。
   */
  workflows: UpscaleWorkflow[];
}

/** ComfyUI 里已上传的工作流（放大那条路线用它） */
export interface UpscaleWorkflow {
  id: number;
  name: string;
  outputKind: string;
  nodeCount: number;
}

export interface UpscaleDevice {
  id: number;
  name: string;
  usable: boolean;
  recommended: boolean;
  note: string;
}

export interface UpscaleOptions {
  kind: "image" | "video";
  source: UpscaleSource;
  routes: UpscaleRoute[];
  devices: UpscaleDevice[];
  /** 提不提供「自动」这一项；有就默认选中它 */
  deviceAuto: boolean;
  deviceNote: string;
  limits: {
    maxFrames: number;
    maxOutputPixels: number;
    maxScale: number;
  };
  /** 按「默认路线 + 默认模型 + 默认倍数」算出来的尺寸 */
  preview: { width: number; height: number };
  /** 0..n 条要在弹窗里逐条显示的提醒。**纯文本**，前端不渲染 markdown */
  notes: string[];
}

/** 放大请求体（§2 图片与 §3 视频共用）。`gpu`：-1 = 自动，>=0 = 具体设备号 */
export interface UpscaleRequest {
  asset_id: number;
  route: string;
  model: string;
  scale: number;
  gpu: number;
  /** 测试时增强：只对图片有意义（视频忽略） */
  tta: boolean;
  /** 只有 route=comfyui 时用 */
  workflow_id?: number;
  param_values?: Record<string, unknown>;
}

/* ---------------- 补帧（v1.1.32） ----------------
 *
 * 与放大是**同一条口径**：能不能补、能补到多少、用哪块卡全由后端一次算好
 * （`GET /api/interpolate/options`），前端只显示、外加两个算术（倍数与预计帧数）。
 *
 * 有一处比放大更硬：**目标帧率跟着模型走**。只有 v4 系能补到任意帧数，
 * 选到只做 2 倍的模型时，`targets` 里就只有一个值（`note2xOnly` 说明原因）——
 * 所以下拉的选项**必须**来自所选模型的 `targets`，不能自己列一列「常见帧率」。
 */

/** 待补帧的素材。帧率 / 帧数 / 时长都以这里的为准，前端不自己 probe */
export interface InterpolateSource {
  id: number;
  name: string;
  width: number;
  height: number;
  /** 原帧率 */
  fps: number;
  /** 秒（浮点；与放大的整数秒不同，这里的倍数是拿它算的） */
  duration: number;
  /** 原帧数 */
  frames: number;
  size: number;
}

export interface InterpolateModel {
  key: string;
  label: string;
  /** 一句话说这一款适合什么 */
  note: string;
  /** true = 能补到任意帧数；false = 只做 2 倍 */
  custom: boolean;
  /** custom=false 时必有：说明「这一版只做 2 倍」（用户会想知道为什么只有 48） */
  note2xOnly: string;
  /** **该模型能选的目标帧率**，只有这些 */
  targets: number[];
}

export interface InterpolateDevice {
  id: number;
  name: string;
  usable: boolean;
  recommended: boolean;
  note: string;
}

/**
 * 补帧弹窗要的一切。
 *
 * `available=false` 时 `reason` 一定非空。与放大那边不同，这里**只有一条路**
 * （本机 RIFE），所以没有路线可选：不能补就把原因与下一步动作直接摆出来，
 * 能跳的按 `actionRoute` 给个入口——而不是给一个点不动的「开始补帧」。
 */
export interface InterpolateOptions {
  kind: "video";
  source: InterpolateSource;
  available: boolean;
  /** available=false 时必有：一句用户能照做的话 */
  reason: string;
  /** 可选：一句下一步动作 */
  action: string;
  /** "engines" = 能跳本机引擎页；空串 = 没有可跳的 */
  actionRoute: string;
  engineLabel: string;
  models: InterpolateModel[];
  defaultModel: string;
  defaultTarget: number;
  devices: InterpolateDevice[];
  deviceAuto: boolean;
  deviceNote: string;
  limits: {
    /** 一次最多能吐多少帧 */
    maxOutFrames: number;
    /** 一次最多补几倍 */
    maxFactor: number;
  };
  /** 纯文本，逐条小字显示，不渲染 markdown */
  notes: string[];
}

/** 补帧请求体（§2）。`gpu`：-1 = 自动，>=0 = 具体设备号 */
export interface InterpolateRequest {
  asset_id: number;
  model: string;
  /** **目标帧率**（不是「补几倍」）：倍数是界面上给用户看的说法，接口要的是帧率 */
  target: number;
  gpu: number;
}

/**
 * 静图缓动样片的出片报告。
 *
 * `skipped` / `truncated` 必须显示出来：一条样片少了哪几镜、为什么少，
 * 是判断「这个节奏可不可信」的前提，藏起来就等于骗人。
 */
export interface CanvasAnimaticReport {
  /** 真的进了样片的镜数 */
  shots: number;
  seconds: number;
  /** 有镜头没进来：镜号 + 原因 */
  skipped: { shot: string; reason: string }[];
  /** 因为总时长上限被截掉的镜号 */
  truncated: string[];
  /** 这次用的总时长上限（秒）：面板要说清楚「截在哪里」 */
  maxSeconds: number;
  size: [number, number];
  fps: number;
  bytes: number;
  /** 旁白：关着时只有 enabled=false，其余字段不出现 */
  narration: {
    enabled: boolean;
    assetId?: number;
    url?: string;
    chars?: number;
    /** 念了几句（分镜表里有台词的镜数） */
    lines?: number;
    seconds?: number | null;
    voice?: string;
    /** 旁白比画面长之类的提醒；没有问题就是空串 */
    note?: string;
  };
}

export interface CanvasAnimaticResult {
  asset: Asset;
  report: CanvasAnimaticReport;
}

export interface CanvasNodeStatus {
  taskId: number;
  status: string;
  assetId: number | null;
  assetUrl?: string;
  assetKind?: string;
  assetName?: string;
  /** 文档节点（自动链）产物正文预览 */
  text?: string;
  /** 资产设定图一次运行产出的任务数 */
  taskCount?: number;
  /** 命中的角色提及注入资产名（后端自动挂的参考图） */
  injectedNames?: string[];
  /** 一次运行的全部产物（资产链 / 分镜图节点会有多张） */
  assets?: {
    id: number;
    url: string;
    kind: string;
    name: string;
    category: string;
    /** 网格上的短标签：分镜图是镜号「镜头3」，资产图是资产名；其余产物为空 */
    label?: string;
    /** 悬停说明：镜号+景别运镜+自动挂的参考图，或资产名+类型 */
    title?: string;
    /** 这一张属于哪一组候选（同一组的几张是同一镜 / 同一资产的备选，只能挑一张定稿） */
    candidateKey?: string;
  }[];
  progress?: number;
  error?: string | null;
  /** 当前交付的是第几版 / 共几版（0 表示这个节点还没有产物） */
  versionIndex?: number;
  versionTotal?: number;
  /** 当前交付版本的标识 */
  versionKey?: string;
  /** 当前交付的是不是最新那一版；false = 用户回滚过 */
  versionLatest?: boolean;
}

/** 节点的一版产物（同一节点多次生成各留一版，可回滚） */
export interface CanvasNodeVersion {
  key: string;
  /** 第几版，从 1 开始、从旧往新数 */
  index: number;
  total: number;
  latest: boolean;
  taskCount: number;
  doneCount: number;
  failedCount: number;
  runningCount: number;
  createdAt: string;
  /** 这一版覆盖了哪些镜号（逐镜节点按镜合并；单镜补跑的那一版只有一个） */
  shotNos?: string[];
  /** 这一版一共有几件产物（`assets` 只带前几张当缩略图） */
  assetCount: number;
  assets: {
    id: number;
    url: string;
    kind: string;
    name: string;
    category: string;
    label?: string;
    title?: string;
  }[];
}

export interface CanvasNodeVersions {
  nodeId: string;
  /** 节点上写着的那个 key（可能因为历史被清而指不到任何一版） */
  pin: string;
  /** 实际生效的那一版 */
  activeKey: string;
  latestKey: string;
  /** 最新的在前 */
  items: CanvasNodeVersion[];
}

// ---- 创作 Agent（自动链） ----

export interface AgentMeta {
  key: string;
  label: string;
  /** 节点浮框里「补充要求」的填写提示 */
  varHint: string;
  /** 块数参数名（chapterCount / sceneCount / shotCount），空串表示单次成文 */
  chunkParam: string;
  /** 块数参数的中文标签 */
  chunkLabel: string;
  /** 是否走「先大纲后逐块续写」 */
  chunked: boolean;
  maxChunks: number;
}

// ---- ComfyUI 工作流 ----

export interface ComfyParamDef {
  key: string;
  label: string;
  type: "prompt" | "text" | "number" | "select" | "image" | "seed";
  nodeId: string;
  field: string;
  default: unknown;
  options?: string[];
  min?: number;
  max?: number;
  step?: number;
}

export interface ComfyWorkflow {
  id: number;
  name: string;
  providerId: number;
  outputKind: "image" | "video" | "mixed";
  paramMap: ComfyParamDef[];
  nodeCount: number;
  createdAt: string | null;
}

/** 扫描 ComfyUI 根目录得到的一个已保存工作流（只描述，尚未导入） */
export interface ComfyScanItem {
  path: string;
  name: string;
  format: "api" | "ui" | string;
  ok: boolean;
  reason: string;
  outputKind: string;
  paramCount: number;
  warnings: string[];
}

/** 提示词模板（公开接口只返回启用项） */
export interface PromptItem {
  id: number;
  key: string;
  title: string;
  modality: string;
  content: string;
  description: string;
  tags: string;
  version?: number;
}

export interface ProviderKindMeta {
  kind: string;
  label: string;
  hint: string;
}

export interface ProviderPresetMeta {
  key: string;
  name: string;
  kind: string;
  base_url: string;
  models: ModelSpec[];
  hint: string;
}

/** 注册表字段描述，用于动态生成管理界面 */
export interface FieldSpecMeta {
  name: string;
  label: string;
  type: "string" | "text" | "int" | "float" | "bool" | "json" | "select";
  required: boolean;
  options: string[];
  default: unknown;
  help: string;
  readonly: boolean;
}

export interface TableSpecMeta {
  name: string;
  label: string;
  description: string;
  group: string;
  has_version: boolean;
  fields: FieldSpecMeta[];
}

export type SchemaRow = Record<string, unknown> & { id: number; version?: number };

export interface AuditLog {
  id: number;
  table_name: string;
  row_id: number | null;
  action: "create" | "update" | "delete" | "rollback";
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  actor: string;
  created_at: string;
}

// ---- 配置导入导出 ----

/** 一个导出范围里包含的配置表 */
export interface ConfigScopeTable {
  name: string;
  label: string;
}

/** 可导出范围（由后端 /api/admin/config/scopes 驱动，后端加范围前端自动出现） */
export interface ConfigScopeMeta {
  name: string;
  label: string;
  description: string;
  /** 默认勾选（「用户资产」那一组） */
  default: boolean;
  tables: ConfigScopeTable[];
}

/** 固定排除项：哪个字段、为什么不带走 */
export interface ConfigExclusion {
  table: string;
  field: string;
  reason: string;
}

/** 导出的 JSON 快照（也是导入接口的请求体） */
export interface ConfigSnapshot {
  format: string;
  schemaVersion: number;
  appVersion: string;
  exportedAt: string;
  scopes: string[];
  tables: Record<string, Record<string, unknown>[]>;
  excluded: ConfigExclusion[];
  warnings: string[];
  notes: string[];
  /** 恒为 false —— 快照里不含任何密钥 */
  containsSecrets: boolean;
  /** 仅导入时带：目前只支持 merge */
  mode?: string;
}

export interface ConfigScopesMeta {
  format: string;
  schemaVersion: number;
  scopes: ConfigScopeMeta[];
  defaultScopes: string[];
  excluded: ConfigExclusion[];
  containsSecrets: boolean;
  notes: string[];
}

export interface ConfigImportCounts {
  created: number;
  updated: number;
  skipped: number;
}

/** 被拒收的一行（脏数据、带密钥、标识重复…），reason 可直接展示 */
export interface ConfigImportConflict {
  table: string;
  row: number | null;
  identity: string;
  reason: string;
}

export interface ConfigImportResult {
  ok: boolean;
  dryRun: boolean;
  mode: string;
  scopes: string[];
  source: { format: string; schemaVersion: number; appVersion: string; exportedAt: string };
  summary: Record<string, ConfigImportCounts>;
  totals: ConfigImportCounts;
  conflicts: ConfigImportConflict[];
  warnings: string[];
  notes: string[];
}

// ---- 在线更新 ----

export interface UpdateStatus {
  /** 当前版本（后端 app.__version__） */
  version: string;
  /** 当前短 commit（无 .git 时为空串） */
  commit: string;
  branch: string;
  /** git 克隆 / docker 容器 / 压缩包解压 */
  installKind: "git" | "docker" | "archive";
  /** 工作区是否有未提交改动；非 git 安装为 null（未知） */
  dirty: boolean | null;
  repoRoot: string;
  gitAvailable: boolean;
  /** 配置的更新源与仓库（owner/repo）；repo 是当前配置源对应的那个 */
  source: string;
  repo: string;
  /** Gitee 专用仓库路径（两个平台账号名不同时单独配） */
  repoGitee: string;
  hasUpdate: boolean;
  latest: string;
  notes: string;
  url: string;
  publishedAt: string;
  checkedAt: string;
  /** 实际取到数据的源与仓库（配置源不通时会回退到另一个） */
  usedSource: string;
  usedRepo: string;
  error?: string;
  /** 打包版（Windows 桌面版 / 便携版）能否在这里一键更新 */
  canSelfUpdate?: boolean;
  /** desktop：带启动器 exe；portable：只有 start.bat */
  packageKind?: "desktop" | "portable" | "";
}

export interface PackagedUpdateResult {
  updated: boolean;
  fromVersion?: string;
  toVersion?: string;
  version?: string;
  latest?: string;
  backup?: string;
  applied?: string[];
  size?: number;
  restartRequired?: boolean;
  message: string;
}

export interface UpdateStep {
  name: string;
  ok: boolean;
  output: string;
}

export interface UpdateRunResult {
  ok: boolean;
  needsRestart: boolean;
  steps: UpdateStep[];
  versions?: { before: string; after: string; branch: string };
  changed?: string[];
  message: string;
}

// ---- 用量 ----

export interface UsageSummary {
  since: string;
  days: number;
  requests: {
    total: number;
    completed: number;
    failed: number;
    running: number;
    avgDurationMs: number | null;
  };
  byKind: { kind: string; total: number; failed: number }[];
  byModel: {
    modelKey: string;
    label: string;
    service: string;
    total: number;
    failed: number;
    avgDurationMs: number | null;
  }[];
  /** 整图受理时的预估 vs 实际：对账用 */
  runs: { count: number; plannedCalls: number; actualCalls: number };
  /** 上游回报的 Agent 用量（供应商没回就是 0，不猜） */
  agentTokens: number;
  /** 文档节点（自动链）上游回报的 token */
  docTokens?: number;
  /** 两者之和 */
  tokens?: number;
  cost: { ready: boolean; currency: string; estimate: number | null; note: string };
}

// ---- 工作流模板 ----

export interface WorkflowTemplateMeta {
  /** `builtin:key` 或 `custom:<id>` */
  id: string;
  source: "builtin" | "custom";
  name: string;
  description: string;
  inputs: { key: string; label: string; hint?: string }[];
  nodeCount: number;
  version: number;
  requirements: { modalities?: string[]; workflows?: number[] };
}

export interface TemplatePreflight {
  ok: boolean;
  name: string;
  required: { modalities?: string[]; workflows?: number[] };
  available: string[];
  missingModalities: string[];
  missingNodes: { nodeId: string; label: string; model: string }[];
}

// ---- 镜头工作台 ----

export interface ShotCandidate {
  id: number;
  url: string;
  kind: string;
  name: string;
  category?: string;
  label: string;
  title: string;
  candidateKey: string;
  duration?: number | null;
}

export interface ShotRow {
  shotId: string;
  /** 分镜表里的镜号（"1" / "12" …） */
  no: string;
  heading: string;
  dialogue: string;
  /** 台词是手改的：分镜表重解析不会覆盖它（点「复原」清掉） */
  dialogueEdited?: boolean;
  /** pending | approved | rejected */
  status: string;
  /** 这一镜已选用的视频（与画布「定稿」同一份数据；空 = 没选过） */
  pickedAssetId?: number | null;
  images: ShotCandidate[];
  videos: ShotCandidate[];
}

export interface ShotTable {
  shots: ShotRow[];
  /** 画布上逐镜出片的节点（按镜补跑默认用它） */
  videoNodeId: string;
  imageNodeId: string;
  /** 接在逐镜节点下游的成片节点（空 = 这条链还没接成片） */
  filmNodeId?: string;
}

// ---- 资产卡（跨项目设定） ----

/**
 * 一张「设定卡」：角色的视觉设定与音色，可以挂在某个画布上，也可以是全局卡。
 *
 * 与资产库里的**文件**是两件事：文件是一次生成的产物，卡是一条**可复用的设定**，
 * 里面引用着形象图与音色两条资产。`projectId` 为空 = 全局卡（所有画布可用）。
 */
export interface AssetCard {
  id: number;
  name: string;
  category: string;
  /** 英文视觉描述：交给生图 / 生视频的提示词用 */
  visual: string;
  /** 归属画布；空 = 全局卡 */
  projectId: number | null;
  imageAssetId: number | null;
  imageUrl: string;
  voiceAssetId: number | null;
  voiceUrl: string;
  /** 音色的显示名（音色 id 本身在音频资产上，这一个是给人看的） */
  voiceName: string;
  /** 锁版本：锁住之后换图会被后端拒绝（要换先解锁） */
  locked: boolean;
  /** 乐观锁版本号：PATCH 时带上它，服务端版本已往前走就回 409 */
  version: number;
  createdAt: string;
  updatedAt: string;
}

/** 建卡 / 改卡的入参（PATCH 是任意子集，`version` 用于乐观锁） */
export interface AssetCardInput {
  name?: string;
  category?: string;
  visual?: string;
  projectId?: number | null;
  imageAssetId?: number | null;
  voiceAssetId?: number | null;
  voiceName?: string;
  locked?: boolean;
  version?: number;
}

/** 把全局卡导进某个画布的结果 */
export interface AssetCardImportResult {
  created: number;
  skipped: number;
  total: number;
}

// ---- 导演台：导出成片工程 ----

export type DirectorExportFormat = "fcpxml" | "otio";

/** 导出的一段时间线：`start` / `end` 是**源视频**秒数，省略表示整段 */
export interface DirectorExportClip {
  asset_id: number;
  start?: number;
  end?: number;
}

// ---- 导演台：成片时间轴与选段重拍 ----

export interface CanvasTimelineItem {
  index: number;
  assetId: number;
  name: string;
  shotNo: string;
  shotId: string;
  /** 这一镜在**成片时间轴**上的起止（秒），不是源片入出点 */
  start: number;
  end: number;
}

export interface CanvasTimeline {
  filmTaskId: number | null;
  filmNodeId: string;
  transition: string;
  transitionSeconds: number;
  duration: number;
  items: CanvasTimelineItem[];
}

export interface TimelineRemakeShot {
  shotId: string;
  no: string;
  start: number;
  end: number;
}

export interface TimelineRemakeResult {
  range: { start: number; end: number };
  filmTaskId: number | null;
  shots: TimelineRemakeShot[];
  runId: string;
  taskIds: number[];
  taskCount: number;
}

// ---- 导演台：静音 / 气口检测 ----

export interface SilenceRange {
  start: number;
  end: number;
  duration: number;
}

export interface SilenceDetection {
  duration: number;
  thresholdDb: number;
  minSeconds: number;
  silences: SilenceRange[];
  /** 这些静音加起来多长（不是「剪完剩多长」） */
  silenceSeconds: number;
}

// ---- 备份与恢复 ----

export interface BackupItem {
  name: string;
  size: number;
  kind: string;
  reason?: string;
  createdAt?: string;
  alembicRevision?: string;
  assets?: number;
  /** manifest 读不出来（包损坏或不是本应用的备份） */
  broken?: boolean;
}

export interface BackupInspectResult {
  ok: boolean;
  kind: string;
  createdAt: string;
  appVersion: string;
  alembicRevision: string;
  currentRevision: string;
  /** 「来自更早版本，恢复后会自动迁移」这类提示 */
  hint: string;
  containsSecrets: boolean;
  totals: Record<string, number>;
  needsRestart: boolean;
  restored?: boolean;
  restoredFiles?: number;
  message?: string;
}
