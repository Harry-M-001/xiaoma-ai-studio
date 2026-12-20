"""异步数据库引擎与会话（SQLite）。"""

from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


# SQLite 文件库默认用 NullPool：每个 session 都会新建一条 aiosqlite 连接线程。
# 这里保留 NullPool——全局连接池会把池队列绑死在某个事件循环上，测试里每个用例
# 一个循环就会报 `bound to a different event loop`。写库开销改在 PRAGMA 上省：
# `synchronous=NORMAL` 让每次 commit 不再 fsync（见 _set_sqlite_pragma）。
engine = create_async_engine(
    settings.database_url,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False},
)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ANN001
    """开启 WAL 与外键约束，提升 SQLite 并发与一致性。

    `busy_timeout` 给到 20 秒（原来是 5 秒）：逐镜出片一次会有十几条任务同时完成，
    每条都要写一次资产。5 秒等不到就报 `database is locked`——而这时视频**已经生成完**，
    写库失败等于把这一条付过费的产物丢掉。等久一点只是慢，失败是丢东西。
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=20000")
    # WAL 下 synchronous=NORMAL 仍然保证「库不会写坏」，只是掉电时可能丢最后几次
    # 已提交的事务；换来的是每次 commit 不再做 fsync。任务完成时逐条落库本来
    # 就是 200 次小事务（并发 4 / 20 实测 557 / 1077 ms），这一条把其中最大的
    # 固定开销去掉了。进程崩溃不受影响（崩溃的是进程，不是操作系统）。
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async def init_db() -> None:
    """执行数据库迁移（Alembic）：首次启动自动建库建表，后续版本自动升级。"""
    from app import models  # noqa: F401  确保所有模型完成注册
    from app.migrations import run_migrations

    await run_migrations()
