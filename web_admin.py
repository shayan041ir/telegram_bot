from contextlib import asynccontextmanager
from html import escape
from io import BytesIO
from secrets import token_urlsafe
from urllib.parse import quote

from aiogram import Bot
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import text

from config import settings
from database import SessionLocal, engine, init_db
from management import save, screen
from models import Payment
from store import ShopError

basic = HTTPBasic()


def authorized(credentials: HTTPBasicCredentials = Depends(basic)):
    password = settings.web_password
    if len(password) < 16:
        raise HTTPException(503, "برای فعال‌سازی پنل رمز حداقل ۱۶ نویسه‌ای تنظیم کنید.")
    try:
        tg = int(credentials.username)
        ticket = URLSafeTimedSerializer(password, salt="web-admin-login").loads(
            credentials.password, max_age=3600
        )
        if tg not in settings.admins or ticket != tg:
            raise ValueError
        return tg
    except (ValueError, BadSignature):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})


@asynccontextmanager
async def lifespan(app):
    await init_db()
    async with Bot(settings.bot_token) as bot:
        app.state.bot = bot
        yield
    await engine.dispose()


app = FastAPI(
    title="مدیریت فروشگاه فیلم", lifespan=lifespan, docs_url=None, redoc_url=None
)
private = [Depends(authorized)]


def html(body, status=200):
    page = (
        """<!DOCTYPE html><html lang="fa" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>مدیریت فروشگاه فیلم</title>
<style>*{box-sizing:border-box}body{background:#f4f5f7;color:#17212c;font:16px/1.8 Tahoma,sans-serif;margin:0}
main{max-width:44rem;margin:2rem auto;padding:1.6rem;background:white;border-radius:12px}
nav a{color:#065950}h1{font-size:1.25rem;white-space:pre-wrap;overflow-wrap:anywhere}
label,input,textarea,button,.action{display:block;width:100%;font:inherit;margin:.5rem 0}
input,textarea{border:1px solid #879c9b;padding:.5rem;border-radius:6px}
button,.action{text-align:start;background:#e9f4f2;border:1px solid #b1d1ca;color:#12463d;border-radius:6px;
padding:.5rem 1rem;cursor:pointer;text-decoration:none}img{max-width:100%;max-height:28rem}</style>
<main><nav><a href="/">مدیریت فروشگاه فیلم</a></nav>"""
        + body
        + "</main></html>"
    )
    return HTMLResponse(
        page,
        status_code=status,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'",
        },
    )


def signed(path):
    return URLSafeTimedSerializer(settings.web_password, salt="admin-form-v1").dumps(
        [path, token_urlsafe(16)]
    )


def form(path, fields, label):
    return (
        f'<form method="post" action="/action"><input type="hidden" name="token" value="{signed(path)}">'
        + fields
        + f"<button>{escape(label)}</button></form>"
    )


@app.get("/health")
async def health():
    async with SessionLocal() as s:
        await s.execute(text("SELECT 1"))
    return {"status": "ok", "service": "filmshop-admin"}


@app.get("/", dependencies=private)
async def panel(p: str = "home"):
    try:
        view = await screen(p)
    except (ShopError, ValueError, KeyError, IndexError, AttributeError):
        return html("صفحه پیدا نشد.", 404)
    body = f"<h1>{escape(view.text)}</h1>"
    if view.photo:
        body += f'<img alt="تصویر رسید" src="/receipt/{int(p.split(":")[-1])}">'
    if view.fields:
        fields = "".join(
            f'<label>{escape(v)}<textarea name="{k}">{escape(view.values.get(k, ""))}</textarea></label>'
            for k, v in view.fields.items()
        )
        body += form(view.submit, fields, "ثبت")
    for label, path in view.buttons:
        body += (
            form(path, "", label)
            if path.startswith("run:")
            else f'<a class="action" href="/?p={quote(path)}">{escape(label)}</a>'
        )
    return html(body)


@app.post("/action", dependencies=private)
async def action(request: Request):
    data = await request.form()
    try:
        path, nonce = URLSafeTimedSerializer(
            settings.web_password, salt="admin-form-v1"
        ).loads(data.get("token", ""), max_age=3600)
    except BadSignature:
        return html("فرم منقضی یا نامعتبر است. صفحه را دوباره باز کنید.", 403)
    try:
        msg = await save(path, dict(data), "web:admin", request.app.state.bot, nonce)
    except ShopError as exc:
        return html(f"<h1>{escape(str(exc))}</h1>", 400)
    return html(f"<h1>{escape(msg)}</h1>")


@app.get("/receipt/{rid}", dependencies=private)
async def receipt(rid: int, request: Request):
    async with SessionLocal() as s:
        p = await s.get(Payment, rid)
        if not p or not p.receipt:
            raise HTTPException(404)
    out = BytesIO()
    await request.app.state.bot.download(p.receipt, destination=out)
    return Response(
        out.getvalue(),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/ready")
async def ready():
    import asyncio

    from fastapi.responses import JSONResponse

    from monitoring import online

    try:
        ok = await asyncio.wait_for(online(), timeout=3)
    except Exception:
        ok = False
    return JSONResponse(
        {"ready": ok},
        status_code=200 if ok else 503,
        headers={"Cache-Control": "no-store"},
    )
