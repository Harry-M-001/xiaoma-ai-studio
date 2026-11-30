"""成片节点的「最后一公里」：转场 / 音效 / 字幕参数，以及字幕文字从哪儿来。

单测只钉两件能在离线状态负责的事：

1. **参数经过同一份清单**（`transitions.py` / `subtitles.py`）：认不出来的值退回默认，
   而不是原样塞进任务参数——原样塞的表现是「合并时才报一个 ffmpeg 看不懂的名字」。
2. **字幕文字按「资产 → 任务镜号 → 分镜表台词」取**，并去掉配音用的说话人标签。

真跑 ffmpeg 的合并与烧字幕属于真机验证，不进单测（要真素材，跑得也慢）。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import models  # noqa: F401  注册全部 ORM 模型
from app.database import Base
from app.models import Asset, ProjectShot, Task
from app.services import canvas_runner, runner


def _film_node(**data) -> dict:
    return {"id": "film-1", "type": "film", "position": {"x": 0, "y": 0}, "data": data}


def _video(asset_id: int) -> Asset:
    return Asset(id=asset_id, kind="video", filename=f"2026-11/{asset_id}.mp4",
                 original_name=f"{asset_id}.mp4", content_type="video/mp4", size=1024,
                 source="generated")


def _upstream(*assets: Asset) -> list[tuple[str, dict, list[Asset]]]:
    return [(f"v{i}", {"position": {"x": i * 100.0, "y": 0}}, [a])
            for i, a in enumerate(assets)]


async def _with_db(fn):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as db:
        await fn(db)
    await engine.dispose()


# ---------- 任务参数 ----------


def test_film_task_keeps_only_known_post_options():
    """转场 / 音效认不出来就退回默认（硬切 / 不加），字幕版式不认识就当没开。"""

    async def run(db):
        node = _film_node(
            transition="dissolve",
            transitionSeconds=0.8,
            sfx="whoosh",
            subtitleStyle="doc_bottom",
            subtitleScale=1.2,
        )
        tasks = await canvas_runner._create_film_task(
            db, 1, node, _upstream(_video(1), _video(2)), dry_run=True
        )
        params = json.loads(tasks[0].params_json)
        assert params["asset_ids"] == [1, 2]
        assert params["transition"] == "dissolve"
        assert params["transition_seconds"] == 0.8
        assert params["sfx"] == "whoosh"
        assert params["subtitle_style"] == "doc_bottom"
        assert params["subtitle_scale"] == 1.2
        # 任务标题要能当历史看：写清转场与字幕，而不是一句「合并」
        assert "转场" in tasks[0].prompt and "字幕" in tasks[0].prompt

        junk = _film_node(transition="不讲道理", sfx="不存在", subtitleStyle="nope")
        task = (await canvas_runner._create_film_task(
            db, 1, junk, _upstream(_video(1), _video(2)), dry_run=True
        ))[0]
        params = json.loads(task.params_json)
        assert params["transition"] == "cut", params
        assert params["sfx"] == "", params
        assert params["subtitle_style"] == "", params
        assert "转场" not in task.prompt and "字幕" not in task.prompt

    asyncio.run(_with_db(run))


def test_film_task_still_insists_on_two_segments():
    async def run(db):
        try:
            await canvas_runner._create_film_task(
                db, 1, _film_node(), _upstream(_video(1)), dry_run=True
            )
        except ValueError as e:
            assert "两段" in str(e), str(e)
            return
        raise AssertionError("只接一段也让它跑成片了")

    asyncio.run(_with_db(run))


# ---------- 字幕文字 ----------


def test_film_dialogue_comes_from_the_storyboard_and_drops_speaker_labels():
    """资产 → 任务镜号 → `ProjectShot.dialogue`；标签（「小焰：」）是给配音挑音色用的。"""

    async def run(db):
        # 两段视频：镜头 3 与镜头 4；镜头 3 的台词写了说话人，镜头 4 没有台词
        t3 = Task(kind="video", status="completed", model="m", prompt="p",
                  params_json=json.dumps({"shot_no": "3"}), canvas_project_id=7,
                  canvas_node_id="v1")
        t4 = Task(kind="video", status="completed", model="m", prompt="p",
                  params_json=json.dumps({"shot_no": "4"}), canvas_project_id=7,
                  canvas_node_id="v1")
        db.add_all([t3, t4])
        await db.commit()
        db.add(ProjectShot(project_id=7, shot_no="3", shot_id="s3",
                           heading="中景", dialogue="小焰：你终于来了。老陈：我不走。"))
        db.add(ProjectShot(project_id=7, shot_no="4", shot_id="s4", heading="特写"))
        await db.commit()

        a3 = _video(31)
        a3.task_id = t3.id
        a4 = _video(32)
        a4.task_id = t4.id
        texts = await runner._film_dialogue(db, 7, [a3, a4])

        assert texts[0] == "你终于来了。\n我不走。", texts
        assert texts[1] == "", texts

    asyncio.run(_with_db(run))


def test_film_dialogue_is_empty_when_assets_are_not_from_the_storyboard():
    """不是逐镜出片的视频（没有镜号）不该硬编一段字幕，也不该报错。"""

    async def run(db):
        plain = _video(41)
        assert await runner._film_dialogue(db, 7, [plain]) == [""]

    asyncio.run(_with_db(run))
