"""Agent 的本机能力：三个开关 + 一道路径守门。

为什么单独立一层：这几件事（工作区边界、权限档位、命令超时）都是**纯判断**，
放进工具层就和「调哪个模型」混在一起，写错了只能等一次真的越界才发现。这里可以单独测。

## 四条口径，改之前先读

1. **默认关，而且关的时候工具不出现在清单里。** 不是「弹个确认就能用」——
   模型看到工具就会去试，用户看到「Agent 能读我磁盘」才是问题。所以 `agent_tools`
   在组装清单时就按这里的结果过滤，`execute` 里再挡一次（两道，防的是「只过滤了一处」）。
2. **工作区是唯一的边界，而且沿用高级模式那份校验。** `harness.validate_workspace`
   已经挡住「仓库根 / 数据目录 / 整个磁盘 / 不存在的目录」这几种；这里不重写一套，
   只补「相对路径不许跑出去」——`resolve()` 之后必须仍在工作区里（软链接也走这一步）。
3. **命令不是沙箱。** 工作区只是 `cwd` 的起点，命令完全可以读别的目录、联网、删东西。
   所以它单独一档（`exec`），并且是**不可逆**工具：每次都要人点确认，弹窗里给出原命令。
   这句话也要写在界面与工具描述里，不能让用户以为「限制在工作区」就等于「安全」。
4. **写文件不许碰 `.git`。** 不是防谁，是防一次「批量改代码」把版本历史一起改坏——
   那种损坏不会报错，只会在下一次提交时才发现。
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from app.services import harness

#: 配置键（`config_items` 里的一行；系统设置里也能改，值非法一律按 off 处理）
CONFIG_KEY = "agent.local_mode"

MODE_OFF = "off"
MODE_READ = "read"
MODE_WRITE = "write"
MODE_EXEC = "exec"
MODES = (MODE_OFF, MODE_READ, MODE_WRITE, MODE_EXEC)
#: 档位从低到高：判定用「当前档 ≥ 需要的档」，免得每加一项工具就改一遍布尔表
_RANK = {MODE_OFF: 0, MODE_READ: 1, MODE_WRITE: 2, MODE_EXEC: 3}
MODE_LABELS = {
    MODE_OFF: "关闭",
    MODE_READ: "只读",
    MODE_WRITE: "可读写",
    MODE_EXEC: "可读写 + 运行命令",
}
MODE_HINTS = {
    MODE_OFF: "Agent 看不到也改不到本机文件（默认）",
    MODE_READ: "只能列目录、读文本；不能改任何东西",
    MODE_WRITE: "能在工作区里新建 / 覆盖文本文件；不跑命令",
    MODE_EXEC: "在上面两项之外还能运行命令——每次都要你点确认；命令不受工作区限制",
}

#: 单次读取上限：Agent 要的是「看一眼」，不是把整个仓库塞进上下文
READ_MAX_BYTES = 256 * 1024
#: 单次写入上限（字符）：再大就属于「用别的办法搬文件」，不该走对话
WRITE_MAX_CHARS = 1000 * 1000
#: 列目录最多回这么多条
LIST_MAX = 500
#: 命令输出保留多少字符（头尾各一半，中间的说明省略了多少）
OUT_MAX_CHARS = 8000
CMD_TIMEOUT_DEFAULT = 60.0
CMD_TIMEOUT_MAX = 300.0


class LocalError(Exception):
    """本机能力的失败：消息是给人看的，`hint` 是「接下来怎么做」。"""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


# ============================================================ 档位


def mode() -> str:
    """当前档位。配错 / 没配一律按 `off`——**失败要朝安全的方向倒**。"""
    from app.services.config_center_service import runtime_value

    raw = str(runtime_value(CONFIG_KEY, MODE_OFF) or "").strip().lower()
    return raw if raw in _RANK else MODE_OFF


def allow(kind: str) -> bool:
    """这个能力现在能不能用。`kind` 取 read / write / exec。"""
    need = _RANK.get(str(kind or "").strip().lower(), 0)
    return bool(need) and _RANK[mode()] >= need


def require(kind: str) -> None:
    if allow(kind):
        return
    raise LocalError(
        f"本机「{'只读' if kind == 'read' else '写文件' if kind == 'write' else '运行命令'}」"
        f"这一档没开（现在是「{MODE_LABELS[mode()]}」）",
        hint="在 Agent 页的「本机能力」里调档；能跑命令那一档会让 Agent 操作整台机器，想清楚再开",
    )


# ============================================================ 工作区与路径


def workspace() -> Path:
    """当前工作区。没设 / 设坏了都给出能照做的说法，而不是一个空路径。"""
    raw = harness.get_workspace()
    if not raw:
        raise LocalError(
            "还没有设置工作区：本机能力只在工作区里生效",
            hint="在 Agent 页的「本机能力」里选一个目录（不能是仓库根或数据目录）",
        )
    try:
        return harness.validate_workspace(raw)
    except ValueError as exc:
        raise LocalError(str(exc), hint="重新选一个普通目录当工作区") from exc


def resolve_path(rel: object, *, for_write: bool = False) -> Path:
    """把用户（模型）给的路径落到工作区里。**跑出去就报错，不猜、不纠正。**

    - 相对路径按工作区解析；绝对路径也允许，但必须落在工作区内；
    - `..` / 软链接 / 大小写差异都交给 `resolve()` 处理，比对的是**真实的最终路径**；
    - 写文件时额外挡住 `.git/`（见文件头第 4 条）。
    """
    base = workspace()
    raw = str(rel or "").strip().strip('"').strip("'")
    if not raw:
        raise LocalError("要给出一个路径", hint="相对路径就行，例如 notes/大纲.md")
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = base / target
    try:
        resolved = target.resolve()
    except OSError as exc:
        raise LocalError(f"这个路径读不了：{raw}", hint="检查一下路径里有没有非法字符") from exc

    if resolved != base and not resolved.is_relative_to(base):
        raise LocalError(
            f"这个路径跑出了工作区：{raw}",
            hint=f"只能动 {base} 里面的东西（工作区之外的一律拒绝）",
        )
    try:
        parts = resolved.relative_to(base).parts
    except ValueError:
        parts = ()
    if for_write:
        if resolved == base:
            raise LocalError("要写到具体文件，不能是工作区目录本身")
        if ".git" in parts:
            raise LocalError(
                "不许写 .git 目录",
                hint="那会把版本历史改坏，而损坏不会当场报错",
            )
    return resolved


# ============================================================ 三个动作


def list_dir(rel: object = "") -> dict:
    """列工作区里的一个目录（只列名字与大小，不读内容）。"""
    require("read")
    target = resolve_path(rel or ".")
    if not target.is_dir():
        raise LocalError(f"这不是一个目录：{rel}", hint="要列目录就给目录；读文件用 read_workspace_file")
    base = workspace()
    entries: list[dict] = []
    try:
        with os.scandir(target) as it:
            for item in it:
                if len(entries) >= LIST_MAX:
                    break
                try:
                    is_dir = item.is_dir(follow_symlinks=False)
                    entries.append({
                        "name": item.name,
                        "path": (target / item.name).relative_to(base).as_posix(),
                        "type": "dir" if is_dir else "file",
                        "bytes": 0 if is_dir else item.stat(follow_symlinks=False).st_size,
                    })
                except OSError:
                    continue
    except PermissionError as exc:
        raise LocalError(f"没有权限读这个目录：{rel}") from exc
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return {
        "path": target.relative_to(base).as_posix() if target != base else ".",
        "workspace": str(base),
        "entries": entries,
        "truncated": len(entries) >= LIST_MAX,
    }


def read_text(rel: object, *, max_bytes: int = READ_MAX_BYTES) -> dict:
    """读一个文本文件。二进制文件明确拒绝，而不是往上下文里塞乱码。"""
    require("read")
    target = resolve_path(rel)
    if not target.is_file():
        raise LocalError(f"文件不存在：{rel}", hint="先用 list_workspace 看看目录里有什么")
    size = target.stat().st_size
    limit = max(1, min(int(max_bytes or READ_MAX_BYTES), READ_MAX_BYTES))
    with target.open("rb") as fh:
        raw = fh.read(limit + 1)
    if b"\x00" in raw[:4096]:
        raise LocalError(
            f"这是二进制文件，读不了：{rel}",
            hint="本机能力只处理文本；图片 / 音频 / 视频请走资产库",
        )
    truncated = len(raw) > limit
    text = _decode(raw[:limit])
    return {
        "path": _rel(target),
        "bytes": size,
        "truncated": truncated,
        "text": text,
    }


def write_text(rel: object, content: object, *, append: bool = False) -> dict:
    """写一个文本文件（会建父目录）。**覆盖写是默认**，`append=True` 时追加。"""
    require("write")
    text = str(content if content is not None else "")
    if len(text) > WRITE_MAX_CHARS:
        raise LocalError(
            f"一次要写 {len(text)} 字，超过上限 {WRITE_MAX_CHARS}",
            hint="分几次写，或者先把内容放进资产库",
        )
    target = resolve_path(rel, for_write=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    mode_ = "a" if append else "w"
    with target.open(mode_, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return {
        "path": _rel(target),
        "bytes": target.stat().st_size,
        "appended": bool(append),
    }


async def run_command(command: object, *, timeout: float | None = None) -> dict:
    """在工作区里跑一条命令。**不是沙箱**：见文件头第 3 条。

    超时直接杀掉整棵子进程；输出按头尾各留一半（中间省略），免得一次 `dir /s`
    把上下文冲爆。失败不抛异常、把退出码与 stderr 交回去——「命令跑了但失败」
    与「命令没跑」对模型是两件事。
    """
    require("exec")
    base = workspace()
    cmd = str(command or "").strip()
    if not cmd:
        raise LocalError("要给出要执行的命令")
    seconds = float(timeout or CMD_TIMEOUT_DEFAULT)
    seconds = max(1.0, min(seconds, CMD_TIMEOUT_MAX))
    args = ["cmd", "/c", cmd] if os.name == "nt" else ["/bin/sh", "-c", cmd]
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=str(base),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise LocalError(f"命令起不来：{exc}") from exc
    timed_out = False
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=seconds)
    except TimeoutError:
        timed_out = True
        proc.kill()
        out, err = await proc.communicate()
    stdout = _clip(_decode(out or b""))
    stderr = _clip(_decode(err or b""))
    return {
        "command": cmd,
        "cwd": str(base),
        "exitCode": None if timed_out else proc.returncode,
        "timedOut": timed_out,
        "timeoutSeconds": seconds,
        "stdout": stdout,
        "stderr": stderr,
        "hint": (
            f"超过 {seconds:g} 秒还没结束，已经杀掉。要更久就传 timeout_seconds（上限 "
            f"{CMD_TIMEOUT_MAX:g}）" if timed_out else ""
        ),
    }


# ============================================================ 状态（给界面）


def status() -> dict:
    """Agent 页要显示的那一块：当前档位、工作区与它的毛病、可选档位。"""
    current = mode()
    ws = ""
    ws_error = ""
    try:
        ws = str(workspace())
    except LocalError as exc:
        ws_error = str(exc)
    return {
        "mode": current,
        "modeLabel": MODE_LABELS[current],
        "modes": [
            {"key": key, "label": MODE_LABELS[key], "hint": MODE_HINTS[key]}
            for key in MODES
        ],
        "workspace": ws,
        "workspaceError": ws_error,
        # 命令这一档的「不是沙箱」必须每次都说，不能只写在文档里
        "commandWarn": "命令不受工作区限制：能读别的目录、联网、删东西；每次执行都要你点确认。",
    }


def prompt_block() -> str:
    """给系统提示词的那一段。

    为什么要由后端现算：**「我现在能不能动你的文件」是随档位变的**。写死在提示词里
    就只有两种结局——模型一直说「不能」（用户明明开了），或者一直说「能」（实际没开）。
    上一版就是这样：用户问「你可以怎么操作我的电脑」，Agent 回答「我不能读写任意文件」，
    而那几句其实已经过时了。
    """
    m = mode()
    if m == MODE_OFF:
        return (
            "本机能力（这台机器）：现在是「关闭」。你不能读写用户电脑上的文件、不能运行命令。"
            "被问到时如实说明「现在关着」，并告诉用户可以在 Agent 页的「本机能力」里开档"
            "（只读 / 可读写 / 可运行命令）。**不要**说自己「永远不能」——那是错的。\n"
            "无论如何都做不到的：操作鼠标键盘、看屏幕、安装软件。这些不要暗示能做。"
        )
    try:
        ws = str(workspace())
    except LocalError as exc:
        return (
            f"本机能力：档位是「{MODE_LABELS[m]}」，但**还没有可用的工作区**（{exc}）。"
            "本机工具会报错；先提醒用户在 Agent 页的「本机能力」里选一个目录，再动手。\n"
            "无论如何都做不到的：操作鼠标键盘、看屏幕、安装软件。"
        )
    allow_bits = ["列目录、读文本文件"]
    if _RANK[m] >= _RANK[MODE_WRITE]:
        allow_bits.append("写文本文件（只在工作区里）")
    if _RANK[m] >= _RANK[MODE_EXEC]:
        allow_bits.append("运行命令")
    text = (
        f"本机能力：档位是「{MODE_LABELS[m]}」，工作区 {ws}。"
        f"你可以{('、'.join(allow_bits))}；**工作区以外的路径一律会被拒绝**，不要试着绕。\n"
        "动手前先说清要改哪个文件 / 跑哪条命令；写完用读一次确认；"
        "命令有 60 秒默认超时，别拿它当浏览器或下载器。\n"
    )
    if _RANK[m] >= _RANK[MODE_EXEC]:
        text += (
            "**命令不是沙箱**：它不受工作区限制（能读别的目录、联网、删东西），"
            "所以每次执行都要用户点确认——别把「用户会看到」当授权，先把目的说清楚。\n"
        )
    text += "无论如何都做不到的：操作鼠标键盘、看屏幕、安装软件。这些不要暗示能做。"
    return text


# ============================================================ 内部


def _rel(path: Path) -> str:
    try:
        return path.relative_to(workspace()).as_posix()
    except ValueError:
        return str(path)


def _decode(raw: bytes) -> str:
    """命令输出按 UTF-8 解，解不开再按 GBK（Windows 的 cmd 默认就是它）。"""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _clip(text: str) -> str:
    if len(text) <= OUT_MAX_CHARS:
        return text
    half = OUT_MAX_CHARS // 2
    omitted = len(text) - OUT_MAX_CHARS
    return f"{text[:half]}\n…（中间省略 {omitted} 字）…\n{text[-half:]}"
