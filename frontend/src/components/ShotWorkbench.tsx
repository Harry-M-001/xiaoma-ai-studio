import { useEffect, useState } from "react";
import { Check, Clapperboard, Film, Play, RotateCcw, X } from "lucide-react";
import { api, thumbUrl } from "../api";
import type { ShotRow, ShotTable } from "../types";
import { Empty, Modal, Spinner } from "./common";
import { useToast } from "./Toast";

const STATUS_LABEL: Record<string, string> = {
  pending: "待审",
  approved: "已通过",
  rejected: "已驳回",
};

/**
 * 镜头工作台（首版）。
 *
 * 它是**现有数据的视图**，不是又一条流水线：身份、首帧、视频候选、对白都来自
 * 已有的项目镜头表与任务产物；这一版只补三件事——稳定 shot_id、审核状态、按镜补跑。
 * 「送往导演台」仍走导演台自己的选片与合并，这里不另造一套排序与导出。
 */
export default function ShotWorkbench({
  projectId,
  onClose,
  onSendToDirector,
  onPicked,
}: {
  projectId: number;
  onClose: () => void;
  onSendToDirector: (assetIds: number[]) => void;
  /** 选片落库后通知画布：服务端画布已经变了（版本号 +1），本地那份要跟上 */
  onPicked?: (nodeId: string, shotNo: string, assetId: number | null, revision: number) => void;
}) {
  const toast = useToast();
  const [table, setTable] = useState<ShotTable | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  /** 只把「已通过」的镜头送进导演台：审过的先剪，没审的下次再说 */
  const [onlyApproved, setOnlyApproved] = useState(false);
  /** 表格筛选：只看未选片 / 未通过，12 镜以上时不用一行行找 */
  const [filter, setFilter] = useState<"all" | "unpicked" | "unapproved">("all");
  /** 正在改台词的那一镜（保存前只存在这里，不碰服务端） */
  const [editing, setEditing] = useState<{ shotId: string; text: string } | null>(null);
  /** 展开了全部候选的镜头（默认只摆前 3 条，补跑几次就会超过） */
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const toggleExpand = (shotId: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(shotId)) next.delete(shotId);
      else next.add(shotId);
      return next;
    });
  };

  const load = async () => {
    setTable(await api.listShots(projectId));
  };

  useEffect(() => {
    (async () => {
      try {
        await load();
      } catch (e) {
        toast.error(e instanceof Error ? e.message : "读取镜头失败");
      } finally {
        setLoading(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const rerun = async (shot: ShotRow) => {
    setBusy(shot.shotId);
    try {
      const nodeId = table?.videoNodeId || table?.imageNodeId || undefined;
      const r = await api.runShot(projectId, shot.shotId, nodeId);
      toast.success(`镜头 ${shot.no} 已补跑（${r.taskCount} 个任务）`);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "补跑失败");
    } finally {
      setBusy("");
    }
  };

  const review = async (shot: ShotRow, status: string) => {
    setBusy(shot.shotId);
    try {
      await api.setShotStatus(projectId, shot.shotId, status);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "保存审核状态失败");
    } finally {
      setBusy("");
    }
  };

  /** 选片：与画布「定稿」同一份数据，下游与成片读到的就是这一条 */
  const pick = async (shot: ShotRow, assetId: number | null) => {
    setBusy(shot.shotId);
    try {
      const r = await api.setShotPick(projectId, shot.shotId, assetId);
      // 选片改的是服务端画布：把新版本号与定稿同步给画布，别让下一次保存撞 409
      const nodeId = table?.videoNodeId;
      if (nodeId) onPicked?.(nodeId, shot.no, r.pickedAssetId, r.revision);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "选片失败");
    } finally {
      setBusy("");
    }
  };

  /** 改台词：字幕与配音读的都是这一份，所以改完不必重跑分镜 */
  const saveDialogue = async (shot: ShotRow) => {
    if (!editing) return;
    setBusy(shot.shotId);
    try {
      await api.setShotDialogue(projectId, shot.shotId, editing.text);
      setEditing(null);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "保存台词失败");
    } finally {
      setBusy("");
    }
  };

  /** 复原：回到分镜表里那一句（重解析时手改标记一并清掉） */
  const resetDialogue = async (shot: ShotRow) => {
    setBusy(shot.shotId);
    try {
      await api.setShotDialogue(projectId, shot.shotId, null);
      setEditing(null);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "复原台词失败");
    } finally {
      setBusy("");
    }
  };

  /**
   * 用所选重出成片：单跑画布上的成片节点。
   *
   * 成片读的就是画布上的定稿（`data.picks`），所以这里不用把选片再传一遍；
   * 本地 ffmpeg 合成，不调模型、不花钱，因此不做二次确认。
   */
  const rerunFilm = async () => {
    const filmId = table?.filmNodeId;
    if (!filmId) return;
    setBusy("film");
    try {
      await api.runCanvas(projectId, filmId);
      toast.success("已按所选镜头开始重出成片…");
      // 成片是本地合成，通常几十秒；给个明确结论，免得用户不知道回哪儿看
      const deadline = Date.now() + 180_000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000));
        const status = await api.canvasStatus(projectId);
        const node = status.nodes[filmId];
        if (!node) continue;
        if (node.status === "completed") {
          toast.success("成片已重出（画布上的成片节点）");
          return;
        }
        if (node.status === "failed") {
          toast.error(node.error || "成片失败，任务中心里能看原因");
          return;
        }
      }
      toast.error("成片还在合成，去任务中心看进度");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "重出成片失败");
    } finally {
      setBusy("");
    }
  };

  const shots = table?.shots ?? [];

  /**
   * 送导演台：**按镜号顺序**取每镜的成片——选过的用选的那条，没选过的用最新一条。
   * 没有视频的镜头跳过（在 footer 里说清跳了几镜），不拿空位去占时间线。
   * 勾了「只送已通过」就再按审核状态筛一遍：审核结果直接决定剪哪些，不用另外导出清单。
   */
  const planned = shots.map((s) => ({ shot: s, assetId: s.pickedAssetId ?? s.videos[0]?.id ?? 0 }));
  const usable = planned.filter((x) => x.assetId > 0);
  const sending = onlyApproved
    ? usable.filter((x) => x.shot.status === "approved")
    : usable;
  const sendable = sending.map((x) => x.assetId);
  const missing = planned.length - usable.length;
  const pickedCount = shots.filter((s) => s.pickedAssetId).length;
  const approvedCount = shots.filter((s) => s.status === "approved").length;
  const skippedByReview = usable.length - sending.length;
  /** 只是屏幕上的筛选：送导演台 / 重出成片仍然按全部镜头算 */
  const visibleShots = shots.filter((s) =>
    filter === "all"
      ? true
      : filter === "unpicked"
        ? !s.pickedAssetId
        : s.status !== "approved",
  );

  return (
    <Modal
      title="镜头工作台"
      onClose={onClose}
      wide
      footer={
        <>
          <span className="canvas-dialog-hint">
            {pickedCount > 0 ? `已选 ${pickedCount} 镜；` : ""}
            {missing > 0 ? `${missing} 镜还没有视频（会跳过）。` : ""}
            {onlyApproved && skippedByReview > 0
              ? `${skippedByReview} 镜没通过审核（这次不送）。`
              : ""}
            送导演台会按镜号顺序排好，选过的用选的那条、没选过的用最新一条。
          </span>
          <label className="canvas-check" title="只把审核通过的镜头送进时间线">
            <input
              type="checkbox"
              checked={onlyApproved}
              onChange={(e) => setOnlyApproved(e.target.checked)}
            />
            <span>只送已通过（{approvedCount} 镜）</span>
          </label>
          <button
            className="btn btn-ghost btn-sm"
            disabled={sendable.length < 2 || !table?.filmNodeId || !!busy}
            onClick={() => void rerunFilm()}
            title={
              table?.filmNodeId
                ? "按当前所选镜头重出成片（本地 ffmpeg 合成，不调模型）"
                : "这条链上还没有接成片节点"
            }
          >
            <Film size={13} /> 用所选重出成片
          </button>
          <button
            className="btn btn-primary btn-sm"
            disabled={sendable.length === 0 || !!busy}
            onClick={() => onSendToDirector(sendable)}
            title="按镜号顺序把成片放进导演台时间线"
          >
            <Clapperboard size={13} /> 送导演台（{sendable.length} 镜）
          </button>
          <button className="btn btn-ghost btn-sm" onClick={onClose}>
            关闭
          </button>
        </>
      }
    >
      {loading ? (
        <div style={{ padding: 28, textAlign: "center" }}>
          <Spinner />
        </div>
      ) : shots.length === 0 ? (
        <Empty
          icon={<Clapperboard />}
          title="还没有镜头"
          desc="先把「分镜」节点接给逐镜出片或分镜图节点跑一次，这里会按镜号列出每一镜。"
        />
      ) : (
        <>
          <div className="row" style={{ justifyContent: "flex-end", marginBottom: 8 }}>
            <select
              className="input"
              style={{ width: 160 }}
              value={filter}
              onChange={(e) => setFilter(e.target.value as typeof filter)}
              title="只是表格筛选，不影响送导演台与重出成片"
            >
              <option value="all">全部镜头（{shots.length}）</option>
              <option value="unpicked">只看未选片</option>
              <option value="unapproved">只看未通过</option>
            </select>
          </div>
          <div className="shot-table">
          <div className="shot-row shot-head">
            <span>镜头</span>
            <span>首帧</span>
            <span>视频候选</span>
            <span>对白</span>
            <span>审核</span>
            <span />
          </div>
          {visibleShots.map((s) => (
            <div className="shot-row" key={s.shotId}>
              <div className="shot-no">
                <b>#{s.no}</b>
                <span title={s.heading}>{s.heading || "—"}</span>
              </div>
              <div className="shot-frame">
                {s.images[0] ? (
                  <img src={thumbUrl(s.images[0].url, 320)} alt={`镜头 ${s.no} 首帧`} />
                ) : (
                  <span className="muted">—</span>
                )}
                {s.images.length > 1 && <em>+{s.images.length - 1}</em>}
              </div>
              <div className="shot-frames">
                {s.videos.length === 0 ? (
                  <span className="muted">还没有</span>
                ) : (
                  <>
                    {(expanded.has(s.shotId) ? s.videos : s.videos.slice(0, 3)).map((v) => {
                      const picked = s.pickedAssetId === v.id;
                      return (
                        <div
                          key={v.id}
                          style={{ display: "flex", flexDirection: "column", gap: 4, width: 96 }}
                        >
                          <a
                            className="shot-video"
                            href={v.url}
                            target="_blank"
                            rel="noreferrer"
                            title={v.title}
                            style={
                              picked
                                ? { outline: "2px solid var(--ok, #22c55e)", outlineOffset: -2 }
                                : undefined
                            }
                          >
                            <img src={thumbUrl(v.url, 320)} alt={`镜头 ${s.no} 视频候选`} />
                            {v.duration ? <em>{v.duration}s</em> : null}
                          </a>
                          <button
                            className="btn btn-ghost btn-xs"
                            disabled={busy === s.shotId}
                            onClick={() => void pick(s, picked ? null : v.id)}
                            title={picked ? "取消选用这一条" : "这一镜用这条视频"}
                          >
                            {picked ? "已选" : "选用"}
                          </button>
                        </div>
                      );
                    })}
                    {s.videos.length > 3 && (
                      <button
                        className="btn btn-ghost btn-xs"
                        onClick={() => toggleExpand(s.shotId)}
                        title="看这一镜的全部候选"
                      >
                        {expanded.has(s.shotId) ? "收起" : `还有 ${s.videos.length - 3} 条`}
                      </button>
                    )}
                  </>
                )}
              </div>
              <div className="shot-dialogue">
                {editing?.shotId === s.shotId ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <textarea
                      className="textarea"
                      rows={3}
                      value={editing.text}
                      onChange={(e) => setEditing({ shotId: s.shotId, text: e.target.value })}
                      placeholder="这一镜的台词（字幕与配音都读它）"
                    />
                    <div style={{ display: "flex", gap: 4 }}>
                      <button
                        className="btn btn-primary btn-xs"
                        disabled={busy === s.shotId}
                        onClick={() => void saveDialogue(s)}
                        title="保存这句台词"
                      >
                        保存
                      </button>
                      {s.dialogueEdited && (
                        <button
                          className="btn btn-ghost btn-xs"
                          disabled={busy === s.shotId}
                          onClick={() => void resetDialogue(s)}
                          title="放弃手改，回到分镜表里的那一句"
                        >
                          复原
                        </button>
                      )}
                      <button
                        className="btn btn-ghost btn-xs"
                        onClick={() => setEditing(null)}
                      >
                        取消
                      </button>
                    </div>
                  </div>
                ) : (
                  <span
                    role="button"
                    tabIndex={0}
                    style={{ cursor: "text" }}
                    title="点一下改这句台词（字幕与配音都读这一份）"
                    onClick={() => setEditing({ shotId: s.shotId, text: s.dialogue })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        setEditing({ shotId: s.shotId, text: s.dialogue });
                      }
                    }}
                  >
                    {s.dialogue || "—"}
                    {s.dialogueEdited && (
                      <em className="canvas-doc-count" title="这句是手改的，重解析分镜表不会覆盖">
                        （手改）
                      </em>
                    )}
                  </span>
                )}
              </div>
              <div>
                <span
                  className={`badge ${
                    s.status === "approved"
                      ? "badge-success"
                      : s.status === "rejected"
                        ? "badge-danger"
                        : ""
                  }`}
                >
                  {STATUS_LABEL[s.status] ?? s.status}
                </span>
              </div>
              <div className="shot-actions">
                <button
                  className="btn btn-ghost btn-xs"
                  onClick={() => void rerun(s)}
                  disabled={busy === s.shotId}
                  title="只补跑这一镜（其余镜头与已选结果不动）"
                >
                  {busy === s.shotId ? <Spinner /> : <Play size={12} />}
                  补跑
                </button>
                <button
                  className="btn btn-ghost btn-xs"
                  onClick={() => void review(s, s.status === "approved" ? "pending" : "approved")}
                  disabled={busy === s.shotId}
                  title={s.status === "approved" ? "取消通过" : "通过这一镜"}
                >
                  {s.status === "approved" ? <RotateCcw size={12} /> : <Check size={12} />}
                  {s.status === "approved" ? "撤销" : "通过"}
                </button>
                <button
                  className="btn btn-ghost btn-xs"
                  onClick={() => void review(s, s.status === "rejected" ? "pending" : "rejected")}
                  disabled={busy === s.shotId}
                  title={s.status === "rejected" ? "取消驳回" : "驳回这一镜"}
                >
                  <X size={12} />
                  {s.status === "rejected" ? "撤销" : "驳回"}
                </button>
              </div>
            </div>
          ))}
          </div>
        </>
      )}
    </Modal>
  );
}
