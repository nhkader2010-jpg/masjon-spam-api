# -*- coding: utf-8 -*-
"""MASJON TCP BOT — الهوية البصرية الموحّدة لكل الرسائل والقوائم.

باليت الألوان:
  ذهبي   #FFD166  للعناوين والإطارات
  سماوي  #22D3EE  للفواصل والأوامر
  أبيض   #F8FAFC  للنصوص
  رمادي  #94A3B8  للتفاصيل الثانوية
  أخضر   #34D399  للنجاح
  أحمر   #F87171  للأخطاء
  بنفسجي #A78BFA  للخصوصيات / الإدارة
  وردي   #F472B6  للحب والتسلية
  برتقالي#FBBF24  للتحذير / الألعاب
"""

GOLD = "[FFD166]"
CYAN = "[22D3EE]"
SKY = "[38BDF8]"
VIOLET = "[A78BFA]"
PINK = "[F472B6]"
GREEN = "[34D399]"
RED = "[F87171]"
AMBER = "[FBBF24]"
WHITE = "[F8FAFC]"
MUTED = "[94A3B8]"
ROSE = "[FB7185]"

# ── سطور جاهزة (كل سطر يبدا بـ [B][C] باش يبان بنفس الشكل في الشات) ──

def row(color: str, text: str) -> str:
    """سطر عادي بلون موحّد."""
    return f"[B][C]{color}{text}"


def title(text: str, icon: str = "✦", accent: str = GOLD, tint: str = CYAN) -> str:
    """عنوان رئيسي على شكل: ✦ ━━━ العنوان ━━━ ✦"""
    return f"[B][C]{accent}{icon} ━━━ {tint}{text} {accent}━━━ {icon}"


def section(text: str, icon: str = "❖", color: str = CYAN) -> str:
    """عنوان قسم فرعي: ── ❖ القسم ❖ ──"""
    return f"[B][C]{color}── {icon} {text} {icon} ──"


def footer(color: str = CYAN, n: int = 16) -> str:
    """فاصل سفلي."""
    return f"[B][C]{color}{'━' * n}"


def item(cmd: str, desc: str, bullet: str = "▸", cmd_color: str = GOLD,
         desc_color: str = WHITE, sep_color: str = MUTED) -> str:
    """سطر أمر: ▸ /command │ الشرح"""
    return f"[B][C]{bullet} {cmd_color}{cmd} {sep_color}│ {desc_color}{desc}"


def bullet(text: str, color: str = WHITE, mark: str = "◆", mark_color: str = CYAN) -> str:
    return f"[B][C]{mark_color}{mark} {color}{text}"


def note(text: str, color: str = MUTED, icon: str = "💡") -> str:
    return f"[B][C]{color}{icon} {text}"


def ok(text: str) -> str:
    return f"[B][C]{GREEN}✅ {text}"


def err(text: str) -> str:
    return f"[B][C]{RED}❌ {text}"


def warn(text: str) -> str:
    return f"[B][C]{AMBER}⚠️ {text}"


def info(text: str) -> str:
    return f"[B][C]{SKY}ℹ️ {text}"


def label_value(label: str, value: str, value_color: str = GREEN,
                label_color: str = WHITE) -> str:
    return f"[B][C]{label_color}{label}: {value_color}{value}"


def card(head: str, body: list, tail: str = "") -> str:
    """تجميع رسالة بطاقة كاملة."""
    lines = [head] + list(body)
    if tail:
        lines.append(tail)
    return "\n".join(lines)


def msg(*lines) -> str:
    """تجميع سطور؛ يضيف [B][C] للسطور العادية فقط ويترك الجاهزة كما هي."""
    out = []
    for ln in lines:
        ln = str(ln)
        if not ln or ln.startswith("[B]"):
            out.append(ln)
        else:
            out.append(f"[B][C]{ln}")
    return "\n".join(out)
