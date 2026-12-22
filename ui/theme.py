"""
shadcn/ui dark-mode theme for The God Factory University.
Uses shadcn zinc-950 design tokens + God Factory brand accents.

Design tokens (shadcn dark):
  - Background (zinc-950):  #09090b
  - Card (zinc-900):        #18181b
  - Border (zinc-800):      #27272a
  - Foreground (zinc-50):   #fafafa
  - Muted (zinc-500):       #a1a1aa
  - God Factory cyan:       #00d4ff   ← brand primary
  - Accent gold:            #ffd700   ← brand secondary
  - Destructive:            #ef4444
  - Success:                #22c55e

Powered by streamlit-shadcn-ui (graceful fallback if not installed).
"""

from __future__ import annotations

import base64
import io
import math
import random
import time
import re

import numpy as np
import streamlit as st

try:
    import streamlit_shadcn_ui as _ui
    _SHADCN = True
except ImportError:
    _SHADCN = False
    _ui = None  # type: ignore[assignment]


# ─── LLM output sanitizer ────────────────────────────────────────────────────

def sanitize_llm_output(text: str) -> str:
    """Sanitize LLM-generated text before rendering via st.markdown.

    Strips potentially dangerous HTML tags while preserving safe Markdown.
    Prevents XSS injection through st.markdown(unsafe_allow_html=True) contexts.
    Also strips layout HTML tags (div, span, p, br, etc.) so they don't render
    as raw text in the UI.
    """
    if not isinstance(text, str):
        return str(text)
    # Remove script tags and their contents
    text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.DOTALL | re.IGNORECASE)
    # Remove iframe, object, embed, form tags
    text = re.sub(r'<(iframe|object|embed|form|link|meta)[^>]*>.*?</\1>', '', text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<(iframe|object|embed|form|link|meta)[^>]*/?\s*>', '', text, flags=re.IGNORECASE)
    # Remove event handler attributes (onclick, onerror, onload, etc.)
    text = re.sub(r'\bon\w+\s*=\s*["\'][^"\']*["\']', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\bon\w+\s*=\s*\S+', '', text, flags=re.IGNORECASE)
    # Remove javascript: URLs
    text = re.sub(r'javascript\s*:', '', text, flags=re.IGNORECASE)
    # Remove data: URLs (can contain scripts)
    text = re.sub(r'data\s*:\s*text/html', 'data:blocked', text, flags=re.IGNORECASE)
    # Strip layout HTML tags that LLMs sometimes emit (div, span, p, br, section, etc.)
    text = re.sub(r'</?(?:div|span|p|br|section|article|header|footer|main|nav|aside|table|tr|td|th|thead|tbody|ul|ol|li|dl|dt|dd|figure|figcaption|details|summary|blockquote|pre|hr|h[1-6])\b[^>]*/?>', '', text, flags=re.IGNORECASE)
    return text

# ─── CSS constants ────────────────────────────────────────────────────────────
FONT_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
"""

CSS = """
<style>
/* ── shadcn zinc-950 dark mode design tokens ──────────────────────────── */
:root {
    --background:    #09090b;
    --card:          #18181b;
    --card-hover:    #1c1c20;
    --border:        #27272a;
    --border-accent: #3f3f46;
    --foreground:    #fafafa;
    --muted:         #71717a;
    --muted-fg:      #a1a1aa;
    --primary:       #00d4ff;
    --secondary:     #ffd700;
    --destructive:   #ef4444;
    --success:       #22c55e;
    --radius:        0.5rem;
}

/* ── Reset & typography ───────────────────────────────────────────────── */
* { box-sizing: border-box; }
html, body, [class*="css"] {
    background-color: var(--background) !important;
    color: var(--foreground) !important;
    font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif !important;
    font-size: 14px !important;
}
h1 { color: var(--foreground) !important; font-weight: 700 !important; letter-spacing: -0.025em !important; }
h2 { color: var(--foreground) !important; font-weight: 600 !important; letter-spacing: -0.015em !important; }
h3 { color: var(--primary) !important; font-weight: 600 !important; }
h4, h5, h6 { color: var(--secondary) !important; font-weight: 500 !important; }

/* ── Sidebar ──────────────────────────────────────────────────────────── */
[data-testid="stSidebar"] {
    background: var(--card) !important;
    border-right: 1px solid var(--border) !important;
}
[data-testid="stSidebar"] h1 { font-size: 1rem !important; }
[data-testid="stSidebar"] .stPageLink a {
    color: var(--muted-fg) !important;
    border-radius: var(--radius) !important;
    padding: 6px 10px !important;
    transition: all 0.15s ease !important;
}
[data-testid="stSidebar"] .stPageLink a:hover {
    background: var(--border) !important;
    color: var(--foreground) !important;
}

/* ── Main content ─────────────────────────────────────────────────────── */
[data-testid="stAppViewContainer"] {
    background-color: var(--background) !important;
}

/* ── Metric boxes ─────────────────────────────────────────────────────── */
[data-testid="stMetric"] {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px;
}
[data-testid="stMetricValue"] { color: var(--primary) !important; font-size: 1.5rem !important; font-weight: 700 !important; }
[data-testid="stMetricLabel"] { color: var(--muted-fg) !important; font-size: 0.75rem !important; font-weight: 500 !important; text-transform: uppercase; letter-spacing: 0.05em; }
[data-testid="stMetricDelta"] { color: var(--secondary) !important; }

/* ── Buttons ──────────────────────────────────────────────────────────── */
div.stButton > button {
    background: var(--card) !important;
    color: var(--foreground) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
    font-family: 'Inter', system-ui, sans-serif !important;
    font-weight: 500 !important;
    font-size: 0.875rem !important;
    padding: 8px 16px !important;
    transition: all 0.15s ease !important;
}
div.stButton > button:hover {
    background: var(--card-hover) !important;
    border-color: var(--border-accent) !important;
    color: var(--foreground) !important;
    box-shadow: 0 1px 3px rgba(0,0,0,0.4) !important;
}
div.stButton > button:active {
    background: var(--border) !important;
}

/* ── Progress bars ────────────────────────────────────────────────────── */
[data-testid="stProgress"] > div > div {
    background: linear-gradient(90deg, var(--primary), var(--secondary)) !important;
    border-radius: 9999px !important;
}
[data-testid="stProgress"] {
    background: var(--border) !important;
    border-radius: 9999px !important;
}

/* ── Inputs ───────────────────────────────────────────────────────────── */
input, textarea, [data-testid="stTextInput"] input {
    background: var(--card) !important;
    color: var(--foreground) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
    font-family: 'Inter', system-ui, sans-serif !important;
    font-size: 0.875rem !important;
}
input:focus, textarea:focus {
    border-color: var(--primary) !important;
    box-shadow: 0 0 0 2px rgba(0,212,255,0.15) !important;
    outline: none !important;
}

/* ── Selectbox ────────────────────────────────────────────────────────── */
[data-testid="stSelectbox"] > div > div {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    color: var(--foreground) !important;
    border-radius: var(--radius) !important;
}

/* ── Tabs ─────────────────────────────────────────────────────────────── */
[data-testid="stTabs"] [data-testid="stTab"] {
    background: transparent !important;
    color: var(--muted-fg) !important;
    border-bottom: 2px solid transparent !important;
    font-weight: 500 !important;
}
[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"] {
    color: var(--foreground) !important;
    border-bottom: 2px solid var(--primary) !important;
}

/* ── Expander ─────────────────────────────────────────────────────────── */
[data-testid="stExpander"] {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
}
[data-testid="stExpander"] summary {
    color: var(--foreground) !important;
    font-weight: 500 !important;
}

/* ── Code / monospace ─────────────────────────────────────────────────── */
code, pre {
    background: var(--card) !important;
    color: var(--primary) !important;
    border: 1px solid var(--border) !important;
    border-radius: calc(var(--radius) - 2px) !important;
    font-family: 'JetBrains Mono', 'Fira Code', 'Courier New', monospace !important;
    font-size: 0.8rem !important;
}

/* ── Scrollbar ────────────────────────────────────────────────────────── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: var(--background); }
::-webkit-scrollbar-thumb { background: var(--border-accent); border-radius: 9999px; }
::-webkit-scrollbar-thumb:hover { background: var(--muted); }

/* ── Alert / info boxes ───────────────────────────────────────────────── */
[data-testid="stAlert"] {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    border-left: 3px solid var(--primary) !important;
    border-radius: var(--radius) !important;
    color: var(--foreground) !important;
}

/* ── Divider ──────────────────────────────────────────────────────────── */
hr { border-color: var(--border) !important; }

/* ── Chat messages ────────────────────────────────────────────────────── */
[data-testid="stChatMessage"] {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
}
[data-testid="stChatMessage"][data-role="assistant"] {
    border-left: 3px solid var(--primary) !important;
}
[data-testid="stChatMessage"][data-role="user"] {
    border-left: 3px solid var(--secondary) !important;
}

/* ── Toast ────────────────────────────────────────────────────────────── */
[data-testid="stToast"] {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
    color: var(--foreground) !important;
}

/* ── Caption / small text ─────────────────────────────────────────────── */
[data-testid="stCaption"], .stCaption, small {
    color: var(--muted-fg) !important;
    font-size: 0.75rem !important;
}
</style>
"""

# ─── Theme injection ──────────────────────────────────────────────────────────

def inject_theme() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


# ─── shadcn component wrappers ───────────────────────────────────────────────

def shadcn_metric(label: str, value: str, description: str = "", key: str | None = None) -> None:
    """Render a shadcn metric_card if available, else fall back to custom HTML."""
    if _SHADCN and key:
        _ui.metric_card(title=label, content=value, description=description, key=key)
    else:
        stat_card(label, value)


def shadcn_badge(text: str, variant: str = "default", key: str | None = None) -> None:
    """Render a shadcn badge if available, else HTML pill."""
    if _SHADCN and key:
        _ui.badges(badge_list=[(text, variant)], key=key)
    else:
        colour_map = {
            "default":     ("#00d4ff", "#09090b"),
            "secondary":   ("#ffd700", "#09090b"),
            "destructive": ("#ef4444", "#fafafa"),
            "outline":     ("#a1a1aa", "#09090b"),
            "success":     ("#22c55e", "#09090b"),
        }
        bg, fg = colour_map.get(variant, colour_map["default"])
        st.markdown(
            f"<span style='display:inline-block;background:{bg};color:{fg};"
            f"border-radius:9999px;padding:2px 10px;font-size:0.75rem;"
            f"font-weight:500;line-height:1.5;'>{text}</span>",
            unsafe_allow_html=True,
        )


def shadcn_progress_bar(value: int, key: str | None = None) -> None:
    """Render a shadcn progress component if available, else st.progress."""
    if _SHADCN and key:
        _ui.progress(value=max(0, min(value, 100)), key=key)
    else:
        st.progress(max(0, min(value, 100)))


# ─── ASCII art components ─────────────────────────────────────────────────────

def gf_header(title: str, subtitle: str = "") -> None:
    sub_html = f"<p style='margin:4px 0 0;color:#a1a1aa;font-size:0.875rem;max-width:640px;'>{subtitle}</p>" if subtitle else ""  # nested quotes in an f-string need Python 3.12+
    st.markdown(
        f"<div style='margin-bottom:1.5rem;'>"
        f"<h1 style='margin:0;font-size:1.75rem;font-weight:700;letter-spacing:-0.025em;"
        f"color:#fafafa;'>{title}</h1>"
        f"{sub_html}"
        f"</div>",
        unsafe_allow_html=True,
    )


def section_divider(label: str = "") -> None:
    if label:
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:12px;margin:20px 0 12px;'>"
            f"<span style='color:#a1a1aa;font-size:0.7rem;font-weight:600;"
            f"text-transform:uppercase;letter-spacing:0.08em;white-space:nowrap;'>{label}</span>"
            f"<div style='flex:1;height:1px;background:#27272a;'></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown("<hr style='border:none;border-top:1px solid #27272a;margin:16px 0;'>", unsafe_allow_html=True)


def stat_card(label: str, value: str, delta: str = "", colour: str = "#00d4ff") -> None:
    delta_html = f"<div style='color:#ffd700;font-size:0.75rem;margin-top:4px;font-weight:500;'>{delta}</div>" if delta else ""  # nested quotes in an f-string need Python 3.12+
    html = (
        f"<div style='background:#18181b;border:1px solid #27272a;border-radius:0.5rem;"
        f"padding:16px 20px;'>"
        f"<div style='color:#a1a1aa;font-size:0.7rem;font-weight:600;"
        f"text-transform:uppercase;letter-spacing:0.08em;margin-bottom:6px;'>{label}</div>"
        f"<div style='color:{colour};font-size:1.5rem;font-weight:700;"
        f"letter-spacing:-0.025em;font-family:inherit;'>{value}</div>"
        f"{delta_html}"
        f"</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def xp_bar(current: int, maximum: int, label: str = "XP") -> None:
    pct = int(min(current / max(maximum, 1), 1.0) * 100)
    st.markdown(
        f"<div style='margin:6px 0;'>"
        f"<div style='display:flex;justify-content:space-between;margin-bottom:4px;"
        f"color:#a1a1aa;font-size:0.7rem;font-weight:600;text-transform:uppercase;"
        f"letter-spacing:0.08em;'><span>{label}</span><span>{current}/{maximum}</span></div>"
        f"<div style='background:#27272a;border-radius:9999px;height:6px;'>"
        f"<div style='background:linear-gradient(90deg,#00d4ff,#ffd700);border-radius:9999px;"
        f"height:6px;width:{pct}%;transition:width 0.3s ease;'></div>"
        f"</div></div>",
        unsafe_allow_html=True,
    )


def level_badge(level_idx: int, title: str) -> None:
    colour_map = [
        "#71717a", "#8b8cf8", "#60a5fa", "#00d4ff",
        "#34d399", "#ffd700", "#f97316", "#ef4444",
        "#e879f9", "#ffffff",
    ]
    col = colour_map[min(level_idx, len(colour_map) - 1)]
    html = (
        f"<div style='display:inline-flex;align-items:center;gap:8px;"
        f"background:#18181b;border:1px solid #27272a;border-radius:9999px;"
        f"padding:6px 14px;'>"
        f"<span style='background:{col};border-radius:9999px;width:8px;height:8px;"
        f"display:inline-block;'></span>"
        f"<span style='color:{col};font-size:0.75rem;font-weight:600;"
        f"text-transform:uppercase;letter-spacing:0.05em;'>Lv {level_idx}</span>"
        f"<span style='color:#a1a1aa;font-size:0.75rem;font-weight:500;'>{title}</span>"
        f"</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def achievement_card(title_or_dict, description: str = "", category: str = "", unlocked: bool = False) -> None:
    """Accepts either a dict or (title, description, category, unlocked) positional args."""
    if isinstance(title_or_dict, dict):
        ach = title_or_dict
        title = ach.get("title", "")
        description = ach.get("description", "")
        category = ach.get("category", "")
        unlocked = bool(ach.get("unlocked_at"))
        xp_reward = ach.get("xp_reward", 0)
    else:
        title = str(title_or_dict)
        xp_reward = 0
    border = "#ffd700" if unlocked else "#27272a"
    dot_col = "#ffd700" if unlocked else "#3f3f46"
    text_col = "#fafafa" if unlocked else "#52525b"
    desc_col = "#a1a1aa" if unlocked else "#3f3f46"
    cat_str = (
        f"<span style='color:#71717a;font-size:0.65rem;font-weight:600;"
        f"text-transform:uppercase;letter-spacing:0.08em;'>{category}</span>"
        if category else ""
    )
    xp_str = (
        f"<span style='color:#ffd700;font-size:0.7rem;font-weight:500;'>+{xp_reward} XP</span>"
        if xp_reward else ""
    )
    html = (
        f"<div style='background:#18181b;border:1px solid {border};border-radius:0.5rem;"
        f"padding:12px 16px;margin:4px 0;display:flex;align-items:flex-start;gap:12px;'>"
        f"<div style='background:{dot_col};border-radius:9999px;width:8px;height:8px;"
        f"flex-shrink:0;margin-top:4px;'></div>"
        f"<div style='flex:1;'>"
        f"<div style='color:{text_col};font-size:0.875rem;font-weight:600;margin-bottom:2px;'>{title}</div>"
        f"<div style='color:{desc_col};font-size:0.75rem;margin-bottom:4px;'>{description}</div>"
        f"<div style='display:flex;gap:8px;align-items:center;'>{cat_str}{xp_str}</div>"
        f"</div></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def progress_badge(status: str) -> str:
    mapping = {
        "completed":   ("<span style='display:inline-flex;align-items:center;gap:4px;background:#14532d;color:#22c55e;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>✓ Complete</span>", "#22c55e"),
        "in_progress": ("<span style='display:inline-flex;align-items:center;gap:4px;background:#78350f;color:#fbbf24;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>→ In Progress</span>", "#fbbf24"),
        "not_started": ("<span style='display:inline-flex;align-items:center;gap:4px;background:#27272a;color:#71717a;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:500;'>○ Not Started</span>", "#71717a"),
    }
    badge, _ = mapping.get(status, mapping["not_started"])
    return badge


def deadline_pill(seconds_remaining: float) -> str:
    if seconds_remaining < 0:
        return "<span style='background:#7f1d1d;color:#ef4444;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>Overdue</span>"
    if seconds_remaining < 3600:
        return f"<span style='background:#7f1d1d;color:#f87171;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>{int(seconds_remaining//60)}m left</span>"
    if seconds_remaining < 86400:
        return f"<span style='background:#78350f;color:#fbbf24;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>{int(seconds_remaining//3600)}h left</span>"
    return f"<span style='background:#14532d;color:#4ade80;border-radius:9999px;padding:2px 10px;font-size:0.7rem;font-weight:600;'>{int(seconds_remaining//86400)}d left</span>"


def render_gpa_display(gpa: float) -> None:
    colour = "#22c55e" if gpa >= 3.5 else "#fbbf24" if gpa >= 2.5 else "#ef4444"
    label = "Summa Cum Laude" if gpa >= 3.9 else "Magna Cum Laude" if gpa >= 3.7 else \
            "Cum Laude" if gpa >= 3.5 else "Dean's List" if gpa >= 3.0 else \
            "Good Standing" if gpa >= 2.0 else "Academic Probation"
    st.markdown(
        f"<div style='display:flex;align-items:baseline;gap:12px;'>"
        f"<span style='color:{colour};font-size:2.5rem;font-weight:700;"
        f"letter-spacing:-0.025em;'>{gpa:.2f}</span>"
        f"<span style='color:#a1a1aa;font-size:0.875rem;font-weight:500;'>{label}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )


# ─── Procedural SFX (autoplay via HTML) ──────────────────────────────────────

def play_sfx(sfx_name: str) -> None:
    from media.audio_engine import generate_sfx_bytes
    wav_bytes = generate_sfx_bytes(sfx_name)
    b64 = base64.b64encode(wav_bytes).decode()
    st.components.v1.html(
        f'<audio autoplay style="display:none">'
        f'<source src="data:audio/wav;base64,{b64}" type="audio/wav">'
        f'</audio>',
        height=0,
    )


# ─── Animated ASCII loading strip ─────────────────────────────────────────────

def loading_strip(text: str = "PROCESSING") -> None:
    frames = ["◐", "◓", "◑", "◒"]
    frame = frames[int(time.time() * 4) % len(frames)]
    st.markdown(
        f"<p style='color:#a1a1aa;font-size:0.875rem;display:flex;align-items:center;gap:8px;'>"
        f"<span style='color:#00d4ff;'>{frame}</span> {text}…</p>",
        unsafe_allow_html=True,
    )


# ─── Completion celebration ──────────────────────────────────────────

def completion_burst(message: str = "QUEST COMPLETE") -> None:
    st.markdown(
        f"<div style='text-align:center;padding:24px;background:#18181b;"
        f"border:1px solid #ffd700;border-radius:0.5rem;'>"
        f"<div style='color:#ffd700;font-size:1.5rem;font-weight:700;"
        f"letter-spacing:-0.025em;margin-bottom:4px;'>{message}</div>"
        f"<div style='color:#a1a1aa;font-size:0.875rem;'>Keep going — the next level awaits.</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


# ─── Degree tier display ─────────────────────────────────────────────────────

DEGREE_SIGILS = {
    "Certificate": "◇",
    "Associate":   "◆",
    "Bachelor":    "★",
    "Master":      "✦",
    "Doctorate":   "⊕",
}

def degree_display(eligible: list[str]) -> None:
    if not eligible:
        st.markdown(
            "<p style='color:#52525b;font-size:0.875rem;'>No degree eligibility yet. Keep studying.</p>",
            unsafe_allow_html=True,
        )
        return
    top = eligible[-1]
    sigil = DEGREE_SIGILS.get(top, "◇")
    html = (
        f"<div style='text-align:center;padding:20px;background:#18181b;"
        f"border:1px solid #ffd700;border-radius:0.5rem;'>"
        f"<div style='color:#ffd700;font-size:2rem;margin-bottom:4px;'>{sigil}</div>"
        f"<div style='color:#ffd700;font-size:1rem;font-weight:600;"
        f"letter-spacing:0.05em;text-transform:uppercase;'>{top}</div>"
        f"</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


# ─── Help button ──────────────────────────────────────────────────────────────

def help_button(topic_key: str, label: str = "?") -> None:
    """Render a small inline help link that navigates to the Help page at the given anchor."""
    url = f"/Help?topic={topic_key}"
    html = (
        f"<a href='{url}' target='_self' "
        f"style='display:inline-flex;align-items:center;justify-content:center;"
        f"width:18px;height:18px;background:#18181b;border:1px solid #27272a;"
        f"border-radius:9999px;color:#a1a1aa;font-size:0.65rem;font-weight:600;"
        f"text-decoration:none;margin-left:6px;vertical-align:middle;'"
        f" title='Help: {topic_key}'>{label}</a>"
    )
    st.markdown(html, unsafe_allow_html=True)
