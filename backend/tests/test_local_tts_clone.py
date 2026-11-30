"""ZipVoice 音色克隆的口径：文件判据、命令行拼装、缺件时的说法。

不下载真实模型：这几条测的是「装好的目录里有什么就拼什么」和「缺什么就说缺什么」，
真正的合成要到装了模型与声码器的机器上验。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.services import local_tts  # noqa: E402


def _touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _fake_engines(tmp_path: Path, *, with_vocoder: bool = True) -> Path:
    root = tmp_path / "engines"
    runtime = root / local_tts.RUNTIME_KEY
    _touch(runtime / "bin" / local_tts.RUNTIME_EXE)
    model = root / local_tts.CLONE_KEY
    _touch(model / "encoder.int8.onnx")
    _touch(model / "decoder.int8.onnx")
    _touch(model / "tokens.txt")
    _touch(model / "lexicon.txt")
    (model / "espeak-ng-data").mkdir(parents=True, exist_ok=True)
    if with_vocoder:
        _touch(root / local_tts.VOCODER_KEY / "vocos_24khz.onnx")
    return root


def test_clone_layout_is_complete_when_all_files_exist(tmp_path, monkeypatch):
    root = _fake_engines(tmp_path)
    monkeypatch.setattr(local_tts, "engines_root", lambda: root)

    layout = local_tts.resolve_clone_layout()

    assert layout is not None
    assert layout.missing() == []
    assert layout.encoder.name == "encoder.int8.onnx"
    assert layout.vocoder.name == "vocos_24khz.onnx"


def test_clone_needs_vocoder(tmp_path, monkeypatch):
    """声码器不在模型包里：少了它，模型装完也出不了声，必须单独报出来。"""
    root = _fake_engines(tmp_path, with_vocoder=False)
    monkeypatch.setattr(local_tts, "engines_root", lambda: root)

    ok, why = local_tts.check_clone_ready()

    assert ok is False
    assert "声码器" in why or "vocos" in why.lower()
