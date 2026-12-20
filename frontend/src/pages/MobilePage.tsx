import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Ban,
  Check,
  Clapperboard,
  FileText,
  ImageIcon,
  Inbox,
  Loader2,
  Mic,
  MicOff,
  Monitor,
  Moon,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Smartphone,
  Sun,
  ThumbsDown,
  ThumbsUp,
  Video,
  WifiOff,
  X,
} from "lucide-react";
import { api, thumbUrl } from "../api";
import Lightbox from "../components/Lightbox";
import { Modal, StatusBadge, formatTime, isDone, isRunning } from "../components/common";
import { useToast } from "../components/Toast";
import { useVoiceInput } from "../voice";
import type { Project, ShotRow, ShotTable, Task } from "../types";

type Tab = "inbox" | "review";

const KIND_LABEL: Record<string, string> = {
  image: "图片",
  video: "视频",
  text: "文档",
  workflow: "工作流",
  audio: "音频",
};

const SHOT_STATUS: Record<string, string> = {
  pending: "待审",
  approved: "已采用",
  rejected: "已退回",
};

type Viewer = { url: string; kind: string; label: string };

/** 安装提示事件（Chromium 系独有，Safari 不派发）。 */
type InstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice?: Promise<{ outcome: "accepted" | "dismissed" }>;
};

/**
 * 手机轻模式：只做「收片 / 预览 / 审片」三件事。
 *
 * 刻意不把画布搬进来：手机上是碎片时间，用户要的是「看一眼新出的片子、
 * 点一下采用/退回、必要时重跑一次」，而不是在触屏上拖节点。
 * 所有动作都走 `api.ts` 里已有的接口（任务列表/重试/取消、镜头表/审核/选片），
 * 不改后端契约；语音只是搜索框的另一种输入方式，不可用时可直接打字。
 */
export default function MobilePage({
  theme,
  onToggleTheme,
  onExit,
}: {
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onExit: () => void;
}) {
  const toast = useToast();
  const [tab, setTab] = useState<Tab>("inbox");
  const [online, setOnline] = useState(() => navigator.onLine);
  const [standalone] = useState(
    () => window.matchMedia?.("(display-mode: standalone)").matches ?? false
  );
  const [installEvt, setInstallEvt] = useState<InstallPromptEvent | null>(null);
  const [query, setQuery] = useState("");

  // ---- 收片 ----
  const [kind, setKind] = useState(""); // "" = 全部
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [tasksLoading, setTasksLoading] = useState(false);
  const [tasksError, setTasksError] = useState<string | null>(null);
  const [retryTask, setRetryTask] = useState<Task | null>(null);
  const [busyTask, setBusyTask] = useState<number | null>(null);

  // ---- 审片 ----
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [projectId, setProjectId] = useState<number | null>(null);
  const [shots, setShots] = useState<ShotTable | null>(null);
  const [shotsLoading, setShotsLoading] = useState(false);
  const [shotsError, setShotsError] = useState<string | null>(null);
  const [busyShot, setBusyShot] = useState<string | null>(null);
  /** 刚点开预览的那一条（「用这条」以它为准，避免手滑即定稿） */
  const [chosen, setChosen] = useState<Record<string, number>>({});

  const [viewer, setViewer] = useState<Viewer | null>(null);

  const voice = useVoiceInput(setQuery);

  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);

  useEffect(() => {
    const onPrompt = (e: Event) => {
      e.preventDefault();
      setInstallEvt(e as InstallPromptEvent);
    };
    window.addEventListener("beforeinstallprompt", onPrompt);
    return () => window.removeEventListener("beforeinstallprompt", onPrompt);
  }, []);

  // ---------------- 收片 ----------------

  const loadTasks = useCallback(async (k = kind) => {
    setTasksLoading(true);
    setTasksError(null);
    try {
      setTasks(await api.listTasks(k || undefined, 40));
    } catch (e) {
      setTasksError(e instanceof Error ? e.message : "任务列表加载失败");
    } finally {
      setTasksLoading(false);
    }
  }, [kind]);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  // 有任务在跑时轻量轮询：手机上没人会去点「刷新」，但会盯着「出片了吗」
  const anyRunning = Boolean(tasks?.some((t) => isRunning(t.status)));
  useEffect(() => {
    if (!anyRunning) return;
    const timer = window.setInterval(() => void loadTasks(), 8000);
    return () => window.clearInterval(timer);
  }, [anyRunning, loadTasks]);

  // ---------------- 审片 ----------------

  const loadProjects = useCallback(async () => {
    try {
      const list = await api.listProjects();
      setProjects(list);
      setShotsError(null);
      setProjectId((prev) => prev ?? (list.find((p) => p.canvas_ready) ?? list[0])?.id ?? null);
    } catch (e) {
      setProjects([]);
      setShotsError(e instanceof Error ? e.message : "画布列表加载失败");
    }
  }, []);

  useEffect(() => {
    if (tab !== "review" || projects !== null) return;
    void loadProjects();
  }, [tab, projects, loadProjects]);

  const loadShots = useCallback(async (id: number) => {
    setShotsLoading(true);
    setShotsError(null);
    try {
      setShots(await api.listShots(id));
    } catch (e) {
      setShots(null);
      setShotsError(e instanceof Error ? e.message : "镜头表加载失败");
    } finally {
      setShotsLoading(false);
    }
  }, []);

  useEffect(() => {
    setShots(null);
    setChosen({});
    if (!projectId) return;
    void loadShots(projectId);
  }, [projectId, loadShots]);

  // ---------------- 动作 ----------------

  const cancelTask = async (task: Task) => {
    setBusyTask(task.id);
    try {
      await api.cancelTask(task.id);
      toast.success("已取消");
      await loadTasks();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "取消失败");
    } finally {
      setBusyTask(null);
    }
  };

  const doRetry = async () => {
    const task = retryTask;
    if (!task) return;
    setRetryTask(null);
    setBusyTask(task.id);
    try {
      await api.retryTask(task.id);
      toast.success("已按原参数重新排队");
      await loadTasks();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "重跑失败");
    } finally {
      setBusyTask(null);
    }
  };

  const markShot = async (shot: ShotRow, status: "approved" | "rejected") => {
    if (!projectId) return;
    const key = `${shot.shotId}:${status}`;
    setBusyShot(key);
    try {
      await api.setShotStatus(projectId, shot.shotId, status);
      toast.success(status === "approved" ? `镜 ${shot.no} 已采用` : `镜 ${shot.no} 已退回`);
      await loadShots(projectId);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "审核状态没保存");
    } finally {
      setBusyShot(null);
    }
  };

  const pickTake = async (shot: ShotRow, assetId: number | null) => {
    if (!projectId) return;
    setBusyShot(`${shot.shotId}:pick`);
    try {
      await api.setShotPick(projectId, shot.shotId, assetId);
      toast.success(assetId ? `镜 ${shot.no} 已定稿这一条` : `镜 ${shot.no} 已取消选片`);
      await loadShots(projectId);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "选片没保存");
    } finally {
      setBusyShot(null);
    }
  };

  const askInstall = async () => {
    if (!installEvt) return;
    try {
      await installEvt.prompt();
      await installEvt.userChoice;
    } finally {
      setInstallEvt(null);
    }
  };

  // ---------------- 过滤 ----------------

  const q = query.trim().toLowerCase();
  const filteredTasks = useMemo(
    () =>
      (tasks ?? []).filter(
        (t) =>
          !q ||
          t.prompt.toLowerCase().includes(q) ||
          t.model.toLowerCase().includes(q) ||
          KIND_LABEL[t.kind]?.includes(q)
      ),
    [tasks, q]
  );

  const filteredShots = useMemo(
    () =>
      (shots?.shots ?? []).filter(
        (s) =>
          !q ||
          s.no.includes(q) ||
          s.heading.toLowerCase().includes(q) ||
          s.dialogue.toLowerCase().includes(q)
      ),
    [shots, q]
  );

  return (
    <div className="mobile-shell">
      <header className="mobile-head">
        <div className="mobile-brand">
          <span className="mobile-logo">马</span>
          <div className="mobile-brand-text">
            <b>小马AI工坊</b>
            <span>收片 · 审片</span>
          </div>
        </div>
        <div className="mobile-head-actions">
          <button
            className="mobile-icon-btn"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "切到浅色模式" : "切到深色模式"}
            title={theme === "dark" ? "浅色模式" : "深色模式"}
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <button className="mobile-icon-btn mobile-exit" onClick={onExit} title="回到桌面版">
            <Monitor size={18} />
            <span>桌面版</span>
          </button>
        </div>
      </header>

      {!online && (
        <div className="mobile-notice">
          <WifiOff size={16} />
          当前离线：已经加载过的内容还能看，新片子要等联网
        </div>
      )}

      {installEvt && !standalone && (
        <div className="mobile-notice install">
          <Smartphone size={16} />
          <span>装到主屏，收片更快</span>
          <button className="btn btn-sm" onClick={() => void askInstall()}>
            安装
          </button>
          <button className="mobile-notice-x" onClick={() => setInstallEvt(null)} aria-label="暂不安装">
            <X size={14} />
          </button>
        </div>
      )}

      <div className="mobile-body">
        <div className="mobile-search">
          <Search size={17} />
          <input
            className="mobile-search-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tab === "inbox" ? "搜提示词、模型…" : "搜镜号、画面、台词…"}
            aria-label="搜索"
          />
          {query && (
            <button className="mobile-search-clear" onClick={() => setQuery("")} aria-label="清空" title="清空">
              <X size={15} />
            </button>
          )}
          <button
            className={`mobile-mic ${voice.listening ? "on" : ""}`}
            onClick={voice.toggle}
            disabled={!voice.supported}
            title={
              voice.supported
                ? voice.listening
                  ? "停止语音输入"
                  : "用语音输入搜索词"
                : "当前浏览器不支持语音输入，可直接打字"
            }
            aria-label="语音输入"
          >
            {voice.listening ? <MicOff size={17} /> : <Mic size={17} />}
          </button>
        </div>
        {voice.error && <div className="mobile-voice-hint">{voice.error}</div>}

        {tab === "inbox" ? (
          <>
            <div className="mobile-filter">
              {[
                ["", "全部"],
                ["video", "视频"],
                ["image", "图片"],
              ].map(([value, label]) => (
                <button
                  key={value || "all"}
                  className={`mobile-chip ${kind === value ? "active" : ""}`}
                  onClick={() => setKind(value)}
                >
                  {label}
                </button>
              ))}
              <button
                className="mobile-chip refresh"
                onClick={() => void loadTasks()}
                disabled={tasksLoading}
              >
                {tasksLoading ? <Loader2 size={13} className="spin-ic" /> : <RefreshCw size={13} />}
                刷新
              </button>
            </div>

            {tasksError && <div className="mobile-error">{tasksError}</div>}

            {tasks === null && tasksLoading && (
              <div className="mobile-loading">
                <span className="spinner" />
                正在收片…
              </div>
            )}

            {tasks !== null && filteredTasks.length === 0 && (
              <div className="mobile-empty">
                <Inbox size={30} />
                <b>{q ? "没有匹配的片子" : "还没有收到片子"}</b>
                <span>{q ? "换个词，或清空搜索" : "去画布或生成页跑一条，成片会出现在这里"}</span>
              </div>
            )}

            {filteredTasks.map((task) => {
              const asset = task.assets[0];
              const running = isRunning(task.status);
              const done = isDone(task.status);
              const busy = busyTask === task.id;
              const previewKind = asset ? asset.kind || task.kind : "";
              // 文稿类产物没有可看的画面：给一个坏掉的 <img> 不如老实说「不能预览」
              const canPreview = Boolean(asset) && ["image", "video", "audio"].includes(previewKind);
              const openViewer = () => {
                if (!asset || !canPreview) return;
                setViewer({
                  url: asset.url,
                  kind: previewKind,
                  label: `${KIND_LABEL[task.kind] ?? task.kind}预览`,
                });
              };
              return (
                <article className="mobile-task" key={task.id}>
                  <button
                    className="mobile-thumb"
                    onClick={openViewer}
                    disabled={!canPreview}
                    aria-label={canPreview ? "预览产物" : "暂不支持预览"}
                  >
                    {asset && (task.kind === "image" || task.kind === "video") ? (
                      <img src={thumbUrl(asset.url, 480)} alt="" loading="lazy" />
                    ) : (
                      <span className="mobile-thumb-icon">
                        {task.kind === "image" ? (
                          <ImageIcon size={22} />
                        ) : task.kind === "video" ? (
                          <Video size={22} />
                        ) : (
                          <FileText size={22} />
                        )}
                      </span>
                    )}
                    {task.kind === "video" && asset && (
                      <span className="mobile-thumb-play">
                        <Play size={16} fill="currentColor" />
                      </span>
                    )}
                  </button>

                  <div className="mobile-task-body">
                    <div className="mobile-task-meta">
                      <StatusBadge status={task.status} />
                      <span className="mobile-kind">{KIND_LABEL[task.kind] ?? task.kind}</span>
                      <span className="mobile-time">{formatTime(task.created_at)}</span>
                    </div>
                    <p className="mobile-prompt" title={task.prompt}>
                      {task.prompt || "（没有提示词）"}
                    </p>
                    {running && (
                      <div className="mobile-progress" title={`进度 ${task.progress}%`}>
                        <i style={{ width: `${Math.max(4, Math.min(100, task.progress))}%` }} />
                      </div>
                    )}
                    {task.error && <div className="mobile-task-error">{task.error}</div>}
                    <div className="mobile-actions">
                      {running ? (
                        <button
                          className="btn btn-sm btn-ghost"
                          onClick={() => void cancelTask(task)}
                          disabled={busy}
                        >
                          <Ban size={14} />
                          取消
                        </button>
                      ) : (
                        <button
                          className="btn btn-sm btn-ghost"
                          onClick={() => setRetryTask(task)}
                          disabled={busy}
                        >
                          <RotateCcw size={14} />
                          重跑
                        </button>
                      )}
                      {done && canPreview && (
                        <button className="btn btn-sm btn-ghost" onClick={openViewer}>
                          <Play size={14} />
                          看片
                        </button>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </>
        ) : (
          <>
            <div className="mobile-project">
              <label htmlFor="m-project">画布</label>
              <select
                id="m-project"
                className="select"
                value={projectId ?? ""}
                onChange={(e) => setProjectId(e.target.value ? Number(e.target.value) : null)}
                disabled={!projects || projects.length === 0}
              >
                {!projects || projects.length === 0 ? (
                  <option value="">还没有画布</option>
                ) : (
                  projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))
                )}
              </select>
              <button
                className="mobile-chip refresh"
                onClick={() => (projectId ? void loadShots(projectId) : void loadProjects())}
                disabled={shotsLoading}
              >
                {shotsLoading ? <Loader2 size={13} className="spin-ic" /> : <RefreshCw size={13} />}
                刷新
              </button>
            </div>

            {shotsError && <div className="mobile-error">{shotsError}</div>}

            {shotsLoading && shots === null && (
              <div className="mobile-loading">
                <span className="spinner" />
                正在读镜头表…
              </div>
            )}

            {!projectId && projects !== null && (
              <div className="mobile-empty">
                <Clapperboard size={30} />
                <b>还没有可审的画布</b>
                <span>先在桌面版建一张画布并跑出逐镜视频</span>
              </div>
            )}

            {shots !== null && filteredShots.length === 0 && (
              <div className="mobile-empty">
                <Clapperboard size={30} />
                <b>{q ? "没有匹配的镜头" : "这张画布还没有镜头"}</b>
                <span>{q ? "换个词，或清空搜索" : "逐镜节点跑过之后，镜头会出现在这里"}</span>
              </div>
            )}

            {filteredShots.map((shot) => {
              const status = SHOT_STATUS[shot.status] ?? shot.status;
              const picked = shot.pickedAssetId ?? null;
              const choice = chosen[shot.shotId] ?? picked;
              const canPick = choice !== null && choice !== picked;
              const picking = busyShot === `${shot.shotId}:pick`;
              return (
                <article className="mobile-shot" key={shot.shotId}>
                  <div className="mobile-shot-head">
                    <b>镜 {shot.no}</b>
                    <span className={`mobile-shot-state ${shot.status}`}>{status}</span>
                    {picked !== null && <span className="mobile-shot-picked">已定稿</span>}
                  </div>
                  {shot.heading && <p className="mobile-shot-heading">{shot.heading}</p>}
                  {shot.dialogue && <p className="mobile-shot-dialogue">「{shot.dialogue}」</p>}

                  {shot.videos.length === 0 ? (
                    <div className="mobile-shot-empty">这一镜还没出片</div>
                  ) : (
                    <div className="mobile-takes">
                      {shot.videos.map((take, i) => (
                        <button
                          key={take.id}
                          className={`mobile-take ${
                            choice === take.id ? "chosen" : ""
                          } ${picked === take.id ? "picked" : ""}`}
                          onClick={() => {
                            setChosen((prev) => ({ ...prev, [shot.shotId]: take.id }));
                            setViewer({ url: take.url, kind: take.kind || "video", label: `镜 ${shot.no} 第 ${i + 1} 条` });
                          }}
                          aria-label={`预览第 ${i + 1} 条`}
                        >
                          <img src={thumbUrl(take.url, 360)} alt="" loading="lazy" />
                          <span className="mobile-take-play">
                            <Play size={14} fill="currentColor" />
                          </span>
                          {picked === take.id && (
                            <span className="mobile-take-done">
                              <Check size={12} />
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="mobile-actions wrap">
                    <button
                      className="btn btn-sm btn-ghost"
                      onClick={() => void markShot(shot, "approved")}
                      disabled={busyShot === `${shot.shotId}:approved` || shot.status === "approved"}
                    >
                      <ThumbsUp size={14} />
                      采用
                    </button>
                    <button
                      className="btn btn-sm btn-ghost"
                      onClick={() => void markShot(shot, "rejected")}
                      disabled={busyShot === `${shot.shotId}:rejected` || shot.status === "rejected"}
                    >
                      <ThumbsDown size={14} />
                      退回
                    </button>
                    {canPick && (
                      <button
                        className="btn btn-sm btn-primary"
                        onClick={() => void pickTake(shot, choice)}
                        disabled={picking}
                      >
                        {picking ? <Loader2 size={14} className="spin-ic" /> : <Check size={14} />}
                        用这条
                      </button>
                    )}
                    {picked !== null && (
                      <button
                        className="btn btn-sm btn-ghost"
                        onClick={() => void pickTake(shot, null)}
                        disabled={picking}
                      >
                        取消定稿
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </>
        )}
      </div>

      <nav className="mobile-tabs" aria-label="移动端导航">
        <button
          className={`mobile-tab ${tab === "inbox" ? "active" : ""}`}
          onClick={() => setTab("inbox")}
        >
          <Inbox size={20} />
          <span>收片</span>
        </button>
        <button
          className={`mobile-tab ${tab === "review" ? "active" : ""}`}
          onClick={() => setTab("review")}
        >
          <Clapperboard size={20} />
          <span>审片</span>
        </button>
      </nav>

      {viewer && (
        <Lightbox url={viewer.url} kind={viewer.kind} onClose={() => setViewer(null)} />
      )}

      {retryTask && (
        <Modal
          title="重新生成？"
          onClose={() => setRetryTask(null)}
          footer={
            <>
              <button className="btn btn-ghost" onClick={() => setRetryTask(null)}>
                先不跑
              </button>
              <button className="btn btn-primary" onClick={() => void doRetry()}>
                重跑一次
              </button>
            </>
          }
        >
          <p className="mobile-confirm-text">
            会按这条任务原来的参数再派一次，<b>会再消耗一次模型调用</b>。
          </p>
          <div className="mobile-confirm-quote">{retryTask.prompt || "（没有提示词）"}</div>
        </Modal>
      )}
    </div>
  );
}
