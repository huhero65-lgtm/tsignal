"""FastAPI 应用：/api 接口 + web/ 静态页面。只监听 127.0.0.1，由 Nginx 对外提供 HTTPS。"""
import logging
import logging.handlers
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, api, auth, config, db, instruments

WEB = Path(__file__).resolve().parents[1] / "web"
PUBLIC_PAGES = {"login.html"}


def setup_logging():
    d = Path(config.S.log_dir)
    d.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("tsignal")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    h = logging.handlers.RotatingFileHandler(d / "tsignal.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(h)
    root.addHandler(logging.StreamHandler())


def create_app():
    setup_logging()
    db.conn()
    app = FastAPI(title="做T信号", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(api.r)

    @app.on_event("startup")
    def _instruments():
        if config.S.data_source != "parquet":     # 证券列表为空或过期时后台下载
            instruments.refresh_in_background()

    @app.get("/healthz")
    def healthz():
        db.q1("SELECT 1 x")
        return {"ok": True, "version": __version__}

    @app.middleware("http")
    async def pages_need_login(request: Request, call_next):
        p = request.url.path
        if p == "/" or (p.endswith(".html") and p.lstrip("/") not in PUBLIC_PAGES):
            if not auth.user_from_token(request.cookies.get(auth.COOKIE)):
                nxt = p if p != "/" else "/index.html"
                return RedirectResponse(f"/login.html?next={nxt}", status_code=302)
        resp = await call_next(request)
        if p.endswith(".html") or p == "/":
            resp.headers["Cache-Control"] = "no-store"
        elif p.startswith("/assets/"):
            # 每次都向服务器确认（文件没变只回 304），发布新版后菜单、样式立刻生效，不会被浏览器旧缓存挡住
            resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "same-origin"
        return resp

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        logging.getLogger("tsignal.api").exception("未处理的错误 %s", request.url.path)
        return JSONResponse({"detail": "服务出错了，请稍后重试"}, status_code=500)

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


app = create_app()
