"""配置：全部来自环境变量（服务器上由 secrets.env + tsignal.env 提供）。密钥不得写进代码或日志。"""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _env(key, default=""):
    return os.environ.get(key, default).strip()


@dataclass(frozen=True)
class Settings:
    db_path: str
    data_source: str          # tencent（默认） | tsp | parquet（开发 / 测试用）
    tsp_base_url: str
    tsp_token: str
    parquet_path: str
    wecom_webhook: str
    public_url: str
    crm_url: str
    crm_token: str
    host: str
    port: int
    backup_dir: str
    today_override: str       # 测试用：固定“今天”，格式 YYYY-MM-DD
    log_dir: str
    review_dir: str           # 每日大盘复盘文章（reviews/YYYY-MM-DD.md）

    @property
    def cookie_secure(self):
        return self.public_url.startswith("https://")


def load():
    return Settings(
        db_path=_env("TSIGNAL_DB", str(ROOT / "data" / "tsignal.db")),
        data_source=_env("TSIGNAL_SOURCE", "tencent"),
        tsp_base_url=_env("TSP_BASE_URL", "http://127.0.0.1:3018").rstrip("/"),
        tsp_token=_env("TSP_TOKEN"),
        parquet_path=_env("TSIGNAL_PARQUET", "/home/claude/swing/panel.parquet"),
        wecom_webhook=_env("WECOM_WEBHOOK"),
        public_url=_env("PUBLIC_URL", "").rstrip("/"),
        crm_url=_env("CRM_URL"),
        crm_token=_env("CRM_TOKEN"),
        host=_env("TSIGNAL_HOST", "127.0.0.1"),
        port=int(_env("TSIGNAL_PORT", "8090")),
        backup_dir=_env("TSIGNAL_BACKUP_DIR", str(ROOT / "data" / "backup")),
        today_override=_env("TSIGNAL_TODAY"),
        log_dir=_env("TSIGNAL_LOG_DIR", str(ROOT / "data" / "logs")),
        review_dir=_env("TSIGNAL_REVIEW_DIR", str(ROOT / "data" / "reviews")),
    )


S = load()


def reload():
    global S
    S = load()
    return S
