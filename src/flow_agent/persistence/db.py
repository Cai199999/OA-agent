"""数据库连接与健康检查。

S0 只建立 engine/session 骨架；S3 起业务表由 Alembic 迁移引入。
"""

from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """懒加载 engine，避免 import 阶段连接数据库。"""

    global _engine
    if _engine is None:
        settings = get_settings()
        url = settings.database_url
        if url.startswith("sqlite"):
            kwargs: dict = {"connect_args": {"check_same_thread": False}}
            if ":memory:" in url:
                kwargs["poolclass"] = StaticPool
            _engine = create_engine(url, future=True, **kwargs)
        else:
            _engine = create_engine(url, pool_pre_ping=True, future=True)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """返回 Session 工厂；调用方负责 commit/rollback/close。"""

    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
        )
    return _session_factory


@contextmanager
def session_scope(
    factory: sessionmaker[Session] | None = None,
) -> Iterator[Session]:
    """事务作用域：成功 commit，异常 rollback。"""

    session = (factory or get_session_factory())()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_db() -> tuple[bool, str]:
    """执行 SELECT 1；返回 (是否可用, 错误摘要)。"""

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "UP"
    except Exception as exc:  # noqa: BLE001 - 健康检查需要吞掉异常并返回状态
        return False, str(exc)[:300]


def dispose_engine() -> None:
    """测试/关停时释放连接池。"""

    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
