"""镜头工作台：稳定 shot_id、按镜补跑、人工审核。

首版只补三件事（路线图定义）：稳定镜头 ID、审核状态、按镜补跑。
这里的验收对准「改第 7 镜」那条：补跑一镜只派这一镜的任务，其余镜头不重做、
已选结果不动；老项目第一次打开时按顺序补号，不改写分镜内容。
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

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import Asset, Project, ProjectShot, Task  # noqa: E402
from app.services import canvas_runner, provider_store  # noqa: E402

logging.getLogger("app.services.canvas_runner").setLevel(logging.CRITICAL)

SHEET = """### 镜头1 | 全景 | 缓慢推近 | 4s
- 画面：小焰站在花园中央
- 台词：小焰：你好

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
    started: list[int] = []

    async def fake_resolve(db, model_key, modality):  # noqa: ANN001, ARG001
        return _FakeResolved()

    async def fake_start(kind, task_id):  # noqa: ANN001, ARG001
        started.append(task_id)
        return True

    async def scenario():  # noqa: ANN202
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        canvas_runner.SessionLocal = maker
        provider_store.resolve_model = fake_resolve
        canvas_runner.runner.start_or_fail = fake_start
        try:
            await fn(maker, started)
        finally:
            canvas_runner.SessionLocal = real_session
            provider_store.resolve_model = real_resolve
            canvas_runner.runner.start_or_fail = real_start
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
        ],
        "edges": [{"id": "e1", "source": "sb", "target": "simg"}],
        "viewport": {},
    }


async def _seed(maker, doc: dict | None = None) -> int:  # noqa: ANN001
    async with maker() as db:
        p = Project(name="镜头台测试", canvas_json=json.dumps(doc or _doc(), ensure_ascii=False))
        db.add(p)
        await db.commit()
        await db.refresh(p)
        pid = p.id
        # 上游分镜节点跑过一次：正文在产物里，节点上也有一份 docText
        t = Task(
            kind="text",
            status="completed",
            service_id=1,
            model="m1",
            prompt="",
            params_json="{}",
            canvas_project_id=pid,
            canvas_node_id="sb",
            completed_at=datetime(2026, 11, 23, 10, 0, 0),
        )
        db.add(t)
        await db.commit()
        await db.refresh(t)
        db.add(
            Asset(
                kind="document",
                filename="sheet.md",
                original_name="sheet.md",
                content_type="text/markdown",
                size=10,
                task_id=t.id,
            )
        )
        await db.commit()
    return pid


def _doc_with_video() -> dict:
    """带「逐镜出片」视频节点的画布：选片写回的就是这个节点的 `data.picks`。"""
    doc = _doc()
    doc["nodes"].append(
        {
            "id": "sv",
            "type": "video",
            "position": {"x": 600, "y": 0},
            "data": {"shotVideo": "on", "mode": "text2video", "model_key": "m1"},
        }
    )
    doc["edges"].append({"id": "e2", "source": "simg", "target": "sv"})
    return doc


async def _seed_video(maker, pid: int, shot_no: str, filename: str) -> int:  # noqa: ANN001
    """给某一镜补一条已完成的视频产物，返回资产 id。"""
    async with maker() as db:
        t = Task(
            kind="video",
            status="completed",
            service_id=1,
            model="m1",
            prompt="",
            params_json=json.dumps({"shot_no": shot_no}),
            canvas_project_id=pid,
            canvas_node_id="sv",
            completed_at=datetime(2026, 11, 23, 12, 0, 0),
        )
        db.add(t)
        await db.commit()
        await db.refresh(t)
        a = Asset(
            kind="video",
            filename=filename,
            original_name=filename,
            content_type="video/mp4",
            size=1,
            task_id=t.id,
        )
        db.add(a)
        await db.commit()
        await db.refresh(a)
        return a.id


def _canvas_node(canvas_json: str, node_id: str) -> dict:
    doc = json.loads(canvas_json)
    return next(n for n in doc["nodes"] if n["id"] == node_id)


def test_shot_ids_are_stable_and_backfilled_in_order():
    """第一次出片按镜号补号；再解析一次不能换号（换号等于审核记录全丢）。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        await canvas_runner.run_shot(pid, "2", node_id="simg")

        async with maker() as db:
            rows = (
                await db.execute(
                    select(ProjectShot).where(ProjectShot.project_id == pid).order_by(ProjectShot.id)
                )
            ).scalars().all()
        assert [r.shot_no for r in rows] == ["1", "2", "3"], "补号没有覆盖整张分镜表"
        before = {r.shot_no: r.shot_id for r in rows}

        # 再解析一次（换一个节点跑）：身份必须还是原来那三个
        await canvas_runner.run_shot(pid, "3", node_id="simg")
        async with maker() as db:
            rows = (
                await db.execute(
                    select(ProjectShot).where(ProjectShot.project_id == pid).order_by(ProjectShot.id)
                )
            ).scalars().all()
        assert {r.shot_no: r.shot_id for r in rows} == before, "shot_id 不稳定"
        assert rows[0].dialogue.startswith("小焰"), "对白没有登记进镜头记录"

    _run(scenario)


def test_rerunning_one_shot_only_creates_one_task_for_that_shot():
    """改第 7 镜只补这一镜：任务数必须是 1，参数里带的是这一镜的镜号。"""
    async def scenario(maker, started):  # noqa: ANN001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "2", node_id="simg")
        assert len(started) == 1, f"按镜补跑派了 {len(started)} 个任务"

        async with maker() as db:
            rows = (await db.execute(select(Task).where(Task.canvas_project_id == pid))).scalars().all()
        shot_tasks = [t for t in rows if canvas_runner.read_task_params(t).get("shot_no") == "2"]
        assert len(shot_tasks) == 1
        assert shot_tasks[0].run_id, "按镜补跑的任务没盖上 run_id"

    _run(scenario)


def test_rerunning_an_unknown_shot_is_rejected():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        with pytest.raises(ValueError) as e:
            await canvas_runner.run_shot(pid, "99", node_id="simg")
        assert "找不到" in str(e.value)

    _run(scenario)


def test_workbench_lists_shots_with_candidates_and_status():
    """工作台每行要能拿到：身份、审核状态、首帧候选、视频候选、对白。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            t = Task(
                kind="image",
                status="completed",
                service_id=1,
                model="m1",
                prompt="",
                params_json=json.dumps({"shot_no": "1"}),
                canvas_project_id=pid,
                canvas_node_id="simg",
                completed_at=datetime(2026, 11, 23, 11, 0, 0),
            )
            db.add(t)
            await db.commit()
            await db.refresh(t)
            db.add(
                Asset(
                    kind="image",
                    filename="shot1.png",
                    original_name="shot1.png",
                    content_type="image/png",
                    size=1,
                    task_id=t.id,
                )
            )
            await db.commit()

        async with maker() as db:
            data = await canvas_runner.list_shots(db, pid)
        assert [s["no"] for s in data["shots"]] == ["1", "2", "3"]
        first = data["shots"][0]
        assert first["shotId"] and first["status"] == "pending"
        assert len(first["images"]) == 1 and first["images"][0]["url"].startswith("/media/")
        assert data["videoNodeId"] == "" and data["imageNodeId"] == "simg"

    _run(scenario)


def test_review_status_is_validated_and_saved():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            out = await canvas_runner.set_shot_status(db, pid, shot_id, "approved")
        assert out["status"] == "approved"

        async with maker() as db:
            with pytest.raises(ValueError):
                await canvas_runner.set_shot_status(db, pid, shot_id, "随便写的")
            with pytest.raises(ValueError):
                await canvas_runner.set_shot_status(db, pid, "no-such-shot", "approved")

    _run(scenario)


def test_rerunning_a_shot_resets_its_review_status():
    """补跑出新候选后，旧的「通过」不能继续给新片背书。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            await canvas_runner.set_shot_status(db, pid, shot_id, "approved")

        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            status = (
                await db.execute(
                    select(ProjectShot.status).where(ProjectShot.shot_id == shot_id)
                )
            ).scalar_one()
        assert status == "pending", "补跑之后审核状态没有回到待审"

    _run(scenario)


def test_picking_a_shot_video_writes_into_the_video_node_picks():
    """工作台选片写的是画布视频节点的 `data.picks`——与「定稿」同一份数据，不另存一套。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker, _doc_with_video())
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        v1 = await _seed_video(maker, pid, "1", "s1-a.mp4")
        await _seed_video(maker, pid, "1", "s1-b.mp4")  # 更新的一条：不选它

        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            out = await canvas_runner.set_shot_pick(db, pid, shot_id, v1)
        assert out["pickedAssetId"] == v1
        assert out["revision"] == 1, "选片没把新版本号带回来，前端会拿旧版本号去保存"

        async with maker() as db:
            data = await canvas_runner.list_shots(db, pid)
            project = await db.get(Project, pid)
        shot = next(s for s in data["shots"] if s["no"] == "1")
        assert shot["pickedAssetId"] == v1
        assert shot["videos"][0]["id"] == v1, "选中的那条没排到最前（只展示前几条时会看不见）"
        assert data["videoNodeId"] == "sv"
        node = _canvas_node(project.canvas_json, "sv")
        assert node["data"]["picks"] == {"shot:1": v1}, "选片没写回画布，下游会读到另一条"
        assert project.canvas_revision == 1, "改画布没升版本号，别处打开的画布收不到冲突提示"

    _run(scenario)


def test_pick_rejects_other_shots_and_non_video_then_can_be_cleared():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker, _doc_with_video())
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        v1 = await _seed_video(maker, pid, "1", "s1.mp4")
        v2 = await _seed_video(maker, pid, "2", "s2.mp4")

        async with maker() as db:
            rows = (
                await db.execute(select(ProjectShot).where(ProjectShot.project_id == pid))
            ).scalars().all()
            by_no = {r.shot_no: r for r in rows}
            with pytest.raises(ValueError) as e:
                await canvas_runner.set_shot_pick(db, pid, by_no["1"].shot_id, v2)
            assert "不属于" in str(e.value)
            with pytest.raises(ValueError):
                await canvas_runner.set_shot_pick(db, pid, "no-such-shot", v1)

            img = Asset(
                kind="image",
                filename="x.png",
                original_name="x.png",
                content_type="image/png",
                size=1,
            )
            db.add(img)
            await db.commit()
            await db.refresh(img)
            with pytest.raises(ValueError) as e2:
                await canvas_runner.set_shot_pick(db, pid, by_no["1"].shot_id, img.id)
            assert "只能选视频" in str(e2.value)

            await canvas_runner.set_shot_pick(db, pid, by_no["1"].shot_id, v1)
            out = await canvas_runner.set_shot_pick(db, pid, by_no["1"].shot_id, None)
        assert out["pickedAssetId"] is None

        async with maker() as db:
            data = await canvas_runner.list_shots(db, pid)
            project = await db.get(Project, pid)
        shot = next(s for s in data["shots"] if s["no"] == "1")
        assert shot["pickedAssetId"] is None, "取消选择之后工作台还显示着已选"
        assert _canvas_node(project.canvas_json, "sv")["data"]["picks"] == {}

    _run(scenario)


def test_picking_without_a_shot_video_node_is_rejected():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)  # 只有分镜图节点，没有逐镜出片
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            with pytest.raises(ValueError) as e:
                await canvas_runner.set_shot_pick(db, pid, shot_id, 1)
        assert "选不了片" in str(e.value)

    _run(scenario)


def test_editing_dialogue_survives_a_rerun_of_the_shot():
    """手改的台词不能被「补跑一镜」重解析分镜表时冲掉——冲掉了字幕与配音就不对了。"""

    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            out = await canvas_runner.set_shot_dialogue(db, pid, shot_id, "小焰：这句是我改的")
        assert out["dialogue"] == "小焰：这句是我改的" and out["dialogueEdited"] is True

        # 再补跑一次这一镜：会重新解析分镜表并把台词写回镜头记录
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            row = (
                await db.execute(
                    select(ProjectShot).where(ProjectShot.project_id == pid, ProjectShot.shot_no == "1")
                )
            ).scalar_one()
            data = await canvas_runner.list_shots(db, pid)
        assert row.dialogue == "小焰：这句是我改的", "补跑把用户改过的台词冲掉了"
        assert next(s for s in data["shots"] if s["no"] == "1")["dialogueEdited"] is True

    _run(scenario)


def test_reset_restores_the_dialogue_from_the_storyboard():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            await canvas_runner.set_shot_dialogue(db, pid, shot_id, "临时改一句")
            out = await canvas_runner.set_shot_dialogue(db, pid, shot_id, None)
        assert out["dialogueEdited"] is False
        assert out["dialogue"] == "小焰：你好", "复原没有回到分镜表里那句"

        # 复原之后再补跑，跟随分镜表（手改标记已清掉）
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            row = (
                await db.execute(
                    select(ProjectShot).where(ProjectShot.project_id == pid, ProjectShot.shot_no == "1")
                )
            ).scalar_one()
        assert row.dialogue == "小焰：你好"

    _run(scenario)


def test_editing_an_unknown_shot_is_rejected():
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            with pytest.raises(ValueError):
                await canvas_runner.set_shot_dialogue(db, pid, "no-such-shot", "x")
            shot_id = (
                await db.execute(
                    select(ProjectShot.shot_id).where(
                        ProjectShot.project_id == pid, ProjectShot.shot_no == "1"
                    )
                )
            ).scalar_one()
            with pytest.raises(ValueError) as e:
                await canvas_runner.set_shot_dialogue(db, pid, shot_id, "x" * 2001)
            assert "太长" in str(e.value)

    _run(scenario)


def test_the_workbench_lists_all_video_candidates():
    """候选不能在后端截断：补跑几次就超过 3 条，截断后第 4 条以后永远点不到。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        pid = await _seed(maker, _doc_with_video())
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        for i in range(6):
            await _seed_video(maker, pid, "1", f"s1-{i}.mp4")
        async with maker() as db:
            data = await canvas_runner.list_shots(db, pid)
        shot = next(s for s in data["shots"] if s["no"] == "1")
        assert len(shot["videos"]) == 6, f"只回了 {len(shot['videos'])} 条候选"

    _run(scenario)


def test_the_workbench_knows_which_film_node_consumes_the_shots():
    """「用所选重出成片」要能直接跑那个节点：工作台得知道它接在哪。"""
    async def scenario(maker, started):  # noqa: ANN001, ARG001
        doc = _doc_with_video()
        doc["nodes"].append(
            {
                "id": "film",
                "type": "film",
                "position": {"x": 900, "y": 0},
                "data": {},
            }
        )
        doc["edges"].append({"id": "e3", "source": "sv", "target": "film"})
        pid = await _seed(maker, doc)
        await canvas_runner.run_shot(pid, "1", node_id="simg")
        async with maker() as db:
            data = await canvas_runner.list_shots(db, pid)
        assert data["filmNodeId"] == "film"

        # 没接成片时如实给空串，前端据此把按钮置灰
        pid2 = await _seed(maker, _doc_with_video())
        await canvas_runner.run_shot(pid2, "1", node_id="simg")
        async with maker() as db:
            data2 = await canvas_runner.list_shots(db, pid2)
        assert data2["filmNodeId"] == ""

    _run(scenario)
