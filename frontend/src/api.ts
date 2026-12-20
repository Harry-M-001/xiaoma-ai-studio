import type {
  AgentMeta,
  AppInfo,
  Asset,
  AssetCard,
  AssetCardImportResult,
  AssetCardInput,
  AuditLog,
  CanvasTimeline,
  ChatMessage,
  DirectorExportClip,
  DirectorExportFormat,
  SilenceDetection,
  TimelineRemakeResult,
  AgentPayload,
  AgentProjectInfo,
  AgentLocalStatus,
  AgentSessionInfo,
  AgentWorkspaceMeta,
  ChatSession,
  ComfyWorkflow,
  ComfyScanItem,
  ConfigImportResult,
  ConfigMap,
  ConfigScopesMeta,
  ConfigSnapshot,
  EngineJob,
  EngineLocalTts,
  EnginePageData,
  InterpolateOptions,
  InterpolateRequest,
  LogExport,
  LogsStatus,
  ModalityMeta,
  ModelOption,
  ModelSpec,
  MergeArgs,
  MergePreview,
  NavMeta,
  ParamOptionItem,
  PreflightResult,
  PromptItem,
  Provider,
  ProviderInput,
  ProviderKindMeta,
  ProviderPresetMeta,
  ShareExportResult,
  ShareImportResult,
  ShareLicense,
  RemovalBox,
  RemovalFrame,
  RemovalMethod,
  RemovalPreview,
  SubtitleOptions,
  SubtitlePreviewResult,
  TransitionOptions,
  Project,
  CanvasDoc,
  CanvasNodeSchema,
  CanvasNodeStatus,
  CanvasAgentDraft,
  CanvasAnimaticResult,
  CanvasLint,
  CanvasNodeVersions,
  CanvasRunSummary,
  CanvasPreview,
  CameraMoveTable,
  OllamaStatus,
  QuickSetupResult,
  BackupItem,
  BackupInspectResult,
  ShotTable,
  WorkflowTemplateMeta,
  TemplatePreflight,
  UsageSummary,
  SchemaRow,
  SetupStatus,
  SpeechResult,
  SpeechVoices,
  StyleOption,
  TableSpecMeta,
  Task,
  TaskLogs,
  TaskRetryIn,
  PackagedUpdateResult,
  UpdateRunResult,
  UpdateStatus,
  UpscaleOptions,
  UpscaleRequest,
} from "./types";
const TOKEN_KEY = "xm_token";

export const authToken = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

interface RequestOptions extends RequestInit {
  raw?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers(options.headers);
  const isForm = options.body instanceof FormData;
  if (!isForm && options.body !== undefined) headers.set("Content-Type", "application/json");
  const t = authToken.get();
  if (t) headers.set("Authorization", `Bearer ${t}`);

  const res = await fetch(path, { ...options, headers });

  if (res.status === 401) {
    authToken.clear();
    window.dispatchEvent(new CustomEvent("xm:unauthorized"));
    throw new ApiError("未授权，请重新输入口令", 401);
  }
  if (!res.ok) {
    let detail = `请求失败（${res.status}）`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const json = (body: unknown) => JSON.stringify(body);

/**
 * 列表 / 网格里的缩略图地址（默认 320px）。只处理本机 `/media/` 资源，
 * 外链或其它地址原样返回；原图与生成链路仍走 `a.url`。
 */
export function thumbUrl(url: string, w = 320): string {
  if (!url.startsWith("/media/")) return url;
  return `/media-thumb/${url.slice("/media/".length)}?w=${w}`;
}

// ---------- 系统 ----------
export const api = {
  appInfo: () => request<AppInfo>("/api/app/info"),
  login: (password: string) =>
    request<{ token: string }>("/api/auth/login", { method: "POST", body: json({ password }) }),
  authCheck: () => request<{ ok: boolean }>("/api/auth/check"),

  // ---------- 模型服务 ----------
  listProviders: () => request<Provider[]>("/api/providers"),
  createProvider: (p: ProviderInput) =>
    request<Provider>("/api/providers", { method: "POST", body: json(p) }),
  updateProvider: (id: number, p: ProviderInput) =>
    request<Provider>(`/api/providers/${id}`, { method: "PUT", body: json(p) }),
  deleteProvider: (id: number) =>
    request<{ ok: boolean }>(`/api/providers/${id}`, { method: "DELETE" }),
  testProvider: (payload: {
    kind: string;
    base_url: string;
    api_key?: string | null;
    service_id?: number | null;
    model?: string | null;
  }) =>
    request<{ ok: boolean; message?: string }>("/api/providers/test", {
      method: "POST",
      body: json(payload),
    }),
  listModels: (modality?: string) =>
    request<ModelOption[]>(`/api/providers/models${modality ? `?modality=${modality}` : ""}`),
  /** 粘贴一个 Key 自动接入（后端会先试一次真实请求，通了才存） */
  quickSetup: (payload: { api_key: string; provider_key?: string; force?: boolean }) =>
    request<QuickSetupResult>("/api/providers/quick-setup", { method: "POST", body: json(payload) }),
  /** 本机 Ollama 检测（服务端探 127.0.0.1:11434，带缓存） */
  ollamaStatus: (refresh = false) =>
    request<OllamaStatus>(`/api/providers/ollama${refresh ? "?refresh=true" : ""}`),
  ollamaConnect: () => request<{ ok: boolean; service: Provider; models: ModelSpec[] }>(
    "/api/providers/ollama",
    { method: "POST" },
  ),
  /** 首屏引导状态：有没有服务、各能力有几个模型、本机有没有 Ollama */
  setupStatus: () => request<SetupStatus>("/api/meta/setup-status"),

  // ---------- 对话 ----------
  listSessions: () => request<ChatSession[]>("/api/chat/sessions"),
  createSession: () =>
    request<ChatSession>("/api/chat/sessions", { method: "POST" }),
  deleteSession: (id: number) =>
    request<{ ok: boolean }>(`/api/chat/sessions/${id}`, { method: "DELETE" }),
  listMessages: (id: number) =>
    request<ChatMessage[]>(`/api/chat/sessions/${id}/messages`),

  // ---------- 任务 ----------
  createImageTask: (payload: {
    model_key: string;
    prompt: string;
    size: string;
    n: number;
    ref_asset_ids: number[];
  }) => request<Task>("/api/images/generations", { method: "POST", body: json(payload) }),
  createImageBatchTasks: (payload: {
    prompts: string[];
    model_keys: string[];
    size: string;
    n: number;
    ref_asset_ids: number[];
  }) => request<Task[]>("/api/images/batch", { method: "POST", body: json(payload) }),

  createVideoTask: (payload: {
    model_key: string;
    prompt: string;
    first_frame_asset_id?: number | null;
    /** 对白音轨（数字人/口播）：一条音频资产的 id，随请求作为参考音频附发 */
    audio_ref_asset_id?: number | null;
    duration: number;
    ratio: string;
    resolution: string;
  }) => request<Task>("/api/videos/generations", { method: "POST", body: json(payload) }),

  // 生成前软校验：只回告警，永远不拦人（后端 blocking 恒为 false）。
  // 这三个调用**失败也不该挡住生成**，所以调用点要自己吞掉异常。
  preflightImage: (payload: {
    model_key: string;
    prompt: string;
    n: number;
    ref_asset_ids: number[];
  }) => request<PreflightResult>("/api/images/preflight", { method: "POST", body: json(payload) }),
  preflightImageBatch: (payload: { prompts: string[]; model_keys: string[]; n: number }) =>
    request<PreflightResult>("/api/images/batch/preflight", { method: "POST", body: json(payload) }),
  preflightVideo: (payload: {
    model_key: string;
    prompt: string;
    first_frame_asset_id?: number | null;
    ratio: string;
    resolution: string;
    audio_ref_asset_id?: number | null;
  }) => request<PreflightResult>("/api/videos/preflight", { method: "POST", body: json(payload) }),

  // 分享：服务端不托管任何内容，这里只做「打包」与「读懂」两件纯事
  shareLicenses: () =>
    request<{ default: string; options: ShareLicense[] }>("/api/share/licenses"),
  shareExport: (payload: {
    doc: unknown;
    title: string;
    description: string;
    author: string;
    license: string;
  }) => request<ShareExportResult>("/api/share/export", { method: "POST", body: json(payload) }),
  shareImport: (text: string) =>
    request<ShareImportResult>("/api/share/import", { method: "POST", body: json({ text }) }),

  listTasks: (kind?: string, limit = 20) =>
    request<Task[]>(`/api/tasks?limit=${limit}${kind ? `&kind=${kind}` : ""}`),
  getTask: (id: number) => request<Task>(`/api/tasks/${id}`),
  cancelTask: (id: number) => request<Task>(`/api/tasks/${id}/cancel`, { method: "POST" }),
  retryTask: (id: number, overrides?: TaskRetryIn) =>
    request<Task>(`/api/tasks/${id}/retry`, {
      method: "POST",
      body: json(overrides ?? {}),
    }),
  revealTask: (id: number) =>
    request<{ ok: boolean; path: string; name: string }>(`/api/tasks/${id}/reveal`, {
      method: "POST",
    }),
  deleteTask: (id: number) => request<{ ok: boolean }>(`/api/tasks/${id}`, { method: "DELETE" }),

  // ---------- 资产 ----------
  listAssets: (params: { kind?: string; limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.kind) q.set("kind", params.kind);
    q.set("limit", String(params.limit ?? 60));
    q.set("offset", String(params.offset ?? 0));
    return request<{ items: Asset[]; total: number }>(`/api/assets?${q.toString()}`);
  },
  uploadAsset: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<Asset>("/api/assets/upload", { method: "POST", body: fd });
  },
  /** Agent 的附件上传：图片 / 文本 / PDF / 音视频都能收，落到资产库后再随消息引用 */
  uploadAgentFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<Asset>("/api/agent/files", { method: "POST", body: fd });
  },
  deleteAsset: (id: number) =>
    request<{ ok: boolean }>(`/api/assets/${id}`, { method: "DELETE" }),

  // ---------- 资产卡（跨项目设定） ----------
  /**
   * 列卡。给 `projectId` 时后端回「全局卡 + 这个画布的卡」，而且**项目卡在前**：
   * 顺序是后端定的，前端不再排一遍（两处排序迟早对不上）。
   */
  listAssetCards: (params: { projectId?: number | null; category?: string; q?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.projectId) q.set("project_id", String(params.projectId));
    if (params.category) q.set("category", params.category);
    if (params.q?.trim()) q.set("q", params.q.trim());
    const qs = q.toString();
    // 外层形状收两路（裸数组 / `{ items }`）：契约没写死这一层，
    // 多兜一次总比「接口有数据、界面空着」好。
    return request<AssetCard[] | { items: AssetCard[] }>(
      `/api/asset-cards${qs ? `?${qs}` : ""}`
    ).then((r) => (Array.isArray(r) ? r : (r.items ?? [])));
  },
  /** 建卡。`projectId` 为空 = 全局卡；同一作用域重名后端回 409 */
  createAssetCard: (input: AssetCardInput) =>
    request<AssetCard>("/api/asset-cards", {
      method: "POST",
      body: json({
        name: input.name ?? "",
        category: input.category ?? "",
        visual: input.visual ?? "",
        project_id: input.projectId ?? null,
        image_asset_id: input.imageAssetId ?? null,
        voice_asset_id: input.voiceAssetId ?? null,
        voice_name: input.voiceName ?? "",
        locked: input.locked ?? false,
      }),
    }),
  /**
   * 改卡：任意子集。带 `version` 时后端做乐观锁——服务端版本已经往前走就回 409；
   * 锁住版本之后再换图也是 409（要换先解锁）。
   */
  updateAssetCard: (id: number, patch: AssetCardInput) => {
    const body: Record<string, unknown> = {};
    if (patch.name !== undefined) body.name = patch.name;
    if (patch.category !== undefined) body.category = patch.category;
    if (patch.visual !== undefined) body.visual = patch.visual;
    if (patch.projectId !== undefined) body.project_id = patch.projectId;
    if (patch.imageAssetId !== undefined) body.image_asset_id = patch.imageAssetId;
    if (patch.voiceAssetId !== undefined) body.voice_asset_id = patch.voiceAssetId;
    if (patch.voiceName !== undefined) body.voice_name = patch.voiceName;
    if (patch.locked !== undefined) body.locked = patch.locked;
    if (patch.version !== undefined) body.version = patch.version;
    return request<AssetCard>(`/api/asset-cards/${id}`, { method: "PATCH", body: json(body) });
  },
  deleteAssetCard: (id: number) =>
    request<{ ok: boolean }>(`/api/asset-cards/${id}`, { method: "DELETE" }),
  /** 把某一作用域的卡导进画布（`scope: "global"` = 从全局卡导入） */
  importAssetCards: (payload: { projectId: number; scope: "global" | "project" }) =>
    request<AssetCardImportResult>("/api/asset-cards/import", {
      method: "POST",
      body: json({ project_id: payload.projectId, scope: payload.scope }),
    }),

  // ---------- Agent 工作台（2.0） ----------
  agentMeta: () => request<AgentWorkspaceMeta>("/api/agent/meta"),
  /** 本机能力：档位与工作区（默认关；改动后工具清单会跟着变） */
  agentLocal: () => request<AgentLocalStatus>("/api/agent/local"),
  setAgentLocal: (payload: { mode?: string; workspace?: string }) =>
    request<AgentLocalStatus>("/api/agent/local", { method: "POST", body: json(payload) }),
  listAgentProjects: () => request<AgentProjectInfo[]>("/api/agent/projects"),
  createAgentProject: (payload: {
    name: string;
    description?: string;
    canvas_project_id?: number | null;
  }) => request<AgentProjectInfo>("/api/agent/projects", { method: "POST", body: json(payload) }),
  patchAgentProject: (
    id: number,
    payload: { name?: string; description?: string; canvas_project_id?: number | null }
  ) => request<AgentProjectInfo>(`/api/agent/projects/${id}`, { method: "PATCH", body: json(payload) }),
  deleteAgentProject: (id: number) =>
    request<{ ok: boolean; unfiled: number }>(`/api/agent/projects/${id}`, { method: "DELETE" }),
  listAgentSessions: () => request<AgentSessionInfo[]>("/api/agent/sessions"),
  createAgentSession: (payload: {
    title?: string;
    model_key?: string;
    project_id?: number | null;
    agent_project_id?: number | null;
    auto_approve?: boolean;
    thinking?: boolean;
  }) => request<AgentPayload>("/api/agent/sessions", { method: "POST", body: json(payload) }),
  getAgentSession: (id: number) => request<AgentPayload>(`/api/agent/sessions/${id}`),
  patchAgentSession: (
    id: number,
    payload: {
      title?: string;
      model_key?: string;
      project_id?: number | null;
      agent_project_id?: number | null;
      auto_approve?: boolean;
      thinking?: boolean;
    }
  ) => request<AgentPayload>(`/api/agent/sessions/${id}`, { method: "PATCH", body: json(payload) }),
  deleteAgentSession: (id: number) =>
    request<{ ok: boolean }>(`/api/agent/sessions/${id}`, { method: "DELETE" }),
  agentSend: (id: number, content: string, assetIds: number[] = []) =>
    request<AgentPayload>(`/api/agent/sessions/${id}/messages`, {
      method: "POST",
      body: json({ content, asset_ids: assetIds }),
    }),
  agentConfirm: (id: number, stepId: number, approve: boolean) =>
    request<AgentPayload>(`/api/agent/sessions/${id}/confirm`, {
      method: "POST",
      body: json({ step_id: stepId, approve }),
    }),
  /** 停止 `/goal` 的持续监测：当前这次模型调用收尾后请求就结束 */
  stopAgentGoal: (id: number) =>
    request<{ ok: boolean; running: boolean }>(`/api/agent/sessions/${id}/goal/stop`, {
      method: "POST",
    }),
  // ---- 导演台 ----
  ffmpegStatus: () => request<{ available: boolean; version: string | null }>("/api/director/ffmpeg"),
  listDirectorVideos: () => request<Asset[]>("/api/director/videos"),
  importDirectorVideo: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<Asset>("/api/director/import", { method: "POST", body: fd });
  },
  probeVideo: (assetId: number) =>
    request<{ duration: number | null; width: number | null; height: number | null; codec: string | null }>(
      "/api/director/probe",
      { method: "POST", body: JSON.stringify({ asset_id: assetId }) }
    ),
  extractClip: (assetId: number, start: number, end: number) =>
    request<Asset>("/api/director/extract", {
      method: "POST",
      body: JSON.stringify({ asset_id: assetId, start, end }),
    }),
  extractThumbnail: (assetId: number, t: number) =>
    request<Asset>("/api/director/thumbnail", {
      method: "POST",
      body: JSON.stringify({ asset_id: assetId, t }),
    }),
  transitionOptions: () => request<TransitionOptions>("/api/director/transitions"),
  /**
   * 合并前算账：成片多长、比硬切短多少、这样接行不行。
   *
   * **纯读**（后端只跑 ffprobe 量时长，不写盘不编码），所以可以放心在每次改动后调，
   * 让「会变短」这件事在**点合并之前**就说出来，而不是等片子出来发现短了。
   */
  mergePreview: (args: MergeArgs) =>
    request<MergePreview>("/api/director/merge/preview", {
      method: "POST",
      body: JSON.stringify({
        asset_ids: args.assetIds,
        transition: args.transition ?? "cut",
        transition_seconds: args.transitionSeconds ?? null,
        sfx: args.sfx ?? "",
        sfx_asset_id: args.sfxAssetId ?? null,
      }),
    }),
  mergeVideos: (args: MergeArgs) =>
    request<Asset>("/api/director/merge", {
      method: "POST",
      body: JSON.stringify({
        asset_ids: args.assetIds,
        transition: args.transition ?? "cut",
        transition_seconds: args.transitionSeconds ?? null,
        sfx: args.sfx ?? "",
        sfx_asset_id: args.sfxAssetId ?? null,
        subtitle_style: args.subtitleStyle ?? "",
        subtitle_scale: args.subtitleScale ?? null,
        subtitles: args.subtitles ?? [],
      }),
    }),
  // ---- 字幕（版式与字体） ----
  /** 版式 + 字体 + 本机能不能烧。**一次给全**，前端不另抄任何一份表 */
  subtitleOptions: () => request<SubtitleOptions>("/api/subtitles/options"),
  /** 下载并安装一款字体（下到本机数据目录，不进程序目录） */
  downloadSubtitleFont: (key: string) =>
    request<{ ok: boolean; message: string; options: SubtitleOptions }>(
      `/api/subtitles/fonts/${encodeURIComponent(key)}/download`,
      { method: "POST" }
    ),
  /**
   * 版式预览：后端**真渲染一帧**回来（JPEG 的 data URI）。
   *
   * 不在前端用 CSS 近似画：版式取决于 libass 的字体选择、字形、描边、缩放、边距，
   * 前端再写一套必然对不上——「预览看着挺好、导出来不一样」是最伤信任的一种不一致。
   */
  subtitlePreview: (args: { style: string; scale?: number; text?: string; width: number; height: number }) =>
    request<SubtitlePreviewResult>("/api/subtitles/preview", {
      method: "POST",
      body: JSON.stringify(args),
    }),
  // ---- 去字幕（v1.1.27） ----
  /**
   * 取一帧用来框选字幕区域，**一次回齐**：帧 + 源视频尺寸 + 推荐框 + 四种手法能不能用。
   *
   * 尺寸回的是源视频像素（框的坐标系），显示用的图后端缩到 1280 以内。
   * 分几次拿会出现「框按旧尺寸画、手法按新尺寸判」这种对不上的中间状态。
   */
  removalFrame: (args: { assetId: number; t?: number }) =>
    request<RemovalFrame>("/api/director/subtitle-removal/frame", {
      method: "POST",
      body: json({ asset_id: args.assetId, t: args.t ?? 0 }),
    }),
  /** 只问「这个框上四种手法各能不能用」——拖动之后可选项会变，而且它不碰 ffmpeg */
  removalCheck: (args: { assetId: number; box: RemovalBox }) =>
    request<{ box: RemovalBox; methods: RemovalMethod[]; defaultMethod: string }>(
      "/api/director/subtitle-removal/check",
      { method: "POST", body: json({ asset_id: args.assetId, box: args.box }) }
    ),
  /** 去字幕预览：后端把同一帧跑一遍同一套滤镜，回 JPEG data URI（不是前端近似画） */
  removalPreview: (args: { assetId: number; t: number; box: RemovalBox; method: string }) =>
    request<RemovalPreview>("/api/director/subtitle-removal/preview", {
      method: "POST",
      body: json({ asset_id: args.assetId, t: args.t, box: args.box, method: args.method }),
    }),
  /** 按这个框与手法处理整段，产物作为**新资产**入库（不动原片） */
  removeSubtitles: (args: { assetId: number; box: RemovalBox; method: string }) =>
    request<Asset>("/api/director/subtitle-removal", {
      method: "POST",
      body: json({ asset_id: args.assetId, box: args.box, method: args.method }),
    }),
  // ---- 超分 / 放大（v1.1.31）----
  /**
   * 一次拿全：这个素材能不能放大、有哪几条路线、每条能用什么模型与倍数、
   * 用哪块显卡、上限是多少。
   *
   * 不在前端拼这份清单：本机引擎装没装、显卡能不能用只有后端知道，
   * 前端猜一次就是一次「界面说行、点下去报错」。
   */
  upscaleOptions: (assetId: number) =>
    request<UpscaleOptions>(`/api/upscale/options?asset_id=${assetId}`),
  /** 图片放大：**同步**（秒级），返回新建的资产（不动原图） */
  upscaleImage: (body: UpscaleRequest) =>
    request<Asset>("/api/upscale/image", { method: "POST", body: json(body) }),
  /** 视频放大：**异步**（逐帧过一遍），返回任务；进度走既有的 getTask */
  upscaleVideo: (body: UpscaleRequest) =>
    request<Task>("/api/upscale/video", { method: "POST", body: json(body) }),
  /**
   * 图片放大走自己的 ComfyUI 工作流：**异步**，返回任务。
   *
   * 与 `upscaleImage` 分开是必须的：ComfyUI 出一张图要排队 + 加载模型，
   * 快的时候也要十几秒，做成同步请求只会让前端一直挂着等。
   */
  upscaleComfy: (body: UpscaleRequest) =>
    request<Task>("/api/upscale/comfy", { method: "POST", body: json(body) }),
  // ---- 补帧（v1.1.32）----
  /**
   * 一次拿全：这段视频能不能补、有哪些模型、每款能补到哪些帧率、用哪块显卡。
   *
   * **能补到多少帧跟着模型走**（只有 v4 系能自定义帧数），所以这份清单必须由后端给：
   * 前端自己列一列「常见帧率」，选到只做 2 倍的模型就会是一个必然被拒的组合。
   * 只对视频有意义（图片会 400——图片该用「放大」）。
   */
  interpolateOptions: (assetId: number) =>
    request<InterpolateOptions>(`/api/interpolate/options?asset_id=${assetId}`),
  /** 补帧：**异步**（逐帧过一遍，几分钟起），返回任务；进度走既有的 getTask */
  interpolateVideo: (body: InterpolateRequest) =>
    request<Task>("/api/interpolate/video", { method: "POST", body: json(body) }),
  // ---- 静音 / 气口（只检测不剪 / 按区间剪成新资产） ----
  /**
   * 检测静音段。**只回区间，不动文件**——剪不剪是下一步的事，
   * 所以这个接口可以放心一点开就调。
   */
  detectSilence: (args: { assetId: number; thresholdDb?: number; minSeconds?: number }) =>
    request<SilenceDetection>("/api/director/silence/detect", {
      method: "POST",
      body: json({
        asset_id: args.assetId,
        ...(args.thresholdDb === undefined ? {} : { threshold_db: args.thresholdDb }),
        ...(args.minSeconds === undefined ? {} : { min_seconds: args.minSeconds }),
      }),
    }),
  /**
   * 按区间剪掉静音：产物是**新资产**（`*_去静音.mp4`），原片不动。
   * `padding` 是每段两侧各留一点（防止把气口剪得太死）。
   */
  applySilence: (args: {
    assetId: number;
    ranges: { start: number; end: number }[];
    padding?: number;
  }) =>
    request<Asset>("/api/director/silence/apply", {
      method: "POST",
      body: json({
        asset_id: args.assetId,
        ranges: args.ranges,
        ...(args.padding === undefined ? {} : { padding: args.padding }),
      }),
    }),
  // ---- 项目 ----
  listProjects: () =>
    request<Project[]>("/api/projects").then((r) => (Array.isArray(r) ? r : [])),
  createProject: (name: string, description: string) =>
    request<Project>("/api/projects", {
      method: "POST",
      body: JSON.stringify({ name, description }),
    }),
  updateProject: (id: number, patch: { name?: string; description?: string; status?: string }) =>
    request<Project>(`/api/projects/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteProject: (id: number) =>
    request<{ ok: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),
  // ---- 画布 ----
  canvasContract: () =>
    request<{
      schemaVersion: number;
      nodeSchemas: Record<string, CanvasNodeSchema>;
    }>("/api/canvas/contract"),
  // 一句话搭画布：只回草稿，不动画布。落定由前端做（它本来就有画布状态与自动保存）。
  // 与 Agent 的 draft_canvas 走同一个 planner，这里只是另一个入口。
  canvasAgentPlan: (payload: { brief: string; model_key?: string }) =>
    request<CanvasAgentDraft>("/api/canvas/agent/plan", { method: "POST", body: json(payload) }),
  getCanvas: (projectId: number) =>
    request<CanvasDoc>(`/api/canvas/${projectId}`),
  /**
   * 保存画布。
   *
   * `baseRevision` 是「我基于第几版改的」：服务端版本已经往前走就返回 409，
   * 不覆盖别人刚保存的内容；不传则按强制覆盖处理（老调用方/迁移场景）。
   */
  saveCanvas: (projectId: number, doc: CanvasDoc, baseRevision?: number) =>
    request<{ ok: boolean; revision: number }>(`/api/canvas/${projectId}`, {
      method: "PUT",
      body: JSON.stringify({
        nodes: doc.nodes,
        edges: doc.edges,
        viewport: doc.viewport,
        baseRevision: baseRevision ?? null,
      }),
    }),
  /**
   * 运行节点 / 整图。
   *
   * `ackCalls` 只在整图运行超过配额上限时才需要：把确认弹窗里看到的调用次数回传过去。
   * 服务端会**按此刻的画布重算一遍**再比（预览之后改过画布的话，旧数字挡不住）。
   * `full=true` 是显式全量重跑；默认增量，只派输入变过的节点。
   */
  runCanvas: (projectId: number, nodeId?: string, ackCalls = 0, full = false) =>
    request<{
      mode: string;
      nodeId: string | null;
      /** 这一跑的标识：拿它去查「实际派了多少」（见 runSummary） */
      runId?: string;
      taskId: number | null;
      /** 资产设定图一次会派发多个任务（一行资产一个） */
      taskIds?: number[];
      taskCount?: number;
      estimate?: { calls: number; incremental?: boolean };
    }>(`/api/canvas/${projectId}/run`, {
      method: "POST",
      body: JSON.stringify({ node_id: nodeId ?? null, ack_calls: ackCalls, full }),
    }),
  /** 跑完之后对一次账：这一跑实际调用几次、成了几条、失败几条、出了多少产物 */
  runSummary: (projectId: number, runId: string) =>
    request<CanvasRunSummary>(
      `/api/canvas/${projectId}/run-summary?run_id=${encodeURIComponent(runId)}`,
    ),
  // 整图执行前的预估：会派多少任务、花多少次调用（纯读，不建任务）
  // `full=true` 才是「全部重做」的账；默认按增量口径算
  previewCanvas: (projectId: number, full = false) =>
    request<CanvasPreview>(`/api/canvas/${projectId}/preview${full ? "?full=true" : ""}`),
  /** 镜头工作台：每镜的身份、审核状态、首帧与视频候选、对白 */
  listShots: (projectId: number) => request<ShotTable>(`/api/canvas/${projectId}/shots`),
  /** 按镜补跑：只给这一镜派任务，其余镜头不动 */
  runShot: (projectId: number, shotId: string, nodeId?: string) =>
    request<{ shotId: string; shotNo: string; taskIds: number[]; taskCount: number }>(
      `/api/canvas/${projectId}/shots/${encodeURIComponent(shotId)}/run`,
      { method: "POST", body: json({ node_id: nodeId ?? null }) },
    ),
  /** 人工审核：pending | approved | rejected */
  setShotStatus: (projectId: number, shotId: string, status: string) =>
    request<{ shotId: string; status: string }>(
      `/api/canvas/${projectId}/shots/${encodeURIComponent(shotId)}`,
      { method: "PATCH", body: json({ status }) },
    ),
  /** 这一镜用哪条视频（null = 取消）；写进视频节点的定稿，与画布同一份数据 */
  setShotPick: (projectId: number, shotId: string, assetId: number | null) =>
    request<{
      shotId: string;
      shotNo: string;
      pickedAssetId: number | null;
      revision: number;
    }>(`/api/canvas/${projectId}/shots/${encodeURIComponent(shotId)}/pick`, {
      method: "PATCH",
      body: json({ asset_id: assetId }),
    }),
  /** 改这一镜的台词（null = 复原成分镜表里的那句）；字幕与配音读的都是这份 */
  setShotDialogue: (projectId: number, shotId: string, dialogue: string | null) =>
    request<{ shotId: string; shotNo: string; dialogue: string; dialogueEdited: boolean }>(
      `/api/canvas/${projectId}/shots/${encodeURIComponent(shotId)}/dialogue`,
      { method: "PATCH", body: json({ dialogue }) },
    ),

  /**
   * 成片时间轴：每一镜在**成片**上的起止（配了转场会跟着变短）。
   * `filmNodeId` / `taskId` 都不给时，后端用这个画布最近的一条成片。
   */
  canvasTimeline: (projectId: number, opts: { filmNodeId?: string; taskId?: number } = {}) => {
    const q = new URLSearchParams();
    if (opts.filmNodeId) q.set("film_node_id", opts.filmNodeId);
    if (opts.taskId) q.set("task_id", String(opts.taskId));
    const qs = q.toString();
    return request<CanvasTimeline>(`/api/canvas/${projectId}/timeline${qs ? `?${qs}` : ""}`);
  },
  /**
   * 选段重拍：只重跑压在这段区间上的镜头，其余镜头不动。
   *
   * `film_node_id` 是「选哪条成片时间轴」，取自 `canvasTimeline` 回来的那个成片节点。
   * `node_id` 是**按镜补跑实际执行的逐镜节点**（逐镜视频 / 分镜图），与成片节点是两回事：
   * 传成片节点会让每个命中镜头派一条整片合成任务。推荐直接省略，由后端按
   * 「逐镜视频 → 分镜图」自己挑；真要显式指定，只能取 `GET /canvas/{id}/shots`
   * 的 `videoNodeId`（其次 `imageNodeId`）——前端这里不猜。
   */
  remakeTimeline: (
    projectId: number,
    payload: { start: number; end: number; nodeId?: string | null; filmNodeId?: string | null },
  ) =>
    request<TimelineRemakeResult>(`/api/canvas/${projectId}/timeline/remake`, {
      method: "POST",
      body: json({
        start: payload.start,
        end: payload.end,
        // 没有显式指定就整个字段不发：发 null 与「不发」在语义上应当等价，
        // 但少一个字段就少一次「后端把 null 当成一个节点 id」的机会
        ...(payload.nodeId ? { node_id: payload.nodeId } : {}),
        film_node_id: payload.filmNodeId ?? null,
      }),
    }),

  // ---- 用量 ----
  /** 近 N 天的实际请求 / 成败 / 耗时 / 计划与实际对账 / Agent 用量 */
  getUsage: (days = 7, projectId?: number) =>
    request<UsageSummary>(
      `/api/stats/usage?days=${days}${projectId ? `&project_id=${projectId}` : ""}`,
    ),

  // ---- 工作流模板 ----
  listWorkflowTemplates: () => request<WorkflowTemplateMeta[]>("/api/workflows/templates"),
  createWorkflowTemplate: (payload: {
    name: string;
    description?: string;
    nodes: CanvasDoc["nodes"];
    edges: CanvasDoc["edges"];
    inputs?: { key: string; label: string; hint?: string }[];
  }) => request<WorkflowTemplateMeta>("/api/workflows/templates", {
    method: "POST",
    body: json(payload),
  }),
  preflightWorkflowTemplate: (template: string) =>
    request<TemplatePreflight>("/api/workflows/preflight", {
      method: "POST",
      body: json({ template }),
    }),
  insertWorkflowTemplate: (
    projectId: number,
    template: string,
    values: Record<string, string> = {},
    baseRevision?: number,
  ) =>
    request<{ ok: boolean; template: string; nodeIds: string[]; revision: number }>(
      `/api/workflows/projects/${projectId}/insert`,
      { method: "POST", body: json({ template, values, baseRevision: baseRevision ?? null }) },
    ),
  // 分镜静态体检：零成本检查镜头语言（纯读，不建任务、不调模型）
  lintCanvas: (projectId: number) =>
    request<CanvasLint>(`/api/canvas/${projectId}/lint`),
  /**
   * 某个节点的历史版本（同一节点多次生成各留一版）。
   *
   * 只读：回滚是把这个节点的 `data.versionKey` 改成要用的那一版，走普通的保存画布那条路
   * ——不另开一个写接口，免得出现两条写画布的路径。
   */
  nodeVersions: (projectId: number, nodeId: string) =>
    request<CanvasNodeVersions>(
      `/api/canvas/${projectId}/nodes/${encodeURIComponent(nodeId)}/versions`,
    ),
  /**
   * 出静图缓动样片：本地 ffmpeg 按分镜表的时长与运镜把分镜图串成一条片子。
   * 不花生成费，但要占 CPU，服务端同时只允许渲染一条（忙时回 409）。
   */
  renderAnimatic: (projectId: number, nodeId: string) =>
    request<CanvasAnimaticResult>(
      `/api/canvas/${projectId}/nodes/${encodeURIComponent(nodeId)}/animatic`,
      { method: "POST" },
    ),
  // ---- 配音（语音合成）----
  /** 音色快捷选项与这一段的上限（音色不做白名单，允许手填别家的 id） */
  speechVoices: (modelKey?: string) =>
    request<SpeechVoices>(
      modelKey ? `/api/audio/voices?model_key=${encodeURIComponent(modelKey)}` : "/api/audio/voices",
    ),
  /** 合成一段语音：同步返回，产物已落成音频资产 */
  speech: (payload: {
    text: string;
    model_key: string;
    voice?: string;
    speed?: number;
    ref_audio_asset_id?: number | null;
    ref_text?: string;
  }) => request<SpeechResult>("/api/audio/speech", { method: "POST", body: json(payload) }),
  canvasStatus: (projectId: number) =>
    request<{ nodes: Record<string, CanvasNodeStatus> }>(`/api/canvas/${projectId}/status`),
  getAgentPrompts: () => request<AgentMeta[]>("/api/meta/agent-prompts"),
  listDirectorStyles: () => request<StyleOption[]>("/api/meta/director-styles"),
  // 运镜词表：分镜表里那一栏的合法写法。体检报「不在词表里」时前端拿它显示可选值，
  // 前端不写死这份清单（与其它 meta 接口同一个口径）。
  listCameraMoves: () => request<CameraMoveTable>("/api/meta/camera-moves"),

  // ---- 本机引擎（批次 9）----
  // 清单、体检、装没装上、下到哪儿了，全在这一个接口里（前端不另抄表）
  listEngines: () => request<EnginePageData>("/api/engines"),
  /** 用户点了「重新检测」（刚插上显卡 / 刚装完驱动时用） */
  refreshEngineHardware: () =>
    request<EnginePageData>("/api/engines/hardware/refresh", { method: "POST" }),
  downloadEngine: (key: string) =>
    request<{ job: EngineJob }>(`/api/engines/${key}/download`, { method: "POST" }),
  cancelEngine: (key: string) =>
    request<{ job: EngineJob }>(`/api/engines/${key}/cancel`, { method: "POST" }),
  removeEngine: (key: string) =>
    request<{ key: string; freed: number; freedText: string }>(
      `/api/engines/${key}/remove`,
      { method: "POST" },
    ),
  verifyEngine: (key: string) =>
    request<{ key: string; ok: boolean; bytes: number; detail: string }>(
      `/api/engines/${key}/verify`,
      { method: "POST" },
    ),
  /** 本机配音：把装好的引擎接成一条音频模型服务（接完配音页就能选「本机跑」） */
  connectLocalTts: () =>
    request<EngineLocalTts>("/api/engines/local-tts/connect", { method: "POST" }),
  disconnectLocalTts: () =>
    request<EngineLocalTts>("/api/engines/local-tts/disconnect", { method: "POST" }),

  // ---- 在线更新 ----
  getUpdateStatus: () => request<UpdateStatus>("/api/update/status"),
  checkUpdate: () => request<UpdateStatus>("/api/update/check", { method: "POST" }),
  runUpdate: () => request<UpdateRunResult>("/api/update/run", { method: "POST" }),
  applyPackagedUpdate: () =>
    request<PackagedUpdateResult>("/api/admin/update/apply", { method: "POST" }),

  // ---- 备份与恢复 ----
  listBackups: () => request<BackupItem[]>("/api/admin/backup/list"),
  createLightBackup: () => request<BackupItem>("/api/admin/backup/light", { method: "POST" }),
  createFullBackup: () => request<BackupItem>("/api/admin/backup/full", { method: "POST" }),
  /** 只校验不落盘：这个备份包能不能恢复、会不会触发迁移 */
  inspectBackup: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<BackupInspectResult>("/api/admin/backup/inspect", { method: "POST", body: fd });
  },
  restoreBackup: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<BackupInspectResult>("/api/admin/backup/restore", { method: "POST", body: fd });
  },
  /** 备份文件直链（走 query 带 token：`<a>` 加不了 Authorization 头） */
  backupDownloadUrl: (name: string) => {
    const t = authToken.get();
    return `/api/admin/backup/download/${encodeURIComponent(name)}${
      t ? `?access_token=${encodeURIComponent(t)}` : ""
    }`;
  },

  // ---- 日志与诊断 ----
  logsStatus: () => request<LogsStatus>("/api/logs/status"),
  exportLogs: (errorLines = 200) => request<LogExport>(`/api/logs/export?errorLines=${errorLines}`),
  exportIssue: (errorLines = 200) => request<LogExport>(`/api/logs/issue?errorLines=${errorLines}`),
  taskLogs: (id: number) => request<TaskLogs>(`/api/tasks/${id}/logs`),

  // ---- ComfyUI 工作流 ----
  listComfyWorkflows: () => request<ComfyWorkflow[]>("/api/comfy/workflows"),
  comfyRoot: () => request<{ root: string }>("/api/comfy/root"),
  comfySetRoot: (root: string) =>
    request<{ ok: boolean; root: string }>("/api/comfy/root", {
      method: "POST",
      body: json({ root }),
    }),
  comfyScan: (root = "") =>
    request<{ root: string; items: ComfyScanItem[] }>("/api/comfy/scan", {
      method: "POST",
      body: json({ root }),
    }),
  comfyImport: (paths: string[], providerId?: number) =>
    request<ComfyWorkflow[]>("/api/comfy/import", {
      method: "POST",
      body: json({ paths, provider_id: providerId }),
    }),
  uploadComfyWorkflow: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<ComfyWorkflow>("/api/comfy/workflows", { method: "POST", body: fd });
  },
  deleteComfyWorkflow: (id: number) =>
    request<{ ok: boolean }>(`/api/comfy/workflows/${id}`, { method: "DELETE" }),
  refreshComfyWorkflow: (id: number) =>
    request<ComfyWorkflow>(`/api/comfy/workflows/${id}/refresh`, { method: "POST" }),

  // ---------- 元数据（全部由后端配置表驱动，前端不写死清单） ----------
  getConfig: () => request<ConfigMap>("/api/meta/config"),
  getModalities: () => request<ModalityMeta[]>("/api/meta/modalities"),
  getParamOptions: (kind?: string) =>
    request<Record<string, ParamOptionItem[]>>(
      `/api/meta/param-options${kind ? `?kind=${encodeURIComponent(kind)}` : ""}`
    ),
  getNav: () => request<NavMeta[]>("/api/meta/nav"),
  getPrompts: () => request<PromptItem[]>("/api/meta/prompts"),
  getProviderKinds: () => request<ProviderKindMeta[]>("/api/meta/provider-kinds"),
  getProviderPresets: () => request<ProviderPresetMeta[]>("/api/meta/provider-presets"),

  // ---------- 通用配置管理（schema 注册制，后端加表这里自动多一个） ----------
  listSchemas: () => request<TableSpecMeta[]>("/api/admin/schema"),
  listSchemaRows: (table: string) => request<SchemaRow[]>(`/api/admin/schema/${table}`),
  createSchemaRow: (table: string, payload: Record<string, unknown>) =>
    request<SchemaRow>(`/api/admin/schema/${table}`, { method: "POST", body: json(payload) }),
  updateSchemaRow: (table: string, id: number, payload: Record<string, unknown>) =>
    request<SchemaRow>(`/api/admin/schema/${table}/${id}`, {
      method: "PUT",
      body: json(payload),
    }),
  deleteSchemaRow: (table: string, id: number) =>
    request<{ ok: boolean }>(`/api/admin/schema/${table}/${id}`, { method: "DELETE" }),
  listSchemaAudit: (table: string, limit = 50) =>
    request<AuditLog[]>(`/api/admin/schema/${table}/audit?limit=${limit}`),
  rollbackSchemaRow: (table: string, logId: number) =>
    request<SchemaRow>(`/api/admin/schema/${table}/rollback/${logId}`, {
      method: "POST",
      body: json({}),
    }),

  // ---------- 配置导入导出 ----------
  /** 可用范围 + 固定排除项说明（前端的多选框与「不含 API Key」都由它驱动） */
  configScopes: () => request<ConfigScopesMeta>("/api/admin/config/scopes"),
  exportConfig: (scopes: string[]) =>
    request<ConfigSnapshot>(
      `/api/admin/config/export?scopes=${encodeURIComponent(scopes.join(","))}`,
    ),
  /** dryRun=true 只预览（一行都不写），false 才真正落库 */
  importConfig: (snapshot: ConfigSnapshot, dryRun: boolean) =>
    request<ConfigImportResult>(`/api/admin/config/import?dryRun=${dryRun ? "true" : "false"}`, {
      method: "POST",
      body: json(snapshot),
    }),
};

// ---------- 导演台导出（回的是文件，不是 JSON） ----------

/**
 * 从 `Content-Disposition` 里取文件名。
 *
 * 中文名会走 RFC 5987（`filename*=UTF-8''%E4%B8%AD%E6%96%87.fcpxml`）；
 * 只认 `filename="..."` 的话，拿到的要么是乱码、要么干脆没有名字。
 */
function dispositionFilename(header: string | null): string {
  if (!header) return "";
  const star = /filename\*\s*=\s*([^;]+)/i.exec(header);
  if (star) {
    const raw = star[1].trim().replace(/^["']|["']$/g, "");
    const m = /^[^']*'[^']*'(.*)$/.exec(raw);
    const value = m ? m[1] : raw;
    try {
      return decodeURIComponent(value);
    } catch {
      return value;
    }
  }
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(header);
  return (plain?.[1] ?? plain?.[2] ?? "").trim();
}

/**
 * 导出时间线工程（fcpxml / otio）。
 *
 * 与其它接口不同，它回的是**文件流**——走 `request()` 会被当成 JSON 解析。
 * 所以这里单独发一次 fetch，把 blob 与文件名拿回来，落盘交给调用方
 * （它才知道该提示什么、该不该刷新别的状态）。
 */
export async function directorExport(args: {
  format: DirectorExportFormat;
  clips: DirectorExportClip[];
  fps?: number;
  name?: string;
}): Promise<{ blob: Blob; filename: string }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = authToken.get();
  if (t) headers.Authorization = `Bearer ${t}`;

  const res = await fetch("/api/director/export", {
    method: "POST",
    headers,
    body: JSON.stringify({
      format: args.format,
      clips: args.clips,
      ...(args.fps === undefined ? {} : { fps: args.fps }),
      ...(args.name ? { name: args.name } : {}),
    }),
  });

  if (res.status === 401) {
    authToken.clear();
    window.dispatchEvent(new CustomEvent("xm:unauthorized"));
    throw new ApiError("未授权，请重新输入口令", 401);
  }
  if (!res.ok) {
    let detail = `导出失败（${res.status}）`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* 后端可能直接回了一段纯文本 */
    }
    throw new ApiError(detail, res.status);
  }

  const fallback = `${(args.name || "时间线").trim() || "时间线"}.${args.format}`;
  return {
    blob: await res.blob(),
    filename: dispositionFilename(res.headers.get("Content-Disposition")) || fallback,
  };
}

/* ---------------- 配置读取辅助（带默认值与类型收敛） ---------------- */

export function cfgString(map: ConfigMap, key: string, fallback = ""): string {
  const v = map[key];
  return v === undefined || v === null ? fallback : String(v);
}

export function cfgNumber(map: ConfigMap, key: string, fallback: number): number {
  const v = Number(map[key]);
  return Number.isFinite(v) ? v : fallback;
}

export function cfgBool(map: ConfigMap, key: string, fallback = false): boolean {
  const v = map[key];
  if (v === undefined || v === null) return fallback;
  if (typeof v === "boolean") return v;
  return ["1", "true", "yes", "on"].includes(String(v).toLowerCase());
}

// ---------- SSE 流式对话（用 fetch 以便携带 Authorization） ----------

export type ChatStreamEvent =
  | { type: "meta"; session_id: number; title: string }
  | { type: "delta"; text: string }
  | { type: "done"; model: string }
  | { type: "error"; message: string };

export async function* chatStream(payload: {
  model_key: string;
  messages: { role: string; content: string }[];
  session_id?: number | null;
  temperature?: number;
}): AsyncGenerator<ChatStreamEvent> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = authToken.get();
  if (t) headers["Authorization"] = `Bearer ${t}`;

  const res = await fetch("/api/chat/stream", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.body) {
    let msg = `连接失败（${res.status}）`;
    try {
      const d = await res.json();
      if (d?.detail) msg = d.detail;
    } catch {
      /* ignore */
    }
    yield { type: "error", message: msg };
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try {
        yield JSON.parse(line.slice(6)) as ChatStreamEvent;
      } catch {
        /* ignore malformed event */
      }
    }
  }
}
