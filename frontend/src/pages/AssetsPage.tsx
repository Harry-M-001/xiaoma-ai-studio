import { useEffect, useRef, useState } from "react";
import { AudioLines, Download, FileText, Gauge, Images, Layers, Library, Maximize2, Play, Trash2, Upload, Video as VideoIcon, VolumeX } from "lucide-react";
import { api, thumbUrl } from "../api";
import type { Asset } from "../types";
import { Empty, formatSize, formatTime, Spinner } from "../components/common";
import { useToast } from "../components/Toast";
import Lightbox from "../components/Lightbox";
import { UpscaleDialog } from "../components/UpscaleDialog";
import { InterpDialog } from "../components/InterpDialog";
import { SilenceDialog } from "../components/SilenceDialog";
import AssetCardsPanel from "../components/AssetCardsPanel";
import { downloadUrl } from "../components/TaskCard";

const FILTERS = [
  { label: "全部", value: "" },
  { label: "图片", value: "image" },
  { label: "视频", value: "video" },
  { label: "音频", value: "audio" },
  { label: "文档", value: "document" },
];
const PAGE = 60;

export default function AssetsPage({
  onNavigate,
}: {
  /** 弹窗里「去本机引擎页下载」那个跳转要用它；不传就不显示那个按钮 */
  onNavigate?: (route: string) => void;
}) {
  const toast = useToast();
  /**
   * 两个页签：文件 / 设定卡。
   *
   * 它们不是同一件事——文件是一次生成的产物，设定卡是一条**可复用的设定**
   * （英文视觉描述 + 参考形象 + 音色）。混在一个列表里，用户既找不到文件也找不到设定。
   */
  const [tab, setTab] = useState<"files" | "cards">("files");
  const [filter, setFilter] = useState("");
  const [items, setItems] = useState<Asset[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [preview, setPreview] = useState<{ url: string; kind: string; dl?: string } | null>(null);
  // 正在放大的那个素材（弹窗里挑路线/模型/倍数）
  const [upscaling, setUpscaling] = useState<Asset | null>(null);
  // 正在补帧的那个素材（弹窗里挑模型 / 目标帧率 / 显卡）。**只有视频有「帧率」这个概念**
  const [interping, setInterping] = useState<Asset | null>(null);
  // 正在测静音的那段素材（音频或视频都可以：检测的是音轨）
  const [silencing, setSilencing] = useState<Asset | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = async (kind: string, append = false) => {
    setLoading(true);
    try {
      const offset = append ? items.length : 0;
      const res = await api.listAssets({ kind: kind || undefined, limit: PAGE, offset });
      setItems((prev) => (append ? [...prev, ...res.items] : res.items));
      setTotal(res.total);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(filter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter]);

  const upload = async (files: FileList | File[]) => {
    const list = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (list.length === 0) {
      toast.error("目前仅支持上传图片素材");
      return;
    }
    setUploading(true);
    let ok = 0;
    for (const f of list) {
      try {
        await api.uploadAsset(f);
        ok++;
      } catch (e) {
        toast.error(e instanceof Error ? e.message : `${f.name} 上传失败`);
      }
    }
    setUploading(false);
    if (ok) {
      toast.success(`已上传 ${ok} 个文件`);
      load(filter === "video" ? "" : filter);
      if (filter === "video") setFilter("");
    }
  };

  const remove = async (a: Asset) => {
    if (!confirm(`确定删除「${a.original_name}」？文件与记录都会被移除。`)) return;
    await api.deleteAsset(a.id);
    setItems((prev) => prev.filter((x) => x.id !== a.id));
    setTotal((t) => t - 1);
  };

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <div className="page-title">资产库</div>
          <div className="page-desc">
            {tab === "files"
              ? `生成的图片、视频与上传的素材都保存在本地，共 ${total} 个文件`
              : "跨项目复用的设定卡：一条英文视觉描述 + 一张参考形象 + 一个音色，写一次哪个画布都能用。"}
          </div>
        </div>
        <div className="row">
          {tab === "files" && (
            <>
              <div className="segmented">
                {FILTERS.map((f) => (
                  <button
                    key={f.value}
                    className={filter === f.value ? "active" : ""}
                    onClick={() => setFilter(f.value)}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
              <button className="btn btn-primary" onClick={() => fileInput.current?.click()} disabled={uploading}>
                {uploading ? <Spinner light /> : <Upload size={15} />}
                上传图片
              </button>
              <input
                ref={fileInput}
                type="file"
                accept="image/*"
                multiple
                hidden
                onChange={(e) => {
                  if (e.target.files) upload(e.target.files);
                  e.target.value = "";
                }}
              />
            </>
          )}
        </div>
      </div>

      <div className="asset-tabs">
        <button type="button" className={tab === "files" ? "on" : ""} onClick={() => setTab("files")}>
          <Images size={14} /> 文件
        </button>
        <button type="button" className={tab === "cards" ? "on" : ""} onClick={() => setTab("cards")}>
          <Layers size={14} /> 设定卡
        </button>
      </div>

      {tab === "cards" ? (
        <AssetCardsPanel />
      ) : loading && items.length === 0 ? (
        <div className="loading-page">
          <span className="spinner lg" />
        </div>
      ) : items.length === 0 ? (
        <div className="card">
          <Empty
            icon={<Library />}
            title="资产库还是空的"
            desc="去生成第一张图片或第一段视频；也可以直接上传本地图片，作为图生图 / 图生视频的素材。"
          />
        </div>
      ) : (
        <>
          <div className="asset-grid">
            {items.map((a) => (
              <div key={a.id} className="asset-card">
                <div className="asset-thumb" onClick={() => setPreview({ url: a.url, kind: a.kind, dl: downloadUrl(a.id) })}>
                  {a.kind === "video" ? (
                    <>
                      {/* 用抽取的首帧当封面、`preload="none"`：网格里几十个视频各自发
                          range 请求会把带宽和磁盘都拖住，这里只要一张图 */}
                      <video src={a.url} muted preload="none" poster={thumbUrl(a.url)} />
                      <span className="play-ic">
                        <Play />
                      </span>
                    </>
                  ) : a.kind === "document" ? (
                    <span className="asset-doc-thumb">
                      <FileText />
                      <em>Markdown 文稿</em>
                    </span>
                  ) : a.kind === "audio" ? (
                    // 音频用「波形条 + 时长」当缩略图：它没有画面可显示，
                    // 但直接塞一个 <audio controls> 会把卡片撑变形
                    <span className="asset-audio-thumb">
                      <AudioLines />
                      <em>{a.duration ? `${a.duration} 秒` : "音频"}</em>
                    </span>
                  ) : (
                    <img src={thumbUrl(a.url)} alt={a.original_name} loading="lazy" />
                  )}
                </div>
                <div className="asset-meta">
                  <div className="asset-name" title={a.prompt || a.original_name}>
                    {a.prompt || a.original_name}
                  </div>
                  <div className="asset-time">
                    {formatTime(a.created_at)} · {formatSize(a.size)}
                  </div>
                </div>
                <div className="asset-actions">
                  {/* 只有图片与视频能放大（音频 / 文稿没有「像素」这个概念） */}
                  {(a.kind === "image" || a.kind === "video") && (
                    <button
                      className="btn btn-ghost btn-sm"
                      title="放大（超分）：把这张图 / 这段片子放大成新资产，原件不动"
                      onClick={() => setUpscaling(a)}
                    >
                      <Maximize2 size={13} />
                      放大
                    </button>
                  )}
                  {/* 补帧只给视频：图片没有「帧率」这个概念，列出来只会是点下去报错的一颗按钮 */}
                  {a.kind === "video" && (
                    <button
                      className="btn btn-ghost btn-sm"
                      title="补帧：把这段片子的帧率补高，画面更顺（原片不动，产物是新资产，跑完在资产库里出现）"
                      onClick={() => setInterping(a)}
                    >
                      <Gauge size={13} />
                      补帧
                    </button>
                  )}
                  {/* 静音剪切：检测的是音轨，所以音频与视频都能用（文稿 / 图片没有音轨） */}
                  {(a.kind === "audio" || a.kind === "video") && (
                    <button
                      className="btn btn-ghost btn-sm"
                      title="静音 / 气口：先测出静音段、挑要剪哪几段，再把它们剪掉（原片不动，产物是新资产）"
                      onClick={() => setSilencing(a)}
                    >
                      <VolumeX size={13} />
                      静音
                    </button>
                  )}
                  <a className="btn btn-ghost btn-sm" href={downloadUrl(a.id)} title="下载">
                    <Download size={13} />
                    下载
                  </a>
                  <button className="btn btn-danger-ghost btn-sm" onClick={() => remove(a)} title="删除">
                    <Trash2 size={13} />
                    删除
                  </button>
                </div>
              </div>
            ))}
          </div>
          {items.length < total && (
            <div className="mt24" style={{ textAlign: "center" }}>
              <button className="btn btn-ghost" onClick={() => load(filter, true)} disabled={loading}>
                {loading ? "加载中…" : "加载更多"}
              </button>
            </div>
          )}
        </>
      )}

      {preview && (
        <Lightbox url={preview.url} kind={preview.kind} downloadUrl={preview.dl} onClose={() => setPreview(null)} />
      )}

      {upscaling && (
        <UpscaleDialog
          asset={upscaling}
          onClose={() => setUpscaling(null)}
          onGoEngines={onNavigate ? () => onNavigate("engines") : undefined}
          onDone={(made) => {
            // 图片是同步出的：产物直接插到列表最前面（列表按新→旧排），不用整页重拉。
            // 视频是后台任务，这里还拿不到东西（made 为 null），跑完在资产库里自己会出现。
            if (made) {
              setItems((prev) => [made, ...prev]);
              setTotal((t) => t + 1);
            }
            setUpscaling(null);
          }}
        />
      )}

      {/* 补帧：与放大同一个口径——产物是新资产、原片不动。
          区别是它**恒为后台任务**（逐帧过一遍），所以关窗时列表里还没有东西，
          产物跑完会在资产库里自己出现，这里不用往列表里插 */}
      {interping && (
        <InterpDialog
          asset={interping}
          onClose={() => setInterping(null)}
          onGoEngines={onNavigate ? () => onNavigate("engines") : undefined}
          onDone={() => setInterping(null)}
        />
      )}
      {silencing && (
        <SilenceDialog
          asset={silencing}
          onClose={() => setSilencing(null)}
          onApplied={(made) => {
            // 剪出来的是**新资产**（原片还在）：按新→旧排在列表最前面。
            // 当前筛选是图片 / 文档时它不属于这一屏，就整页重拉一次。
            if (filter && filter !== made.kind) void load(filter);
            else {
              setItems((prev) => [made, ...prev]);
              setTotal((t) => t + 1);
            }
            setSilencing(null);
          }}
        />
      )}
    </div>
  );
}
