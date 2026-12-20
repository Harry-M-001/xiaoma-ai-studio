"""六项 P1 性能优化的可复跑基线（全程本地、零费用）。

对应《换语言重写可行性评估》里的六条热点：

1. `GET /api/tasks?limit=50` 的 N+1 资产查询；
2. 对话每轮是否重建 TCP/TLS 连接；
3. 画布状态轮询（300 节点 / 2000 任务）的响应体与耗时；
4. 缩略图生成（图片 / 视频各一档）；
5. showcase 240 帧 PIL 渲染；
6. SQLite 200 次写在并发 4 / 20 下的耗时。

用法（在仓库根执行；先装好 backend/requirements.txt 与 pytest 无关的依赖）：

    backend/venv/bin/python backend/tools/perf_baseline.py --label before --out /tmp/perf-before.json
    backend/venv/bin/python backend/tools/perf_baseline.py --label after  --out /tmp/perf-after.json

也可以用 `--only tasks,canvas,sqlite` 只跑其中几项。

设计约定：
- 每个部分在独立子进程里跑：数据目录、事件循环、SSL 信任库互不污染；
- `api` / `chat` 用真 uvicorn 子进程 + 临时数据目录，绝不碰 `backend/data`；
- 对话基线用 `mock_model_server.py --tls-cert/--tls-key` 起 HTTPS，
  再用 `/__stats` 的客户端连接数证明「有没有复用连接」；
- 脚本对新旧代码都可用：新加的 `resolve_model(reuse_client=...)` 用签名探测，
  旧代码自动退回「每轮新建 + 关闭」的路径，因此 before/after 是同一把尺子。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
TOOLS = BACKEND / "tools"
PY = sys.executable

TASK_COUNT = 50
TASKS_PER_TASK = 2
CANVAS_NODES = 300
CANVAS_TASKS = 2000
WRITE_TOTAL = 200
CHAT_ROUNDS = 30


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, seconds: float = 60.0, *, insecure: bool = False) -> None:
    import ssl

    ctx = ssl._create_unverified_context() if insecure else None
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2, context=ctx) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    raise RuntimeError(f"等待服务超时：{url}")


def _stats(base: str, *, insecure: bool = False) -> dict:
    import ssl

    ctx = ssl._create_unverified_context() if insecure else None
    with urllib.request.urlopen(f"{base}/__stats", timeout=5, context=ctx) as resp:
        return json.load(resp)


def _median_ms(samples: list[float]) -> float:
    return round(statistics.median(samples) * 1000, 2)


def _ms(samples: list[float]) -> dict:
    return {
        "median_ms": _median_ms(samples),
        "min_ms": round(min(samples) * 1000, 2),
        "max_ms": round(max(samples) * 1000, 2),
        "runs": len(samples),
    }


# --------------------------------------------------------------------------
# 数据准备
# --------------------------------------------------------------------------


def _prepare_env(data_dir: Path) -> None:
    """在 import app.* 之前把数据目录与信任库定下来。"""
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["APP_PASSWORD"] = ""
    os.environ["XMS_HARNESS"] = "0"
    os.environ.setdefault("FRONTEND_DIST", str(ROOT / "frontend" / "webroot"))
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))


def _migrate() -> None:
    from app.migrations import run_migrations_sync

    run_migrations_sync()


def _seed_api_data(db_path: Path) -> dict[str, int]:
    """任务列表 + 大画布两份样本，直接写 SQLite（不经过 ORM，几秒内建完）。"""
    import sqlite3

    con = sqlite3.connect(db_path)
    try:
        with con:
            task_rows = []
            asset_rows = []
            # 画布任务先写、任务列表样本后写：`/api/tasks` 按 id 倒序取最新 50 条，
            # 要让那 50 条正是「每条带 2 个资产」的样本，N+1 才量得准。
            for i in range(CANVAS_TASKS):
                node = f"n{i % CANVAS_NODES + 1}"
                task_rows.append((
                    "image", "completed", "mock", f"画布样本 {i}",
                    json.dumps(
                        {"size": "1280x720", "n": 1, "asset_batch": f"batch-{node}",
                         "injected_names": ["角色A", "场景B"]},
                        ensure_ascii=False,
                    ),
                    100,
                ))
            for i in range(TASK_COUNT):
                task_rows.append((
                    "image", "completed", "mock", f"任务列表样本 {i}",
                    json.dumps({"size": "1280x720", "n": 1}, ensure_ascii=False),
                    100,
                ))
            con.executemany(
                "INSERT INTO tasks (kind,status,model,prompt,params_json,progress)"
                " VALUES (?,?,?,?,?,?)",
                task_rows,
            )
            canvas_first_task_id = con.execute("SELECT MIN(id) FROM tasks").fetchone()[0]
            first_task_id = canvas_first_task_id + CANVAS_TASKS

            for i in range(TASK_COUNT * TASKS_PER_TASK):
                tid = first_task_id + i // TASKS_PER_TASK
                asset_rows.append((
                    "image", f"2026-01/perf-{i}.png", f"perf-{i}.png",
                    "image/png", 200_000, "generated", tid, "", "", 1280, 720,
                ))
            for i in range(CANVAS_TASKS):
                tid = canvas_first_task_id + i
                asset_rows.append((
                    "image", f"2026-01/canvas-{i}.png", f"canvas-{i}.png",
                    "image/png", 200_000, "generated", tid,
                    f"资产{i % 40}", "character" if i % 2 else "", 1280, 720,
                ))
            con.executemany(
                "INSERT INTO assets (kind,filename,original_name,content_type,size,"
                "source,task_id,name,category,width,height) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                asset_rows,
            )

            nodes = [
                {"id": f"n{i + 1}", "type": "image", "position": {"x": i * 20, "y": 40},
                 "data": {"nodeType": "image", "prompt": f"节点 {i + 1}"}}
                for i in range(CANVAS_NODES)
            ]
            con.execute(
                "INSERT INTO projects (name,description,status,canvas_json,canvas_revision)"
                " VALUES (?,?,?,?,?)",
                ("性能基线", "", "active",
                 json.dumps({"nodes": nodes, "edges": [], "viewport": {}}, ensure_ascii=False), 1),
            )
            project_id = con.execute("SELECT MAX(id) FROM projects").fetchone()[0]

            # 把 2000 条画布任务挂到那张项目 / 各节点上
            con.execute(
                "UPDATE tasks SET canvas_project_id=?, canvas_node_id=?, run_id=?"
                " WHERE id>=? AND id<?",
                (project_id, None, "perf-run", canvas_first_task_id, first_task_id),
            )
            for i in range(CANVAS_TASKS):
                con.execute(
                    "UPDATE tasks SET canvas_node_id=? WHERE id=?",
                    (f"n{i % CANVAS_NODES + 1}", canvas_first_task_id + i),
                )
        return {
            "project_id": project_id,
            "tasks": TASK_COUNT,
            "canvas_tasks": CANVAS_TASKS,
            "canvas_nodes": CANVAS_NODES,
            "assets": len(asset_rows),
        }
    finally:
        con.close()


def _sample_image(path: Path, *, width: int = 1280, height: int = 720) -> None:
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(7)
    base = np.linspace(0, 255, width, dtype=np.float32)[None, :, None]
    arr = np.repeat(base, height, axis=0).repeat(3, axis=2)
    arr += rng.normal(0, 6, size=arr.shape)
    Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB").save(path)


def _sample_video(path: Path, *, seconds: int = 3) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path),
    ]
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


# --------------------------------------------------------------------------
# local 部分：缩略图 / showcase / SQLite 写
# --------------------------------------------------------------------------


def part_local(data_dir: str, only: set[str]) -> dict[str, Any]:
    _prepare_env(Path(data_dir))
    _migrate()
    out: dict[str, Any] = {}

    if "thumb" in only:
        out["thumbnail"] = _bench_thumbnail(Path(data_dir))
    if "showcase" in only:
        out["showcase"] = _bench_showcase(Path(data_dir))
    if "sqlite" in only:
        out["sqlite"] = _bench_sqlite_writes()
    return out


def _bench_thumbnail(data_dir: Path) -> dict:
    from app.services import ffmpeg_service

    storage = data_dir / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    image = storage / "perf-sample.png"
    _sample_image(image)
    video = storage / "perf-sample.mp4"
    has_video = _sample_video(video)

    async def run(src: Path, runs: int) -> list[float]:
        samples = []
        for i in range(runs):
            dst = data_dir / "thumb-cache" / f"{src.stem}-{i}.jpg"
            dst.parent.mkdir(parents=True, exist_ok=True)
            started = time.perf_counter()
            ok = await ffmpeg_service.make_thumbnail(src, dst, 320)
            samples.append(time.perf_counter() - started)
            assert ok and dst.is_file() and dst.stat().st_size > 0, f"缩略图生成失败：{src}"
            dst.unlink(missing_ok=True)
        return samples

    image_samples = asyncio.run(run(image, 7))[2:]
    result = {"image_1280x720": _ms(image_samples)}
    if has_video:
        video_samples = asyncio.run(run(video, 5))[1:]
        result["video_720p_3s"] = _ms(video_samples)
    else:
        result["video_720p_3s"] = {"skipped": "ffmpeg 不可用"}
    return result


def _bench_showcase(data_dir: Path) -> dict:
    from app.services import motion_showcase

    out: dict[str, Any] = {}
    for template in ("water_park", "gel_pen", "rural_town"):
        spec = motion_showcase.ShowcaseVideo(template=template)
        draw = motion_showcase.RENDERERS[template][0]
        for i in range(5):  # 字体 / 渐变预热
            draw(i / 24, spec).tobytes()
        started = time.perf_counter()
        for i in range(motion_showcase.FPS * motion_showcase.LENGTH):
            draw(i / motion_showcase.FPS, spec).tobytes()
        elapsed = time.perf_counter() - started
        out[template] = {
            "frames": motion_showcase.FPS * motion_showcase.LENGTH,
            "total_ms": round(elapsed * 1000, 1),
            "ms_per_frame": round(elapsed / (motion_showcase.FPS * motion_showcase.LENGTH) * 1000, 2),
        }

    # 端到端（含 ffmpeg 编码）只测一条，用来确认优化没有把编码链路弄坏
    try:
        started = time.perf_counter()
        output, _meta = asyncio.run(
            motion_showcase.render(motion_showcase.ShowcaseVideo(template="gel_pen"))
        )
        out["gel_pen_end_to_end"] = {"total_ms": round((time.perf_counter() - started) * 1000, 1)}
        output.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        out["gel_pen_end_to_end"] = {"error": str(exc)[:200]}
    return out


def _bench_sqlite_writes() -> dict:
    from app.database import SessionLocal
    from app.models import ChatMessage

    async def batch(concurrency: int) -> float:
        sem = asyncio.Semaphore(concurrency)

        async def one(i: int) -> None:
            async with sem:
                async with SessionLocal() as db:
                    db.add(ChatMessage(session_id=1, role="user", content=f"perf-{i}"))
                    await db.commit()

        started = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(WRITE_TOTAL)))
        return time.perf_counter() - started

    async def one_transaction() -> float:
        """对照：同样 200 行放在一个事务里（批量接口现在就是这么写的）。"""
        async with SessionLocal() as db:
            started = time.perf_counter()
            db.add_all([
                ChatMessage(session_id=1, role="user", content=f"bulk-{i}")
                for i in range(WRITE_TOTAL)
            ])
            await db.commit()
            return time.perf_counter() - started

    out: dict[str, Any] = {"writes": WRITE_TOTAL}
    for conc in (4, 20):
        samples = [asyncio.run(batch(conc)) for _ in range(5)]
        out[f"concurrency_{conc}"] = _ms(samples)
    out["single_transaction"] = _ms([asyncio.run(one_transaction()) for _ in range(5)])
    return out


# --------------------------------------------------------------------------
# api 部分：/api/tasks 与 /api/canvas/{id}/status
# --------------------------------------------------------------------------


def part_api(data_dir: str, only: set[str]) -> dict[str, Any]:
    import httpx

    data_path = Path(data_dir)
    _prepare_env(data_path)
    _migrate()
    seed = _seed_api_data(data_path / "xiaoma.db")

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    log = open(data_path / "app.log", "w", encoding="utf-8")  # noqa: SIM115
    env = {**os.environ, "DATA_DIR": str(data_path), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    out: dict[str, Any] = {"seed": seed}
    try:
        _wait_http(f"{base}/api/health")
        with httpx.Client(base_url=base, timeout=60, trust_env=False) as client:
            if "tasks" in only:
                out["tasks"] = _bench_tasks(client)
            if "canvas" in only:
                out["canvas"] = _bench_canvas(client, seed["project_id"])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
    return out


def _bench_tasks(client) -> dict:
    for _ in range(5):
        client.get("/api/tasks", params={"limit": TASK_COUNT})
    samples = []
    payload = None
    for _ in range(15):
        started = time.perf_counter()
        resp = client.get("/api/tasks", params={"limit": TASK_COUNT})
        samples.append(time.perf_counter() - started)
        resp.raise_for_status()
        payload = resp.content
    items = json.loads(payload or b"[]")
    return {
        **_ms(samples),
        "tasks": len(items),
        "assets": sum(len(item.get("assets") or []) for item in items),
        "bytes": len(payload or b""),
    }


def _bench_canvas(client, project_id: int) -> dict:
    import gzip

    url = f"/api/canvas/{project_id}/status"
    for _ in range(3):
        client.get(url)
    samples = []
    payload = b""
    wire = None
    encoding = ""
    for _ in range(9):
        started = time.perf_counter()
        resp = client.get(url, headers={"Accept-Encoding": "gzip"})
        samples.append(time.perf_counter() - started)
        resp.raise_for_status()
        payload = resp.content
        encoding = resp.headers.get("content-encoding", "")
        wire = getattr(resp, "num_bytes_downloaded", None)
    body = json.loads(payload or b"{}")
    nodes = body.get("nodes") or {}
    return {
        **_ms(samples),
        "bytes_raw": len(payload),
        "bytes_gzip_potential": len(gzip.compress(payload, 6)),
        "bytes_on_wire": wire,
        "content_encoding": encoding or "identity",
        "nodes": len(nodes),
        "assets_in_payload": sum(len(st.get("assets") or []) for st in nodes.values()),
    }


# --------------------------------------------------------------------------
# chat 部分：每轮对话是否重连（TLS）
# --------------------------------------------------------------------------


def _make_cert(directory: Path) -> tuple[Path, Path]:
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def part_chat(data_dir: str, rounds: int = CHAT_ROUNDS) -> dict[str, Any]:
    data_path = Path(data_dir)
    _prepare_env(data_path)
    _migrate()

    cert, key = _make_cert(data_path)
    # httpx 在 verify=True 时用 certifi 的 CA 包，不吃 SSL_CERT_FILE；
    # 这里只在本进程里给默认 SSL 上下文补上这张自签证书，应用代码零改动。
    import ssl

    _orig_default_context = ssl.create_default_context

    def _trust_local(*a, **kw):  # noqa: ANN002, ANN003
        ctx = _orig_default_context(*a, **kw)
        try:
            ctx.load_verify_locations(str(cert))
        except Exception:  # noqa: BLE001
            pass
        return ctx

    ssl.create_default_context = _trust_local  # type: ignore[assignment]

    port = _free_port()
    base = f"https://127.0.0.1:{port}"
    log = open(data_path / "mock.log", "w", encoding="utf-8")  # noqa: SIM115
    mock = subprocess.Popen(
        [
            PY, str(TOOLS / "mock_model_server.py"),
            "--port", str(port), "--log", str(data_path / "mock.jsonl"),
            "--media-dir", str(data_path / "media"),
            "--tls-cert", str(cert), "--tls-key", str(key),
        ],
        cwd=str(BACKEND), stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        _wait_http(f"{base}/healthz", insecure=True)
        return asyncio.run(_bench_chat_rounds(base, rounds))
    finally:
        mock.terminate()
        try:
            mock.wait(timeout=15)
        except subprocess.TimeoutExpired:
            mock.kill()
        log.close()


async def _bench_chat_rounds(base: str, rounds: int) -> dict:
    import inspect

    import httpx

    from app.database import SessionLocal
    from app.schemas import ModelSpec, ProviderIn
    from app.services import provider_store

    async with SessionLocal() as db:
        created = await provider_store.create(
            db,
            ProviderIn(
                name="Mock TLS（性能基线）",
                kind="openai",
                base_url=f"{base}/openai/v1",
                api_key="mock-key",
                enabled=True,
                sort_order=1,
                models=[ModelSpec(name="mock-chat", modality="text")],
            ),
        )
    key = f"{created.id}:mock-chat"
    pooled = "reuse_client" in inspect.signature(provider_store.resolve_model).parameters

    async def one_round() -> None:
        async with SessionLocal() as db:
            if pooled:
                resolved = await provider_store.resolve_model(
                    db, key, "text", reuse_client=True
                )
            else:
                resolved = await provider_store.resolve_model(db, key, "text")
            async for _ in resolved.adapter.chat_stream(
                "mock-chat", [{"role": "user", "content": "ping"}]
            ):
                pass
            if not pooled:
                await resolved.adapter.close()

    # 单独一条连接读 /__stats，它的连接计入 before 与 after，差值即对话新增连接数
    async with httpx.AsyncClient(verify=True, trust_env=False, timeout=30) as probe:
        before = (await probe.get(f"{base}/__stats")).json()["connections"]
        await one_round()  # 预热（连接池首条连接也在这里建立）
        started = time.perf_counter()
        for _ in range(rounds):
            await one_round()
        elapsed = time.perf_counter() - started
        after = (await probe.get(f"{base}/__stats")).json()["connections"]

    if pooled and hasattr(provider_store, "close_pooled_adapters"):
        await provider_store.close_pooled_adapters()

    return {
        "rounds": rounds,
        "pooled_client": pooled,
        "total_ms": round(elapsed * 1000, 1),
        "ms_per_round": round(elapsed / rounds * 1000, 2),
        "new_connections": after - before,
    }


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------


ALL_PARTS = {"tasks", "canvas", "thumb", "showcase", "sqlite", "chat"}


def _run_one(part: str, data_dir: Path, only: set[str]) -> dict:
    started = time.time()
    if part == "local":
        result = part_local(str(data_dir), only)
    elif part == "api":
        result = part_api(str(data_dir), only)
    elif part == "chat":
        result = part_chat(str(data_dir))
    else:
        raise SystemExit(f"未知部分：{part}")
    result["_elapsed_s"] = round(time.time() - started, 1)
    return result


def _parse_only(raw: str) -> set[str]:
    only = {x.strip() for x in raw.split(",") if x.strip()} or set(ALL_PARTS)
    unknown = only - ALL_PARTS
    if unknown:
        raise SystemExit(f"未知项：{sorted(unknown)}")
    return only


def _parts_for(only: set[str]) -> list[str]:
    parts = []
    if only & {"thumb", "showcase", "sqlite"}:
        parts.append("local")
    if only & {"tasks", "canvas"}:
        parts.append("api")
    if "chat" in only:
        parts.append("chat")
    return parts


def main() -> None:
    parser = argparse.ArgumentParser(description="六项 P1 性能基线")
    parser.add_argument("--label", default="run", help="结果标签，例如 before / after")
    parser.add_argument("--out", default="", help="结果 JSON 路径")
    parser.add_argument("--only", default="", help="逗号分隔：tasks,canvas,thumb,showcase,sqlite,chat")
    parser.add_argument("--keep", action="store_true", help="保留临时数据目录")
    # 内部使用：父进程按部分拉起子进程，保证 DATA_DIR / 事件循环 / SSL 信任库互不污染
    parser.add_argument("--part", default="")
    parser.add_argument("--data-dir", default="")
    args = parser.parse_args()

    only = _parse_only(args.only)

    if args.part:
        data_dir = Path(args.data_dir) if args.data_dir else Path(
            tempfile.mkdtemp(prefix=f"xiaoma-perf-{args.part}-")
        )
        result = _run_one(args.part, data_dir, only)
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return

    root = Path(tempfile.mkdtemp(prefix="xiaoma-perf-"))
    results: dict[str, Any] = {
        "label": args.label,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python": sys.version.split()[0],
        "cpus": os.cpu_count(),
        "parts": {},
    }
    try:
        for part in _parts_for(only):
            out = root / f"{part}.json"
            subprocess.run(
                [
                    PY, __file__, "--part", part,
                    "--data-dir", str(root / part),
                    "--only", ",".join(sorted(only)),
                    "--out", str(out),
                ],
                check=True, cwd=str(BACKEND),
            )
            results["parts"][part] = json.loads(out.read_text(encoding="utf-8"))
    finally:
        if args.keep:
            results["data_dir"] = str(root)
            print(f"已保留临时数据目录：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

    text = json.dumps(results, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"结果已写入：{args.out}")
    print(text)


if __name__ == "__main__":
    main()
