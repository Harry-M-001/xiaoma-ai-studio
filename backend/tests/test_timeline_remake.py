"""时间轴选段重拍：成片区间 → 镜号 → 只补这一镜。

验收对准「不要重跑整条片子」：拖中第 2 镜的区间，只给第 2 镜派任务；
其余镜头的任务数、已选结果都不变。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import Asset, Project, ProjectShot, Task  # noqa: E402
from app.services import canvas_runner, ffmpeg_service, provider_store  # noqa: E402

logging.getLogger("app.services.canvas_runner").setLevel(logging.CRITICAL)

SHEET = """### 镜头1 | 全景 | 缓慢推近 | 4s
- 画面：小焰站在花园中央

### 镜头2 | 中景 | 固定 | 3s
- 画面：阿蓝从树后探出头

### 镜头3 | 特写 | 推进 | 2s
- 画面：两人对视
"""


class _FakeResolved:
    class _Svc:
        id = 1

    service = _Svc()
    adapter = None
    model_name = "fake-model"


def _run(fn):  # noqa: ANN001
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    real_session = canvas_runner.SessionLocal
    real_resolve = provider_store.resolve_model
    real_start = canvas_runner.runner.start_or_fail
    real_probe = ffmpeg_service.probe
    started: list[int] = []

    async def fake_resolve(db, model_key, modality):  # noqa: ANN001, ARG001
        return _FakeResolved()

    async def fake_start(kind, task_id):  # noqa: ANN001, ARG001
        started.append(task_id)
        return True

    async def fake_probe(path):  # noqa: ANN001, ARG001
        return {}

    async def scenario():  # noqa: ANN202
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        canvas_runner.SessionLocal = maker
        provider_store.resolve_model = fake_resolve
        canvas_runner.runner.start_or_fail = fake_start
        ffmpeg_service.probe = fake_probe
        try:
            await fn(maker, started)
        finally:
            canvas_runner.SessionLocal = real_session
            provider_store.resolve_model = real_resolve
            canvas_runner.runner.start_or_fail = real_start
            ffmpeg_service.probe = real_probe
            await engine.dispose()

    asyncio.run(scenario())


def _doc() -> dict:
    return {
        "schemaVersion": 1,
        "nodes": [
            {
                "id": "sb",
                "type": "storyboard",
                "position": {"x": 0, "y": 0},
                "data": {"docText": SHEET, "prompt": "", "model_key": "m1"},
            },
            {
                "id": "simg",
                "type": "storyboardImage",
                "position": {"x": 300, "y": 0},
                "data": {"model_key": "m1", "size": "1024x1024", "n": 1, "shotLimit": 6},
            },
            {
                "id": "sv",
                "type": "video",
                "position": {"x": 600, "y": 0},
                "data": {"shotVideo": "on", "mode": "text2video", "model_key": "m1"},
            },
            {"id": "film", "type": "film", "position": {"x": 900, "y": 0}, "data": {}},
        ],
        "edges": [
            {"id": "e1", "source": "sb", "target": "simg"},
            {"id": "e2", "source": "simg", "target": "sv"},
            {"id": "e3", "source": "sv", "target": "film"},
        ],
        "viewport": {},
    }


async def _seed(maker, *, durations=(4, 3, 2), transition="cut", seconds=0.5, film=True):  # noqa: ANN001
    """建项目 + 三镜视频 + 成片任务，返回 (项目 id, 成片任务 id, 视频资产 id 列表)。"""
    async with maker() as db:
        project = Project(name="重拍测试", canvas_json=json.dumps(_doc(), ensure_ascii=False))
        db.add(project)
        await db.commit()
        await db.refresh(project)
        pid = project.id

        # 上游分镜表产物（逐镜补跑要重新解析它）
        doc_task = Task(
            kind="text", status="completed", service_id=1, model="m1", prompt="",
            params_json="{}", canvas_project_id=pid, canvas_node_id="sb",
            completed_at=datetime(2026, 12, 1, 10, 0, 0),
        )
        db.add(doc_task)
        await db.commit()
        await db.refresh(doc_task)
        db.add(
            Asset(
                kind="document", filename="sheet.md", original_name="sheet.md",
                content_type="text/markdown", size=1, task_id=doc_task.id,
            )
        )

        asset_ids: list[int] = []
        for i, (no, seconds_len) in enumerate(zip(("1", "2", "3"), durations), 1):
            t = Task(
                kind="video", status="completed", service_id=1, model="m1", prompt="",
                params_json=json.dumps({"shot_no": no}), canvas_project_id=pid,
                canvas_node_id="sv", completed_at=datetime(2026, 12, 1, 11, 0, 0),
            )
            db.add(t)
            await db.commit()
            await db.refresh(t)
            a = Asset(
                kind="video", filename=f"shot{no}.mp4", original_name=f"shot{no}.mp4",
                content_type="video/mp4", size=1, duration=seconds_len, task_id=t.id,
            )
            db.add(a)
            await db.commit()
            await db.refresh(a)
            asset_ids.append(a.id)
            db.add(
                ProjectShot(
                    project_id=pid, shot_no=no, shot_id=f"sid-{no}",
                    heading=f"镜头{no}", dialogue="",
                )
            )
        await db.commit()

        film_task_id = None
        if film:
            film_task = Task(
                kind="film", status="completed", service_id=None, model="local:ffmpeg",
                prompt="成片",
                params_json=json.dumps(
                    {
                        "asset_ids": asset_ids,
                        "transition": transition,
                        "transition_seconds": seconds,
                    }
                ),
                canvas_project_id=pid, canvas_node_id="film",
                completed_at=datetime(2026, 12, 1, 12, 0, 0),
            )
            db.add(film_task)
            await db.commit()
            await db.refresh(film_task)
            film_task_id = film_task.id
        return pid, film_task_id, asset_ids


def test_timeline_maps_each_clip_to_its_shot():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid, film_id, _ids = await _seed(maker)
        async with maker() as db:
            data = await canvas_runner.shot_timeline(db, pid)
        assert data["filmTaskId"] == film_id
        assert data["duration"] == 9.0
        assert [it["shotNo"] for it in data["items"]] == ["1", "2", "3"]
        assert [it["shotId"] for it in data["items"]] == ["sid-1", "sid-2", "sid-3"]
        assert [(it["start"], it["end"]) for it in data["items"]] == [
            (0.0, 4.0), (4.0, 7.0), (7.0, 9.0),
        ]

    _run(scenario)


def test_remaking_a_range_only_reruns_the_shot_inside_it():
    async def scenario(maker, started):  # noqa: ANN001
        pid, _film, _ids = await _seed(maker)
        out = await canvas_runner.remake_range(
            pid, 4.2, 5.1, node_id="simg"  # 落在第 2 镜（4–7 秒）
        )
        assert [s["no"] for s in out["shots"]] == ["2"], out["shots"]
        assert out["taskCount"] == 1 and len(started) == 1

        async with maker() as db:
            rows = (
                await db.execute(
                    select(Task).where(Task.canvas_project_id == pid)
                )
            ).scalars().all()
        shot_tasks = [t for t in rows if canvas_runner.read_task_params(t).get("shot_no")]
        by_shot = {}
        for t in shot_tasks:
            by_shot.setdefault(canvas_runner.read_task_params(t)["shot_no"], 0)
            by_shot[canvas_runner.read_task_params(t)["shot_no"]] += 1
        # 种子数据本来每镜一条；重拍只该给第 2 镜再加一条
        assert by_shot == {"1": 1, "2": 2, "3": 1}, f"重拍牵动了别的镜：{by_shot}"
        async with maker() as db:
            fresh = await db.get(Task, started[0])
        assert canvas_runner.read_task_params(fresh)["shot_no"] == "2"

    _run(scenario)


def test_a_range_covering_a_transition_remakes_both_shots():
    """转场处两段是交叠的：拖过交界点，两边都要重拍（否则接不上）。"""

    async def scenario(maker, started):  # noqa: ANN001
        # 4/3/2 秒 + 0.5 秒叠化：三段在成片里的起点是 0 / 3.5 / 6.0
        pid, _film, _ids = await _seed(maker, transition="dissolve", seconds=0.5)
        async with maker() as db:
            data = await canvas_runner.shot_timeline(db, pid)
        assert [(it["start"], it["end"]) for it in data["items"]] == [
            (0.0, 3.5), (3.5, 6.0), (6.0, 8.0),
        ]
        assert data["duration"] == 8.0, "成片时长没按转场口径算（会与区间末端对不上）"
        out = await canvas_runner.remake_range(pid, 5.9, 6.2, node_id="simg")
        assert [s["no"] for s in out["shots"]] == ["2", "3"]
        assert out["taskCount"] == 2 and len(started) == 2

    _run(scenario)


def test_a_range_without_any_shot_is_rejected():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid, _film, _ids = await _seed(maker)
        with pytest.raises(ValueError) as e:
            await canvas_runner.remake_range(pid, 100, 101, node_id="simg")
        assert "没有对应的镜头" in str(e.value)
        assert started == [], "没有命中镜头却派了任务"

    _run(scenario)


def test_bad_range_and_missing_film_are_reported_separately():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid, _film, _ids = await _seed(maker)
        with pytest.raises(ValueError) as e:
            await canvas_runner.remake_range(pid, 5, 5, node_id="simg")
        assert "晚于" in str(e.value)
        with pytest.raises(ValueError):
            await canvas_runner.remake_range(pid, -1, 2, node_id="simg")

        pid2, _f2, _i2 = await _seed(maker, film=False)
        with pytest.raises(canvas_runner.TimelineNotFound) as e2:
            await canvas_runner.remake_range(pid2, 0, 1, node_id="simg")
        assert "成片" in str(e2.value)
        # 读时间轴同样是 404 口径
        async with maker() as db:
            with pytest.raises(canvas_runner.TimelineNotFound):
                await canvas_runner.shot_timeline(db, pid2)

    _run(scenario)


def test_http_endpoints_map_404_and_400():
    """前端拿到的是 404 / 400，不是一句笼统的 500。"""
    from app.routers import canvas as canvas_router

    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid, _film, _ids = await _seed(maker)
        out = await canvas_router.remake_timeline_range(
            pid, canvas_router.TimelineRemakeIn(start=4.2, end=5.1, node_id="simg")
        )
        assert out["taskCount"] == 1

        with pytest.raises(HTTPException) as e:
            await canvas_router.remake_timeline_range(
                pid, canvas_router.TimelineRemakeIn(start=50, end=51, node_id="simg")
            )
        assert e.value.status_code == 400

        pid2, _f2, _i2 = await _seed(maker, film=False)
        async with maker() as db:
            with pytest.raises(HTTPException) as e2:
                await canvas_router.get_shot_timeline(pid2, db=db)
        assert e2.value.status_code == 404

    _run(scenario)
