"""资产卡：跨项目实体、绑音色、锁版本，以及按名解析的回退路径。

这一项的核心验收只有一条：**换一集时，新画布提到老角色，能直接拿到上一集的设定图**。
其余（音色、锁版本、同名冲突）都是为了不把这张图悄悄换掉。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import Asset, AssetCard, Project, Task  # noqa: E402
from app.routers import asset_cards as router  # noqa: E402
from app.schemas import AssetCardImportIn, AssetCardIn, AssetCardPatchIn  # noqa: E402
from app.services import asset_cards as service  # noqa: E402
from app.services import canvas_runner  # noqa: E402


def _run(fn):  # noqa: ANN001
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def scenario():  # noqa: ANN202
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        try:
            async with maker() as db:
                return await fn(db)
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


async def _add_asset(db, kind: str, filename: str, **over) -> Asset:  # noqa: ANN001
    a = Asset(
        kind=kind,
        filename=filename,
        original_name=filename,
        content_type="image/png" if kind == "image" else "audio/mpeg",
        size=1,
        **over,
    )
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return a


async def _add_project(db, name: str = "第一集") -> Project:  # noqa: ANN001
    p = Project(name=name, canvas_json=json.dumps({"nodes": [], "edges": []}))
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return p


def test_creating_a_card_normalizes_category_and_binds_voice():
    async def scenario(db):  # noqa: ANN001
        img = await _add_asset(db, "image", "twilight.png")
        voice = await _add_asset(db, "audio", "twilight.mp3", name="小马音色")
        out = await router.create_asset_card(
            AssetCardIn(
                name="暮光闪闪",
                category="人物",  # 归一到「角色」
                visual="purple unicorn, violet mane",
                image_asset_id=img.id,
                voice_asset_id=voice.id,
            ),
            db,
        )
        assert out.category == "角色"
        assert out.imageAssetId == img.id and out.imageUrl == "/media/twilight.png"
        assert out.voiceAssetId == voice.id and out.voiceName == "小马音色"
        assert out.version == 1 and out.locked is False
        return out

    out = _run(scenario)
    assert out.name == "暮光闪闪"


def test_duplicate_name_in_the_same_scope_is_rejected():
    async def scenario(db):  # noqa: ANN001
        await router.create_asset_card(AssetCardIn(name="小焰"), db)
        with pytest.raises(HTTPException) as e:
            await router.create_asset_card(AssetCardIn(name="小焰"), db)
        assert e.value.status_code == 409, e.value.detail
        # 换一个项目作用域就不冲突：项目卡是各自独立的
        out = await router.create_asset_card(AssetCardIn(name="小焰", project_id=7), db)
        assert out.projectId == 7

    _run(scenario)


def test_locked_card_refuses_to_swap_the_reference_image():
    async def scenario(db):  # noqa: ANN001
        first = await _add_asset(db, "image", "v1.png")
        second = await _add_asset(db, "image", "v2.png")
        card = await router.create_asset_card(
            AssetCardIn(name="阿蓝", image_asset_id=first.id), db
        )

        locked = await router.update_asset_card(
            card.id, AssetCardPatchIn(locked=True), db
        )
        assert locked.locked is True

        with pytest.raises(HTTPException) as e:
            await router.update_asset_card(
                card.id, AssetCardPatchIn(image_asset_id=second.id), db
            )
        assert e.value.status_code == 409 and "锁" in str(e.value.detail), e.value.detail

        # 显式解锁 + 换图：允许，版本号 +1（下游参考图变化必须留下版本痕迹）
        out = await router.update_asset_card(
            card.id,
            AssetCardPatchIn(locked=False, image_asset_id=second.id),
            db,
        )
        assert out.imageAssetId == second.id
        assert out.version == 2, out.version

    _run(scenario)


def test_optimistic_version_conflict_is_reported():
    async def scenario(db):  # noqa: ANN001
        card = await service.create_card(db, {"name": "小马"})
        with pytest.raises(service.CardConflict):
            await service.update_card(
                db, card.id, {"visual": "x", "version": card.version + 1}
            )

    _run(scenario)


def test_referencing_the_wrong_asset_kind_is_rejected():
    async def scenario(db):  # noqa: ANN001
        img = await _add_asset(db, "image", "a.png")
        with pytest.raises(HTTPException) as e:
            await router.create_asset_card(
                AssetCardIn(name="小焰", voice_asset_id=img.id), db
            )
        assert e.value.status_code == 400 and "音频" in str(e.value.detail), e.value.detail

        with pytest.raises(HTTPException) as e2:
            await router.create_asset_card(
                AssetCardIn(name="小焰", image_asset_id=9999), db
            )
        assert e2.value.status_code == 400 and "不存在" in str(e2.value.detail)

    _run(scenario)


def test_listing_by_project_returns_global_plus_that_projects_cards():
    async def scenario(db):  # noqa: ANN001
        p1 = await _add_project(db, "第一集")
        p2 = await _add_project(db, "第二集")
        await service.create_card(db, {"name": "全局角色"})
        await service.create_card(db, {"name": "一集角色", "project_id": p1.id})
        await service.create_card(db, {"name": "二集角色", "project_id": p2.id})

        rows = await service.list_cards(db, project_id=p1.id)
        names = [r.name for r in rows]
        assert names == ["一集角色", "全局角色"], names  # 项目卡在前
        all_names = [r.name for r in await service.list_cards(db)]
        assert len(all_names) == 3

    _run(scenario)


def test_mention_falls_back_to_a_cross_project_card():
    """换集验收：第二集的画布里提到第一集的老角色，直接挂上卡片上的设定图。"""

    async def scenario(db):  # noqa: ANN001
        p1 = await _add_project(db, "第一集")
        p2 = await _add_project(db, "第二集")
        card_img = await _add_asset(db, "image", "twilight.png")
        # 卡片是全局卡：第一集的设定图，第二集也能用
        await service.create_card(
            db,
            {
                "name": "暮光闪闪",
                "category": "角色",
                "visual": "purple unicorn",
                "image_asset_id": card_img.id,
            },
        )
        assert p1.id != p2.id

        refs, names = await canvas_runner._inject_asset_refs(
            db, p2.id, "暮光闪闪走进花园", []
        )
        assert names == ["暮光闪闪"], names
        assert [a.id for a in refs] == [card_img.id]

    _run(scenario)


def test_project_asset_still_wins_over_the_card():
    """现有「项目内按名挂图」的优先级不变：项目里出过图就用项目里那张。"""

    async def scenario(db):  # noqa: ANN001
        pid = (await _add_project(db, "第一集")).id
        card_img = await _add_asset(db, "image", "card.png")
        await service.create_card(
            db, {"name": "小焰", "image_asset_id": card_img.id}
        )

        task = Task(kind="image", status="completed", model="m", prompt="",
                    params_json="{}", canvas_project_id=pid, canvas_node_id="img")
        db.add(task)
        await db.commit()
        await db.refresh(task)
        own = Asset(
            kind="image", filename="own.png", original_name="own.png",
            content_type="image/png", size=1, name="小焰", task_id=task.id,
        )
        db.add(own)
        await db.commit()
        await db.refresh(own)

        refs, names = await canvas_runner._inject_asset_refs(db, pid, "小焰抬头", [])
        assert names == ["小焰"]
        assert [a.id for a in refs] == [own.id], "项目里的图被卡片顶掉了"

    _run(scenario)


def test_project_card_wins_over_a_global_card_of_the_same_name():
    async def scenario(db):  # noqa: ANN001
        pid = (await _add_project(db, "第一集")).id
        global_img = await _add_asset(db, "image", "global.png")
        local_img = await _add_asset(db, "image", "local.png")
        await service.create_card(
            db, {"name": "小焰", "image_asset_id": global_img.id}
        )
        await service.create_card(
            db, {"name": "小焰", "project_id": pid, "image_asset_id": local_img.id}
        )
        refs, _ = await canvas_runner._inject_asset_refs(db, pid, "小焰笑了", [])
        assert [a.id for a in refs] == [local_img.id]

    _run(scenario)


def test_deleting_a_card_leaves_the_asset_alone():
    async def scenario(db):  # noqa: ANN001
        img = await _add_asset(db, "image", "keep.png")
        card = await service.create_card(db, {"name": "小焰", "image_asset_id": img.id})
        await router.delete_asset_card(card.id, db)
        assert await db.get(AssetCard, card.id) is None
        assert await db.get(Asset, img.id) is not None, "删卡不该动资产库里的图"

    _run(scenario)


def test_import_upgrades_existing_assets_into_global_cards():
    """存量项目一键升级：项目里已出过的设定图变成全局卡，换集直接可用。"""

    async def scenario(db):  # noqa: ANN001
        pid = (await _add_project(db, "第一集")).id
        task = Task(
            kind="image", status="completed", model="m", prompt="", params_json="{}",
            canvas_project_id=pid, canvas_node_id="assetImage",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        first = Asset(
            kind="image", filename="twilight-v1.png", original_name="twilight-v1.png",
            content_type="image/png", size=1, name="暮光闪闪", category="角色",
            prompt="character reference sheet of purple unicorn", task_id=task.id,
        )
        second = Asset(
            kind="image", filename="twilight-v2.png", original_name="twilight-v2.png",
            content_type="image/png", size=1, name="暮光闪闪", category="角色",
            task_id=task.id,
        )
        scene = Asset(
            kind="image", filename="garden.png", original_name="garden.png",
            content_type="image/png", size=1, name="花园", category="场景",
            task_id=task.id,
        )
        db.add_all([first, second, scene])
        await db.commit()

        out = await router.import_asset_cards(AssetCardImportIn(project_id=pid), db)
        assert out.total == 2 and out.skipped == 0
        names = [c.name for c in out.created]
        assert names == ["暮光闪闪", "花园"], names
        assert all(c.projectId is None for c in out.created), "默认应升级成全局卡"
        # 同名取最早那张，后面的补跑版本不覆盖它
        twilight = next(c for c in out.created if c.name == "暮光闪闪")
        assert twilight.imageAssetId == first.id

        # 再导入一次：全部跳过，不覆盖用户改过的卡
        again = await router.import_asset_cards(AssetCardImportIn(project_id=pid), db)
        assert again.created == [] and again.skipped == 2

        # 换一集也能按名挂上这张图
        p2 = await _add_project(db, "第二集")
        refs, hit = await canvas_runner._inject_asset_refs(
            db, p2.id, "暮光闪闪走进花园", []
        )
        assert set(hit) == {"暮光闪闪", "花园"}
        assert {a.id for a in refs} == {first.id, scene.id}

    _run(scenario)

