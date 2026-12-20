"""资产卡：跨项目复用的角色 / 场景 / 道具设定。

为什么要有这一层：`assets` 表里的一行是「一张生成的图」，它归属于某个任务、某个项目；
而创作里真正要复用的是一个**设定**——「暮光闪闪长这样、说话是这个音色」。换一集时
新画布提到同一个名字，应该直接拿到上一集那张设定图，而不是再花一次生图的钱。

这张表因此不挂项目：`project_id` 为空是全局卡；填了项目 id 的卡只在那张画布里生效，
同名时项目卡优先于全局卡。

三条口径（改之前先读）：

1. **按名解析只做精确子串**：与 `canvas_runner._inject_asset_refs` 的现有行为一致，
   不做模糊近义。宁可少挂，也不要把「小马」挂成「小马宝莉」。
2. **锁版本锁的是设定图**：`locked=True` 时不允许换 `image_asset_id`（要换先解锁）。
   下游拿到的永远是同一张脸，这才是跨集一致性真正依赖的东西。
3. **引用资产必须当场校验**：图片 / 音色的 id 指错了要报错，不能静默落一个空引用——
   等按名解析时才发现挂不上图，用户已经不知道是哪一步错了。
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Asset, AssetCard, Project, Task
from app.schemas import AssetCardOut
from app.services import asset_sheet


class AssetCardError(ValueError):
    """资产卡的可读错误。status_code 供路由层直接使用。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class CardConflict(AssetCardError):
    """同名卡已存在 / 版本不一致。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class CardLocked(AssetCardError):
    """锁版本状态下要更换设定图。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


def _clean_name(raw: object) -> str:
    name = str(raw or "").strip()
    if not name:
        raise AssetCardError("资产名不能为空")
    if len(name) > 80:
        raise AssetCardError("资产名太长（最多 80 个字）")
    return name


def _clean_category(raw: object) -> str:
    """归一成角色 / 场景 / 道具；认不出来就保留原词（与资产表解析同一套规则）。"""
    text = str(raw or "").strip()
    if not text:
        return "角色"
    return asset_sheet.normalize_category(text)[:20]


async def _check_image(db: AsyncSession, asset_id: int | None) -> Asset | None:
    if asset_id is None:
        return None
    asset = await db.get(Asset, int(asset_id))
    if asset is None:
        raise AssetCardError("设定图资产不存在，先到资产库确认这张图还在")
    if asset.kind != "image":
        raise AssetCardError(f"设定图要选一张**图片**资产，而 #{asset.id} 是{asset.kind}")
    return asset


async def _check_voice(db: AsyncSession, asset_id: int | None) -> Asset | None:
    if asset_id is None:
        return None
    asset = await db.get(Asset, int(asset_id))
    if asset is None:
        raise AssetCardError("音色资产不存在，先到配音页或资产库确认这条音频还在")
    if asset.kind != "audio":
        raise AssetCardError(f"音色要绑一条**音频**资产，而 #{asset.id} 是{asset.kind}")
    return asset


def _voice_label(asset: Asset | None, fallback: str) -> str:
    """音色展示名：用户填了就用它，否则用资产的业务名 / 原文件名。"""
    text = str(fallback or "").strip()
    if text:
        return text[:120]
    if asset is None:
        return ""
    return (asset.name or asset.original_name or "")[:120]


async def _find_same_name(
    db: AsyncSession, name: str, project_id: int | None, exclude_id: int | None = None
) -> AssetCard | None:
    """同一作用域里的同名卡。SQLite 的唯一约束对 NULL 不去重，所以显式查一次。"""
    stmt = select(AssetCard).where(AssetCard.name == name)
    stmt = stmt.where(
        AssetCard.project_id.is_(None) if project_id is None else AssetCard.project_id == project_id
    )
    if exclude_id is not None:
        stmt = stmt.where(AssetCard.id != exclude_id)
    return (await db.execute(stmt)).scalars().first()


async def list_cards(
    db: AsyncSession,
    *,
    project_id: int | None = None,
    category: str = "",
    q: str = "",
) -> list[AssetCard]:
    """列资产卡。

    给了 `project_id` 就回「全局卡 + 这张项目的卡」，这是新一集画布要看到的范围；
    不给则回全部（资产卡管理页用）。
    """
    stmt = select(AssetCard)
    if project_id is not None:
        stmt = stmt.where(
            or_(AssetCard.project_id == project_id, AssetCard.project_id.is_(None))
        )
    if category:
        stmt = stmt.where(AssetCard.category == _clean_category(category))
    if q.strip():
        stmt = stmt.where(AssetCard.name.contains(q.strip()[:80]))
    # 项目卡排在全局卡前面：同名时前端先看到的是这一张项目里的
    stmt = stmt.order_by(AssetCard.project_id.is_(None), AssetCard.id.asc())
    return list((await db.execute(stmt)).scalars().all())


async def get_card(db: AsyncSession, card_id: int) -> AssetCard:
    card = await db.get(AssetCard, card_id)
    if card is None:
        raise AssetCardError("资产卡不存在", status_code=404)
    return card


async def create_card(db: AsyncSession, data: dict) -> AssetCard:
    name = _clean_name(data.get("name"))
    project_id = data.get("project_id")
    project_id = int(project_id) if project_id not in (None, "") else None
    if await _find_same_name(db, name, project_id) is not None:
        scope = f"项目 #{project_id}" if project_id is not None else "全局"
        raise CardConflict(f"{scope}里已经有一张叫「{name}」的资产卡，直接改那一张")

    image = await _check_image(db, data.get("image_asset_id"))
    voice = await _check_voice(db, data.get("voice_asset_id"))
    card = AssetCard(
        name=name,
        category=_clean_category(data.get("category")),
        visual=str(data.get("visual") or "")[:2000],
        project_id=project_id,
        image_asset_id=image.id if image else None,
        voice_asset_id=voice.id if voice else None,
        voice_name=_voice_label(voice, data.get("voice_name")),
        locked=bool(data.get("locked")),
        version=1,
    )
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


# 改这些字段算「内容变了」，版本号要 +1（锁版本锁的就是这一版）
_CONTENT_FIELDS = ("name", "category", "visual", "image_asset_id", "voice_asset_id", "voice_name")


async def update_card(db: AsyncSession, card_id: int, data: dict) -> AssetCard:
    """按传入字段改卡。`data` 应来自 `model_dump(exclude_unset=True)`。

    锁版本时只拦「换设定图」：改名 / 改描述 / 换音色不改这张脸，允许；
    要换图就在同一请求里带 `locked=false`，显式解锁一次。
    """
    card = await get_card(db, card_id)

    incoming_version = data.get("version")
    if incoming_version is not None:
        try:
            incoming = int(incoming_version)
        except (TypeError, ValueError) as e:
            raise AssetCardError("version 参数不正确") from e
        if incoming != int(card.version):
            raise CardConflict(
                f"这张卡已被改过（服务端现在是第 {card.version} 版），请刷新后重试"
            )

    unlock = data.get("locked") is False
    if card.locked and not unlock and "image_asset_id" in data:
        raw_image = data["image_asset_id"]
        try:
            want = int(raw_image) if raw_image not in (None, "") else None
        except (TypeError, ValueError):
            want = card.image_asset_id
        if want != card.image_asset_id:
            raise CardLocked(
                "这张资产卡已锁版本，设定图不能直接换。"
                "确实要换就先解锁（locked=false）再改，解锁即代表接受下游参考图变化"
            )

    before = {f: getattr(card, f) for f in _CONTENT_FIELDS}
    changed = False

    if "name" in data:
        name = _clean_name(data["name"])
        if name != card.name:
            if await _find_same_name(db, name, card.project_id, exclude_id=card.id) is not None:
                raise CardConflict(f"同一作用域里已经有一张叫「{name}」的资产卡")
            card.name = name
    if "category" in data and data["category"] is not None:
        card.category = _clean_category(data["category"])
    if "visual" in data and data["visual"] is not None:
        card.visual = str(data["visual"])[:2000]
    if "project_id" in data:
        project_id = data["project_id"]
        project_id = int(project_id) if project_id not in (None, "") else None
        if project_id != card.project_id:
            if await _find_same_name(db, card.name, project_id, exclude_id=card.id) is not None:
                raise CardConflict("目标作用域里已经有同名资产卡")
            card.project_id = project_id
    if "image_asset_id" in data:
        image = await _check_image(db, data["image_asset_id"])
        card.image_asset_id = image.id if image else None
    if "voice_asset_id" in data:
        voice = await _check_voice(db, data["voice_asset_id"])
        card.voice_asset_id = voice.id if voice else None
        if not str(data.get("voice_name") or "").strip():
            card.voice_name = _voice_label(voice, "")
    if "voice_name" in data and data["voice_name"] is not None:
        card.voice_name = str(data["voice_name"]).strip()[:120]
    if "locked" in data and data["locked"] is not None:
        card.locked = bool(data["locked"])

    after = {f: getattr(card, f) for f in _CONTENT_FIELDS}
    changed = before != after
    if changed:
        card.version = int(card.version or 1) + 1

    await db.commit()
    await db.refresh(card)
    return card


async def delete_card(db: AsyncSession, card_id: int) -> None:
    card = await get_card(db, card_id)
    await db.delete(card)
    await db.commit()


async def import_from_project(
    db: AsyncSession, project_id: int, scope: str = "global"
) -> tuple[list[AssetCard], int, int]:
    """把一张画布已出过的设定图批量升级成资产卡（存量改造入口）。

    每个名字取**最早**那张图（同一角色补跑过多次时，第一版通常就是定下来的那版）。
    同名卡已存在就跳过，绝不覆盖用户改过的卡片；`scope="global"` 让这些卡在换集后
    仍然可用，这正是「不用重出设定图」的落点。
    """
    scope = str(scope or "global").strip().lower()
    if scope not in ("global", "project"):
        raise AssetCardError("scope 只能是 global（全局复用）或 project（只在本项目生效）")
    target = None if scope == "global" else int(project_id)
    if await db.get(Project, int(project_id)) is None:
        raise AssetCardError("项目不存在", status_code=404)

    rows = await db.execute(
        select(Asset)
        .join(Task, Asset.task_id == Task.id)
        .where(
            Task.canvas_project_id == int(project_id),
            Asset.kind == "image",
            Asset.name != "",
        )
        .order_by(Asset.id.asc())
    )
    seen: set[str] = set()
    created: list[AssetCard] = []
    skipped = 0
    total = 0
    for asset in rows.scalars().all():
        name = (asset.name or "").strip()[:80]
        if not name or name in seen:
            continue
        seen.add(name)
        total += 1
        if await _find_same_name(db, name, target) is not None:
            skipped += 1
            continue
        card = AssetCard(
            name=name,
            category=_clean_category(asset.category or ""),
            visual=(asset.prompt or "")[:2000],
            project_id=target,
            image_asset_id=asset.id,
            version=1,
        )
        db.add(card)
        created.append(card)
    await db.commit()
    for card in created:
        await db.refresh(card)
    return created, skipped, total


async def resolve_images(
    db: AsyncSession,
    project_id: int,
    text: str,
    exclude_names: set[str] | None = None,
) -> dict[str, Asset]:
    """按名解析的回退路径：提示词里提到的名字 → 资产卡上的设定图。

    只在**项目资产里没匹配到**的名字上兜底（`exclude_names` 由调用方传入），
    所以现有「项目内按名挂图」的优先级完全不变：
    项目里这个角色出过图就用项目里那张，没出过才用卡上的跨项目设定图。

    同名时项目卡优先于全局卡。返回 `{名字: 图片资产}`。
    """
    if not (text or "").strip():
        return {}
    excluded = exclude_names or set()

    rows = await db.execute(
        select(AssetCard)
        .where(
            or_(AssetCard.project_id == project_id, AssetCard.project_id.is_(None)),
            AssetCard.image_asset_id.is_not(None),
        )
        .order_by(AssetCard.project_id.is_(None), AssetCard.id.asc())
    )
    picked: dict[str, AssetCard] = {}
    for card in rows.scalars().all():
        name = (card.name or "").strip()
        if not name or name in excluded or name in picked:
            continue
        if name not in text:
            continue
        picked[name] = card
    if not picked:
        return {}

    ids = {int(c.image_asset_id) for c in picked.values() if c.image_asset_id}
    arows = await db.execute(select(Asset).where(Asset.id.in_(ids), Asset.kind == "image"))
    assets = {a.id: a for a in arows.scalars().all()}
    out: dict[str, Asset] = {}
    for name, card in picked.items():
        asset = assets.get(int(card.image_asset_id or 0))
        if asset is not None:
            out[name] = asset
    return out


async def cards_to_out(db: AsyncSession, cards: list[AssetCard]) -> list[AssetCardOut]:
    """批量转对外形状：引用到的图片 / 音频一次查出来，避免逐行查库。"""
    ids = {c.image_asset_id for c in cards if c.image_asset_id}
    ids |= {c.voice_asset_id for c in cards if c.voice_asset_id}
    assets: dict[int, Asset] = {}
    if ids:
        rows = await db.execute(select(Asset).where(Asset.id.in_(ids)))
        assets = {a.id: a for a in rows.scalars().all()}

    def _url(asset_id: int | None) -> str:
        asset = assets.get(int(asset_id or 0))
        return f"/media/{asset.filename}" if asset is not None else ""

    return [
        AssetCardOut(
            id=c.id,
            name=c.name,
            category=c.category,
            visual=c.visual,
            projectId=c.project_id,
            imageAssetId=c.image_asset_id,
            imageUrl=_url(c.image_asset_id),
            voiceAssetId=c.voice_asset_id,
            voiceUrl=_url(c.voice_asset_id),
            voiceName=c.voice_name,
            locked=bool(c.locked),
            version=int(c.version or 1),
            createdAt=c.created_at,
            updatedAt=c.updated_at,
        )
        for c in cards
    ]
