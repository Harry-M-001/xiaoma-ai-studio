"""画布 API：契约下发 / 文档存取 / 节点执行 / 状态查询。

连线校验已前移到前端本地（契约驱动）；后端在保存时 validate_document 兜底。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.deps import require_auth
from app.models import Asset, Project, ProjectShot, Task
from app.registry.canvas_nodes import (
    CANVAS_SCHEMA_VERSION,
    NODE_SCHEMAS,
    normalize_type,
    validate_document,
)
from app.schemas import AssetOut
from app.services import canvas_agent, canvas_runner, ffmpeg_service, storage

router = APIRouter(prefix="/api/canvas", tags=["canvas"], dependencies=[Depends(require_auth)])

# 状态查询一次最多回看多少个任务（资产链批量运行后单节点任务很多）
_MAX_STATUS_TASKS = 2000

# 逐镜节点在状态里每镜最多列几条候选：状态是每 2–3 秒一次的轮询，
# 而按镜补跑会不断累积候选（12 镜 × 10 版 = 120 条 URL）。
# 面板只需要「能看一眼、能点定稿」，全部候选去工作台（/shots）看。
_STATUS_SHOT_CANDIDATES = 6


async def get_db() -> AsyncSession:
    async with SessionLocal() as session:
        yield session


class CanvasDocIn(BaseModel):
    nodes: list[dict] = []
    edges: list[dict] = []
    viewport: dict = {}
    # 前端保存时带上「我基于第几版改的」。与库里不一致就拒绝覆盖（409），
    # 避免两个标签页同时打开时，晚到的那次保存悄悄盖掉别人刚改的内容。
    # 不传 = 老调用方，按「强制覆盖」处理，保持兼容。
    baseRevision: int | None = None


class RunNodeIn(BaseModel):
    node_id: str | None = None  # 不传 = 整图执行
    # 预算闸：整图运行超限时，客户端要把预览里的调用次数回传过来表示「已确认」。
    # 不传（=0）时只要没超限照样放行，所以老调用方不受影响。
    ack_calls: int = 0
    # 显式全量重跑：默认只派输入变过的节点，勾了这个才把已有产物也重做一遍
    full: bool = False


class AgentPlanIn(BaseModel):
    brief: str = ""
    model_key: str = ""


class ShotStatusIn(BaseModel):
    status: str


class ShotRunIn(BaseModel):
    # 不传 = 自动挑「逐镜视频 → 分镜图」里第一个能逐镜出片的节点
    node_id: str | None = None


class TimelineRemakeIn(BaseModel):
    """成片时间区间重拍：start / end 是在**成片**里的秒数。"""

    start: float
    end: float
    # 不传 = 自动挑「逐镜视频 → 分镜图」里第一个能逐镜出片的节点
    node_id: str | None = None
    # 指定成片节点（多成片节点时用）；不传则找接在逐镜视频后面的那个
    film_node_id: str = ""


class ShotPickIn(BaseModel):
    """这一镜用哪条视频；`asset_id=None` = 取消选择。"""

    asset_id: int | None = None


class ShotDialogueIn(BaseModel):
    """这一镜的台词；`dialogue=None` = 复原成分镜表里的那一句。"""

    dialogue: str | None = None


@router.get("/contract")
async def canvas_contract() -> dict:
    """节点契约下发：前端属性面板与连线校验的数据源。"""
    return {"schemaVersion": CANVAS_SCHEMA_VERSION, "nodeSchemas": NODE_SCHEMAS}


@router.post("/agent/plan")
async def canvas_agent_plan(payload: AgentPlanIn, db: AsyncSession = Depends(get_db)) -> dict:
    """自然语言搭画布：**只出草稿**，不改画布、不建任务。

    落定交给前端（它本来就有画布状态与自动保存）。放服务端「先存草稿再让用户确认」
    会多出一份需要清理的中间态，而用户直接关掉页面就没人清。
    """
    draft = await canvas_agent.plan(db, payload.brief, model_key=payload.model_key)
    return draft.to_dict()


def _aggregate_status(tasks: list[Task]) -> dict:
    """把一批任务汇总成一个节点状态。

    资产设定图一行一个任务，只要还有一行在跑，节点就显示「运行中」，
    不能因为最后一行先跑完就误报已完成。
    """
    if not tasks:
        return {"status": "pending", "progress": 0, "error": None}

    running = [t for t in tasks if t.status in ("pending", "processing")]
    if running:
        avg = sum(t.progress or 0 for t in tasks) // len(tasks)
        return {"status": "processing", "progress": max(1, avg), "error": None}

    failed = [t for t in tasks if t.status in ("failed", "cancelled")]
    if failed:
        return {
            "status": "failed",
            "progress": sum(t.progress or 0 for t in tasks) // len(tasks),
            "error": next((t.error for t in failed if t.error), "部分资产生成失败"),
        }

    return {"status": "completed", "progress": 100, "error": None}


@router.get("/{project_id}")
async def get_canvas(project_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if not project.canvas_json:
        return {
            "schemaVersion": CANVAS_SCHEMA_VERSION,
            "nodes": [],
            "edges": [],
            "viewport": {},
            "revision": project.canvas_revision,
        }
    doc = json.loads(project.canvas_json)
    # 旧类型归一（imageEdit → image），前端契约表里已无旧键
    for n in doc.get("nodes", []):
        if isinstance(n, dict) and n.get("type"):
            n["type"] = normalize_type(n["type"])
    # 修订号以数据库列为准（老画布的 JSON 里没有这个字段）
    doc["revision"] = project.canvas_revision
    return doc


@router.put("/{project_id}")
async def save_canvas(project_id: int, doc: CanvasDocIn, db: AsyncSession = Depends(get_db)) -> dict:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    payload = {
        "schemaVersion": CANVAS_SCHEMA_VERSION,
        "nodes": doc.nodes,
        "edges": doc.edges,
        "viewport": doc.viewport,
    }
    try:
        nodes, edges = validate_document(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    body = json.dumps({**payload, "nodes": nodes, "edges": edges}, ensure_ascii=False)

    # 比较并交换：把「版本没变」写进 WHERE，两个请求同时到也不会都成功。
    # 先读后写会有窗口——两个标签页都读到第 3 版，后到的那个照样能覆盖。
    stmt = (
        update(Project)
        .where(Project.id == project_id)
        .values(canvas_json=body, canvas_revision=Project.canvas_revision + 1)
    )
    if doc.baseRevision is not None:
        stmt = stmt.where(Project.canvas_revision == int(doc.baseRevision))
    result = await db.execute(stmt)
    await db.commit()
    if result.rowcount == 0:
        await db.refresh(project)
        raise HTTPException(
            status_code=409,
            detail=(
                f"画布已在别处被修改（服务端现在是第 {project.canvas_revision} 版），"
                "本地这份没有保存。请重新加载最新版本，或以本地这份为准强制覆盖。"
            ),
        )
    await db.refresh(project)
    return {"ok": True, "revision": project.canvas_revision}


@router.get("/{project_id}/preview")
async def preview_canvas(project_id: int, full: bool = False) -> dict:
    """整图执行前的预估：会派多少任务、花多少次调用、哪些节点已有产物会被重做。

    默认按**增量**口径算（输入没变的节点直接复用，不进任务数）；
    `?full=true` 才是「全部重做」的账。
    """
    try:
        return await canvas_runner.preview_graph(project_id, incremental=not full)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{project_id}/lint")
async def lint_canvas(project_id: int) -> dict:
    """分镜静态体检：零成本检查镜头语言（运镜雷同 / 景别单调 / AI 腔…）。

    与 `/preview` 的分工：那个答「这一跑要花多少钱」，这个答「拍出来会不会难看」。
    同样纯读——不建任务、不写库、不调模型，`blocking` 恒为 false（只告警不阻断）。
    """
    try:
        return await canvas_runner.lint_graph(project_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{project_id}/nodes/{node_id}/animatic")
async def render_animatic(project_id: int, node_id: str) -> dict:
    """从「分镜图」节点出一版静图缓动样片。

    零生成成本：本地 FFmpeg 按分镜表的时长与运镜把已出的静图串成一条片子，
    用来先审节奏再决定要不要花视频钱。**不建任务、不调模型**，但会占用 CPU，
    所以同一时间只允许渲染一条（正在渲染时回 409，而不是排队）。
    """
    available, _ = await ffmpeg_service.ffmpeg_available()
    if not available:
        raise HTTPException(
            status_code=503,
            detail="本机未检测到可用的 FFmpeg，出不了样片；安装方法见「导演台」页的提示",
        )
    try:
        asset, report = await canvas_runner.render_animatic(project_id, node_id)
    except canvas_runner.AnimaticBusy as e:
        raise HTTPException(status_code=409, detail=str(e))
    except canvas_runner.AnimaticInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        # 走到这里只剩「画布/节点不存在」（其余 ValueError 都是 AnimaticInputError）
        raise HTTPException(status_code=404, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))

    return {
        "asset": AssetOut(
            id=asset.id,
            kind=asset.kind,
            url=f"/media/{asset.filename}",
            original_name=asset.original_name,
            content_type=asset.content_type,
            size=asset.size,
            source=asset.source,
            prompt=asset.prompt,
            width=asset.width,
            height=asset.height,
            duration=asset.duration,
            created_at=asset.created_at,
        ),
        "report": report,
    }


@router.post("/{project_id}/run")
async def run_canvas(
    project_id: int, payload: RunNodeIn, db: AsyncSession = Depends(get_db)
) -> dict:
    project = await db.get(Project, project_id)
    if project is None or not project.canvas_json:
        raise HTTPException(status_code=404, detail="画布不存在")

    if payload.node_id:
        run_id = canvas_runner.new_run_id()
        try:
            tasks = await canvas_runner.run_single_node(project_id, payload.node_id, run_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {
            "mode": "node",
            "nodeId": payload.node_id,
            "runId": run_id,
            # 资产设定图节点一行一个任务，所以除了首个任务 id，还把总数带回去
            "taskId": tasks[0].id if tasks else None,
            "taskIds": [t.id for t in tasks],
            "taskCount": len(tasks),
        }

    # 预算闸：整图运行是「一次点击派出几十次调用」的入口。
    # 这里**重新算一遍**预估而不是信前端传来的数字——预览之后用户可能又改了画布，
    # 拿过期的确认值放行等于没设闸。只在超限时才要求回传（ack=0 的老调用方照旧可用）。
    incremental = not payload.full
    preview = await canvas_runner.preview_graph(project_id, incremental=incremental)
    state = preview.get("gate") or {}
    if state.get("exceeds") and int(payload.ack_calls or 0) < int(state.get("calls") or 0):
        raise HTTPException(
            status_code=409,
            detail=(
                f"这一跑会调用 {state.get('calls')} 次，超过你设的上限 {state.get('limit')} 次"
                f"（「系统设置 → 安全 → 整图运行调用上限」）。"
                f"确认要跑就把 ack_calls 设成 {state.get('calls')} 再请求。"
            ),
        )

    estimate_calls = (preview.get("totals") or {}).get("calls", 0)
    run_id = canvas_runner.start_full_graph(
        project_id, expected=estimate_calls, incremental=incremental
    )
    return {
        "mode": "graph",
        "nodeId": None,
        "runId": run_id,
        "taskId": None,
        "taskIds": [],
        "taskCount": 0,
        "estimate": {"calls": estimate_calls, "incremental": incremental},
    }


@router.get("/{project_id}/shots")
async def list_shots(project_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """镜头工作台：每镜的身份、审核状态、首帧与视频候选、对白。

    老项目第一次调用时按分镜表顺序补号（不改写分镜内容）。
    """
    try:
        return await canvas_runner.list_shots(db, project_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{project_id}/shots/{shot_id}")
async def set_shot_status(
    project_id: int, shot_id: str, payload: ShotStatusIn, db: AsyncSession = Depends(get_db)
) -> dict:
    """人工审核：通过 / 驳回 / 待审。不触发任何生成。"""
    try:
        return await canvas_runner.set_shot_status(db, project_id, shot_id, payload.status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/shots/{shot_id}/run")
async def run_shot(
    project_id: int,
    shot_id: str,
    payload: ShotRunIn | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """按镜补跑：只给这一镜派任务，其余镜头与已选结果都不动。"""
    row = (
        await db.execute(
            select(ProjectShot).where(
                ProjectShot.project_id == project_id, ProjectShot.shot_id == shot_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="镜头不存在")
    try:
        tasks = await canvas_runner.run_shot(
            project_id, row.shot_no, node_id=(payload.node_id if payload else "") or ""
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "shotId": shot_id,
        "shotNo": row.shot_no,
        "taskIds": [t.id for t in tasks],
        "taskCount": len(tasks),
    }


@router.get("/{project_id}/timeline")
async def get_shot_timeline(
    project_id: int,
    film_node_id: str = "",
    task_id: int = 0,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """成片时间轴：每段在成片里的区间、对应的镜号与 shot_id。

    前端把这条时间轴画在成片下面，用户拖一段就知道自己选的是哪几镜；
    「时间轴选段重拍」也用它来做映射。
    """
    try:
        return await canvas_runner.shot_timeline(
            db, project_id, film_node_id=film_node_id, task_id=task_id
        )
    except canvas_runner.TimelineNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/timeline/remake")
async def remake_timeline_range(
    project_id: int, payload: TimelineRemakeIn
) -> dict:
    """选中成片里的一段，只重拍落在这段里的镜头。

    复用按镜补跑（`canvas_runner.run_shot`）：其余镜头不重做、已选结果不动，
    也不会重跑整条片子。
    """
    try:
        return await canvas_runner.remake_range(
            project_id,
            payload.start,
            payload.end,
            node_id=(payload.node_id or ""),
            film_node_id=payload.film_node_id,
        )
    except canvas_runner.TimelineNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{project_id}/shots/{shot_id}/pick")
async def pick_shot_video(
    project_id: int, shot_id: str, payload: ShotPickIn, db: AsyncSession = Depends(get_db)
) -> dict:
    """选这一镜用哪条视频（或取消）。与画布「定稿」同一份数据，不另存一份。"""
    try:
        return await canvas_runner.set_shot_pick(db, project_id, shot_id, payload.asset_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{project_id}/shots/{shot_id}/dialogue")
async def set_shot_dialogue(
    project_id: int, shot_id: str, payload: ShotDialogueIn, db: AsyncSession = Depends(get_db)
) -> dict:
    """改这一镜的台词（`dialogue=null` 复原）。字幕与配音读的都是这一份。"""
    try:
        return await canvas_runner.set_shot_dialogue(
            db, project_id, shot_id, payload.dialogue
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/run-summary")
async def run_summary(project_id: int, run_id: str = "") -> dict:
    """跑完之后对一次账：这一跑实际派了多少次、成了几条、失败几条、出了多少产物。

    与 `/preview`（跑之前的预估）配对使用；`finished` 为 false 时前端继续轮询。
    """
    try:
        return await canvas_runner.run_summary(project_id, run_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{project_id}/status")
async def canvas_status(project_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """每个可执行节点的最新任务状态与产物。

    媒体节点返回产物 URL（资产链节点一次运行有多张，全部返回）；
    文档节点（自动链）额外返回正文预览，前端据此在节点与浮框里直接展示生成的 Markdown。

    「哪一批产物算数」与 `canvas_runner._latest_task_assets` **共用同一套版本分组**：
    节点上回滚过就给回滚到的那一版，并带上「第 N 版 / 共 M 版」让前端标出来。
    分两份实现的话，迟早出现「画布上显示的是新版、下游读的是旧版」。
    """
    project = await db.get(Project, project_id)
    doc = json.loads(project.canvas_json) if project and project.canvas_json else {}
    pins = {
        str(n.get("id")): canvas_runner.version_pin_of(n)
        for n in doc.get("nodes", [])
        if n.get("id")
    }

    rows = await db.execute(
        select(Task)
        .where(Task.canvas_project_id == project_id)
        .order_by(Task.id.desc())
        .limit(_MAX_STATUS_TASKS)
    )
    tasks_by_node: dict[str, list[Task]] = {}
    task_ids: list[int] = []
    for t in rows.scalars().all():
        if t.canvas_node_id:
            tasks_by_node.setdefault(t.canvas_node_id, []).append(t)
            task_ids.append(t.id)

    # 只查这一张画布的任务产物。以前这里查「全库所有图片/视频/文档」，
    # 每 2 秒一次的状态轮询会把别的项目几十万个资产也扫一遍——画布一大就越来越慢。
    asset_by_task: dict[int, list[Asset]] = {}
    if task_ids:
        asset_rows = await db.execute(select(Asset).where(Asset.task_id.in_(task_ids)))
        for a in asset_rows.scalars().all():
            if a.task_id is not None:
                asset_by_task.setdefault(a.task_id, []).append(a)

    node_status: dict[str, dict] = {}
    node_batch: dict[str, list[Task]] = {}
    for nid, tasks in tasks_by_node.items():
        latest = tasks[0]
        groups = canvas_runner.group_versions(tasks)
        pin = pins.get(nid)
        chosen = canvas_runner.pick_version(groups, pin)
        # 一版 = 一次运行；节点状态里的「产物」永远指当前那一版。
        # 逐镜节点是唯一的例外：按镜补跑会不断累积候选，节点面板要把**全部候选**
        # 按镜号摆出来（不按定稿收缩）——否则用户没法比较、也没法改选。
        shot_scoped = any(canvas_runner.read_task_params(t).get("shot_no") for t in tasks)
        if shot_scoped:
            # 状态看「每镜最新那条」：旧的一次失败不该把整个节点永久标成失败
            status_tasks = canvas_runner.merge_shot_tasks(tasks, str(pin or "").strip())
            # 产物看候选：每镜最多列 _STATUS_SHOT_CANDIDATES 条（新的在前），
            # 全部候选去工作台看——状态是 2–3 秒一次的轮询，不该背着几十条历史候选
            display_tasks: list[Task] = []
            listed: dict[str, int] = {}
            for t in sorted(
                tasks,
                key=lambda t: (
                    canvas_runner.shot_sort_key(
                        str(canvas_runner.read_task_params(t).get("shot_no") or "")
                    ),
                    -t.id,
                ),
            ):
                shot = str(canvas_runner.read_task_params(t).get("shot_no") or "")
                if listed.get(shot, 0) >= _STATUS_SHOT_CANDIDATES:
                    continue
                listed[shot] = listed.get(shot, 0) + 1
                display_tasks.append(t)
        else:
            status_tasks = chosen["tasks"] if chosen else [latest]
            display_tasks = status_tasks
        node_batch[nid] = display_tasks
        node_status[nid] = {
            "taskId": latest.id,
            **_aggregate_status(status_tasks),
            "assetId": None,
            "taskCount": len(status_tasks),
            "injectedNames": canvas_runner.read_task_params(latest).get("injected_names") or [],
            # 版本：第 N 版 / 共 M 版；`versionLatest` 为 false 时前端要标出「不是最新」
            "versionIndex": chosen["index"] if chosen else 0,
            "versionTotal": chosen["total"] if chosen else 0,
            "versionKey": chosen["key"] if chosen else "",
            "versionLatest": bool(chosen and chosen["latest"]),
        }

    for nid, st in node_status.items():
        # 按任务顺序铺平产物（同一批任务是按资产表行序 / 镜号建的），
        # 每个产物带上展示标签（镜号 / 资产名），前端网格才认得出哪张是哪张。
        # 逐镜节点的批次已是镜号顺序（见 merge_shot_tasks），不能再按 id 排——
        # 补跑出来的第 7 镜 id 最大，按 id 排会跑到最后一格。
        batch = node_batch[nid]
        shot_scoped = bool(batch) and bool(canvas_runner.read_task_params(batch[0]).get("shot_no"))
        ordered_tasks = batch if shot_scoped else sorted(batch, key=lambda x: x.id)
        views: list[dict] = []
        doc_asset: Asset | None = None
        for t in ordered_tasks:
            tparams = canvas_runner.read_task_params(t)
            for a in asset_by_task.get(t.id, []):
                views.append(canvas_runner.asset_view(a, tparams))
                if doc_asset is None and a.kind == "document":
                    doc_asset = a
        if not views:
            continue
        first = views[0]
        st["assetId"] = first["id"]
        st["assetKind"] = first["kind"]
        st["assetUrl"] = first["url"]
        st["assetName"] = first["name"]
        st["assets"] = views
        if doc_asset is not None and st["status"] == "completed":
            st["text"] = _read_text_preview(doc_asset.filename)
    return {"nodes": node_status}


@router.get("/{project_id}/nodes/{node_id}/versions")
async def node_versions(
    project_id: int, node_id: str, db: AsyncSession = Depends(get_db)
) -> dict:
    """某个节点的历史版本（同一节点多次生成各留一版，可回滚）。

    节点上「当前用哪一版」存在节点 data 的 `versionKey`（和模型、时长那些一样，
    跟着图一起存），所以**这里不写任何东西**：回滚走的是普通的保存画布那条路，
    前端把 `versionKey` 改掉即可。给一个专门的写接口反而会出现两条写画布的路径。

    `pin` 与 `activeKey` 分开回：`pin` 是节点上写着的那个 key（可能因为历史任务被清理
    而指不到任何一版），`activeKey` 是实际生效的那一版——前端才能如实说明。
    """
    project = await db.get(Project, project_id)
    if project is None or not project.canvas_json:
        raise HTTPException(status_code=404, detail="画布不存在")
    doc = json.loads(project.canvas_json)
    node = next((n for n in doc.get("nodes", []) if str(n.get("id")) == str(node_id)), None)
    if node is None:
        raise HTTPException(status_code=404, detail="节点不存在")
    return await canvas_runner.node_versions(
        db, project_id, node_id, canvas_runner.version_pin_of(node)
    )


_DOC_PREVIEW_CHARS = 6000


def _read_text_preview(filename: str) -> str:
    """读取文档产物前若干字符（本地文件，失败不影响其它节点状态）。"""
    try:
        text = storage.abs_path(filename).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(text) <= _DOC_PREVIEW_CHARS:
        return text
    return text[:_DOC_PREVIEW_CHARS] + "\n\n…（预览已截断，完整内容见资产库）"
