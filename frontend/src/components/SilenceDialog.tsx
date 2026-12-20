import { useEffect, useState } from "react";
import { Scissors, VolumeX, X } from "lucide-react";
import { api } from "../api";
import type { Asset, SilenceDetection } from "../types";
import { Dialog } from "./Dialog";
import { Spinner } from "./common";
import { useToast } from "./Toast";

/**
 * 静音 / 气口剪切：先测、再挑、最后才剪。
 *
 * 三件事决定了它的形状：
 * 1. **检测本身不动文件**（`/silence/detect` 只回区间），所以一点开就能测，
 *    不需要二次确认。
 * 2. **要剪哪几段是用户挑的**，不是「一键全剪」：句中换气也常常落在静音里，
 *    全剪会把语气剪碎。所以逐段勾选，默认全选。
 * 3. **产物是新资产**（`*_去静音.mp4`），原片不动。这句话必须写在按钮旁边——
 *    否则用户会以为原片被改掉了。
 */
export function SilenceDialog({
  asset,
  onClose,
  onApplied,
}: {
  asset: Asset;
  onClose: () => void;
  /** 剪出来的新资产：调用方把它插进列表（原片仍在） */
  onApplied: (made: Asset) => void;
}) {
  const toast = useToast();
  const [det, setDet] = useState<SilenceDetection | null>(null);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState("");
  /** 判定为静音的响度阈值（dBFS）：越接近 0 越严格 */
  const [threshold, setThreshold] = useState(-30);
  /** 短于这个长度的静音不算数（气口常常只有零点几秒） */
  const [minSeconds, setMinSeconds] = useState(0.5);
  /** 每段两侧各留一点，免得把气口剪得太死 */
  const [padding, setPadding] = useState(0.05);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [applying, setApplying] = useState(false);

  const detect = async (db = threshold, min = minSeconds) => {
    setLoading(true);
    setProblem("");
    try {
      const data = await api.detectSilence({ assetId: asset.id, thresholdDb: db, minSeconds: min });
      setDet(data);
      // 默认全选：绝大多数人来这里就是要剪掉全部静音；不想剪的再逐个取消
      setPicked(new Set(data.silences.map((_, i) => i)));
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "检测失败");
      setDet(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void detect();
    // 只在打开时测一次；改阈值由「重新检测」触发
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asset.id]);

  const toggle = (i: number) => {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  };

  const chosen = det?.silences.filter((_, i) => picked.has(i)) ?? [];
  const chosenSeconds = chosen.reduce((s, r) => s + r.duration, 0);
  // 剪完大概多长：这里只是把区间加起来做个预估，真正的成片时长由后端算
  const estimate = det ? Math.max(0, det.duration - chosenSeconds) : 0;

  const apply = async () => {
    if (applying || chosen.length === 0) return;
    setApplying(true);
    setProblem("");
    try {
      const made = await api.applySilence({
        assetId: asset.id,
        ranges: chosen.map((r) => ({ start: r.start, end: r.end })),
        padding,
      });
      toast.success("已剪成新资产（原片仍在资产库）");
      onApplied(made);
    } catch (e) {
      // 不关窗：换个阈值 / 少选几段就能重试，关掉等于让用户重测一遍
      setProblem(e instanceof Error ? e.message : "剪切失败");
    } finally {
      setApplying(false);
    }
  };

  return (
    <Dialog
      onClose={onClose}
      label="静音检测与剪切"
      maskClassName="canvas-dialog-mask"
      className="canvas-dialog subrm-dialog silence-dialog"
    >
      <div className="canvas-dialog-head">
        <span className="canvas-dialog-title">
          <VolumeX size={15} /> 静音 / 气口 · {asset.original_name}
        </span>
        <button type="button" className="canvas-dialog-close" onClick={onClose} title="关闭">
          <X size={14} />
        </button>
      </div>

      <div className="subrm-body">
        <div className="canvas-float-hint">
          先测出静音段，再挑要剪掉哪几段。<b>检测本身不动文件</b>；点「剪掉选中的」才会生成一条
          <b>新资产</b>（{asset.kind === "audio" ? "音频" : "视频"}仍在资产库里）。
        </div>

        <div className="subrm-row silence-params">
          <label className="field">
            <span>静音阈值（dB）</span>
            <input
              className="input"
              type="number"
              step={1}
              min={-60}
              max={-5}
              value={threshold}
              onChange={(e) => setThreshold(Number(e.target.value))}
            />
            <span className="field-hint">越接近 0 越严格（-30 大概对应「几乎听不见」）</span>
          </label>
          <label className="field">
            <span>最短静音（秒）</span>
            <input
              className="input"
              type="number"
              step={0.1}
              min={0.1}
              max={10}
              value={minSeconds}
              onChange={(e) => setMinSeconds(Number(e.target.value))}
            />
            <span className="field-hint">比这更短的静音不算（换气常常不到半秒）</span>
          </label>
          <label className="field">
            <span>每段留边（秒）</span>
            <input
              className="input"
              type="number"
              step={0.01}
              min={0}
              max={1}
              value={padding}
              onChange={(e) => setPadding(Number(e.target.value))}
            />
            <span className="field-hint">剪的时候两侧各留一点，别把气口剪死</span>
          </label>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={loading || applying}
            onClick={() => void detect()}
          >
            {loading ? <Spinner /> : <VolumeX size={13} />} 重新检测
          </button>
        </div>

        {loading && !det && (
          <div className="subrm-loading">
            <Spinner /> 正在听这段素材里的静音…
          </div>
        )}

        {det && (
          <>
            <div className="silence-sum">
              全长 <b>{det.duration.toFixed(2)}s</b>，测到 <b>{det.silences.length}</b> 段静音，
              合计 <b>{det.silenceSeconds.toFixed(2)}s</b>
              {chosen.length > 0 && (
                <>
                  ；选中的 {chosen.length} 段约 <b>{chosenSeconds.toFixed(2)}s</b>，
                  剪完约 <b>{estimate.toFixed(2)}s</b>
                </>
              )}
            </div>

            {det.silences.length === 0 ? (
              <div className="silence-empty">
                这个阈值下没测到静音。把阈值调高一点（更接近 0）再试一次。
              </div>
            ) : (
              <div className="silence-list">
                <div className="silence-list-head">
                  <span>要剪掉哪几段</span>
                  <span className="muted">
                    共 {det.silences.length} 段
                    <button
                      type="button"
                      className="btn btn-ghost btn-xs silence-all"
                      onClick={() =>
                        setPicked(
                          picked.size === det.silences.length
                            ? new Set()
                            : new Set(det.silences.map((_, i) => i)),
                        )
                      }
                    >
                      {picked.size === det.silences.length ? "全不选" : "全选"}
                    </button>
                  </span>
                </div>
                {det.silences.map((r, i) => (
                  <label key={`${r.start}-${r.end}`} className={`silence-row${picked.has(i) ? " on" : ""}`}>
                    <input type="checkbox" checked={picked.has(i)} onChange={() => toggle(i)} />
                    <span className="silence-range">
                      {r.start.toFixed(2)}s – {r.end.toFixed(2)}s
                    </span>
                    <span className="muted">{r.duration.toFixed(2)}s</span>
                  </label>
                ))}
              </div>
            )}
          </>
        )}

        {problem && <div className="director-merge-warn">{problem}</div>}

        {det && (
          <div className="subrm-foot">
            <span className="muted">
              剪完是<b>新资产</b>（*_去静音），原片不动；每段两侧各留 {padding}s。
            </span>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={applying || loading || chosen.length === 0}
              onClick={() => void apply()}
            >
              {applying ? <Spinner /> : <Scissors size={14} />}
              {applying ? "剪…" : `剪掉选中的 ${chosen.length} 段`}
            </button>
          </div>
        )}
      </div>
    </Dialog>
  );
}

export default SilenceDialog;
