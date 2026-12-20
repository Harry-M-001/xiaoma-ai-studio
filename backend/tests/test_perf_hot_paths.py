"""首屏热点：Ollama 探测不再阻塞、静态资源有压缩与长缓存。

以及《换语言重写可行性评估》P1 六项的回归用例：
任务列表 N+1、对话连接复用、画布轮询瘦身与 gzip、缩略图、showcase、SQLite PRAGMA。
"""

from __future__ import annotations

import asyncio
import glob
import json
import sys
import time
from pathlib import Path

import httpx
from sqlalchemy import delete, event, text

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.main import app  # noqa: E402
from app.services import ollama_service  # noqa: E402


def test_setup_status_ollama_probe_never_blocks(monkeypatch):
    """没有缓存时立刻回「检测中」，不等 4 秒的端口探测。"""
    monkeypatch.setattr(ollama_service, "_cache", None)
    monkeypatch.setattr(ollama_service, "_probing", False)
    scheduled: list[str] = []
    monkeypatch.setattr(ollama_service, "_schedule_probe", lambda host: scheduled.append(host))

    started = time.monotonic()
    info = asyncio.run(ollama_service.detect(cached_only=True))
    elapsed = time.monotonic() - started

    assert info["error"] == "detecting", info
    assert elapsed < 0.2, elapsed
    assert scheduled, "应当顺手在后台补一次探测"


def test_stale_ollama_result_is_served_immediately(monkeypatch):
    """缓存过期也先给旧值（stale-while-revalidate），不要让首屏等探测。"""
    stale = {"running": True, "baseUrl": ollama_service.DEFAULT_HOST, "models": ["qwen3:4b"], "error": ""}
    monkeypatch.setattr(
        ollama_service, "_cache",
        (time.monotonic() - 9999, ollama_service.DEFAULT_HOST, stale),
    )
    monkeypatch.setattr(ollama_service, "_probing", False)
    calls: list[str] = []
    monkeypatch.setattr(ollama_service, "_schedule_probe", lambda host: calls.append(host))

    started = time.monotonic()
    info = asyncio.run(ollama_service.detect(cached_only=True))
    elapsed = time.monotonic() - started

    assert info["running"] is True and info["models"] == ["qwen3:4b"], info
    assert elapsed < 0.2, elapsed
    assert calls, "过期缓存应当触发后台刷新"


def test_hashed_assets_are_gzipped_and_cached_forever():
    assets = glob.glob(str(BACKEND.parent / "frontend" / "webroot" / "assets" / "index-*.js"))
    if not assets:
        return  # 未构建前端时跳过（CI 里先 npm run build）
    name = Path(assets[0]).name

    async def case() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/assets/{name}", headers={"Accept-Encoding": "gzip"})
            assert resp.status_code == 200, resp.text
            assert resp.headers.get("content-encoding") == "gzip", dict(resp.headers)
            assert "immutable" in (resp.headers.get("cache-control") or ""), dict(resp.headers)
            # `.js` 的 MIME 由标准库 mimetypes 给：Linux 上多为 text/javascript，
            # Windows 注册表会给 application/javascript，两者都是对的（浏览器都认）。
            ctype = resp.headers.get("content-type", "")
            assert ctype.startswith(("text/javascript", "application/javascript")), dict(resp.headers)

    asyncio.run(case())


def test_task_list_loads_all_assets_with_one_query():
    """50 条任务的资产必须一次 IN 查完，而不是 50 次往返（N+1）。"""
    from app.database import SessionLocal, engine
    from app.models import Asset, Task
    from app.routers.generation import _tasks_to_out

    async def case() -> None:
        async with SessionLocal() as db:
            tasks = [
                Task(kind="image", status="completed", model="mock",
                     prompt="perf-n1", params_json="{}", progress=100)
                for _ in range(50)
            ]
            db.add_all(tasks)
            await db.flush()
            for task in tasks:
                db.add_all([
                    Asset(kind="image", filename=f"perf/{task.id}-a.png", task_id=task.id),
                    Asset(kind="image", filename=f"perf/{task.id}-b.png", task_id=task.id),
                ])
            await db.commit()
            task_ids = [t.id for t in tasks]

            statements: list[str] = []

            def before_cursor(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
                statements.append(statement)

            event.listen(engine.sync_engine, "before_cursor_execute", before_cursor)
            try:
                out = await _tasks_to_out(db, tasks)
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", before_cursor)

            try:
                assert len(out) == 50
                assert all(len(item.assets) == 2 for item in out)
                asset_queries = [s for s in statements if "FROM assets" in s]
                assert len(asset_queries) == 1, asset_queries
            finally:
                await db.execute(delete(Asset).where(Asset.task_id.in_(task_ids)))
                await db.execute(delete(Task).where(Task.id.in_(task_ids)))
                await db.commit()

    asyncio.run(case())


def test_canvas_status_drops_redundant_fields_and_is_gzipped():
    """轮询响应只保留前端真正读的字段，并且 /api 的 JSON 走 gzip。"""
    from app.database import SessionLocal
    from app.models import Asset, Project, Task

    async def case() -> None:
        async with SessionLocal() as db:
            nodes = [
                {"id": f"n{i}", "type": "image", "data": {"nodeType": "image"}}
                for i in range(20)
            ]
            project = Project(
                name="perf-gzip",
                canvas_json=json.dumps({"nodes": nodes, "edges": [], "viewport": {}}),
            )
            db.add(project)
            await db.flush()
            task_ids: list[int] = []
            for i in range(20):
                for _ in range(3):
                    task = Task(
                        kind="image", status="completed", model="mock",
                        prompt="perf-gzip", params_json=json.dumps({"asset_batch": "b1"}),
                        canvas_project_id=project.id, canvas_node_id=f"n{i}",
                    )
                    db.add(task)
                    await db.flush()
                    task_ids.append(task.id)
                    for k in range(2):
                        db.add(Asset(
                            kind="image", filename=f"perf/{task.id}-{k}.png",
                            name="资产", category="", task_id=task.id,
                        ))
            await db.commit()
            project_id = project.id

            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    resp = await client.get(
                        f"/api/canvas/{project_id}/status",
                        headers={"Accept-Encoding": "gzip"},
                    )
                assert resp.status_code == 200, resp.text
                assert resp.headers.get("content-encoding") == "gzip", dict(resp.headers)
                status = resp.json()
                first = status["nodes"]["n0"]["assets"][0]
                assert {"id", "url", "kind", "name", "category"} <= set(first)
                # 与 name 重复、或者本来就是空的展示字段不再下发（前端有 `|| name` 兜底）
                assert "label" not in first and "title" not in first
                assert "duration" not in first
            finally:
                async with SessionLocal() as db:
                    await db.execute(delete(Asset).where(Asset.task_id.in_(task_ids)))
                    await db.execute(delete(Task).where(Task.id.in_(task_ids)))
                    await db.execute(delete(Project).where(Project.id == project_id))
                    await db.commit()

    asyncio.run(case())


def test_chat_rounds_reuse_the_same_adapter(monkeypatch):
    """对话每轮 resolve 应拿到同一个适配器（同一条连接池），别每轮重握手。"""
    from app.database import SessionLocal
    from app.models import ProviderService
    from app.schemas import ModelSpec, ProviderIn
    from app.services import provider_store

    built: list[object] = []
    closed: list[object] = []

    class FakeAdapter:
        async def close(self) -> None:
            closed.append(self)

    def fake_build(row):  # noqa: ANN001
        adapter = FakeAdapter()
        built.append(adapter)
        return adapter

    monkeypatch.setattr(provider_store, "build_adapter", fake_build)

    async def case() -> None:
        async with SessionLocal() as db:
            service = await provider_store.create(
                db,
                ProviderIn(
                    name="perf-pool", kind="openai",
                    base_url="http://127.0.0.1:9/v1", api_key="k",
                    models=[ModelSpec(name="m", modality="text")],
                ),
            )
            key = f"{service.id}:m"
            try:
                first = await provider_store.resolve_model(db, key, "text", reuse_client=True)
                second = await provider_store.resolve_model(db, key, "text", reuse_client=True)
                assert first.adapter is second.adapter
                assert len(built) == 1

                # 任务执行那条链不走池：每次都用新适配器，免得 finally 里误关共享连接
                one_off = await provider_store.resolve_model(db, key, "text")
                assert one_off.adapter is not first.adapter
                assert len(built) == 2

                await provider_store.forget_adapter(service.id)
                assert first.adapter in closed
            finally:
                row = await db.get(ProviderService, service.id)
                if row is not None:
                    await db.delete(row)
                    await db.commit()

    asyncio.run(case())


def test_image_thumbnail_works_without_ffmpeg(tmp_path, monkeypatch):
    """图片缩略图走 PIL：即使机器上没有 ffmpeg 也要能出图。"""
    from PIL import Image

    from app.services import ffmpeg_service

    src = tmp_path / "cover.png"
    Image.new("RGB", (1280, 720), (30, 120, 200)).save(src)
    dst = tmp_path / "cover.jpg"

    async def no_binaries():
        return None, None

    monkeypatch.setattr(ffmpeg_service, "_resolve_binaries", no_binaries)
    assert asyncio.run(ffmpeg_service.make_thumbnail(src, dst, 320)) is True
    with Image.open(dst) as im:
        assert im.format == "JPEG"
        assert im.size == (320, 180)


def test_showcase_text_is_rasterized_once_and_templates_still_render():
    """文字精灵按内容缓存；三个模板的帧尺寸/模式保持不变。"""
    from app.services import motion_showcase

    motion_showcase._text_sprite.cache_clear()
    first = motion_showcase._text_sprite("夏日记事", 40, "#ffffff", True, "")
    second = motion_showcase._text_sprite("夏日记事", 40, "#ffffff", True, "")
    assert first[0] is second[0], "同一段文字应当命中缓存"
    assert first[0].mode == "RGBA" and first[0].size[0] > 0

    for template in motion_showcase.RENDERERS:
        spec = motion_showcase.ShowcaseVideo(template=template, title="测试", closing_title="收尾")
        frame = motion_showcase.RENDERERS[template][0](2.0, spec)
        assert frame.size == (motion_showcase.W, motion_showcase.H)
        assert frame.mode == "RGB"


def test_sqlite_keeps_busy_timeout_and_uses_wal_normal():
    """busy_timeout 保持 20s；WAL 下用 synchronous=NORMAL（少一次 fsync）。"""
    from app.database import engine

    async def case() -> None:
        async with engine.connect() as conn:
            assert (await conn.execute(text("PRAGMA journal_mode"))).scalar() == "wal"
            assert (await conn.execute(text("PRAGMA busy_timeout"))).scalar() == 20000
            assert (await conn.execute(text("PRAGMA synchronous"))).scalar() == 1

    asyncio.run(case())
