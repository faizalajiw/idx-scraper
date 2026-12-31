import hashlib
import hmac
import json
import os
import re
import secrets
import time
from threading import Lock
from urllib.parse import urlencode
from urllib.request import urlopen

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from idx_scraper.api.watchlist_identity import watchlist_owner

COOKIE = "__Host-ml-human"
ACTION = "market_labs_login"
VERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


class Verification(BaseModel):
    token: str = Field(min_length=1, max_length=2048)


def validate_token(token: str, secret: str, host: str) -> None:
    data = urlencode({"secret": secret, "response": token}).encode()
    try:
        with urlopen(VERIFY, data=data, timeout=6) as result:
            payload = json.load(result)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Verifikasi sementara tidak tersedia") from exc
    if not (
        isinstance(payload, dict)
        and payload.get("success") is True
        and payload.get("hostname") == host
        and payload.get("action") == ACTION
    ):
        raise HTTPException(403, "Verifikasi gagal")


TICKET = "__Secure-ml-login"


def register_gate(app: FastAPI) -> None:
    site = os.environ["IDX_TURNSTILE_SITE_KEY"]
    secret = os.environ["IDX_TURNSTILE_SECRET"]
    host = "auth.marketlabs.web.id"
    domain = "marketlabs.web.id"
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", site) or not secret:
        raise ValueError("Invalid Turnstile keys")
    signing_key = secrets.token_bytes(32)
    tickets: dict[str, float] = {}
    lock = Lock()

    @app.get("/_gate/check", include_in_schema=False)
    def check(request: Request, owner: str | None = Depends(watchlist_owner)):
        if not owner:
            raise HTTPException(401, "Cloudflare Access wajib")
        assertion = request.headers["Cf-Access-Jwt-Assertion"]
        expected = hmac.new(signing_key, assertion.encode(), hashlib.sha256).hexdigest()
        response = Response(status_code=204, headers={"Cache-Control": "private, no-store"})
        if hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), expected.encode()):
            return response
        with lock:
            expiry = tickets.pop(request.cookies.get(TICKET, ""), 0)
        if expiry <= time.monotonic():
            raise HTTPException(403, "Verifikasi diperlukan")
        response.set_cookie(COOKIE, expected, secure=True, httponly=True, samesite="lax")
        return response

    @app.post("/_gate/verify", include_in_schema=False)
    def verify(request: Request, body: Verification):
        if request.headers.get("origin") != f"https://{host}":
            raise HTTPException(403, "Origin tidak sesuai")
        validate_token(body.token, secret, host)
        ticket = secrets.token_urlsafe(32)
        now = time.monotonic()
        with lock:
            for key in [key for key, expiry in tickets.items() if expiry <= now]:
                del tickets[key]
            if len(tickets) >= 5000:
                raise HTTPException(503, "Coba lagi nanti")
            tickets[ticket] = now + 300
        response = Response(status_code=204, headers={"Cache-Control": "private, no-store"})
        response.set_cookie(
            TICKET, ticket, domain=domain, max_age=300, secure=True, httponly=True, samesite="lax"
        )
        return response

    @app.get("/_gate/page", include_in_schema=False)
    def page():
        nonce = secrets.token_urlsafe(20)
        html = PAGE.replace("NONCE", nonce).replace("SITE_KEY", site).replace("ACTION", ACTION)
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": (
                    f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}' "
                    "https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com; "
                    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
                ),
            },
        )


PAGE = """<!doctype html>
<html lang="id"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#ffffff">
<title>Masuk · Market Labs</title>
<script nonce="NONCE">
try {
  if (localStorage.getItem('ml-login-theme') === 'dark') document.documentElement.dataset.theme = 'dark';
} catch {}
</script>
<style nonce="NONCE">
* { box-sizing:border-box }
body {
  margin:0; min-height:100vh; min-height:100dvh; display:flex; flex-direction:column;
  color:#101e19; background:#f7faf8; font:16px/1.5 "Segoe UI",system-ui,sans-serif;
}
header {
  background:white; border-bottom:1px solid #e0ebe5; display:flex; align-items:center;
  justify-content:space-between; min-height:72px; padding:0 max(5vw, (100vw - 1320px)/2);
}
.brand,button,summary { display:flex; align-items:center; gap:10px }
.brand { font-size:25px; font-weight:700; letter-spacing:-1px }
.brand span span { color:#00835d }
details { position:relative; font-size:14px }
summary { cursor:pointer; color:#00664a; font-weight:600; padding:10px 16px; border-radius:24px; background:#e2f8ee }
summary::-webkit-details-marker { display:none }
details p {
  position:absolute; right:0; top:100%; width:min(320px,90vw); background:white; padding:18px;
  box-shadow:0 8px 26px #123b2c14; border:1px solid #d4e6dc; border-radius:12px; text-align:left;
}
main {
  width:min(504px,calc(100% - 32px)); margin:auto; padding:36px clamp(12px,calc(50vw - 170px),36px);
  border:1px solid #dbe8e0; border-radius:18px; background:white; box-shadow:0 3px 10px #103b2908;
}
body::before,body::after { content:""; height:28px }
body::before { order:1 }
main { order:2 }
body::after { order:3 }
h1 { text-align:center; font-weight:600; font-size:clamp(26px,5vw,32px); line-height:1.25; letter-spacing:-1px; margin:0 0 8px }
p { margin:8px 0 0; text-align:center; color:#50635b }
h2 { font-size:15px; font-weight:600; margin:32px 0 9px }
.cf-turnstile { min-height:65px; margin-bottom:22px }
button {
  justify-content:center; width:100%; min-height:48px; padding:8px 16px; border:none;
  background:#41dca5; color:#07281c; border-radius:28px; font:600 16px/1.4 "Segoe UI",system-ui,sans-serif;
  cursor:pointer;
}
button svg { box-sizing:content-box; background:white; padding:5px; border-radius:50% }
button:not(:disabled):hover { background:#35cf98 }
button:disabled { background:#e5eee9; color:#53665c; cursor:default }
:focus-visible { outline:3px solid #007853; outline-offset:4px }
#message { min-height:21px; font-size:14px; margin-top:14px }
#message[data-state="ready"] { color:#127451 }
#message[data-state="error"] { color:#b02c31 }
[hidden] { display:none }
nav { display:flex; align-items:center; gap:10px }
#theme { width:auto; min-width:44px; min-height:44px; padding:10px; font-size:14px;
  background:transparent; color:#15644e; gap:6px }
#theme:hover { background:#e2f8ee }
#theme svg { background:transparent; padding:0 }
html:not([data-theme="dark"]) .sun, html[data-theme="dark"] .moon { display:none }
html[data-theme="dark"] { color-scheme:dark }
[data-theme="dark"] body { background:#080a09; color:#eef4f1 }
[data-theme="dark"] :is(main,header,details p) { background:#101513; border-color:#2c3832 }
[data-theme="dark"] p { color:#b1c2ba }
[data-theme="dark"] :is(.brand span span,summary,#theme,#message[data-state="ready"]) { color:#49dfab }
[data-theme="dark"] .brand svg { stroke:#49dfab }
[data-theme="dark"] :is(summary,#theme:hover) { background:#19372c }
[data-theme="dark"] button:disabled { background:#263b33; color:#b2c6bd }
[data-theme="dark"] #message[data-state="error"] { color:#ff9c9c }
[data-theme="dark"] :focus-visible { outline-color:#49dfab }
@media(max-width:540px) {
  nav { gap:4px }
  #theme span { display:none }
  header { min-height:60px }
  .brand { font-size:20px; gap:7px; letter-spacing:-.6px }
  .brand svg { width:23px; height:25px }
  summary { font-size:13px; padding:10px 14px }
  main { padding-block:26px }
  h1 { font-size:clamp(21px,6vw,24px); letter-spacing:-.5px }
  p, h2 { font-size:14px }
  h2 { margin-top:24px }
  button { font-size:14px }
  #message { font-size:13px }
}
@media(max-width:360px) {
  main { padding-inline:16px }
  main > p { text-wrap:balance }
  h2 { text-align:center }
  .cf-turnstile { display:flex; justify-content:center; min-height:140px }
  summary { padding-inline:12px }
}
</style>
<header>
<div class="brand">
<svg aria-hidden="true" width="28" height="30" viewBox="0 0 32 34" fill="none"
 stroke="#00835d" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
<path d="M11 3h10m-8 0v10L4 27q-1 3 2 3h20q3 0 2-3l-9-14V3M9 20h14"/></svg>
<span>Market <span>Labs</span></span>
</div>
<nav aria-label="Pengaturan login">
<button id="theme" type="button">
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path class="moon" d="M21 13a9 9 0 0 1-10-10 9 9 0 1 0 10 10Z"/>
    <g class="sun"><circle cx="12" cy="12" r="4"/>
      <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>
    </g>
  </svg>
  <span></span>
</button>
<details>
<summary>Bantuan</summary>
<p>Tunggu verifikasi Cloudflare selesai, lalu pilih akun Google yang biasa kamu gunakan untuk membuka Watchlist. Jika verifikasi kedaluwarsa, pilih <b>Coba lagi</b>.</p>
</details>
</nav>
</header>
<main>
<h1>Selamat datang kembali</h1>
<p>Masuk untuk melanjutkan ke Market Labs.</p>
<h2>Verifikasi keamanan</h2>
<div class="cf-turnstile" data-sitekey="SITE_KEY" data-action="ACTION" data-theme="light"
 data-size="flexible" data-callback="verify" data-error-callback="failed"></div>
<button hidden id="retry">Coba lagi</button>
<button disabled id="login">
  <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24">
    <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.57c2.09-1.92 3.27-4.75 3.27-8.09z"/>
    <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.76c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z"/>
    <path fill="#FBBC05" d="M5.84 14.1a6.61 6.61 0 0 1 0-4.2V7.05H2.18a11 11 0 0 0 0 9.9l3.66-2.85z"/>
    <path fill="#EA4335" d="M12 5.36c1.62 0 3.06.56 4.2 1.64l3.15-3.15A10.56 10.56 0 0 0 12 1a11 11 0 0 0-9.82 6.05L5.84 9.9c.87-2.61 3.3-4.54 6.16-4.54z"/>
  </svg>
  Masuk dengan Google
</button>
<p role="status" id="message">Menunggu verifikasi Cloudflare…</p>
</main>
<script nonce="NONCE">
const message = document.querySelector('#message');
const retry = document.querySelector('#retry');
const login = document.querySelector('#login');
const theme = document.querySelector('#theme');
const root = document.documentElement;
const widget = document.querySelector('.cf-turnstile');
if (matchMedia('(max-width:360px)').matches) widget.dataset.size = 'compact';
function syncTheme() {
  const dark = root.dataset.theme === 'dark';
  const label = dark ? 'Terang' : 'Gelap';
  theme.querySelector('span').textContent = label;
  theme.title = 'Gunakan tema ' + label.toLowerCase();
  theme.setAttribute('aria-label', theme.title);
  document.querySelector('meta[name="theme-color"]').content = dark ? '#101513' : '#ffffff';
  widget.dataset.theme = dark ? 'dark' : 'light';
}
syncTheme();
theme.onclick = () => {
  root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  try { localStorage.setItem('ml-login-theme', root.dataset.theme); } catch {}
  syncTheme();
};
retry.onclick = () => location.reload();
login.onclick = () => location.assign('https://marketlabs.web.id/');
function failed() {
  message.dataset.state = 'error';
  message.textContent = 'Verifikasi gagal atau kedaluwarsa.';
  login.hidden = true;
  retry.hidden = false;
}
const timer = setTimeout(failed, 90000);
async function verify(token) {
  clearTimeout(timer);
  message.textContent = 'Memeriksa hasil verifikasi…';
  try {
    const result = await fetch('/_gate/verify', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({token})
    });
    if (result.status === 204) {
      message.dataset.state = 'ready';
      message.textContent = 'Verifikasi berhasil';
      retry.hidden = true;
      login.hidden = false;
      login.disabled = false;
      setTimeout(failed, 240000);
      return;
    }
  } catch {}
  failed();
}
</script>
<script nonce="NONCE" src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>
</html>"""


def create_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register_gate(app)
    return app
