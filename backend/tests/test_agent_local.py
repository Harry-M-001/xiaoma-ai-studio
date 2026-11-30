"""Agent 本机能力：档位门、路径守卫、三个动作。

这一层的错法都很安静：多放一个 `..` 就是读到工作区外面，少判一次档位就是
「关着也能用」。所以判据全部钉在纯函数上，不依赖模型、不依赖网络。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from app.services import agent_local, agent_tools, config_center_service

LOCAL_TOOLS = {
    "list_workspace",
    "read_workspace_file",
    "write_workspace_file",
    "run_workspace_command",
}


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    """把工作区指到一个临时目录。

    必须是 `tmp_path` 的**子目录**：conftest 把 `DATA_DIR` 设成了 `tmp_path/data`，
    而工作区不能是「包含数据目录的上级目录」（`validate_workspace` 会拒绝）。
    """
    target = tmp_path / "ws"
    target.mkdir()
    monkeypatch.setattr(agent_local.harness, "get_workspace", lambda: str(target))
    return target


def _set_mode(monkeypatch, value: str) -> None:
    monkeypatch.setattr(
        config_center_service, "runtime_value", lambda key, default=None: value
    )


def _names() -> set[str]:
    return {t["name"] for t in agent_tools.describe()}


# ---------- 档位 ----------


def test_default_is_off_and_local_tools_are_invisible(monkeypatch, workspace):
    """默认关：清单里根本不该出现这四个工具（模型看到就会去试）。"""
    _set_mode(monkeypatch, "off")
    assert agent_local.mode() == "off"
    assert not (_names() & LOCAL_TOOLS), _names() & LOCAL_TOOLS
    assert not {t["function"]["name"] for t in agent_tools.openai_tools()} & LOCAL_TOOLS


def test_an_unknown_mode_falls_back_to_off(monkeypatch):
    """配置写错一个字，结果必须是「更安全」，而不是「当成打开」。"""
    _set_mode(monkeypatch, "reade")
    assert agent_local.mode() == "off"


def test_read_mode_hides_write_and_exec(monkeypatch, workspace):
    _set_mode(monkeypatch, "read")
    names = _names()
    assert {"list_workspace", "read_workspace_file"} <= names
    assert not ({"write_workspace_file", "run_workspace_command"} & names)


def test_execute_refuses_even_if_the_name_is_known(monkeypatch, workspace):
    """第二道门：清单已过滤，但历史消息重放 / 中途调档也要挡住。"""
    import asyncio

    _set_mode(monkeypatch, "read")
    result = asyncio.run(agent_tools.execute(None, "write_workspace_file",  # type: ignore[arg-type]
                                             {"path": "a.txt", "content": "x"}))
    assert result["ok"] is False
    assert "权限" in result["error"] or "本机" in result["error"], result
    assert not (workspace / "a.txt").exists()


# ---------- 路径守卫 ----------


def test_relative_path_cannot_escape_the_workspace(monkeypatch, workspace):
    _set_mode(monkeypatch, "read")
    with pytest.raises(agent_local.LocalError):
        agent_local.resolve_path("../outside.txt")


def test_absolute_path_outside_the_workspace_is_refused(monkeypatch, workspace, tmp_path_factory):
    _set_mode(monkeypatch, "read")
    outside = tmp_path_factory.mktemp("elsewhere") / "x.txt"
    outside.write_text("nope", encoding="utf-8")
    with pytest.raises(agent_local.LocalError):
        agent_local.read_text(str(outside))


def test_writing_into_dot_git_is_refused(monkeypatch, workspace):
    _set_mode(monkeypatch, "write")
    with pytest.raises(agent_local.LocalError):
        agent_local.write_text(".git/config", "[core]\n")


def test_workspace_missing_says_what_to_do(monkeypatch):
    monkeypatch.setattr(agent_local.harness, "get_workspace", lambda: "")
    _set_mode(monkeypatch, "read")
    with pytest.raises(agent_local.LocalError) as exc:
        agent_local.read_text("a.txt")
    assert "工作区" in str(exc.value)
    assert exc.value.hint, "报错要给出下一步怎么做"


# ---------- 三个动作 ----------


def test_write_then_read_and_list(monkeypatch, workspace):
    _set_mode(monkeypatch, "write")
    written = agent_local.write_text("notes/大纲.md", "第一行\n第二行\n")
    assert written["path"] == "notes/大纲.md"

    got = agent_local.read_text("notes/大纲.md")
    assert got["text"] == "第一行\n第二行\n"
    assert got["truncated"] is False

    entries = agent_local.list_dir("notes")
    assert [e["name"] for e in entries["entries"]] == ["大纲.md"], entries

    # append=true 不该把原内容冲掉
    agent_local.write_text("notes/大纲.md", "第三行\n", append=True)
    assert agent_local.read_text("notes/大纲.md")["text"].endswith("第三行\n")


def test_binary_file_is_refused_instead_of_mojibake(monkeypatch, workspace):
    _set_mode(monkeypatch, "read")
    (workspace / "a.bin").write_bytes(b"\x00\x01\x02")
    with pytest.raises(agent_local.LocalError) as exc:
        agent_local.read_text("a.bin")
    assert "二进制" in str(exc.value)


def test_run_command_is_irreversible_and_shows_the_exact_command(monkeypatch, workspace):
    """命令能做的事不受工作区限制，所以它必须是「人点确认」那一档，且弹窗里给原命令。"""
    import asyncio

    _set_mode(monkeypatch, "exec")
    spec = agent_tools.by_name("run_workspace_command")
    assert spec is not None
    assert spec.tier == agent_tools.TIER_IRREVERSIBLE
    preview = asyncio.run(spec.preview(None, {"command": "del /q *"}))  # type: ignore[arg-type]
    assert preview["command"] == "del /q *"
    assert preview["cwd"] == str(workspace)


def test_run_command_reports_exit_code_and_output(monkeypatch, workspace):
    import asyncio

    _set_mode(monkeypatch, "exec")
    result = asyncio.run(agent_local.run_command("echo hello-local"))
    assert result["exitCode"] == 0, result
    assert "hello-local" in result["stdout"], result
    assert result["cwd"] == str(workspace)


def test_long_output_is_clipped_from_both_ends():
    text = "A" * 5000 + "B" * 5000
    clipped = agent_local._clip(text)
    assert len(clipped) < len(text)
    assert clipped.startswith("A")
    assert clipped.endswith("B")
    assert "省略" in clipped


# ---------- 系统提示词 ----------


def test_prompt_says_off_but_not_never(monkeypatch):
    """关着的时候要说「现在关着、可去开档」——说成「永远不能」就是错的（上一版就是这么答的）。"""
    _set_mode(monkeypatch, "off")
    text = agent_local.prompt_block()
    assert "关闭" in text
    assert "Agent 页" in text and "开档" in text
    assert "鼠标" in text, "做不到的事也要写清，免得它暗示能操作屏幕"


def test_prompt_carries_the_workspace_and_the_tier(monkeypatch, workspace):
    _set_mode(monkeypatch, "write")
    text = agent_local.prompt_block()
    assert str(workspace) in text, text
    assert "可读写" in text
    assert "运行命令" not in text, "可读写档没有命令，不该提"
    assert "不是沙箱" not in text, "可读写档没有命令，别吓人"


def test_prompt_warns_that_commands_are_not_a_sandbox(monkeypatch, workspace):
    _set_mode(monkeypatch, "exec")
    text = agent_local.prompt_block()
    assert "不是沙箱" in text
    assert "确认" in text
