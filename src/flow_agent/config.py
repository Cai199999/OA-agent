"""应用配置。

所有环境变量集中在这里读取；不在业务代码里散落 os.getenv。
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """flow-agent 运行配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # app
    app_env: str = "dev"
    app_name: str = "flow-agent"
    app_host: str = "127.0.0.1"
    app_port: int = 8810
    log_level: str = "INFO"
    timezone: str = "Asia/Shanghai"

    # mysql
    database_url: str = (
        "mysql+pymysql://flow_agent_app:change-me@127.0.0.1:3306/"
        "flow_agent_db?charset=utf8mb4"
    )

    # redis（P2 才启用；前缀必须隔离）
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_prefix: str = "flow_agent:"

    # llm
    llm_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.0
    llm_timeout_seconds: int = 30
    llm_input_price_per_1k: float = 0.0
    llm_output_price_per_1k: float = 0.0
    llm_daily_budget_cny: float = 0.0

    # 底座接入（底座已冻结为 base-v1.1-2026-11-24）
    agent_id: str = "oa-entry-agent"
    agent_card_url: str = "http://127.0.0.1:8810/.well-known/agent-card.json"
    base_api_base_url: str = "http://127.0.0.1:8600"
    base_admin_user: str = "admin"
    base_admin_password: str = "admin123"
    oa_internal_token: str = ""
    # 底座站内通知内部写入令牌；为空时 OA 不发通知
    base_notify_token: str = ""
    base_notify_timeout_seconds: float = 2.0
    # 底座身份断言：BASE_IDENTITY_SECRET 与底座 IDENTITY_ASSERTION_SECRET 一致
    base_identity_secret: str = ""
    identity_assertion_required: bool = False
    identity_assertion_audience: str = "agent-task-v1"

    # auth
    actor_header: str = "X-Actor-Id"
    internal_token_header: str = "X-Internal-Token"
    ignore_roles_header: bool = True

    # eval
    eval_now: str = "2026-11-24T09:00:00+08:00"
    eval_seed: int = 42
    eval_dataset_version: str = "v1"
    eval_output_dir: str = "eval/runs"
    knowledge_dir: str = "data/knowledge"
    preview_base_url: str = "http://127.0.0.1:8810"
    # 生产建议 true：工作台必须先登录底座；false 仅限本机演示
    workbench_auth_enabled: bool = False
    # Outbox 后台消费：通知重试与知识卡沉淀
    outbox_worker_enabled: bool = True
    outbox_interval_seconds: float = 5.0
    # 进程内限流：按 actorId 或来源 IP
    rate_limit_per_minute: int = 300

    # 附件
    attachment_max_bytes: int = 10 * 1024 * 1024
    minio_enabled: bool = False
    minio_endpoint: str = "127.0.0.1:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "flow-agent"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回进程级配置单例。"""

    return Settings()
