"""Agent 工作台接口（2.0）：会话、步骤、发消息、确认不可逆操作。

三条口径：

1. **一轮对话可能停两次**：模型说要跑整图 → 这里返回 `need_confirm` 与一份代价预估 →
   人点确认后再调 `/confirm` 继续。所以「发消息」不是一次请求跑完就算了，界面要能渲染中间态。
2. **返回完整步骤而不是增量**：步骤量很小（一屏几十条），而增量协议要维护游标、
   一旦断线就要重同步。这里每次把 `steps` 整体给出去，前端替换即可。
3. **工具清单一起下发**：界面上要能看见「它现在能做什么、哪些要人点」，
   而不是让人猜。工具表由 `agent_tools.describe()` 现生成。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_db, require_auth
from app.models import AgentProject, AgentSession, AgentStep, Asset
from app.providers.base import AdapterError
from app.schemas import ModelOption
from app.services import (
    agent_local,
    agent_runner,
    agent_skills,
    agent_tools,
    config_center_service,
    harness,
    provider_store,
    storage,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent", tags=["agent"], dependencies=[Depends(require_auth)])

#: `/goal` 正在持续监测的会话 → 停止信号。请求没结束时这一条一直在，
#: 既用来点「停止」，也用来挡住同一会话的第二次发送。
_GOAL_RUNS: dict[int, asyncio.Event] = {}
#: 目标模式撞上「要人点确认」而暂停的会话：人点确认后从这里接着监测。
_GOAL_PENDING: set[int] = set()


# ============================================================ 出入参


class SessionIn(BaseModel):
    title: str = ""
    model_key: str = ""
    project_id: int | None = None
    agent_project_id: int | None = None
    auto_approve: bool = False
    thinking: bool = True


class SessionPatch(BaseModel):
    title: str | None = None
    model_key: str | None = None
    project_id: int | None = None
    agent_project_id: int | None = None
    auto_approve: bool | None = None
    thinking: bool | None = None


class AgentProjectIn(BaseModel):
    name: str
    description: str = ""
    canvas_project_id: int | None = None


class AgentProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    canvas_project_id: int | None = None


class MessageIn(BaseModel):
    content: str
    # 随消息一起带上的本地文件（先走 /api/agent/files 上传拿到 asset id）
    asset_ids: list[int] = []


class ConfirmIn(BaseModel):
    step_id: int
    approve: bool = True


# ============================================================ 序列化


def _step_out(s: AgentStep) -> dict[str, Any]:
    def _load(raw: str) -> Any:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return raw

    return {
        "id": s.id,
        "seq": s.seq,
        "role": s.role,
        "content": s.content,
        "toolName": s.tool_name,
        "toolArgs": _load(s.tool_args) if s.tool_args else None,
        "toolResult": _load(s.tool_result) if s.tool_result else None,
        "tier": s.tier,
        "tierLabel": agent_tools.TIER_LABELS.get(s.tier, s.tier) if s.tier else "",
        "status": s.status,
        "durationMs": s.duration_ms,
        "tokens": s.tokens,
        # 思考模式下的思维链（回放时看得见，也是下一轮必须回传的东西）
        "reasoning": s.reasoning,
        "createdAt": s.created_at.isoformat() if s.created_at else "",
    }


def _session_out(s: AgentSession) -> dict[str, Any]:
    return {
        "id": s.id,
        "title": s.title,
        "modelKey": s.model_key,
        "projectId": s.canvas_project_id,
        "agentProjectId": s.agent_project_id,
        "autoApprove": bool(s.auto_approve),
        "thinking": bool(s.thinking),
        # 刷新 / 另一个标签页也要知道：这个会话的 /goal 还在跑，能显示「监测中」并停止
        "goalRunning": s.id in _GOAL_RUNS,
        "createdAt": s.created_at.isoformat() if s.created_at else "",
        "updatedAt": s.updated_at.isoformat() if s.updated_at else "",
    }


def _agent_project_out(p: AgentProject, sessions: int = 0) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description or "",
        "canvasProjectId": p.canvas_project_id,
        "sessions": sessions,
        "createdAt": p.created_at.isoformat() if p.created_at else "",
        "updatedAt": p.updated_at.isoformat() if p.updated_at else "",
    }


async def _steps(db: AsyncSession, session_id: int) -> list[AgentStep]:
    return list((await db.execute(
        select(AgentStep).where(AgentStep.session_id == session_id).order_by(AgentStep.id)
    )).scalars().all())


async def _session_counts(db: AsyncSession) -> dict[int, int]:
    rows = (await db.execute(
        select(AgentSession.agent_project_id, AgentSession.id)
    )).all()
    out: dict[int, int] = {}
    for pid, _sid in rows:
        if pid is not None:
            out[int(pid)] = out.get(int(pid), 0) + 1
    return out


async def _resolve_canvas_id(db: AsyncSession, session: AgentSession) -> int | None:
    """会话能用哪张自由画布：项目绑定优先（与工具层同一口径）。"""
    if session.agent_project_id:
        project = await db.get(AgentProject, session.agent_project_id)
        if project is not None and project.canvas_project_id:
            return project.canvas_project_id
    return session.canvas_project_id


async def _payload(db: AsyncSession, session: AgentSession) -> dict[str, Any]:
    steps = await _steps(db, session.id)
    pending = next((s for s in steps if s.role == "tool" and s.status == "pending"), None)
    project = (
        await db.get(AgentProject, session.agent_project_id)
        if session.agent_project_id else None
    )
    out = _session_out(session)
    # 前端要显示「这次会话实际在动哪张画布」：项目绑定与会话兜底合并成同一个数
    out["canvasId"] = await _resolve_canvas_id(db, session)
    return {
        "session": out,
        "agentProject": _agent_project_out(project) if project else None,
        "steps": [_step_out(s) for s in steps],
        "pending": _step_out(pending) if pending else None,
    }


# ============================================================ 元信息


@router.get("/meta")
async def meta(db: AsyncSession = Depends(get_db)) -> dict:
    """页面打开时要的东西：可选模型、工具清单、项目与会话。"""
    rows = await provider_store.list_services(db)
    models = provider_store.list_model_options(rows, "text")
    sessions = list((await db.execute(
        select(AgentSession).order_by(AgentSession.updated_at.desc(), AgentSession.id.desc()).limit(100)
    )).scalars().all())
    counts = await _session_counts(db)
    projects = list((await db.execute(
        select(AgentProject).order_by(AgentProject.updated_at.desc(), AgentProject.id.desc())
    )).scalars().all())
    return {
        "models": [
            ModelOption(
                key=m.key, service_id=m.service_id, service_name=m.service_name,
                name=m.name, label=m.label, modality=m.modality, thinking=m.thinking,
            ).model_dump()
            for m in models
        ],
        "tools": agent_tools.describe(),
        "skills": agent_skills.metadata(),
        "tiers": agent_tools.TIER_LABELS,
        "projects": [_agent_project_out(p, counts.get(p.id, 0)) for p in projects],
        "sessions": [_session_out(s) for s in sessions],
        "ready": bool(models),
        "problem": "" if models else "还没有可用的文本模型：到「模型服务」接入一个（支持工具调用的最好）。",
    }


# ============================================================ 本机能力
#
# 三档（只读 / 可读写 / 可运行命令）+ 一个「关」。**默认关**，关着的时候
# 四个本机工具根本不出现在 `/meta` 的工具清单里（见 `agent_tools._visible`）。
# 工作区沿用「高级模式」那一份校验与存储，不另立一套（`harness.validate_workspace`）。


class LocalAccessIn(BaseModel):
    """改档位或工作区。两个都可空——只想改其中一项时另一个不必回传。"""

    mode: str | None = None
    workspace: str | None = None


@router.get("/local")
async def local_status() -> dict:
    return agent_local.status()


@router.post("/local")
async def update_local(payload: LocalAccessIn, db: AsyncSession = Depends(get_db)) -> dict:
    if payload.workspace is not None:
        try:
            harness.set_workspace(payload.workspace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.mode is not None:
        mode = str(payload.mode).strip().lower()
        if mode not in agent_local.MODES:
            raise HTTPException(
                status_code=400, detail="档位只认 off / read / write / exec 四个值"
            )
        await config_center_service.set_config_value(db, agent_local.CONFIG_KEY, mode)
    return agent_local.status()


# ============================================================ Agent 项目


@router.get("/projects")
async def list_agent_projects(db: AsyncSession = Depends(get_db)) -> list[dict]:
    counts = await _session_counts(db)
    rows = (await db.execute(
        select(AgentProject).order_by(AgentProject.updated_at.desc(), AgentProject.id.desc())
    )).scalars().all()
    return [_agent_project_out(p, counts.get(p.id, 0)) for p in rows]


@router.post("/projects")
async def create_agent_project(
    payload: AgentProjectIn, db: AsyncSession = Depends(get_db)
) -> dict:
    name = payload.name.strip()[:120]
    if not name:
        raise HTTPException(status_code=400, detail="项目名不能为空")
    if payload.canvas_project_id is not None:
        from app.models import Project

        if await db.get(Project, payload.canvas_project_id) is None:
            raise HTTPException(status_code=400, detail="画布不存在")
    project = AgentProject(
        name=name,
        description=(payload.description or "").strip()[:300],
        canvas_project_id=payload.canvas_project_id,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return _agent_project_out(project)


@router.patch("/projects/{project_id}")
async def patch_agent_project(
    project_id: int, payload: AgentProjectPatch, db: AsyncSession = Depends(get_db)
) -> dict:
    project = await db.get(AgentProject, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if payload.name is not None:
        project.name = payload.name.strip()[:120] or project.name
    if payload.description is not None:
        project.description = payload.description.strip()[:300]
    if payload.canvas_project_id is not None:
        project.canvas_project_id = payload.canvas_project_id or None
    await db.commit()
    await db.refresh(project)
    counts = await _session_counts(db)
    return _agent_project_out(project, counts.get(project.id, 0))


@router.delete("/projects/{project_id}")
async def delete_agent_project(project_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """删项目：**里面的会话不删，退回「未归档」**。

    级联删会话等于把用户的历史思考一起删了，而他想删的通常只是「这个归类」。
    """
    project = await db.get(AgentProject, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    rows = list((await db.execute(
        select(AgentSession).where(AgentSession.agent_project_id == project_id)
    )).scalars().all())
    for s in rows:
        s.agent_project_id = None
    await db.delete(project)
    await db.commit()
    return {"ok": True, "unfiled": len(rows)}


# ============================================================ 会话


@router.post("/sessions")
async def create_session(payload: SessionIn, db: AsyncSession = Depends(get_db)) -> dict:
    # 项目必须存在：画布 id 写错时，后面每一步都会报「画布不存在」，不如在这里拦住
    if payload.project_id is not None:
        from app.models import Project

        if await db.get(Project, payload.project_id) is None:
            raise HTTPException(status_code=400, detail="画布不存在")
    if payload.agent_project_id is not None:
        if await db.get(AgentProject, payload.agent_project_id) is None:
            raise HTTPException(status_code=400, detail="Agent 项目不存在")
    session = AgentSession(
        title=(payload.title or "").strip() or "新会话",
        model_key=payload.model_key.strip(),
        canvas_project_id=payload.project_id,
        agent_project_id=payload.agent_project_id,
        auto_approve=bool(payload.auto_approve),
        thinking=bool(payload.thinking),
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return await _payload(db, session)


@router.get("/sessions")
async def list_sessions(db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.execute(
        select(AgentSession).order_by(AgentSession.updated_at.desc(), AgentSession.id.desc()).limit(50)
    )).scalars().all()
    return [_session_out(s) for s in rows]


@router.get("/sessions/{session_id}")
async def get_session(session_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    session = await db.get(AgentSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return await _payload(db, session)


@router.patch("/sessions/{session_id}")
async def patch_session(
    session_id: int, payload: SessionPatch, db: AsyncSession = Depends(get_db)
) -> dict:
    session = await db.get(AgentSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if payload.title is not None:
        session.title = payload.title.strip()[:120] or "新会话"
    if payload.model_key is not None:
        session.model_key = payload.model_key.strip()
    if payload.project_id is not None:
        session.canvas_project_id = payload.project_id or None
    if payload.agent_project_id is not None:
        if payload.agent_project_id and await db.get(AgentProject, payload.agent_project_id) is None:
            raise HTTPException(status_code=400, detail="Agent 项目不存在")
        session.agent_project_id = payload.agent_project_id or None
    if payload.auto_approve is not None:
        session.auto_approve = bool(payload.auto_approve)
    if payload.thinking is not None:
        session.thinking = bool(payload.thinking)
    await db.commit()
    await db.refresh(session)
    return await _payload(db, session)


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    session = await db.get(AgentSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    await db.execute(AgentStep.__table__.delete().where(AgentStep.session_id == session_id))
    await db.delete(session)
    await db.commit()
    return {"ok": True}


# ============================================================ 发消息 / 确认


def _fail(e: Exception) -> HTTPException:
    if isinstance(e, (AdapterError, ValueError)):
        return HTTPException(status_code=400, detail=str(e))
    logger.warning("Agent 执行失败：%s", e, exc_info=True)
    return HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@router.post("/files")
async def upload_agent_file(
    file: UploadFile = File(...), db: AsyncSession = Depends(get_db)
) -> dict:
    """Agent 的文件上传入口：任意本地文件先落资产库，再随消息引用给模型。

    和图片页的上传不是同一条口径：那里只收图片（要当参考图），而 Agent 需要
    读文本 / 表格 / PDF 这类「内容」。图片仍然收，存成 image 资产，模型可以在
    后续工具里用资产 id 引用它。
    """
    from pathlib import Path

    content = await file.read()
    limit = _max_upload_bytes()
    if len(content) > limit:
        raise HTTPException(status_code=400, detail=f"文件过大（上限 {limit // 1024 // 1024}MB）")
    if not content:
        raise HTTPException(status_code=400, detail="文件是空的")

    name = Path(file.filename or "上传文件").name
    ct = (file.content_type or "").lower()
    kind = storage.guess_kind(ct)
    suffix = Path(name).suffix.lower()
    if kind == "other":
        # 文本 / PDF / Word 等统一归到 document：资产库里能筛出来，Agent 也能读
        kind = "document"
    rel = storage.save_bytes(
        content, ct or "application/octet-stream", preferred_ext=suffix.lstrip(".") or None
    )
    asset = Asset(
        kind=kind,
        filename=rel,
        original_name=name,
        content_type=ct or "application/octet-stream",
        size=len(content),
        source="uploaded",
        **storage.image_size_kwargs(content, ct),
    )
    db.add(asset)
    await db.commit()
    await db.refresh(asset)
    return {
        "id": asset.id,
        "kind": asset.kind,
        "url": f"/media/{asset.filename}",
        "original_name": asset.original_name,
        "content_type": asset.content_type,
        "size": asset.size,
        "source": "uploaded",
        "name": "",
        "category": "",
        "prompt": None,
        "width": getattr(asset, "width", None),
        "height": getattr(asset, "height", None),
        "duration": getattr(asset, "duration", None),
        "task_id": None,
        "created_at": asset.created_at.isoformat() if asset.created_at else "",
    }


def _max_upload_bytes() -> int:
    from app.services.config_center_service import runtime_value

    try:
        mb = int(runtime_value("limits.upload_max_mb", 100) or 100)
    except (TypeError, ValueError):
        mb = 100
    return max(1, mb) * 1024 * 1024


@router.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: int, payload: MessageIn, db: AsyncSession = Depends(get_db)
) -> dict:
    session = await db.get(AgentSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    pending = (await db.execute(
        select(AgentStep).where(
            AgentStep.session_id == session_id,
            AgentStep.status == "pending",
        )
    )).scalars().first()
    if pending is not None:
        # 上一轮还在等人确认：再发消息会让那一步永远悬着
        raise HTTPException(
            status_code=409,
            detail="上一次调用还在等你确认（跑整图/跑节点），先点确认或拒绝，再继续说。",
        )

    # 斜杠命令：/spec 只出规范、/plan 只出计划、/goal 持续跑到完成
    mode, content = agent_runner.parse_command(payload.content)
    if not content:
        raise HTTPException(
            status_code=400, detail="在 /spec、/plan、/goal 后面写一句要做什么。"
        )
    attachments = (
        await agent_runner.describe_attachments(db, payload.asset_ids)
        if payload.asset_ids else ""
    )
    if mode == "goal":
        if session_id in _GOAL_RUNS:
            raise HTTPException(
                status_code=409, detail="这个任务正在持续监测中；先点「停止」再发新消息。"
            )
        cancel = asyncio.Event()
        _GOAL_RUNS[session_id] = cancel
    else:
        cancel = None

    result: dict = {}
    try:
        try:
            result = await agent_runner.send(
                db, session, content, mode=mode, cancel=cancel, attachments=attachments
            )
            if (
                mode == "goal"
                and cancel is not None
                and result.get("status") not in ("need_confirm", "cancelled")
            ):
                result = await agent_runner.monitor_goal(db, session, cancel)
        except Exception as e:  # noqa: BLE001
            raise _fail(e) from e
    finally:
        if mode == "goal":
            _GOAL_RUNS.pop(session_id, None)
            if result.get("status") == "need_confirm":
                # 目标被「要人点确认」打断：记住它，人点完确认再接着监测
                _GOAL_PENDING.add(session_id)
            else:
                _GOAL_PENDING.discard(session_id)

    await db.refresh(session)
    body = await _payload(db, session)
    body["run"] = result
    return body


@router.post("/sessions/{session_id}/goal/stop")
async def stop_goal(session_id: int) -> dict:
    """停止 `/goal` 的持续监测：请求会在下一次检查时收尾。"""
    cancel = _GOAL_RUNS.get(session_id)
    if cancel is None:
        return {"ok": True, "running": False}
    cancel.set()
    return {"ok": True, "running": True}


@router.post("/sessions/{session_id}/confirm")
async def confirm_step(
    session_id: int, payload: ConfirmIn, db: AsyncSession = Depends(get_db)
) -> dict:
    session = await db.get(AgentSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    # 这个确认是不是 /goal 被打断的那一步：是的话，确认完要接着持续监测
    resume_goal = payload.approve and session_id in _GOAL_PENDING
    _GOAL_PENDING.discard(session_id)
    try:
        result = await agent_runner.confirm(db, session, payload.step_id, payload.approve)
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from e

    if resume_goal and result.get("status") not in ("need_confirm", "cancelled"):
        if session_id in _GOAL_RUNS:
            raise HTTPException(status_code=409, detail="这个任务正在持续监测中。")
        cancel = asyncio.Event()
        _GOAL_RUNS[session_id] = cancel
        try:
            result = await agent_runner.monitor_goal(db, session, cancel)
        except Exception as e:  # noqa: BLE001
            raise _fail(e) from e
        finally:
            _GOAL_RUNS.pop(session_id, None)
            if result.get("status") == "need_confirm":
                _GOAL_PENDING.add(session_id)

    await db.refresh(session)
    body = await _payload(db, session)
    body["run"] = result
    return body
