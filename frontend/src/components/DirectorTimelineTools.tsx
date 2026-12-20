import { useEffect, useRef, useState } from "react";
import { ArrowDownToLine, CheckSquare, RotateCcw, X } from "lucide-react";
import { api, directorExport } from "../api";
import type {
  Asset,
  CanvasTimeline,
  CanvasTimelineItem,
  DirectorExportFormat,
  Project,
  Task,
  TimelineRemakeResult,
} from "../types";
import { isDone, isRunning, Spinner } from "./common";
import { useToast } from "./Toast";

/** 把接口回的 blob 存成文件（走 Blob：`<a href>` 带不上 Authorization） */
function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/**
 * 导出时间线工程（fcpxml / otio）。
 *
 * 为什么值得单独一块：导演台能把片子剪出来，但「接着细剪」是在别的软件里做的
 * （FCP / 剪映 / DaVinci）。导出时间线工程就是把「哪几段、什么顺序」交出去，
 * 而不是把成片再转一遍码——转码会掉画质，而这里一个像素都不动。
 *
 * 时间线上的每一段在资产库里本来就是**切好的整段**，所以 clips 只报 `asset_id`，
 * 入出点省略（省略 = 整段），不自己编一组 0 到 duration 的数。
 *
 * 帧率给的是常见整数档：工程是 24 / 25 / 60 帧就选对应的那一档，传过去的必须是那个整数
 * （一律按 30 写，导回 FCP 时时间码会对不上）。
 */
const FPS_OPTIONS = [24, 25, 30, 50, 60] as const;

export function DirectorExportPanel({ clips }: { clips: Asset[] }) {
  const toast = useToast();
  const [format, setFormat] = useState<DirectorExportFormat>("fcpxml");
  // 默认 30：AI 生成的片子大多是 24 / 30，最常见的默认值给 30
  const [fps, setFps] = useState<number>(30);
  const [name, setName] = useState("时间线");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const run = async () => {
    if (busy || clips.length === 0) return;
    setBusy(true);
    setProblem("");
    try {
      const { blob, filename } = await directorExport({
        format,
        clips: clips.map((c) => ({ asset_id: c.id })),
        // 只发整数：契约里 fps 是整数帧率，24 / 25 / 60 的工程要传它自己那一档
        fps: Math.round(fps) || undefined,
        name: name.trim() || undefined,
      });
      saveBlob(blob, filename);
      toast.success(`已导出 ${filename}`);
    } catch (e) {
      // 400（时间线为空 / 入点超片长 / 出点不晚于入点 / 源文件不在）与
      // 404（片段不存在或不是视频）都带一句能直接看的话，原样摆出来
      setProblem(e instanceof Error ? e.message : "导出失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dir-export">
      <div className="section-label">导出时间线工程</div>
      <div className="director-transition-row">
        <label className="field">
          <span>格式</span>
          <select
            className="select"
            value={format}
            onChange={(e) => setFormat(e.target.value as DirectorExportFormat)}
          >
            <option value="fcpxml">FCPXML（Final Cut Pro）</option>
            <option value="otio">OTIO（OpenTimelineIO）</option>
          </select>
          <span className="field-hint">给别的剪辑软件接着剪用的，不是成片文件</span>
        </label>
        <label className="field">
          <span>工程名</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="时间线" />
          <span className="field-hint">也是下载下来的文件名</span>
        </label>
        <label className="field">
          <span>帧率</span>
          <select className="select" value={fps} onChange={(e) => setFps(Number(e.target.value))}>
            {FPS_OPTIONS.map((v) => (
              <option key={v} value={v}>
                {v} fps
              </option>
            ))}
          </select>
          <span className="field-hint">
            按工程实际帧率选（24 / 25 / 60 的就选那一档）；只写时间基，不改画面
          </span>
        </label>
      </div>
      <div className="dir-export-foot">
        <span className="muted">
          导出时间线上这 {clips.length} 段（整段、按现在的顺序），<b>不重新编码</b>。
        </span>
        <button
          className="btn btn-ghost btn-sm"
          disabled={busy || clips.length === 0}
          onClick={() => void run()}
        >
          {busy ? <Spinner /> : <ArrowDownToLine size={14} />}
          {busy ? "导出中…" : "导出"}
        </button>
      </div>
      {problem && <div className="director-merge-warn">{problem}</div>}
    </div>
  );
}

/* ---------------- 选段重拍 ---------------- */

function pct(v: number, total: number): string {
  if (!(total > 0)) return "0%";
  return `${Math.min(100, Math.max(0, (v / total) * 100))}%`;
}

/** 起止两位小数，够对得上画面（再细的零点零几秒肉眼也分不出来） */
function sec(v: number): string {
  return v.toFixed(2);
}

/**
 * 成片时间轴上的「选段重拍」。
 *
 * 为什么是拖选而不是填镜号：用户手上只有一条**成片**——他看见的是「第 12 秒那一段不对」，
 * 不是「第 7 镜不对」。所以这里让他直接在时间轴上划过那段，由后端算出压在这一段上的镜头，
 * 前端只把「压到的是哪几镜」摆出来给他确认。
 *
 * 三条口径：
 * 1. **区间以成片时间轴为准**（接口回来的 start/end 就是成片上的秒数），不是源片入出点。
 * 2. **只重跑命中的镜头**，其余不动——所以命中列表必须先看见，再点确认。
 * 3. **已派发的任务要能看进度**：任务中心是另一个页面，这里就地轮询，跑完/失败都说清楚。
 */
export function TimelineRemakePanel({ onNavigate }: { onNavigate?: (route: string) => void }) {
  const toast = useToast();
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<number | null>(null);
  const [timeline, setTimeline] = useState<CanvasTimeline | null>(null);
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState("");
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const [remaking, setRemaking] = useState(false);
  const [result, setResult] = useState<TimelineRemakeResult | null>(null);
  const [tasks, setTasks] = useState<Record<number, Task>>({});

  const barRef = useRef<HTMLDivElement>(null);
  /** 拖选的起点（成片秒数）。用 ref 是因为 pointermove 读的是最新的那个数 */
  const dragFrom = useRef<number | null>(null);
  const tasksRef = useRef<Record<number, Task>>({});
  tasksRef.current = tasks;

  useEffect(() => {
    api
      .listProjects()
      .then((list) => {
        const rows = Array.isArray(list) ? list : [];
        setProjects(rows);
        // 只有一个画布时就不必让用户再选一次
        if (rows.length === 1) setProjectId(rows[0].id);
      })
      .catch(() => setProjects([]));
  }, []);

  const load = async (id: number) => {
    setLoading(true);
    setProblem("");
    setTimeline(null);
    setRange(null);
    setResult(null);
    setTasks({});
    try {
      // 不带 film_node_id / task_id：用这个画布**最近的一条成片**
      const data = await api.canvasTimeline(id);
      setTimeline(data);
    } catch (e) {
      // 「这个画布还没有成片」是常态，不是故障：原样显示后端那句话
      setProblem(e instanceof Error ? e.message : "读取成片时间轴失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (projectId) void load(projectId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // 派发出去的任务就地轮询：跑完 / 失败都说一声，不必去任务中心才知道
  const taskKey = result ? result.taskIds.join(",") : "";
  useEffect(() => {
    if (!result || result.taskIds.length === 0) return;
    let alive = true;
    const ids = result.taskIds;
    const tick = async () => {
      const rows = await Promise.all(ids.map((id) => api.getTask(id).catch(() => null)));
      if (!alive) return;
      setTasks((prev) => {
        const next = { ...prev };
        rows.forEach((t) => {
          if (t) next[t.id] = t;
        });
        return next;
      });
    };
    void tick();
    const timer = setInterval(() => {
      const settled = ids.every((id) => {
        const t = tasksRef.current[id];
        return t && !isRunning(t.status);
      });
      if (settled) {
        clearInterval(timer);
        return;
      }
      void tick();
    }, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskKey]);

  const duration = timeline?.duration ?? 0;

  const hitsOf = (r: { start: number; end: number } | null): CanvasTimelineItem[] => {
    if (!timeline || !r) return [];
    // 压到就算：区间与镜头的成片区间有交叠（半点接触不算，免得边界上的镜头被重复重拍）
    return timeline.items.filter((it) => it.end > r.start + 0.001 && it.start < r.end - 0.001);
  };
  const hits = hitsOf(range);
  const hitIds = new Set(hits.map((h) => h.shotId));

  const posFromEvent = (e: React.PointerEvent): number => {
    const rect = barRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || duration <= 0) return 0;
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    return ratio * duration;
  };

  const begin = (e: React.PointerEvent) => {
    if (!timeline) return;
    const t = posFromEvent(e);
    dragFrom.current = t;
    setRange({ start: t, end: t });
    // 拖出时间轴外面再松手也要收得到（不然区间会跟着鼠标乱跑）
    try {
      (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    } catch {
      /* 指针已经没了就算了 */
    }
  };

  const move = (e: React.PointerEvent) => {
    if (dragFrom.current == null) return;
    const t = posFromEvent(e);
    const from = dragFrom.current;
    setRange({ start: Math.min(from, t), end: Math.max(from, t) });
  };

  const finish = () => {
    if (dragFrom.current == null) return;
    dragFrom.current = null;
    // 点一下（没有划出距离）等于「清掉区间」，不要留一段 0.01 秒的选框
    setRange((prev) => (prev && prev.end - prev.start >= 0.05 ? prev : null));
  };

  /** 数字输入：两端随便填，提交时再判「终点要晚于起点」 */
  const setEdge = (which: "start" | "end", v: number) => {
    const value = Math.max(0, Math.min(duration, Number.isFinite(v) ? v : 0));
    setRange((prev) => {
      const base = prev ?? { start: 0, end: duration };
      return which === "start" ? { ...base, start: value } : { ...base, end: value };
    });
  };

  const remake = async () => {
    if (!timeline || !projectId || !range || remaking) return;
    if (!(range.end > range.start)) {
      setProblem("终点要晚于起点");
      return;
    }
    if (hits.length === 0) {
      setProblem("这一段没有压到任何镜头：换个区间，或把两侧放宽一点");
      return;
    }
    setRemaking(true);
    setProblem("");
    try {
      const r = await api.remakeTimeline(projectId, {
        start: range.start,
        end: range.end,
        // `node_id`（按镜补跑实际执行的逐镜节点）**不传**：后端会按「逐镜视频 → 分镜图」
        // 自己挑。传成片节点是错的——那会让每个命中镜头派一条整片合成任务。
        // 真要显式指定，只能取 `/canvas/{id}/shots` 的 videoNodeId（其次 imageNodeId）。
        filmNodeId: timeline.filmNodeId,
      });
      setResult(r);
      setTasks({});
      toast.success(`已派发 ${r.taskCount} 个镜头重拍，跑完这里会显示结果`);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "重拍失败");
    } finally {
      setRemaking(false);
    }
  };

  return (
    <div className="card tline-panel">
      <div className="card-title-sm">成片时间轴 · 选段重拍</div>

      <div className="tline-head">
        <select
          className="select"
          value={projectId ?? ""}
          onChange={(e) => setProjectId(e.target.value ? Number(e.target.value) : null)}
          aria-label="选画布"
        >
          <option value="">选一个画布…</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button
          className="btn btn-ghost btn-sm"
          disabled={!projectId || loading}
          onClick={() => projectId && void load(projectId)}
          title="重新读一次成片时间轴"
        >
          {loading ? <Spinner /> : <RotateCcw size={13} />}
          刷新
        </button>
      </div>

      <div className="canvas-float-hint">
        在下面这条时间轴上<b>划过一段</b>（或在右边填起止秒数），这里会列出压在这一段上的镜头；
        确认之后<b>只重跑这几镜</b>，其余镜头不动。
      </div>

      {problem && <div className="director-merge-warn">{problem}</div>}

      {loading && !timeline && (
        <div className="subrm-loading">
          <Spinner /> 正在读成片时间轴…
        </div>
      )}

      {timeline && (
        <>
          <div className="tline-meta">
            <span>
              成片 <b>{sec(timeline.duration)}s</b> · {timeline.items.length} 镜
            </span>
            <span className="muted">
              转场 {timeline.transition || "cut"}
              {timeline.transitionSeconds ? ` · ${timeline.transitionSeconds}s` : ""}
            </span>
          </div>

          {timeline.items.length === 0 ? (
            <div className="tline-empty">这条成片里还没有镜头。</div>
          ) : (
            <>
              <div
                className="tline"
                ref={barRef}
                role="group"
                aria-label="成片时间轴：按住并划过一段，选中要重拍的区间（也可以直接在下面填起止秒数）"
                onPointerDown={begin}
                onPointerMove={move}
                onPointerUp={finish}
                onPointerCancel={finish}
                title="按住并划过一段，选中要重拍的区间"
              >
                {timeline.items.map((it) => (
                  <span
                    key={`${it.shotId}-${it.index}`}
                    className={`tline-seg${hitIds.has(it.shotId) ? " hit" : ""}`}
                    style={{ left: pct(it.start, duration), width: pct(it.end - it.start, duration) }}
                    title={`${it.shotNo || `第 ${it.index + 1} 镜`} · ${sec(it.start)}s–${sec(it.end)}s`}
                  >
                    <em>{it.shotNo || it.index + 1}</em>
                  </span>
                ))}
                {range && (
                  <span
                    className="tline-sel"
                    style={{ left: pct(range.start, duration), width: pct(range.end - range.start, duration) }}
                  />
                )}
              </div>
              <div className="tline-scale">
                <span>0s</span>
                <span>{sec(duration)}s</span>
              </div>

              <div className="tline-row">
                <label className="field">
                  <span>起点（秒）</span>
                  <input
                    className="input"
                    type="number"
                    step={0.1}
                    min={0}
                    max={duration}
                    value={range ? Number(range.start.toFixed(2)) : ""}
                    onChange={(e) => setEdge("start", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  <span>终点（秒）</span>
                  <input
                    className="input"
                    type="number"
                    step={0.1}
                    min={0}
                    max={duration}
                    value={range ? Number(range.end.toFixed(2)) : ""}
                    onChange={(e) => setEdge("end", Number(e.target.value))}
                  />
                </label>
                <button className="btn btn-ghost btn-sm" onClick={() => setRange({ start: 0, end: duration })}>
                  整段
                </button>
                <button className="btn btn-ghost btn-sm" onClick={() => setRange(null)} disabled={!range}>
                  <X size={13} /> 清空
                </button>
              </div>

              <div className="tline-hits">
                <div className="tline-hits-head">
                  压在这一段上的镜头（{hits.length}）
                  {range && (
                    <span className="muted">
                      {sec(range.start)}s – {sec(range.end)}s
                    </span>
                  )}
                </div>
                {hits.length === 0 ? (
                  <div className="muted tline-hint">还没选到镜头：在时间轴上划一下，或填一个区间。</div>
                ) : (
                  <div className="tline-hit-list">
                    {hits.map((h) => (
                      <span key={h.shotId} className="tline-hit">
                        <em>{h.shotNo || `第 ${h.index + 1} 镜`}</em>
                        <span className="muted">
                          {sec(h.start)}–{sec(h.end)}s
                        </span>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <button
                className="btn btn-primary btn-block"
                disabled={remaking || hits.length === 0}
                onClick={() => void remake()}
              >
                {remaking ? <Spinner light /> : <CheckSquare size={15} />}
                {remaking ? "正在派发…" : `确认重拍（${hits.length} 镜）`}
              </button>
            </>
          )}
        </>
      )}

      {result && (
        <div className="tline-result">
          <div className="tline-result-head">
            已派发 {result.taskCount} 个任务
            {result.runId && <span className="muted"> · run {result.runId.slice(0, 8)}</span>}
            {onNavigate && (
              <button className="btn btn-ghost btn-xs" onClick={() => onNavigate("tasks")}>
                去任务中心
              </button>
            )}
          </div>
          {result.shots.map((s) => (
            <div key={s.shotId} className="tline-result-row">
              <span className="tline-hit-name">{s.no || s.shotId}</span>
              <span className="muted">
                {sec(s.start)}–{sec(s.end)}s
              </span>
            </div>
          ))}
          {/* 任务与镜头是两条清单：接口只给了一批 taskIds，前端不假设「第 i 个任务就是第 i 镜」 */}
          {result.taskIds.length > 0 && (
            <div className="tline-result-tasks">
              {result.taskIds.map((id) => {
                const task = tasks[id];
                const label = !task
                  ? "排队中"
                  : isDone(task.status)
                    ? "已完成"
                    : task.status === "failed"
                      ? "失败"
                      : "进行中";
                const cls = !task
                  ? "badge-primary"
                  : isDone(task.status)
                    ? "badge-success"
                    : task.status === "failed"
                      ? "badge-danger"
                      : "badge-primary";
                return (
                  <span key={id} className="tline-task">
                    <span className="muted">#{id}</span>
                    <span className={`badge ${cls}`}>{label}</span>
                  </span>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
