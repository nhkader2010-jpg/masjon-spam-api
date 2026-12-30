"""
AYAN WORKER (second server)
===========================
Runs the same "rolling line" of game accounts as the main bot, but has NO
Telegram part. The main Telegram bot calls this server over HTTP:

    GET  /status   -> how many accounts are online / ready
    POST /invite   -> {"uid": "1234567890"}  : one ready account invites that UID

Every call must carry the header  X-Secret: <worker_secret>.
Start with:  python main.py
"""

import asyncio
import hmac
import re
import sys

from aiohttp import web

import AYAN_squad_bot as B

UID_RE = re.compile(r"^\d{5,12}$")


# ── plain logic (no web code, easy to test) ───────────────────────────────

def status_data(pool):
    online, busy, total = pool.counts()
    return {"online": online, "total": total, "ready": pool.ready_count(),
            "preparing": pool.preparing_count(), "busy": busy}


async def invite_data(pool, payload):
    """returns (json_dict, http_status)"""
    uid = str((payload or {}).get("uid", "")).strip()
    if not UID_RE.match(uid):
        return {"ok": False, "error": "invalid uid"}, 400
    ok, acc, err = await pool.invite(uid, tries=1, wait=0)       # never waits: nothing ready -> answer "busy"
    return {
        "ok": ok,
        "account": acc.name if acc else "",
        "bot_uid": acc.bot_uid if acc else "",
        "error": err,
        "ready": pool.ready_count(),
        "online": pool.counts()[0],
    }, 200


# ── web part ──────────────────────────────────────────────────────────────

def make_app(pool, secret):
    @web.middleware
    async def auth(request, handler):
        if request.path == "/":
            return await handler(request)
        given = request.headers.get("X-Secret", "")
        if not hmac.compare_digest(given.encode(), secret.encode()):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        return await handler(request)

    async def root(_request):
        return web.Response(text="AYAN worker OK")

    async def status(_request):
        return web.json_response(status_data(pool))

    async def invite(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "bad json"}, status=400)
        data, code = await invite_data(pool, payload)
        return web.json_response(data, status=code)

    app = web.Application(middlewares=[auth])
    app.router.add_get("/", root)
    app.router.add_get("/status", status)
    app.router.add_post("/invite", invite)
    return app


async def amain():
    try:
        creds, login_mode, _token, settings = B.load_config(need_token=False)
    except RuntimeError as e:
        B.log("ERROR", str(e))
        await asyncio.sleep(10)
        raise SystemExit(1)

    secret = settings["worker_secret"]
    if B._is_placeholder(secret) or len(secret) < 8:
        B.log("ERROR", 'Set "worker_secret" (at least 8 characters) in YOUR_UID_AND_PASSWORD.json. '
                       'The main bot must use the same secret.')
        await asyncio.sleep(10)
        raise SystemExit(1)

    B.LOGIN_PARALLEL = settings["login_parallel"]
    accounts = [B.Account(u, p, r, login_mode) for (u, p, r) in creds]
    B.log("WORKER", f"{len(accounts)} account(s) loaded")
    pool = B.Pool(accounts, settings["window"], settings["step"])

    asyncio.create_task(pool.pump())
    asyncio.create_task(B.start_accounts(accounts))
    asyncio.create_task(B.status_loop(pool))

    runner = web.AppRunner(make_app(pool, secret))
    await runner.setup()
    port = settings["worker_port"]
    await web.TCPSite(runner, "0.0.0.0", port).start()
    B.log("WORKER", f"listening on port {port}  (main bot -> http://<this server>:{port})")
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(0)
