import { useEffect, useMemo, useState } from "react";
import {
  ImageOff,
  Import,
  Layers,
  Lock,
  LockOpen,
  Pencil,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { ApiError, api, thumbUrl } from "../api";
import type { Asset, AssetCard, AssetCardInput, Project } from "../types";
import { Empty, Modal, Spinner } from "./common";
import { useToast } from "./Toast";

/**
 * 资产卡（跨项目设定）：一张卡 = 一条可复用的设定，里面引用形象图与音色。
 *
 * 四条口径：
 * 1. **项目卡在前、全局卡在后**——顺序由后端的 `GET /api/asset-cards` 定，
 *    前端不再排一遍（两处排序迟早对不上）。
 * 2. **锁版本是「钉住这张卡」**：锁住之后换图会被后端拒绝（409）。所以界面上
 *    锁着时换图的下拉是灰的，并写清「要换先解锁」，而不是等点保存才报错。
 * 3. **一冲突就整表重拉**：409 的另一半是「别人刚改过」，只弹一句错、列表里还是旧版本，
 *    用户会对着旧值继续改。所以冲突后重新拉一次，让界面跟上真实版本。
 * 4. **导入说的是实话**：全局卡导进画布会跳过重名的，所以结果按「新增 / 跳过 / 共」三个数
 *    摆出来，而不是笼统一句「导入成功」。
 */

/** 只看全局卡：后端没有这个取值，所以在拿到结果后按 `projectId` 过滤 */
const GLOBAL_ONLY = "__global__";

/** 资产链沿用的三类；库里已有的其它类型会追加进来，不丢信息 */
const BASE_CATEGORIES = ["角色", "场景", "道具"];

const NEW_CARD_TEMPLATE: AssetCardInput = {
  name: "",
  category: BASE_CATEGORIES[0],
  visual: "",
  projectId: null,
  imageAssetId: null,
  voiceAssetId: null,
  voiceName: "",
  locked: false,
};

function errText(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback;
}

/** 图片 / 音频两种候选资产。一次拉 200 条：设定图与配音都在这两堆里 */
function useAssetOptions(kind: "image" | "audio") {
  const [items, setItems] = useState<Asset[]>([]);
  useEffect(() => {
    let alive = true;
    api
      .listAssets({ kind, limit: 200 })
      .then((r) => {
        if (alive) setItems(r.items);
      })
      .catch(() => {
        if (alive) setItems([]);
      });
    return () => {
      alive = false;
    };
  }, [kind]);
  return items;
}

/* ---------------- 建卡 / 改卡 ---------------- */

function CardEditor({
  card,
  projects,
  categories,
  defaultProjectId,
  onClose,
  onSaved,
}: {
  /** null = 新建 */
  card: AssetCard | null;
  projects: Project[];
  categories: string[];
  /** 新建时的默认归属（沿用当前的筛选） */
  defaultProjectId: number | null;
  onClose: () => void;
  onSaved: (made: AssetCard, created: boolean) => void;
}) {
  const images = useAssetOptions("image");
  const audios = useAssetOptions("audio");

  const [name, setName] = useState(card?.name ?? "");
  const [category, setCategory] = useState(card?.category ?? BASE_CATEGORIES[0]);
  const [visual, setVisual] = useState(card?.visual ?? "");
  const [scope, setScope] = useState<string>(
    card ? (card.projectId ? String(card.projectId) : "") : defaultProjectId ? String(defaultProjectId) : "",
  );
  const [imageId, setImageId] = useState<number | null>(card?.imageAssetId ?? null);
  const [voiceId, setVoiceId] = useState<number | null>(card?.voiceAssetId ?? null);
  const [voiceName, setVoiceName] = useState(card?.voiceName ?? "");
  // 新建时不显示「锁」——一张刚建的卡就锁住没有意义，先存下来再说
  const [locked, setLocked] = useState(card?.locked ?? false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");

  const imageLocked = Boolean(card?.locked);
  const pickedImage = images.find((a) => a.id === imageId) ?? null;
  const pickedVoice = audios.find((a) => a.id === voiceId) ?? null;
  // 库里已有的类型也要能选回来，否则把它改成别的类型之后就换不回去了
  const catOptions = categories.includes(category) || !category
    ? categories
    : [category, ...categories];

  const save = async () => {
    if (saving) return;
    if (!name.trim()) {
      setProblem("先给这张卡起个名字");
      return;
    }
    setSaving(true);
    setProblem("");
    const body: AssetCardInput = {
      name: name.trim(),
      category,
      visual: visual.trim(),
      projectId: scope ? Number(scope) : null,
      // 锁着的时候不能换图：界面已经禁了，这里再兜一次，免得从别的路径提交上去
      imageAssetId: imageLocked ? undefined : imageId,
      voiceAssetId: voiceId,
      voiceName: voiceName.trim(),
      locked,
    };
    try {
      if (card) {
        const made = await api.updateAssetCard(card.id, { ...body, version: card.version });
        onSaved(made, false);
      } else {
        const made = await api.createAssetCard(body);
        onSaved(made, true);
      }
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setProblem(
        status === 409
          ? card
            ? `没存上：这张卡刚被别处改过（或是锁着版本还要换图）。关掉这个弹窗重新打开，看到最新版本再改。`
            : "同一作用域里已经有同名的卡了：换个名字，或先打开那张改。"
          : errText(e, "保存失败"),
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={card ? "编辑设定卡" : "新建设定卡"}
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose} disabled={saving}>
            取消
          </button>
          <button className="btn btn-primary" onClick={() => void save()} disabled={saving}>
            {saving ? <Spinner light /> : null}
            保存
          </button>
        </>
      }
    >
      <div className="acard-form">
        <div className="acard-form-row">
          <label className="field">
            <span className="field-label">名字</span>
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：暮光闪闪"
              autoFocus
            />
          </label>
          <label className="field">
            <span className="field-label">类型</span>
            <select className="select" value={category} onChange={(e) => setCategory(e.target.value)}>
              {catOptions.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">归属</span>
            <select className="select" value={scope} onChange={(e) => setScope(e.target.value)}>
              <option value="">全局（所有画布都能用）</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <span className="field-hint">项目卡只在这个画布里出现；全局卡每张画布都能用。</span>
          </label>
        </div>

        <label className="field">
          <span className="field-label">英文视觉描述</span>
          <textarea
            className="textarea"
            rows={3}
            value={visual}
            onChange={(e) => setVisual(e.target.value)}
            placeholder="Twilight Sparkle, purple unicorn, star cutie mark, …"
          />
          <span className="field-hint">写英文：这一栏会原样进生图 / 生视频的提示词。</span>
        </label>

        <div className="acard-form-row">
          <label className="field">
            <span className="field-label">形象图</span>
            <select
              className="select"
              value={imageId === null ? "" : String(imageId)}
              disabled={imageLocked}
              onChange={(e) => setImageId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">不绑形象图</option>
              {images.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name || a.prompt || a.original_name}
                </option>
              ))}
            </select>
            <span className="field-hint">
              {imageLocked
                ? "这张卡锁着版本：换图会被后端拒绝，先解锁再换。"
                : "从资产库的图片里挑一张，作为这个设定的参考形象。"}
            </span>
          </label>
          <label className="field">
            <span className="field-label">音色（配音资产）</span>
            <select
              className="select"
              value={voiceId === null ? "" : String(voiceId)}
              onChange={(e) => setVoiceId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">不绑音色</option>
              {audios.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name || a.prompt || a.original_name}
                  {a.duration ? `（${a.duration} 秒）` : ""}
                </option>
              ))}
            </select>
            <span className="field-hint">到「音频生成」页生成一段，再回来绑到这张卡上。</span>
          </label>
          <label className="field">
            <span className="field-label">音色名</span>
            <input
              className="input"
              value={voiceName}
              onChange={(e) => setVoiceName(e.target.value)}
              placeholder="例如：小马·温柔女声"
            />
            <span className="field-hint">给人看的名字；留空就只记着绑了哪条音频。</span>
          </label>
        </div>

        <div className="acard-form-preview">
          {pickedImage ? (
            <img src={thumbUrl(pickedImage.url, 320)} alt={pickedImage.original_name} />
          ) : (
            <span className="acard-form-empty">
              <ImageOff size={16} /> 还没有形象图
            </span>
          )}
          {pickedVoice && (
            <audio className="acard-form-audio" src={pickedVoice.url} controls preload="none" />
          )}
        </div>

        {card && (
          <label className="acard-form-lock">
            <input type="checkbox" checked={locked} onChange={(e) => setLocked(e.target.checked)} />
            <span>
              <b>锁版本</b>：锁住之后这张卡的设定就钉住了，换形象图会被拒绝（要换先解锁）。
            </span>
          </label>
        )}

        {problem && <div className="director-merge-warn">{problem}</div>}
      </div>
    </Modal>
  );
}

/* ---------------- 列表 ---------------- */

export function AssetCardsPanel() {
  const toast = useToast();
  const [projects, setProjects] = useState<Project[]>([]);
  const [cards, setCards] = useState<AssetCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState("");
  /** "" = 全部；GLOBAL_ONLY = 只看全局；数字串 = 某个画布 */
  const [scope, setScope] = useState("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  /** 防抖之后的搜索词：每敲一个字就发一次请求没有意义 */
  const [appliedQ, setAppliedQ] = useState("");
  const [editing, setEditing] = useState<{ card: AssetCard | null } | null>(null);
  const [importing, setImporting] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  useEffect(() => {
    api
      .listProjects()
      .then((list) => setProjects(Array.isArray(list) ? list : []))
      .catch(() => setProjects([]));
  }, []);

  useEffect(() => {
    const t = setTimeout(() => setAppliedQ(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const load = async () => {
    setLoading(true);
    setProblem("");
    try {
      const projectId = scope && scope !== GLOBAL_ONLY ? Number(scope) : null;
      const rows = await api.listAssetCards({ projectId, category, q: appliedQ });
      // 计划只保留「项目卡在前」的后端顺序；只在「只看全局」时做一次本地过滤
      setCards(scope === GLOBAL_ONLY ? rows.filter((c) => !c.projectId) : rows);
    } catch (e) {
      setProblem(errText(e, "读取设定卡失败"));
      setCards([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope, category, appliedQ]);

  /** 库里出现过的类型也算候选（后端认的类型可能不止那三类） */
  const categories = useMemo(() => {
    const seen = new Set(BASE_CATEGORIES);
    cards.forEach((c) => {
      if (c.category) seen.add(c.category);
    });
    return Array.from(seen);
  }, [cards]);

  const projectName = (id: number | null): string =>
    id ? (projects.find((p) => p.id === id)?.name ?? `画布 #${id}`) : "全局";

  const currentProjectId = scope && scope !== GLOBAL_ONLY ? Number(scope) : null;

  const remove = async (card: AssetCard) => {
    if (!window.confirm(`删除设定卡「${card.name}」？只是这条设定没了，绑的图片与音频还在资产库里。`)) {
      return;
    }
    setBusyId(card.id);
    try {
      await api.deleteAssetCard(card.id);
      toast.success("已删除");
      await load();
    } catch (e) {
      toast.error(errText(e, "删除失败"));
    } finally {
      setBusyId(null);
    }
  };

  /**
   * 锁 / 解锁：带当前 `version` 发出去。
   * 别人刚改过就会 409 —— 这时把列表重拉一次，让界面跟上真实版本，
   * 而不是让用户对着旧值反复点。
   */
  const toggleLock = async (card: AssetCard) => {
    setBusyId(card.id);
    try {
      await api.updateAssetCard(card.id, { locked: !card.locked, version: card.version });
      toast.success(card.locked ? "已解锁：可以换形象图了" : "已锁版本：这张卡的设定钉住了");
      await load();
    } catch (e) {
      const conflict = e instanceof ApiError && e.status === 409;
      toast.error(conflict ? "这张卡刚被别处改过，已经重新读了一次，请看最新版本再操作" : errText(e, "操作失败"));
      if (conflict) await load();
    } finally {
      setBusyId(null);
    }
  };

  const doImport = async () => {
    if (!currentProjectId) return;
    setImporting(true);
    try {
      const r = await api.importAssetCards({ projectId: currentProjectId, scope: "global" });
      toast.success(
        r.created > 0
          ? `已导入 ${r.created} 张（跳过重名的 ${r.skipped} 张，共 ${r.total} 张全局卡）`
          : `没有可导入的：${r.total} 张全局卡都已在当前画布里`,
      );
      await load();
    } catch (e) {
      toast.error(errText(e, "导入失败"));
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="acard-panel">
      <div className="acard-bar">
        <select className="select acard-scope" value={scope} onChange={(e) => setScope(e.target.value)}>
          <option value="">全部（全局卡 + 各画布）</option>
          <option value={GLOBAL_ONLY}>只看全局卡</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <div className="acard-search">
          <Search size={14} />
          <input
            className="input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜名字或视觉描述"
            aria-label="搜索设定卡"
          />
        </div>
        <div className="segmented">
          <button className={category === "" ? "active" : ""} onClick={() => setCategory("")}>
            全部
          </button>
          {categories.map((c) => (
            <button key={c} className={category === c ? "active" : ""} onClick={() => setCategory(c)}>
              {c}
            </button>
          ))}
        </div>
        <div className="acard-bar-ops">
          {/* 导入只在选中某个画布时才有意义：全局 → 它自己是没有意义的 */}
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => void doImport()}
            disabled={!currentProjectId || importing}
            title={
              currentProjectId
                ? "把这台机器上的全局卡一次性导进这个画布（重名的会跳过）"
                : "先在左边选一个画布，才能把全局卡导进去"
            }
          >
            {importing ? <Spinner /> : <Import size={13} />}
            导入全局卡
          </button>
          <button className="btn btn-primary btn-sm" onClick={() => setEditing({ card: null })}>
            <Plus size={14} />
            新建卡
          </button>
        </div>
      </div>

      {problem && <div className="director-merge-warn">{problem}</div>}

      {loading && cards.length === 0 ? (
        <div className="loading-page">
          <span className="spinner lg" />
        </div>
      ) : cards.length === 0 ? (
        <div className="card">
          <Empty
            icon={<Layers />}
            title="这里还没有设定卡"
            desc="设定卡是「跨项目复用的一条设定」：角色的英文视觉描述、参考形象图、音色，都放在一张卡上。写一次，哪个画布都能用。"
            action={
              <button className="btn btn-primary" onClick={() => setEditing({ card: null })}>
                <Plus size={15} />
                新建第一张卡
              </button>
            }
          />
        </div>
      ) : (
        <div className="acard-grid">
          {cards.map((card) => (
            <div key={card.id} className={`acard${card.locked ? " locked" : ""}`}>
              <div className="acard-top">
                <div className="acard-thumb">
                  {card.imageUrl ? (
                    <img src={thumbUrl(card.imageUrl, 160)} alt={card.name} loading="lazy" />
                  ) : (
                    <ImageOff size={18} />
                  )}
                </div>
                <div className="acard-main">
                  <div className="acard-name" title={card.name}>
                    {card.name}
                  </div>
                  <div className="acard-tags">
                    {card.category && <span className="badge">{card.category}</span>}
                    <span className={`badge ${card.projectId ? "badge-primary" : ""}`}>
                      {projectName(card.projectId)}
                    </span>
                    {card.locked && (
                      <span className="badge badge-warning">
                        <Lock size={11} />
                        锁版本
                      </span>
                    )}
                  </div>
                </div>
              </div>
              <div className="acard-visual" title={card.visual}>
                {card.visual || "（还没有视觉描述）"}
              </div>
              <div className="acard-voice">
                {card.voiceAssetId || card.voiceName ? (
                  <>
                    <span className="acard-voice-label">音色</span>
                    <span className="acard-voice-name" title={card.voiceName}>
                      {card.voiceName || "已绑一条配音"}
                    </span>
                    {card.voiceUrl && (
                      <audio src={card.voiceUrl} controls preload="none" className="acard-voice-audio" />
                    )}
                  </>
                ) : (
                  <span className="muted">还没绑音色</span>
                )}
              </div>
              <div className="acard-actions">
                <button className="btn btn-ghost btn-sm" onClick={() => setEditing({ card })} disabled={busyId === card.id}>
                  <Pencil size={13} />
                  编辑
                </button>
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={() => void toggleLock(card)}
                  disabled={busyId === card.id}
                  title={
                    card.locked
                      ? "解锁：解锁之后才能换形象图"
                      : "锁版本：钉住这张卡的设定，换图会被拒绝"
                  }
                >
                  {busyId === card.id ? <Spinner /> : card.locked ? <LockOpen size={13} /> : <Lock size={13} />}
                  {card.locked ? "解锁" : "锁版本"}
                </button>
                <button
                  className="btn btn-danger-ghost btn-sm"
                  onClick={() => void remove(card)}
                  disabled={busyId === card.id}
                  title="删除这张设定卡"
                >
                  <Trash2 size={13} />
                  删除
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {editing && (
        <CardEditor
          card={editing.card}
          projects={projects}
          categories={categories}
          defaultProjectId={currentProjectId}
          onClose={() => setEditing(null)}
          onSaved={(made, created) => {
            setEditing(null);
            toast.success(created ? `${made.name} 已创建` : `${made.name} 已保存`);
            // 新建的卡可能落在别的画布、被当前筛选挡住，或版本号刚往前走过：
            // 统一重拉一次，比「往列表里插一条可能看不见的」更诚实
            void load();
          }}
        />
      )}
    </div>
  );
}

export default AssetCardsPanel;
