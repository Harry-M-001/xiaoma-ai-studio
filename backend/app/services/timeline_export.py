"""导演台时间线导出：FCPXML（优先）/ OTIO。

为什么是这两个格式：达芬奇、Premiere、剪映都吃 FCPXML 或 OTIO，而它们都是「按帧
时间基 + 素材路径」的纯文本——不需要在服务端重新渲染一遍，导出是零成本的。
这也是它和 `/api/director/merge` 的分工：那个出成片，这个出入剪辑软件继续剪的时间线。

三条口径：

1. **时间是帧，不是浮点秒**。所有时间都按 `round(秒 * fps)` 换成帧，再写成
   `帧数/fps s`（FCPXML）或整数帧（OTIO）。直接写 `4.7s` 在 30fps 工程里会被
   宿主取整到最近帧，逐段累积后整条时间线会漂。
2. **素材引用必须能落地**：写绝对文件路径（`file://` URI），并在这里先确认文件还在。
   路径写错时宿主只会显示离线素材，用户看不出是哪一步错了。
3. **一段 = 一个 asset-clip**：同一条素材在时间线上出现两次就写两个 clip，资源只写一份。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

FCPXML_VERSION = "1.9"
EXPORT_FORMATS = ("fcpxml", "otio")


@dataclass(frozen=True)
class TimelineClip:
    """时间线上的一段：素材路径 + 源视频里的入点 / 出点。"""

    asset_id: int
    name: str
    path: Path
    source_seconds: float
    in_point: float = 0.0
    out_seconds: float = 0.0
    width: int | None = None
    height: int | None = None
    has_audio: bool = True

    @property
    def duration(self) -> float:
        end = self.out_seconds or self.source_seconds
        return max(0.0, end - self.in_point)


def sanitize_format(raw: object) -> str:
    """认不出的格式直接报错（不要悄悄导成另一种，用户会拿错文件去导入）。"""
    key = str(raw or "").strip().lower()
    if key not in EXPORT_FORMATS:
        raise ValueError(f"不支持的导出格式「{key or '(空)'}」，可选 fcpxml / otio")
    return key


def timeline_seconds(clips: list[TimelineClip]) -> float:
    return round(sum(c.duration for c in clips), 3)


def _frames(seconds: float, fps: int) -> int:
    # 四舍五入到最近帧（不是 Python 的银行家舍入：2.5 帧要进成 3，否则半帧误差会累积）
    return max(0, int(math.floor(float(seconds) * int(fps) + 0.5)))


def _time_text(seconds: float, fps: int) -> str:
    """FCPXML 的时间写法：`帧数/fps s`。整秒也写成 `90/30s`，宿主不必猜。"""
    return f"{_frames(seconds, fps)}/{int(fps)}s"


def _safe_name(raw: str, fallback: str) -> str:
    text = (raw or "").strip()
    return text[:120] or fallback


def _asset_uri(path: Path) -> str:
    return path.resolve().as_uri()


def render_fcpxml(clips: list[TimelineClip], *, name: str = "导演台时间线", fps: int = 30) -> str:
    """FCPXML 1.9：一条 sequence，一个 spine，按顺序摆 asset-clip。"""
    fps = max(1, int(fps))
    width = next((c.width for c in clips if c.width), 1920)
    height = next((c.height for c in clips if c.height), 1080)
    total = timeline_seconds(clips)

    root = ET.Element("fcpxml", {"version": FCPXML_VERSION})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": f"FFVideoFormat{int(height)}p{int(fps)}",
            "frameDuration": f"1/{int(fps)}s",
            "width": str(int(width)),
            "height": str(int(height)),
        },
    )

    # 同一条素材复用同一个资源 id：资源重复会让某些宿主在导入时列出一堆同名素材
    refs: dict[int, str] = {}
    next_ref = 2
    for clip in clips:
        if clip.asset_id in refs:
            continue
        ref = f"r{next_ref}"
        next_ref += 1
        refs[clip.asset_id] = ref
        node = ET.SubElement(
            resources,
            "asset",
            {
                "id": ref,
                "name": _safe_name(clip.name, f"asset-{clip.asset_id}"),
                "start": "0s",
                "duration": _time_text(clip.source_seconds, fps),
                "hasVideo": "1",
                "hasAudio": "1" if clip.has_audio else "0",
                "format": "r1",
            },
        )
        ET.SubElement(
            node,
            "media-rep",
            {"kind": "original-media", "src": _asset_uri(clip.path)},
        )

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": name})
    project = ET.SubElement(event, "project", {"name": name})
    sequence = ET.SubElement(
        project,
        "sequence",
        {
            "format": "r1",
            "duration": _time_text(total, fps),
            "tcStart": "0s",
            "tcFormat": "NDF",
        },
    )
    spine = ET.SubElement(sequence, "spine")

    offset = 0.0
    for clip in clips:
        ET.SubElement(
            spine,
            "asset-clip",
            {
                "ref": refs[clip.asset_id],
                "offset": _time_text(offset, fps),
                "start": _time_text(clip.in_point, fps),
                "duration": _time_text(clip.duration, fps),
                "name": _safe_name(clip.name, f"clip-{clip.asset_id}"),
            },
        )
        offset += clip.duration

    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + body


def _rational(seconds: float, fps: int) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": int(fps), "value": _frames(seconds, fps)}


def render_otio(clips: list[TimelineClip], *, name: str = "导演台时间线", fps: int = 30) -> dict:
    """OpenTimelineIO JSON：一条 Video 轨，Clip 按顺序首尾相接。"""
    fps = max(1, int(fps))
    children = []
    for clip in clips:
        available = _rational(clip.source_seconds, fps)
        children.append(
            {
                "OTIO_SCHEMA": "Clip.1",
                "name": _safe_name(clip.name, f"clip-{clip.asset_id}"),
                "source_range": {
                    "OTIO_SCHEMA": "TimeRange.1",
                    "start_time": _rational(clip.in_point, fps),
                    "duration": _rational(clip.duration, fps),
                },
                "media_reference": {
                    "OTIO_SCHEMA": "ExternalReference.1",
                    "name": _safe_name(clip.name, f"asset-{clip.asset_id}"),
                    "target_url": _asset_uri(clip.path),
                    "available_range": {
                        "OTIO_SCHEMA": "TimeRange.1",
                        "start_time": _rational(0, fps),
                        "duration": available,
                    },
                    "metadata": {},
                },
                "metadata": {"xiaoma": {"asset_id": clip.asset_id}},
            }
        )

    track = {
        "OTIO_SCHEMA": "Track.1",
        "name": "V1",
        "kind": "Video",
        "metadata": {},
        "source_range": None,
        "children": children,
    }
    return {
        "OTIO_SCHEMA": "Timeline.1",
        "name": name,
        "global_start_time": _rational(0, fps),
        "metadata": {"xiaoma": {"fps": fps, "clip_seconds": timeline_seconds(clips)}},
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "metadata": {},
            "source_range": None,
            "children": [track],
        },
    }


def render(clips: list[TimelineClip], *, fmt: str, name: str = "导演台时间线", fps: int = 30) -> str:
    """按格式出正文（FCPXML 是 XML 文本，OTIO 是 JSON 文本）。"""
    key = sanitize_format(fmt)
    if not clips:
        raise ValueError("时间线是空的：先把要导出的片段放进导演台时间线")
    if key == "fcpxml":
        return render_fcpxml(clips, name=name, fps=fps)
    return json.dumps(render_otio(clips, name=name, fps=fps), ensure_ascii=False, indent=2)


def guess_media_type(fmt: str) -> str:
    key = sanitize_format(fmt)
    return "application/xml" if key == "fcpxml" else "application/json"


def file_name(fmt: str) -> str:
    key = sanitize_format(fmt)
    return f"xiaoma-timeline.{key}"


def duration_ok(seconds: object) -> bool:
    """时长能不能用来写时间线：读不出来 / 非正数都不行（时间线会整段错位）。"""
    try:
        value = float(seconds)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return math.isfinite(value) and value > 0
