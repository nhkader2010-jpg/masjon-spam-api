"""/ai - Gemini powered guild assistant."""
import json
import os
import time

import aiohttp

_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MASJON_ai.json")
FALLBACK_MODEL = "gemini-3.5-flash-lite"
COOLDOWN = 5           # seconds between questions, protects the free quota
_last = 0.0

GREETING = "مرحباً! أنا MASJON، المساعد الذكي تاع النقابة. كيفاش نقدر نعاونك اليوم؟"

SYSTEM = (
    "You are MASJON, the personal AI assistant of a Free Fire guild. "
    "Always reply in Arabic (العربية), regardless of the language of the question. "
    "Be friendly, polite and suitable for all ages. "
    "When greeted, say you are MASJON, the guild's personal AI assistant, and ask how you can help. "
    "Answer in at most 40 words of plain text: no markdown, no lists, no links, no emoji."
)

# أحرف غير مرئية قد تُلصق مع المفتاح عند النسخ
_INVISIBLE = ("\u2060", "\u200b", "\u200c", "\u200d", "\ufeff", "\u00ad", "\u202a", "\u202b", "\u202c")


def _clean(s: str) -> str:
    s = (s or "").strip()
    for ch in _INVISIBLE:
        s = s.replace(ch, "")
    return s.strip()


async def ask(question: str) -> str:
    """Return the answer text, or a short message explaining what is wrong."""
    global _last
    if not question:
        return GREETING
    try:
        with open(_CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
        key = _clean(cfg.get("api_key", ""))
        model_cfg = _clean(cfg.get("model", ""))
    except Exception:
        return "ملف MASJON_ai.json فيه مشكل."
    if not key or key.startswith("PASTE"):
        return "مفتاح Gemini API ما راهوش محطوط في ملف MASJON_ai.json."
    if time.monotonic() - _last < COOLDOWN:
        return "اسأل مرة أخرى بعد شوية."
    _last = time.monotonic()

    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": question[:500]}]}],
        "generationConfig": {"maxOutputTokens": 800},
    }
    models = [m for m in (model_cfg or FALLBACK_MODEL, FALLBACK_MODEL) if m]
    status = None
    for model in dict.fromkeys(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as ses:
                async with ses.post(url, json=body) as r:
                    status = r.status
                    data = await r.json(content_type=None)
            if status == 200:
                parts = data["candidates"][0]["content"]["parts"]
                text = " ".join(p.get("text", "") for p in parts if not p.get("thought"))
                text = " ".join(text.replace("*", "").replace("#", "").split())
                if text:
                    return text
            else:
                print(f"[AI] {model}: HTTP {status} {str(data)[:200]}")
        except Exception as e:
            print(f"[AI] {model}: {e!r}")
    if status == 429:
        return "خلاص الحد المجاني تاع اليوم، عاود جرّب لاحقاً."
    return "ما قدرتش نجاوب دوك، عاود جرّب لاحقاً."