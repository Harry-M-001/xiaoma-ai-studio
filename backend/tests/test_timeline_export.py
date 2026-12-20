"""导演台导出 FCPXML / OTIO：时间基、素材引用、下载响应。

导出不重新渲染，所以这一项的价值全在「写对」：时间按帧、素材写绝对路径、
同一条素材复用同一个资源。写错了宿主只会显示离线素材或整条时间线漂移，
用户在剪辑软件里很难反查到是哪一段。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import Asset, Task  # noqa: E402
from app.routers import director  # noqa: E402
from app.schemas import DirectorExportClipIn, DirectorExportIn  # noqa: E402
from app.services import ffmpeg_service, timeline_export  # noqa: E402


def _clips() -> list[timeline_export.TimelineClip]:
    return [
        timeline_export.TimelineClip(
            asset_id=7, name="镜头1.mp4", path=Path("/tmp/one.mp4"),
            source_seconds=5.0, width=1920, height=1080, has_audio=True,
        ),
        timeline_export.TimelineClip(
            asset_id=8, name="镜头2.mp4", path=Path("/tmp/two.mp4"),
            source_seconds=4.0, in_point=1.0, out_seconds=3.5,
            width=1920, height=1080, has_audio=False,
        ),
    ]


def test_fcpxml_writes_frame_based_offsets_and_source_paths():
    xml = timeline_export.render_fcpxml(_clips(), name="第一集粗剪", fps=30)
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    root = ET.fromstring(xml.split("\n", 2)[2])
    assert root.get("version") == timeline_export.FCPXML_VERSION

    resources = root.find("resources")
    fmt = resources.find("format")
    assert fmt.get("frameDuration") == "1/30s"
    assert fmt.get("width") == "1920"

    assets = resources.findall("asset")
    assert len(assets) == 2
    assert assets[0].find("media-rep").get("src").startswith("file:///tmp/one.mp4")
    assert assets[1].get("hasAudio") == "0"

    spine = root.find("library/event/project/sequence/spine")
    clips = spine.findall("asset-clip")
    assert [c.get("offset") for c in clips] == ["0/30s", "150/30s"]
    # 第二段用了源入点 1s、出点 3.5s：时间线上长度是 2.5s
    assert clips[1].get("start") == "30/30s"
    assert clips[1].get("duration") == "75/30s"

    # 序列总长 = 5 + 2.5 秒
    assert root.find("library/event/project/sequence").get("duration") == "225/30s"


def test_the_same_asset_appearing_twice_only_declares_one_resource():
    clip = _clips()[0]
    twice = [clip, timeline_export.TimelineClip(
        asset_id=clip.asset_id, name=clip.name, path=clip.path,
        source_seconds=5.0, in_point=2.0, out_seconds=4.0,
    )]
    root = ET.fromstring(
        timeline_export.render_fcpxml(twice, fps=30).split("\n", 2)[2]
    )
    assert len(root.find("resources").findall("asset")) == 1
    assert len(root.find("library/event/project/sequence/spine").findall("asset-clip")) == 2


def test_otio_is_a_valid_timeline_with_media_references():
    data = timeline_export.render_otio(_clips(), name="粗剪", fps=25)
    assert data["OTIO_SCHEMA"] == "Timeline.1"
    assert data["global_start_time"] == {"OTIO_SCHEMA": "RationalTime.1", "rate": 25, "value": 0}
    track = data["tracks"]["children"][0]
    assert track["OTIO_SCHEMA"] == "Track.1" and track["kind"] == "Video"
    first, second = track["children"]
    assert first["OTIO_SCHEMA"] == "Clip.1"
    assert first["source_range"]["duration"]["value"] == 125  # 5 秒 × 25
    assert second["source_range"]["start_time"]["value"] == 25  # 源入点 1 秒
    assert second["source_range"]["duration"]["value"] == 63  # 2.5 秒 × 25 取整
    assert second["media_reference"]["target_url"].startswith("file:///tmp/two.mp4")
    assert second["media_reference"]["available_range"]["duration"]["value"] == 100


def test_unknown_format_and_empty_timeline_are_rejected():
    with pytest.raises(ValueError) as e:
        timeline_export.sanitize_format("aaf")
    assert "fcpxml" in str(e.value) and "otio" in str(e.value)

    with pytest.raises(ValueError) as e2:
        timeline_export.render([], fmt="fcpxml")
    assert "空" in str(e2.value)


# ------------------------------------------------------------------ 接口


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


async def _seed_video(db, filename: str, **over) -> Asset:  # noqa: ANN001
    path = settings.storage_dir / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(16))
    task = Task(kind="video", status="completed", model="m", prompt="", params_json="{}")
    db.add(task)
    await db.commit()
    await db.refresh(task)
    asset = Asset(
        kind="video",
        filename=filename,
        original_name=filename,
        content_type="video/mp4",
        size=1,
        duration=5,
        width=640,
        height=360,
        task_id=task.id,
        **over,
    )
    db.add(asset)
    await db.commit()
    await db.refresh(asset)
    return asset


def _stub_probe(durations: dict[str, float]):
    real = ffmpeg_service.probe

    async def fake_probe(path):  # noqa: ANN001
        name = Path(path).name
        return {
            "duration": durations.get(name, 5.0),
            "width": 640,
            "height": 360,
            "has_audio": True,
        }

    ffmpeg_service.probe = fake_probe  # type: ignore[assignment]
    return real


def test_export_returns_a_downloadable_fcpxml():
    async def scenario(db):  # noqa: ANN001
        a = await _seed_video(db, "a.mp4")
        b = await _seed_video(db, "b.mp4")
        real = _stub_probe({"a.mp4": 5.0, "b.mp4": 4.0})
        try:
            resp = await director.export_timeline(
                DirectorExportIn(
                    format="fcpxml",
                    clips=[
                        DirectorExportClipIn(asset_id=a.id),
                        DirectorExportClipIn(asset_id=b.id, start=1, end=3),
                    ],
                    fps=30,
                    name="第一集",
                ),
                db,
            )
        finally:
            ffmpeg_service.probe = real
        return resp

    resp = _run(scenario)
    assert resp.media_type == "application/xml"
    assert "attachment" in resp.headers["content-disposition"]
    assert ".fcpxml" in resp.headers["content-disposition"]

    root = ET.fromstring(resp.body.decode("utf-8").split("\n", 2)[2])
    clips = root.find("library/event/project/sequence/spine").findall("asset-clip")
    assert len(clips) == 2
    # 第二段只取 1→3 秒：时间线上从第 5 秒开始、长 2 秒
    assert clips[1].get("offset") == "150/30s"
    assert clips[1].get("duration") == "60/30s"


def test_export_otio_returns_json():
    async def scenario(db):  # noqa: ANN001
        a = await _seed_video(db, "a.mp4")
        real = _stub_probe({"a.mp4": 5.0})
        try:
            return await director.export_timeline(
                DirectorExportIn(format="otio", clips=[DirectorExportClipIn(asset_id=a.id)]),
                db,
            )
        finally:
            ffmpeg_service.probe = real

    resp = _run(scenario)
    assert resp.media_type == "application/json"
    data = json.loads(resp.body)
    assert data["OTIO_SCHEMA"] == "Timeline.1"
    assert data["tracks"]["children"][0]["children"][0]["OTIO_SCHEMA"] == "Clip.1"


def test_export_rejects_bad_input():
    async def scenario(db):  # noqa: ANN001
        a = await _seed_video(db, "a.mp4")
        real = _stub_probe({"a.mp4": 5.0})
        try:
            cases = [
                (DirectorExportIn(format="aaf", clips=[DirectorExportClipIn(asset_id=a.id)]), 400),
                (DirectorExportIn(format="fcpxml", clips=[]), 400),
                (DirectorExportIn(format="fcpxml",
                                  clips=[DirectorExportClipIn(asset_id=a.id, start=4, end=2)]), 400),
                (DirectorExportIn(format="fcpxml",
                                  clips=[DirectorExportClipIn(asset_id=9999)]), 404),
            ]
            codes = []
            for payload, _want in cases:
                with pytest.raises(HTTPException) as e:
                    await director.export_timeline(payload, db)
                codes.append(e.value.status_code)
            return codes
        finally:
            ffmpeg_service.probe = real

    assert _run(scenario) == [400, 400, 400, 404]


def test_export_refuses_a_missing_source_file():
    async def scenario(db):  # noqa: ANN001
        a = await _seed_video(db, "gone.mp4")
        (settings.storage_dir / "gone.mp4").unlink()
        with pytest.raises(HTTPException) as e:
            await director.export_timeline(
                DirectorExportIn(format="fcpxml", clips=[DirectorExportClipIn(asset_id=a.id)]),
                db,
            )
        return e.value.status_code, str(e.value.detail)

    code, detail = _run(scenario)
    assert code == 400 and "源文件" in detail, detail
