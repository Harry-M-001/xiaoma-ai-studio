"""静音 / 气口自动剪：本地 silencedetect 检测 + 人工勾选后应用剪切。

两条硬约束：
1. **不调用任何模型**，也不联网——检测与剪切都是本地 ffmpeg，零模型费用；
2. 检测只负责「报出区间」，剪不剪由人勾选——自动剪会把表演里的停顿也吃掉。

这里既有纯口径（日志解析、保留区间换算），也有真跑 ffmpeg 的验收。
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import Asset  # noqa: E402
from app.routers import director  # noqa: E402
from app.schemas import (  # noqa: E402
    DirectorSilenceApplyIn,
    DirectorSilenceDetectIn,
    DirectorSilenceRangeIn,
)
from app.services import ffmpeg_service  # noqa: E402


# ------------------------------------------------------------------ 纯口径


def test_silencedetect_log_is_parsed_including_a_trailing_silence():
    log = """
[silencedetect @ 0x55] silence_start: 1.234
[silencedetect @ 0x55] silence_end: 2.556 | silence_duration: 1.322
[silencedetect @ 0x55] silence_start: 5.000
"""
    rows = ffmpeg_service.parse_silencedetect(log, duration=6.0)
    assert rows == [
        {"start": 1.234, "end": 2.556, "duration": 1.322},
        # 片尾只出现 silence_start：用整片时长收尾，否则最后一段气口会漏
        {"start": 5.0, "end": 6.0, "duration": 1.0},
    ]


def test_unrelated_lines_and_negative_starts_do_not_break_parsing():
    log = "  Stream #0:0: Video: h264\n silence_start: -0.01\n silence_end: 1.0 | silence_duration: 1.01"
    rows = ffmpeg_service.parse_silencedetect(log, duration=10)
    assert rows == [{"start": 0.0, "end": 1.0, "duration": 1.0}]


def test_keep_segments_merges_overlaps_and_leaves_breathing_room():
    # 用户可能把相邻两段都勾上：重叠部分只剪一次
    keeps = ffmpeg_service.keep_segments(10.0, [(2.0, 3.0), (2.5, 4.0)], padding=0)
    assert keeps == [(0.0, 2.0), (4.0, 10.0)]

    # 默认留白：两端各收 0.05 秒，字头的气声不会被切掉
    padded = ffmpeg_service.keep_segments(10.0, [(2.0, 4.0)], padding=0.05)
    assert padded == [(0.0, 2.05), (3.95, 10.0)]


def test_keep_segments_clamps_and_ignores_degenerate_ranges():
    assert ffmpeg_service.keep_segments(5.0, [(-3, 20)], padding=0) == []
    assert ffmpeg_service.keep_segments(5.0, [(2, 1)], padding=0) == [(0.0, 5.0)]
    # 留白把整段吃掉时不产生一个零长度的保留段
    assert ffmpeg_service.keep_segments(5.0, [(2.0, 2.05)], padding=0.05) == [
        (0.0, 5.0)
    ]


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


async def _seed_video(db):  # noqa: ANN001
    a = Asset(
        kind="video", filename="talk.mp4", original_name="talk.mp4",
        content_type="video/mp4", size=1, duration=10, width=640, height=360,
    )
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return a


def _patch(**attrs):
    """临时替换 ffmpeg_service 上的若干函数，返回还原函数。"""
    originals = {k: getattr(ffmpeg_service, k) for k in attrs}
    for k, v in attrs.items():
        setattr(ffmpeg_service, k, v)

    def restore():
        for k, v in originals.items():
            setattr(ffmpeg_service, k, v)

    return restore


def test_detect_endpoint_returns_intervals_for_manual_selection():
    async def scenario(db):  # noqa: ANN001
        asset = await _seed_video(db)

        async def fake_available():
            return True, "7.1"

        async def fake_detect(path, *, noise_db, min_seconds):  # noqa: ANN001
            return {
                "duration": 10.0,
                "thresholdDb": noise_db,
                "minSeconds": min_seconds,
                "silences": [{"start": 1.0, "end": 2.5, "duration": 1.5}],
                "silenceSeconds": 1.5,
            }

        restore = _patch(ffmpeg_available=fake_available, detect_silence=fake_detect)
        try:
            return await director.detect_silence(
                DirectorSilenceDetectIn(asset_id=asset.id, threshold_db=-35, min_seconds=0.6),
                db,
            )
        finally:
            restore()

    out = _run(scenario)
    assert out["silences"][0]["start"] == 1.0
    assert out["silenceSeconds"] == 1.5
    assert out["thresholdDb"] == -35


def test_detect_refuses_without_ffmpeg_or_an_unknown_asset():
    async def scenario(db):  # noqa: ANN001

        async def no_ffmpeg():
            return False, None

        restore = _patch(ffmpeg_available=no_ffmpeg)
        try:
            with pytest.raises(HTTPException) as e:
                await director.detect_silence(DirectorSilenceDetectIn(asset_id=1), db)
            assert e.value.status_code == 503
        finally:
            restore()

    _run(scenario)


def test_apply_cuts_and_saves_a_new_asset():
    async def scenario(db):  # noqa: ANN001
        asset = await _seed_video(db)
        out_path = settings.storage_dir / "cut.mp4"
        out_path.parent.mkdir(parents=True, exist_ok=True)

        async def fake_available():
            return True, "7.1"

        async def fake_cut(src, ranges, *, padding):  # noqa: ANN001
            assert ranges == [(1.0, 2.0), (5.0, 6.5)]
            assert padding == 0.1
            out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(16))
            return out_path

        async def fake_probe(path):  # noqa: ANN001
            return {"duration": 7.5, "width": 640, "height": 360, "has_audio": True}

        restore = _patch(
            ffmpeg_available=fake_available, cut_silence=fake_cut, probe=fake_probe
        )
        try:
            out = await director.apply_silence_cut(
                DirectorSilenceApplyIn(
                    asset_id=asset.id,
                    ranges=[
                        DirectorSilenceRangeIn(start=1, end=2),
                        DirectorSilenceRangeIn(start=5, end=6.5),
                    ],
                    padding=0.1,
                ),
                db,
            )
        finally:
            restore()
        return out

    out = _run(scenario)
    assert out.source == "clip"
    assert out.original_name.endswith("_去静音.mp4")
    assert out.duration == 8  # probe 给 7.5，对外统一取整
    assert "2 段" in (out.prompt or ""), out.prompt


def test_apply_rejects_an_upside_down_range():
    async def scenario(db):  # noqa: ANN001
        asset = await _seed_video(db)

        async def fake_available():
            return True, "7.1"

        restore = _patch(ffmpeg_available=fake_available)
        try:
            with pytest.raises(HTTPException) as e:
                await director.apply_silence_cut(
                    DirectorSilenceApplyIn(
                        asset_id=asset.id,
                        ranges=[DirectorSilenceRangeIn(start=3, end=2)],
                    ),
                    db,
                )
            return e.value.status_code, str(e.value.detail)
        finally:
            restore()

    code, detail = _run(scenario)
    assert code == 400 and "晚于" in detail, detail


# ------------------------------------------------------------------ 真跑 ffmpeg

_FFMPEG = shutil.which("ffmpeg")


@pytest.mark.skipif(_FFMPEG is None, reason="本机没有 ffmpeg，跳过真实渲染用例")
def test_real_ffmpeg_detects_and_cuts_the_silence(tmp_path):
    """真跑一遍：2 秒有声 + 2 秒静音 + 2 秒有声，检出来、剪完变短。"""
    src = tmp_path / "tone-silence-tone.mp4"
    cmd = [
        _FFMPEG, "-y",
        "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=6",
        "-f", "lavfi", "-i", "sine=f=440:d=2:r=48000",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=2",
        "-f", "lavfi", "-i", "sine=f=740:d=2:r=48000",
        "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
        "-map", "0:v", "-map", "[a]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(src),
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    detected = asyncio.run(
        ffmpeg_service.detect_silence(src, noise_db=-40, min_seconds=0.5)
    )
    assert detected["duration"] and detected["duration"] > 5.5
    silences = detected["silences"]
    hit = [
        s for s in silences
        if abs(s["start"] - 2.0) < 0.35 and abs(s["end"] - 4.0) < 0.35
    ]
    assert hit, f"没检出中间那 2 秒静音：{silences}"

    out = asyncio.run(
        ffmpeg_service.cut_silence(
            src, [(s["start"], s["end"]) for s in silences], padding=0.0
        )
    )
    info = asyncio.run(ffmpeg_service.probe(out))
    assert info.get("has_video"), info
    assert 3.4 < float(info["duration"]) < 4.8, info
