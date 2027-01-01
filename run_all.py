# -*- coding: utf-8 -*-
"""MASJON Render all-in-one runner.

- Serves the spam API (aiohttp) on $PORT (same routes as spam_api.py).
- Runs the MASJON TCP bot (bot/MASJON_bot.py) as a supervised subprocess
  with automatic restart on exit or long silence.
- Decodes secret bot config files from BOT_DATA_B64 env var into bot/.
- Self-pings the public /health URL every few minutes so the Render free
  web service never idles/spins down.
- Adds an owner-only status route: GET /api/bot/status (X-API-Key).
"""

import base64
import gzip
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
BOT_DIR = os.path.join(HERE, "bot")
BOT_SCRIPT = os.path.join(BOT_DIR, "MASJON_bot.py")
CHAT_LOG = os.path.join(BOT_DIR, "MASJON_chat_log.txt")
LAG_LOG = os.path.join(BOT_DIR, "MASJON_lag_log.txt")
MUSIC_LOG = os.path.join(BOT_DIR, "MASJON_music_log.txt")

BOT_ENABLED = str(os.environ.get("BOT_ENABLED", "1")).strip().lower() not in ("0", "false", "no", "off")
KEEPALIVE_ENABLED = str(os.environ.get("KEEPALIVE_ENABLED", "1")).strip().lower() not in ("0", "false", "no", "off")
try:
    KEEPALIVE_INTERVAL = max(60.0, float(os.environ.get("KEEPALIVE_INTERVAL", "240")))
except Exception:
    KEEPALIVE_INTERVAL = 240.0
try:
    BOT_STALL_SECONDS = max(300.0, float(os.environ.get("BOT_STALL_SECONDS", "1200")))
except Exception:
    BOT_STALL_SECONDS = 1200.0
PUBLIC_URL = (os.environ.get("RENDER_EXTERNAL_URL") or "https://masjon-spam-api.onrender.com").rstrip("/")

BOT_STATE = {
    "proc": None,
    "started_at": None,
    "restarts": 0,
    "last_exit": None,
    "last_spawn_error": None,
}

# Make sibling modules importable even under embedded/isolated Python builds.
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Importing spam_api strips proxy env vars from os.environ.
import spam_api  # noqa: E402
from aiohttp import web  # noqa: E402


def _log(msg):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [RUNNER] {msg}", flush=True)


def materialize_bot_data():
    raw = (os.environ.get("BOT_DATA_B64") or "").strip()
    if not raw:
        _log("BOT_DATA_B64 not set; using config files already present in bot/")
        return
    try:
        payload = json.loads(gzip.decompress(base64.b64decode(raw)).decode("utf-8"))
        names = []
        for name, b64 in payload.items():
            safe = os.path.basename(name)
            if safe != name or not safe:
                continue
            content = base64.b64decode(b64)
            dst = os.path.join(BOT_DIR, safe)
            try:
                if os.path.exists(dst) and open(dst, "rb").read() == content:
                    continue
            except Exception:
                pass
            with open(dst, "wb") as f:
                f.write(content)
            names.append(safe)
        _log(f"bot config files materialized/updated: {sorted(names)}")
    except Exception as exc:
        _log(f"ERROR decoding BOT_DATA_B64: {exc!r}")


def _bot_env():
    env = dict(os.environ)
    for k in list(env.keys()):
        if k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY", "SOCKS_PROXY", "SOCKS5_PROXY"):
            env.pop(k, None)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if not env.get("TERM"):
        env["TERM"] = "xterm"
    return env


def _spawn_bot():
    proc = subprocess.Popen(
        [sys.executable, "-u", BOT_SCRIPT],
        cwd=BOT_DIR,
        env=_bot_env(),
        stdin=subprocess.DEVNULL,
    )
    BOT_STATE["proc"] = proc
    BOT_STATE["started_at"] = time.time()
    BOT_STATE["last_spawn_error"] = None
    _log(f"bot started pid={proc.pid}")
    return proc


def _chat_log_idle_seconds(now):
    started = BOT_STATE.get("started_at") or now
    try:
        last = os.path.getmtime(CHAT_LOG)
    except OSError:
        last = started
    return now - max(last, started)


def _supervise_bot():
    while True:
        try:
            if not BOT_ENABLED:
                time.sleep(5)
                continue
            proc = BOT_STATE.get("proc")
            if proc is None:
                _spawn_bot()
                time.sleep(1)
                continue
            rc = proc.poll()
            if rc is not None:
                BOT_STATE["last_exit"] = rc
                BOT_STATE["restarts"] = int(BOT_STATE.get("restarts") or 0) + 1
                _log(f"bot exited code={rc}; restarting in 5s")
                BOT_STATE["proc"] = None
                time.sleep(5)
                continue
            now = time.time()
            age = now - (BOT_STATE.get("started_at") or now)
            if age > 300 and _chat_log_idle_seconds(now) > BOT_STALL_SECONDS:
                _log(f"bot silent for {int(_chat_log_idle_seconds(now))}s -> killing pid={proc.pid}")
                try:
                    proc.kill()
                except Exception:
                    pass
        except Exception as exc:
            BOT_STATE["last_spawn_error"] = repr(exc)
            _log(f"bot supervisor error: {exc!r}")
        time.sleep(2)


def _keepalive_loop():
    if not KEEPALIVE_ENABLED:
        _log("keepalive disabled")
        return
    url = PUBLIC_URL + "/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    time.sleep(12)
    while True:
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MASJON-KeepAlive/1.0"})
            with opener.open(req, timeout=30) as resp:
                body = resp.read(100).decode("utf-8", "replace").strip().replace("\n", " ")
                _log(f"keepalive {resp.status} in {time.time() - t0:.2f}s -> {body[:60]}")
        except Exception as exc:
            _log(f"keepalive error: {type(exc).__name__}: {str(exc)[:140]}")
        time.sleep(KEEPALIVE_INTERVAL)


def _tail(path, max_lines=60, max_chars=12000, skip=()):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f if not any(s in ln for s in skip)]
        return "".join(lines[-max_lines:])[-max_chars:]
    except Exception:
        return ""


async def _h_bot_status(request):
    proc = BOT_STATE.get("proc")
    alive = bool(proc is not None and proc.poll() is None)
    now = time.time()
    started = BOT_STATE.get("started_at")
    return web.json_response({
        "ok": True,
        "bot_enabled": BOT_ENABLED,
        "bot_alive": alive,
        "bot_pid": proc.pid if proc is not None else None,
        "uptime_s": round(now - started, 1) if alive and started else None,
        "restarts": BOT_STATE.get("restarts"),
        "last_exit": BOT_STATE.get("last_exit"),
        "chat_log_idle_s": round(_chat_log_idle_seconds(now), 1) if alive else None,
        "keepalive_enabled": KEEPALIVE_ENABLED,
        "keepalive_url": PUBLIC_URL + "/health",
        "keepalive_interval_s": KEEPALIVE_INTERVAL,
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "chat_log_tail": _tail(CHAT_LOG, 80, 12000, skip=("RX pkt type=",)),
        "lag_log_tail": _tail(LAG_LOG, 25, 4500),
        "music_log_tail": _tail(MUSIC_LOG, 140, 14000, skip=("voice event:",)),
    })


def main():
    materialize_bot_data()
    cfg = spam_api.load_config()
    try:
        data_dir = spam_api._resolve(cfg.get("data_dir") or "data")
        os.makedirs(data_dir, exist_ok=True)
        spam_api._LOG_FILE = os.path.join(data_dir, "spam_api.log")
    except Exception:
        pass
    spam_api._log(
        f"MASJON runner starting: port={cfg['port']} bot_enabled={BOT_ENABLED} "
        f"keepalive={KEEPALIVE_ENABLED} url={PUBLIC_URL} every={int(KEEPALIVE_INTERVAL)}s"
    )
    app = spam_api.make_app(cfg)
    app.router.add_get("/api/bot/status", _h_bot_status)

    threading.Thread(target=_keepalive_loop, name="masjon-keepalive", daemon=True).start()
    if BOT_ENABLED:
        threading.Thread(target=_supervise_bot, name="masjon-bot-supervisor", daemon=True).start()
    try:
        web.run_app(
            app,
            host=str(cfg.get("host") or "0.0.0.0"),
            port=int(cfg.get("port") or 8080),
            print=None,
            access_log=None,
        )
    finally:
        proc = BOT_STATE.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        spam_api._log("MASJON runner stopped")


if __name__ == "__main__":
    main()
