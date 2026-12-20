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
    wecom_corp_id: str        # 企业微信自建应用：按成员单独推送（2026-12-01 起）
    wecom_agent_id: str
    wecom_app_secret: str
    public_url: str
    crm_url: str
    crm_token: str
    host: str
    port: int
    backup_dir: str
    today_override: str       # 测试用：固定“今天”，格式 YYYY-MM-DD
    log_dir: str
    review_dir: str           # 每日大盘复盘文章（reviews/YYYY-MM-DD.md）
    supabase_url: str = ""    # Supabase 中转（定时任务写文章、服务器取回；2026-12-04 起）
    supabase_key: str = ""    # 公开（publishable）密钥，表有行级权限
    hithink_key: str = ""     # 同花顺金融数据服务 API Key（2026-12-20 起；没配就不用这个数据源）

    @property
    def app_configured(self):
        return bool(self.wecom_corp_id and self.wecom_agent_id and self.wecom_app_secret)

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
        wecom_corp_id=_env("WECOM_CORP_ID"),
        wecom_agent_id=_env("WECOM_AGENT_ID"),
        wecom_app_secret=_env("WECOM_APP_SECRET"),
        public_url=_env("PUBLIC_URL", "").rstrip("/"),
        crm_url=_env("CRM_URL"),
        crm_token=_env("CRM_TOKEN"),
        host=_env("TSIGNAL_HOST", "127.0.0.1"),
        port=int(_env("TSIGNAL_PORT", "8090")),
        backup_dir=_env("TSIGNAL_BACKUP_DIR", str(ROOT / "data" / "backup")),
        today_override=_env("TSIGNAL_TODAY"),
        log_dir=_env("TSIGNAL_LOG_DIR", str(ROOT / "data" / "logs")),
        review_dir=_env("TSIGNAL_REVIEW_DIR", str(ROOT / "data" / "reviews")),
        supabase_url=_env("SUPABASE_URL"),
        supabase_key=_env("SUPABASE_KEY"),
        hithink_key=_env("HITHINK_FINANCE_API_KEY"),
    )


S = load()


def reload():
    global S
    S = load()
    return S
