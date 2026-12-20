"""资产卡 API：跨项目复用角色 / 场景 / 道具设定。

    GET    /api/asset-cards                 列表（可按项目过滤：全局卡 + 该项目卡）
    POST   /api/asset-cards                 新建
    GET    /api/asset-cards/{id}            详情
    PATCH  /api/asset-cards/{id}            改（含绑音色 / 锁版本）
    DELETE /api/asset-cards/{id}            删除

按名解析注入参考图不在这里：它发生在画布执行时（见
`services/canvas_runner._inject_asset_refs` 与 `services/asset_cards.resolve_images`），
前端不需要参与，也就不该多一条「手动挂参考图」的路径。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.deps import require_auth
from app.schemas import (
    AssetCardImportIn,
    AssetCardImportOut,
    AssetCardIn,
    AssetCardOut,
    AssetCardPatchIn,
)
from app.services import asset_cards

router = APIRouter(
    prefix="/api/asset-cards", tags=["asset-cards"], dependencies=[Depends(require_auth)]
)


async def get_db() -> AsyncSession:
    async with SessionLocal() as session:
        yield session


def _fail(exc: asset_cards.AssetCardError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=list[AssetCardOut])
async def list_asset_cards(
    project_id: int | None = None,
    category: str = "",
    q: str = "",
    db: AsyncSession = Depends(get_db),
) -> list[AssetCardOut]:
    """资产卡列表。

    `project_id` 给了就回「全局卡 + 这张项目的卡」（新一集画布要看的范围）；
    不给则回全部。同名时项目卡排在全局卡前面。
    """
    cards = await asset_cards.list_cards(
        db, project_id=project_id, category=category, q=q
    )
    return await asset_cards.cards_to_out(db, cards)


@router.post("", response_model=AssetCardOut)
async def create_asset_card(
    payload: AssetCardIn, db: AsyncSession = Depends(get_db)
) -> AssetCardOut:
    """新建资产卡。`project_id` 留空 = 全局卡，任意项目都能复用。"""
    try:
        card = await asset_cards.create_card(db, payload.model_dump())
    except asset_cards.AssetCardError as e:
        raise _fail(e) from e
    return (await asset_cards.cards_to_out(db, [card]))[0]


@router.post("/import", response_model=AssetCardImportOut)
async def import_asset_cards(
    payload: AssetCardImportIn, db: AsyncSession = Depends(get_db)
) -> AssetCardImportOut:
    """把一张画布已出过的设定图批量升级成资产卡（存量项目一键升级）。

    同名卡已存在就跳过，不覆盖用户改过的卡片；默认升级成**全局卡**，
    这样换一集时新画布提到同一个名字就能直接取到设定图。
    """
    try:
        cards, skipped, total = await asset_cards.import_from_project(
            db, payload.project_id, payload.scope
        )
    except asset_cards.AssetCardError as e:
        raise _fail(e) from e
    return AssetCardImportOut(
        created=await asset_cards.cards_to_out(db, cards),
        skipped=skipped,
        total=total,
    )


@router.get("/{card_id}", response_model=AssetCardOut)
async def get_asset_card(card_id: int, db: AsyncSession = Depends(get_db)) -> AssetCardOut:
    try:
        card = await asset_cards.get_card(db, card_id)
    except asset_cards.AssetCardError as e:
        raise _fail(e) from e
    return (await asset_cards.cards_to_out(db, [card]))[0]


@router.patch("/{card_id}", response_model=AssetCardOut)
async def update_asset_card(
    card_id: int, payload: AssetCardPatchIn, db: AsyncSession = Depends(get_db)
) -> AssetCardOut:
    """改资产卡：只改传上来的字段。

    - 绑音色：传 `voice_asset_id`（可选 `voice_name`），必须是音频资产；
    - 锁版本：`locked=true` 之后不允许换 `image_asset_id`，要换先一起传
      `locked=false` 解锁；
    - 乐观锁：传 `version` 时与服务端不一致回 409。
    """
    try:
        card = await asset_cards.update_card(
            db, card_id, payload.model_dump(exclude_unset=True)
        )
    except asset_cards.AssetCardError as e:
        raise _fail(e) from e
    return (await asset_cards.cards_to_out(db, [card]))[0]


@router.delete("/{card_id}")
async def delete_asset_card(card_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """删除资产卡。只删卡，不动资产库里的设定图 / 音频。"""
    try:
        await asset_cards.delete_card(db, card_id)
    except asset_cards.AssetCardError as e:
        raise _fail(e) from e
    return {"ok": True}
