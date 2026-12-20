"""
ui_style.py - the look of the website: one stylesheet + small HTML pieces.

Colours and fonts come from the theme in .streamlit/config.toml. Here is what
the theme cannot do: the pitch banner, the player card, chips, list rows.

SAFETY: these pieces are raw HTML. Everything that comes from users (names,
emails, game names) goes through esc(), so nobody can put HTML or scripts on
the page through their name. Never build HTML here without esc().
"""

import html

import streamlit as st

VOLT = "#b9f227"

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Inter:wght@400;500;600;700&display=swap');

:root {
  --ko-volt: #b9f227;
  --ko-volt-soft: rgba(185, 242, 39, 0.10);
  --ko-volt-line: rgba(185, 242, 39, 0.28);
  --ko-panel: #121a15;
  --ko-panel-2: #16211b;
  --ko-line: #22302a;
  --ko-muted: #8fa197;
  --ko-ink: #0a0f0c;
}

/* Wider, calmer page; less empty space at the top. */
.block-container { padding-top: 2.2rem; max-width: 860px; }
h1, h2, h3 { letter-spacing: 0.01em; }

/* Primary buttons: dark text on volt (white on lime is unreadable). */
button[data-testid^="stBaseButton-primary"] {
  color: var(--ko-ink) !important; font-weight: 700;
  box-shadow: 0 6px 20px -8px rgba(185, 242, 39, 0.55);
}
button[data-testid^="stBaseButton-primary"] p { color: var(--ko-ink) !important; }
button[data-testid^="stBaseButton-primary"]:hover { filter: brightness(1.08); }

/* ---------- sidebar ---------- */
section[data-testid="stSidebar"] .block-container { padding-top: 1.4rem; }
.ko-brand {
  display: flex; align-items: center; gap: 10px; margin: 0 0 4px 2px;
  font-family: 'Barlow Condensed', sans-serif; font-weight: 800; font-size: 1.7rem;
  letter-spacing: 0.06em; text-transform: uppercase; color: #f2f7f3;
}
.ko-brand .ko-dot { color: var(--ko-volt); }
.ko-brand-ball {
  display: grid; place-items: center; width: 34px; height: 34px; border-radius: 10px;
  background: var(--ko-volt-soft); border: 1px solid var(--ko-volt-line); font-size: 1.1rem;
}

.ko-user {
  display: flex; gap: 12px; align-items: center; padding: 12px;
  border-radius: 14px; background: var(--ko-panel-2); border: 1px solid var(--ko-line);
}
.ko-avatar {
  flex: none; display: grid; place-items: center; width: 44px; height: 44px; border-radius: 50%;
  background: linear-gradient(135deg, #d4ff4f 0%, #4ade80 100%); color: var(--ko-ink);
  font-family: 'Barlow Condensed', sans-serif; font-weight: 800; font-size: 1.35rem;
}
.ko-avatar.ko-big { width: 72px; height: 72px; font-size: 2.2rem; }
.ko-user-text { min-width: 0; }
.ko-user-name { font-weight: 700; color: #f2f7f3; line-height: 1.2; }
.ko-user-mail {
  color: var(--ko-muted); font-size: 0.78rem;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ko-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.ko-chip {
  display: inline-flex; align-items: center; gap: 5px; padding: 2px 10px; border-radius: 999px;
  background: var(--ko-volt-soft); border: 1px solid var(--ko-volt-line);
  color: #d6f88a; font-size: 0.74rem; font-weight: 600; white-space: nowrap;
}
.ko-chip.ko-muted { background: transparent; border-color: var(--ko-line); color: var(--ko-muted); }
.ko-chip.ko-ok { background: rgba(74, 222, 128, 0.12); border-color: rgba(74, 222, 128, 0.35); color: #86efac; }
.ko-chip.ko-bad { background: rgba(248, 113, 113, 0.10); border-color: rgba(248, 113, 113, 0.35); color: #fca5a5; }

/* ---------- pitch banner ---------- */
.ko-hero {
  position: relative; overflow: hidden; border-radius: 20px; padding: 26px 28px;
  border: 1px solid #1f3a2a;
  background:
    repeating-linear-gradient(90deg, rgba(255,255,255,0.028) 0 64px, transparent 64px 128px),
    radial-gradient(120% 140% at 0% 0%, #17502f 0%, #0e2a1a 45%, #0a1810 100%);
}
.ko-hero::before {   /* centre circle */
  content: ""; position: absolute; right: -70px; top: 50%; width: 240px; height: 240px;
  border: 2px solid rgba(255,255,255,0.09); border-radius: 50%; transform: translateY(-50%);
}
.ko-hero::after {    /* halfway line */
  content: ""; position: absolute; right: 49px; top: 0; bottom: 0;
  border-left: 2px solid rgba(255,255,255,0.09);
}
.ko-hero > * { position: relative; z-index: 1; }
.ko-eyebrow {
  color: var(--ko-volt); font-size: 0.74rem; font-weight: 700;
  letter-spacing: 0.16em; text-transform: uppercase;
}
.ko-hero h1, .ko-hero-title {
  font-family: 'Barlow Condensed', sans-serif !important; font-weight: 800; text-transform: uppercase;
  font-size: 2.6rem; line-height: 1.0; margin: 6px 0 8px; padding: 0; color: #f4f9f5;
}
.ko-hero-title .ko-dot { color: var(--ko-volt); }
.ko-hero p { color: #b9c9bf; margin: 0; max-width: 34rem; }
.ko-hero .ko-chips { margin-top: 14px; }

.ko-features { list-style: none; padding: 0; margin: 18px 0 0; }
.ko-features li { display: flex; gap: 10px; align-items: baseline; color: #c9d6ce; margin: 8px 0; }
.ko-features b { color: #f2f7f3; }
.ko-features .ko-tick { color: var(--ko-volt); font-weight: 800; }

/* ---------- empty chat: quick starts ---------- */
.ko-section-label {
  color: var(--ko-muted); font-size: 0.74rem; font-weight: 700; letter-spacing: 0.14em;
  text-transform: uppercase; margin: 22px 0 2px;
}
.st-key-quickstart button {
  justify-content: flex-start; text-align: left; min-height: 62px; padding: 12px 16px;
  background: var(--ko-panel); border: 1px solid var(--ko-line);
  transition: border-color .15s ease, transform .15s ease;
}
.st-key-quickstart button:hover { border-color: var(--ko-volt); transform: translateY(-1px); }
.st-key-quickstart button div, .st-key-quickstart button span { justify-content: flex-start; }
.st-key-quickstart button p { text-align: left; }

/* Notifications in the sidebar: smaller text, so a long one fits. */
section[data-testid="stSidebar"] [data-testid="stExpander"] [data-testid="stMarkdownContainer"] p {
  font-size: 0.86rem; line-height: 1.45;
}

/* ---------- chat ---------- */
[data-testid="stChatMessage"] { padding: 14px 16px; border-radius: 16px; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--ko-panel-2); border: 1px solid var(--ko-line);
}
[data-testid="stChatMessageAvatarUser"] { background: var(--ko-volt) !important; color: var(--ko-ink) !important; }
[data-testid="stChatMessageAvatarCustom"] { background: var(--ko-volt-soft) !important; border: 1px solid var(--ko-volt-line); }
[data-testid="stChatMessage"] table { font-size: 0.9rem; }
[data-testid="stChatMessage"] th { color: var(--ko-volt); }
[data-testid="stChatInput"] { border-radius: 16px; }
[data-testid="stChatInput"]:focus-within { box-shadow: 0 0 0 1px var(--ko-volt), 0 8px 30px -12px rgba(185,242,39,.5); }

/* Booking cards from the AI: a volt edge so they stand out from the chat. */
div[class*="st-key-card_"] {
  border-left: 4px solid var(--ko-volt) !important;
  background: linear-gradient(90deg, rgba(185,242,39,0.06), transparent 40%);
}

/* ---------- sign-in ---------- */
/* One card: .st-key-auth_shell holds the pitch (left) and the form (right). */
.st-key-auth_shell {
  border: 1px solid #1f3a2a; border-radius: 22px; overflow: hidden; gap: 0;
  background: linear-gradient(180deg, var(--ko-panel-2) 0%, var(--ko-panel) 70%);
  box-shadow: 0 40px 80px -40px rgba(0,0,0,0.9);
}
.st-key-auth_shell [data-testid="stHorizontalBlock"] { gap: 0; align-items: stretch; }
.st-key-auth_shell [data-testid="stColumn"]:first-child,
.st-key-auth_shell [data-testid="stColumn"]:first-child > [data-testid="stVerticalBlock"],
.st-key-auth_shell [data-testid="stColumn"]:first-child [data-testid="stElementContainer"],
.st-key-auth_shell [data-testid="stColumn"]:first-child [data-testid="stHtml"] { height: 100%; }
.ko-auth-hero {
  height: 100%; box-sizing: border-box; min-height: 600px; display: flex; flex-direction: column;
  padding: 32px 34px 28px; border: none; border-radius: 0; border-right: 1px solid #1f3a2a;
}
.ko-auth-hero::before { right: auto; left: 100%; margin-left: -120px; width: 240px; height: 240px; }
.ko-auth-hero::after { right: 0; border-left-color: rgba(255,255,255,0.11); }
.ko-auth-hero .ko-brand { font-size: 1.35rem; margin-bottom: 26px; }
.ko-auth-hero .ko-brand-ball { width: 30px; height: 30px; font-size: 0.95rem; }
.ko-auth-hero .ko-hero-title { font-size: 3.1rem; line-height: 0.95; margin: 10px 0 14px; }
.ko-auth-hero p { max-width: 25rem; font-size: 1rem; line-height: 1.55; }
.ko-pitch-box {    /* penalty box on the right edge */
  position: absolute; right: 0; top: 50%; width: 70px; height: 190px; transform: translateY(-50%);
  border: 2px solid rgba(255,255,255,0.07); border-right: none;
}
.ko-pitch-spot {
  position: absolute; right: 96px; top: 50%; width: 6px; height: 6px; border-radius: 50%;
  background: rgba(255,255,255,0.12); transform: translateY(-50%);
}
.ko-auth-hero .ko-features { margin: 24px 0 28px; display: grid; gap: 12px; max-width: 24rem; }
.ko-auth-hero .ko-features li { margin: 0; align-items: center; gap: 12px; line-height: 1.3; }
.ko-feature-icon {
  flex: none; display: grid; place-items: center; width: 38px; height: 38px; border-radius: 11px;
  background: rgba(10,15,12,0.45); border: 1px solid var(--ko-volt-line); font-size: 1.05rem;
}
.ko-feature-text { color: #a9bbb0; font-size: 0.88rem; }
.ko-stats {
  margin-top: auto; padding-top: 22px; display: flex; gap: 28px;
  border-top: 1px solid rgba(255,255,255,0.08);
}
.ko-stats div { display: flex; flex-direction: column; }
.ko-stats b {
  font-family: 'Barlow Condensed', sans-serif; font-weight: 800; font-size: 2rem;
  line-height: 1; color: var(--ko-volt);
}
.ko-stats span { color: var(--ko-muted); font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; }

.st-key-auth_card { padding: 34px 34px 24px; }
/* Both tabs keep the same height, so the card does not jump when switching. */
.st-key-auth_card [data-baseweb="tab-panel"] { min-height: 390px; }
.ko-auth-title {
  font-family: 'Barlow Condensed', sans-serif; font-weight: 800; font-size: 2rem;
  text-transform: uppercase; letter-spacing: 0.01em; color: #f4f9f5; line-height: 1.05;
}
.st-key-forgot_password { margin: -6px 0 -4px; display: flex; justify-content: flex-end; }
.st-key-forgot_password button p, .st-key-reset_back button p, .st-key-reset_again button p {
  color: var(--ko-muted); font-size: 0.85rem;
}
.st-key-forgot_password button:hover p, .st-key-reset_back button:hover p,
.st-key-reset_again button:hover p { color: var(--ko-volt); }
.ko-auth-sub { color: var(--ko-muted); font-size: 0.92rem; margin-top: 4px; }
.st-key-auth_card [data-testid="stTabs"] [data-baseweb="tab-list"] { gap: 20px; }
.st-key-auth_card [data-testid="stTabs"] button p { font-weight: 600; font-size: 0.95rem; }
.st-key-auth_card [data-testid="stTextInputRootElement"] { background: var(--ko-ink); }
.st-key-auth_card button[data-testid^="stBaseButton-primary"] { min-height: 46px; margin-top: 4px; }
.st-key-demo_users button {
  border-radius: 999px; padding: 2px 14px; min-height: 32px;
  background: transparent; border: 1px solid var(--ko-line);
}
.st-key-demo_users button:hover { border-color: var(--ko-volt); color: var(--ko-volt); }
.ko-or {
  display: flex; align-items: center; gap: 10px; color: var(--ko-muted); font-size: 0.8rem; margin: 2px 0;
}
.ko-or::before, .ko-or::after { content: ""; flex: 1; border-top: 1px solid var(--ko-line); }

/* ---------- profile ---------- */
.ko-profile-head { display: flex; gap: 18px; align-items: center; }
.ko-profile-head .ko-hero-title { font-size: 2.3rem; margin: 0; }
.ko-profile-head .ko-user-mail { font-size: 0.9rem; }
.ko-row {
  display: flex; gap: 14px; align-items: center; padding: 12px 14px; margin-bottom: 8px;
  border-radius: 14px; background: var(--ko-panel); border: 1px solid var(--ko-line);
}
.ko-row-icon {
  flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 12px;
  background: var(--ko-panel-2); font-size: 1.2rem;
}
.ko-row-main { flex: 1; min-width: 0; }
.ko-row-title { font-weight: 700; color: #f2f7f3; }
.ko-row-meta { color: var(--ko-muted); font-size: 0.84rem; }
.ko-empty {
  padding: 16px; border-radius: 14px; border: 1px dashed var(--ko-line);
  color: var(--ko-muted); font-size: 0.9rem; text-align: center;
}
[data-testid="stMetric"] {
  background: var(--ko-panel); border: 1px solid var(--ko-line); border-radius: 14px; padding: 12px 16px;
}
[data-testid="stMetricValue"] { font-family: 'Barlow Condensed', sans-serif; font-weight: 800; }
"""


def esc(value):
    """User text -> safe HTML text."""
    return html.escape(str(value if value is not None else ""))


def apply_style():
    """Add the stylesheet to the page (call once per run, before drawing)."""
    st.html(f"<style>{CSS}</style>")


def initial(name):
    name = (name or "?").strip()
    return esc(name[:1].upper() or "?")


def chips(items):
    """[(text, kind)] -> chips; kind is '', 'muted', 'ok' or 'bad'."""
    parts = "".join(
        f'<span class="ko-chip{" ko-" + kind if kind else ""}">{esc(text)}</span>' for text, kind in items
    )
    return f'<div class="ko-chips">{parts}</div>' if parts else ""


def profile_chips(profile):
    items = []
    if profile.get("level"):
        items.append((f"⚡ {profile['level'].capitalize()}", ""))
    if profile.get("home_field"):
        items.append((f"📍 {profile['home_field']}", ""))
    if not items:
        items.append(("Set your level & home field in Profile", "muted"))
    return chips(items)


def brand():
    st.html('<div class="ko-brand"><span class="ko-brand-ball">⚽</span>'
            '<span>Kick<span class="ko-dot">Off</span></span></div>')


def user_card(profile):
    st.html(
        f'<div class="ko-user"><div class="ko-avatar">{initial(profile["name"])}</div>'
        f'<div class="ko-user-text"><div class="ko-user-name">{esc(profile["name"])}</div>'
        f'<div class="ko-user-mail">{esc(profile.get("email") or "")}</div></div></div>'
        f'{profile_chips(profile)}'
    )


def hero(eyebrow, title_html, text, chip_items=()):
    """The pitch banner. title_html is OUR text (may contain spans), never user text.
    eyebrow and title_html may be empty: then only the text is shown."""
    top = f'<div class="ko-eyebrow">{esc(eyebrow)}</div>' if eyebrow else ""
    if title_html:
        top += f'<div class="ko-hero-title">{title_html}</div>'
    st.html(f'<div class="ko-hero">{top}<p>{esc(text)}</p>{chips(chip_items)}</div>')


def section_label(text):
    st.html(f'<div class="ko-section-label">{esc(text)}</div>')


def row(icon, title, meta, chip_items=()):
    """One booking / game line on the Profile page."""
    st.html(
        f'<div class="ko-row"><div class="ko-row-icon">{esc(icon)}</div>'
        f'<div class="ko-row-main"><div class="ko-row-title">{esc(title)}</div>'
        f'<div class="ko-row-meta">{esc(meta)}</div></div>{chips(chip_items)}</div>'
    )


def empty(text):
    st.html(f'<div class="ko-empty">{esc(text)}</div>')
