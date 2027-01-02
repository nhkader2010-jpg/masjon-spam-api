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

import asyncio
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
HELPER_FILE = os.path.join(BOT_DIR, "MASJON_audio_helper.json")
BOT_ADMINS_FILE = os.path.join(BOT_DIR, "MASJON_admins.json")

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
try:
    # إعادة تشغيل دورية للبوت كل 30 دقيقة (BOT_RESTART_SECONDS=0 لتعطيلها)
    BOT_RESTART_SECONDS = float(os.environ.get("BOT_RESTART_SECONDS", "1800"))
    if BOT_RESTART_SECONDS <= 0:
        BOT_RESTART_SECONDS = 0.0
    elif BOT_RESTART_SECONDS < 60.0:
        BOT_RESTART_SECONDS = 60.0
except Exception:
    BOT_RESTART_SECONDS = 1800.0
PUBLIC_URL = (os.environ.get("RENDER_EXTERNAL_URL") or "https://masjon-spam-api.onrender.com").rstrip("/")

BOT_STATE = {
    "proc": None,
    "started_at": None,
    "restarts": 0,
    "scheduled_restarts": 0,
    "last_restart_at": None,
    "last_restart_reason": None,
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


def _stop_bot_proc(proc, wait_s=8.0):
    """إيقاف عملية البوت بهدوء (terminate) ثم قتلها (kill) إلا ما خرجتش."""
    if proc is None:
        return None
    try:
        proc.terminate()
    except Exception:
        pass
    deadline = time.time() + wait_s
    while time.time() < deadline:
        rc = proc.poll()
        if rc is not None:
            return rc
        time.sleep(0.25)
    try:
        proc.kill()
    except Exception:
        pass
    try:
        return proc.wait(timeout=3)
    except Exception:
        return proc.poll()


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
                BOT_STATE["last_restart_at"] = time.time()
                BOT_STATE["last_restart_reason"] = "exit"
                _log(f"bot exited code={rc}; restarting in 5s")
                BOT_STATE["proc"] = None
                time.sleep(5)
                continue
            now = time.time()
            age = now - (BOT_STATE.get("started_at") or now)
            if BOT_RESTART_SECONDS > 0 and age >= BOT_RESTART_SECONDS:
                _log(f"bot scheduled restart after {int(age)}s "
                     f"(interval={int(BOT_RESTART_SECONDS)}s) pid={proc.pid}")
                rc = _stop_bot_proc(proc)
                BOT_STATE["last_exit"] = rc
                BOT_STATE["last_restart_at"] = time.time()
                BOT_STATE["last_restart_reason"] = "scheduled"
                BOT_STATE["restarts"] = int(BOT_STATE.get("restarts") or 0) + 1
                BOT_STATE["scheduled_restarts"] = int(BOT_STATE.get("scheduled_restarts") or 0) + 1
                BOT_STATE["proc"] = None
                time.sleep(2)
                continue
            if age > 300 and _chat_log_idle_seconds(now) > BOT_STALL_SECONDS:
                _log(f"bot silent for {int(_chat_log_idle_seconds(now))}s -> killing pid={proc.pid}")
                BOT_STATE["last_restart_at"] = time.time()
                BOT_STATE["last_restart_reason"] = "stall"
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


def _helper_info():
    try:
        d = json.load(open(HELPER_FILE, encoding="utf-8"))
        age = time.time() - float(d.get("updated_at") or 0)
        return {"url": d.get("url"), "age_s": round(age, 1), "fresh": age < 600}
    except Exception:
        return {"url": None, "age_s": None, "fresh": False}


def _bot_admins_info():
    try:
        d = json.load(open(BOT_ADMINS_FILE, encoding="utf-8"))
        items = d.get("admins") if isinstance(d, dict) else d
        if isinstance(items, list):
            return [str(x).strip() for x in items if str(x).strip().isdigit()]
    except Exception:
        pass
    return []


async def _h_audio_helper(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "bad json"}, status=400)
    url = str(data.get("url") or "").strip().rstrip("/")
    key = str(data.get("key") or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")) or len(key) < 8:
        return web.json_response({"ok": False, "error": "bad payload"}, status=400)
    # ما نبدلوش الـhelper المخزن إلا إذا الـtunnel الجديد reachable فعلاً من Render
    try:
        import aiohttp
        t0 = time.time()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5), trust_env=False) as ses:
            async with ses.get(url + "/health", headers={"Cache-Control": "no-cache"}) as r:
                if r.status != 200:
                    _log(f"audio helper rejected: health HTTP {r.status}")
                    return web.json_response({"ok": False, "error": f"helper health HTTP {r.status}"}, status=502)
                hd = await r.json(content_type=None)
                if not (isinstance(hd, dict) and hd.get("ok")):
                    _log("audio helper rejected: bad health body")
                    return web.json_response({"ok": False, "error": "bad helper health"}, status=502)
        _log(f"audio helper health ok in {time.time() - t0:.2f}s")
    except Exception as e:
        _log(f"audio helper rejected: unreachable ({type(e).__name__}: {str(e)[:90]})")
        return web.json_response({"ok": False, "error": "helper unreachable"}, status=502)
    payload = {"url": url, "key": key, "updated_at": time.time()}
    tmp = HELPER_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, HELPER_FILE)
    except Exception as e:
        return web.json_response({"ok": False, "error": f"write failed: {e}"}, status=500)
    _log(f"audio helper registered: {url}")
    return web.json_response({"ok": True, "url": url})


async def _h_audiofetch(request):
    import aiohttp
    url = (request.query.get("url") or "").strip()
    title = (request.query.get("title") or "").strip()
    server = (request.query.get("server") or "helper").strip()
    if server == "helper":
        try:
            d = json.load(open(HELPER_FILE, encoding="utf-8"))
            base, key = str(d.get("url") or ""), str(d.get("key") or "")
        except Exception as e:
            return web.json_response({"ok": False, "error": f"no helper file: {e}"}, status=400)
    else:
        base = os.environ.get("MASJON_YT_API_URL", "").strip().rstrip("/")
        key = os.environ.get("MASJON_YT_API_KEY", "").strip()
    t0 = time.time()
    try:
        timeout = aiohttp.ClientTimeout(total=150)
        async with aiohttp.ClientSession(timeout=timeout) as ses:
            async with ses.get(base + "/audio", params={"url": url, "title": title},
                               headers={"X-Key": key}) as r:
                if r.status != 200:
                    body = (await r.text())[:200]
                    return web.json_response({"ok": False, "status": r.status,
                                              "dt": round(time.time() - t0, 1), "body": body})
                n = 0
                async for ch in r.content.iter_chunked(65536):
                    n += len(ch)
                return web.json_response({"ok": True, "status": 200, "dt": round(time.time() - t0, 1),
                                          "bytes": n, "ext": r.headers.get("X-Ext")})
    except Exception as e:
        return web.json_response({"ok": False, "err": f"{type(e).__name__}: {str(e)[:120]}",
                                  "dt": round(time.time() - t0, 1)})


async def _h_bot_status(request):
    proc = BOT_STATE.get("proc")
    alive = bool(proc is not None and proc.poll() is None)
    now = time.time()
    started = BOT_STATE.get("started_at")
    next_restart_s = None
    if alive and started and BOT_RESTART_SECONDS > 0:
        next_restart_s = max(0, round(started + BOT_RESTART_SECONDS - now, 1))
    try:
        chat_lines = int(request.query.get("chat_lines", "80"))
    except Exception:
        chat_lines = 80
    chat_lines = max(1, min(1000, chat_lines))
    chat_max_chars = min(120000, max(12000, chat_lines * 300))
    return web.json_response({
        "ok": True,
        "bot_enabled": BOT_ENABLED,
        "bot_alive": alive,
        "bot_pid": proc.pid if proc is not None else None,
        "uptime_s": round(now - started, 1) if alive and started else None,
        "restart_interval_s": BOT_RESTART_SECONDS if BOT_RESTART_SECONDS > 0 else None,
        "next_restart_s": next_restart_s,
        "scheduled_restarts": BOT_STATE.get("scheduled_restarts"),
        "last_restart_at": BOT_STATE.get("last_restart_at"),
        "last_restart_reason": BOT_STATE.get("last_restart_reason"),
        "restarts": BOT_STATE.get("restarts"),
        "last_exit": BOT_STATE.get("last_exit"),
        "chat_log_idle_s": round(_chat_log_idle_seconds(now), 1) if alive else None,
        "keepalive_enabled": KEEPALIVE_ENABLED,
        "keepalive_url": PUBLIC_URL + "/health",
        "keepalive_interval_s": KEEPALIVE_INTERVAL,
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "audio_helper": _helper_info(),
        "bot_admins": _bot_admins_info(),
        "chat_log_tail": _tail(CHAT_LOG, chat_lines, chat_max_chars, skip=("RX pkt type=",)),
        "lag_log_tail": _tail(LAG_LOG, 25, 4500),
        "music_log_tail": _tail(MUSIC_LOG, 140, 14000, skip=("voice event:",)),
    })


def _diag_host(u):
    try:
        from urllib.parse import urlparse
        return urlparse(u).hostname or "?"
    except Exception:
        return "?"


async def _diag_run(args, timeout=20):
    t0 = time.time()
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL)
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
        return {"rc": proc.returncode, "dt": round(time.time() - t0, 1),
                "out": (out or b"").decode("utf-8", "replace"),
                "err": (err or b"").decode("utf-8", "replace")}
    except asyncio.TimeoutError:
        try:
            if proc is not None and proc.returncode is None:
                proc.kill()
        except Exception:
            pass
        return {"rc": None, "timeout": True, "dt": round(time.time() - t0, 1), "out": "", "err": ""}
    except Exception as e:
        return {"rc": None, "dt": round(time.time() - t0, 1), "out": "", "err": f"{type(e).__name__}: {e}"}


async def _diag_get_head(url, headers=None, nbytes=65536, timeout=8):
    import aiohttp
    t0 = time.time()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as ses:
            async with ses.get(url, headers=headers or {}, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                got = 0
                async for ch in r.content.iter_chunked(16384):
                    got += len(ch)
                    if got >= nbytes:
                        break
                return {"status": r.status, "ct": r.headers.get("Content-Type"),
                        "bytes": got, "dt": round(time.time() - t0, 1)}
    except Exception as e:
        return {"err": f"{type(e).__name__}: {str(e)[:100]}"}


_INV_HOSTS = [
    "https://yt.chocolatemoo53.com", "https://invidious.nerdvpn.de", "https://invidious.tiekoetter.com",
    "https://inv.nadeko.net", "https://yewtu.be", "https://invidious.privacyredirect.com",
    "https://invidious.jing.rocks", "https://iv.ggtyler.dev", "https://invidious.f5.si",
    "https://invidious.materialio.us", "https://invidious.privacydev.net", "https://invidious.darkness.services",
    "https://invidious.reallyaweso.me", "https://invidious.einfachzocken.eu", "https://iv.melmac.space",
]
_PIPED_HOSTS = [
    "https://pipedapi.kavin.rocks", "https://pipedapi.adminforge.de", "https://api.piped.yt",
    "https://pipedapi.r4fo.com", "https://pipedapi.reallyaweso.me", "https://pipedapi.leptons.xyz",
    "https://pipedapi.nosebs.ru", "https://piped-api.lunar.icu", "https://pipedapi.drgns.space",
    "https://pipedapi.ducks.party", "https://pipedapi.darkness.services", "https://pipedapi.ggtyler.dev",
    "https://pipedapi.astartes.nl",
]


async def _h_ytdiag(request):
    import aiohttp
    q = (request.query.get("q") or "Amr Diab Tamally Maak").strip()
    tests = set((request.query.get("tests") or "search,yt,sc").split(","))
    ytdlp = [sys.executable, "-m", "yt_dlp"]
    res = {"q": q, "py": sys.version.split()[0], "ytdlp_ver": None}
    v = await _diag_run(ytdlp + ["--version"], 15)
    res["ytdlp_ver"] = (v.get("out") or "").strip()[:30]
    vid = (request.query.get("vid") or "").strip()
    if "search" in tests:
        r = await _diag_run(ytdlp + [f"ytsearch3:{q}", "--flat-playlist", "--dump-json",
                                     "--no-warnings", "--socket-timeout", "10"], 30)
        items = []
        for line in (r.get("out") or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            items.append({"id": d.get("id"), "title": (d.get("title") or "")[:70],
                          "dur": d.get("duration"), "ie": d.get("ie_key")})
        res["search"] = {"rc": r.get("rc"), "dt": r.get("dt"), "timeout": r.get("timeout"),
                         "items": items[:3], "err": (r.get("err") or "")[-220:]}
        if items and items[0].get("id") and not vid:
            vid = str(items[0]["id"])
    if not vid:
        vid = "5HRvBdWaAY4"
    res["vid"] = vid
    yt_url = f"https://www.youtube.com/watch?v={vid}"
    if "yt" in tests:
        clients = ["", "android_music", "android_vr", "android", "ios", "tv", "tv_embedded",
                   "web_safari", "web_embedded", "mweb", "web_creator"]
        sem = asyncio.Semaphore(3)

        async def one_client(cl):
            async with sem:
                args = ytdlp + ["-g", "-f", "bestaudio/best", "--no-playlist", "--no-warnings",
                                "--socket-timeout", "8"]
                if cl:
                    args += ["--extractor-args", f"youtube:player_client={cl}"]
                args += [yt_url]
                r = await _diag_run(args, 22)
                lines = [l.strip() for l in (r.get("out") or "").splitlines() if l.strip().startswith("http")]
                ent = {"client": cl or "default", "rc": r.get("rc"), "timeout": r.get("timeout"), "dt": r.get("dt")}
                if lines:
                    ent["host"] = _diag_host(lines[0])
                    ent["head"] = await _diag_get_head(lines[0], {"User-Agent": "Mozilla/5.0"}, 65536, 8)
                else:
                    ent["err"] = " | ".join([x for x in (r.get("err") or "").splitlines() if x.strip()][-2:])[-220:]
                return ent

        res["yt"] = list(await asyncio.gather(*[one_client(c) for c in clients]))
    if "sc" in tests:
        r = await _diag_run(ytdlp + [f"scsearch5:{q}", "--flat-playlist", "--dump-json",
                                     "--no-warnings", "--socket-timeout", "10"], 30)
        sc_items = []
        for line in (r.get("out") or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            sc_items.append({"id": d.get("id"), "title": (d.get("title") or "")[:70],
                             "dur": d.get("duration"),
                             "url": d.get("webpage_url") or d.get("url")})
        sc_out = {"search": {"rc": r.get("rc"), "dt": r.get("dt"), "timeout": r.get("timeout"),
                             "items": [{"t": x["title"], "dur": x["dur"], "id": x["id"]} for x in sc_items[:5]],
                             "err": " | ".join([x for x in (r.get("err") or "").splitlines() if x.strip()][-2:])[-220:]},
                  "streams": []}
        for it in sc_items[:3]:
            target = it.get("url") or ""
            if not target:
                continue
            r2 = await _diag_run(ytdlp + ["-g", "-f", "bestaudio/best", "--no-playlist", "--no-warnings",
                                          "--socket-timeout", "10", target], 25)
            lines = [l.strip() for l in (r2.get("out") or "").splitlines() if l.strip().startswith("http")]
            ent = {"title": it["title"][:40], "dur": it.get("dur"), "rc": r2.get("rc"),
                   "timeout": r2.get("timeout"), "dt": r2.get("dt")}
            if lines:
                ent["host"] = _diag_host(lines[0])
                ent["head"] = await _diag_get_head(lines[0], {"User-Agent": "Mozilla/5.0"}, 65536, 8)
            else:
                ent["err"] = " | ".join([x for x in (r2.get("err") or "").splitlines() if x.strip()][-2:])[-200:]
            sc_out["streams"].append(ent)
        res["sc"] = sc_out
    if "inv" in tests:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as ses:
            async def one_inv(base):
                t0 = time.time()
                try:
                    async with ses.get(base.rstrip("/") + f"/api/v1/videos/{vid}",
                                       timeout=aiohttp.ClientTimeout(total=9)) as r:
                        if r.status != 200:
                            return {"base": base, "status": r.status, "dt": round(time.time() - t0, 1)}
                        d = await r.json(content_type=None)
                        afs = [f for f in (d.get("adaptiveFormats") or [])
                               if str(f.get("type", "")).startswith("audio")]
                        ent = {"base": base, "status": 200, "dt": round(time.time() - t0, 1),
                               "audio": len(afs), "title": (d.get("title") or "")[:50]}
                        if afs and afs[-1].get("url"):
                            ent["head"] = await _diag_get_head(afs[-1]["url"], None, 32768, 8)
                        return ent
                except Exception as e:
                    return {"base": base, "err": f"{type(e).__name__}: {str(e)[:80]}",
                            "dt": round(time.time() - t0, 1)}
            res["invidious"] = list(await asyncio.gather(*[one_inv(b) for b in _INV_HOSTS]))
    if "piped" in tests:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as ses:
            async def one_piped(base):
                t0 = time.time()
                try:
                    async with ses.get(base.rstrip("/") + f"/streams/{vid}",
                                       timeout=aiohttp.ClientTimeout(total=9)) as r:
                        if r.status != 200:
                            return {"base": base, "status": r.status, "dt": round(time.time() - t0, 1)}
                        d = await r.json(content_type=None)
                        aus = d.get("audioStreams") or []
                        ent = {"base": base, "status": 200, "dt": round(time.time() - t0, 1),
                               "audio": len(aus), "title": (d.get("title") or "")[:50]}
                        pick = None
                        for a in aus:
                            if a.get("url") and (pick is None or int(a.get("bitrate") or 0) > int(pick.get("bitrate") or 0)):
                                pick = a
                        if pick:
                            ent["host"] = _diag_host(pick["url"])
                            ent["head"] = await _diag_get_head(pick["url"], None, 32768, 8)
                        return ent
                except Exception as e:
                    return {"base": base, "err": f"{type(e).__name__}: {str(e)[:80]}",
                            "dt": round(time.time() - t0, 1)}
            res["piped"] = list(await asyncio.gather(*[one_piped(b) for b in _PIPED_HOSTS]))
    return web.json_response(res)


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
        f"keepalive={KEEPALIVE_ENABLED} url={PUBLIC_URL} every={int(KEEPALIVE_INTERVAL)}s "
        f"bot_restart_every={int(BOT_RESTART_SECONDS)}s"
    )
    app = spam_api.make_app(cfg)
    app.router.add_get("/api/bot/status", _h_bot_status)
    app.router.add_get("/api/bot/ytdiag", _h_ytdiag)
    app.router.add_get("/api/bot/audiofetch", _h_audiofetch)
    app.router.add_post("/api/audio/helper", _h_audio_helper)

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
