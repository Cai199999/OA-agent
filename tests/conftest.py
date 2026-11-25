"""测试环境：不连共享 MySQL，使用内存 SQLite。"""

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("LLM_API_KEY", "")
os.environ.setdefault("OA_INTERNAL_TOKEN", "test-internal-token")
os.environ.setdefault("WORKBENCH_AUTH_ENABLED", "false")
os.environ.setdefault("OUTBOX_WORKER_ENABLED", "false")
os.environ.setdefault("MINIO_ENABLED", "false")
