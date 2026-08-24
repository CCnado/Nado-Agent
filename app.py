import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path

import anthropic
from flask import Flask, jsonify, render_template_string, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-to-something-random")

# The SDK reads your API key from the ANTHROPIC_API_KEY environment variable —
# set that on your server, never hardcode a key here.
client = anthropic.Anthropic()
MODEL = "claude-opus-5"
SYSTEM_PROMPT = "You are Nado, a friendly and helpful AI assistant. Keep answers clear and conversational."

# Chat history lives in a JSON file next to this script, keyed by a per-browser
# session id, so it survives server restarts. Fine for a personal project;
# swap for a real database if multiple people will use this at once.
DATA_FILE = Path(__file__).parent / "chat_history.json"
_lock = threading.Lock()


def _now():
    return datetime.utcnow().isoformat() + "Z"


def _load_db():
    if not DATA_FILE.exists():
        return {}
    with DATA_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def _save_db(db):
    with DATA_FILE.open("w", encoding="utf-8") as f:
        json.dump(db, f, indent=2)


def _user_id():
    if "user_id" not in session:
        session["user_id"] = uuid.uuid4().hex
    return session["user_id"]


def _user_chats(db, uid):
    return db.setdefault(uid, {"chats": {}})["chats"]


def _chat_summary(chat):
    return {
        "id": chat["id"],
        "title": chat["title"],
        "created_at": chat["created_at"],
        "updated_at": chat["updated_at"],
        "message_count": len(chat["messages"]),
    }


def _make_title(message):
    title = " ".join(message.strip().split())
    return (title[:40] + "...") if len(title) > 40 else (title or "New chat")


def _ask_claude(history):
    """history: list of {"role", "content"} dicts. Returns (reply_text, error_message)."""
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            output_config={"effort": "medium"},
            messages=history,
        )
        text = next((b.text for b in response.content if b.type == "text"), "")
        return text, None
    except anthropic.AuthenticationError:
        return None, "The server's ANTHROPIC_API_KEY is missing or invalid."
    except anthropic.RateLimitError:
        return None, "Claude is rate-limiting requests right now — please try again shortly."
    except anthropic.APIConnectionError:
        return None, "Couldn't reach the Claude API — check the server's network connection."
    except anthropic.APIStatusError as e:
        return None, f"The Claude API returned an error ({e.status_code})."
    except TypeError:
        # Raised locally by the SDK (before any network call) when
        # ANTHROPIC_API_KEY isn't set at all.
        return None, "No Anthropic API key is configured. Set the ANTHROPIC_API_KEY environment variable on the server."


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

HTML = """
<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="UTF-8">
<title>Nado</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Sora:wght@600;700&display=swap" rel="stylesheet">
<style>
  :root {
    --font-body: 'Inter', system-ui, sans-serif;
    --font-display: 'Sora', 'Inter', system-ui, sans-serif;
    --bg: #131318; --bg-elevated: #1b1b23; --sidebar-bg: #17171d;
    --border: #2a2a34; --text: #f1f1f6; --text-muted: #a3a3b3; --text-faint: #6f6f80;
    --accent: #6c5ce7; --accent-grad: linear-gradient(135deg, #6c5ce7 0%, #a06ce7 55%, #ff6ec7 100%);
    --accent-soft: rgba(140, 122, 255, 0.16);
    --user-bubble: linear-gradient(135deg, #6c5ce7, #8a6ff0);
    --assistant-bubble: #23232d; --danger: #ef4444;
    --shadow-sm: 0 1px 2px rgba(0,0,0,.3); --shadow-md: 0 8px 24px rgba(0,0,0,.35); --shadow-lg: 0 16px 40px rgba(0,0,0,.5);
    --radius-sm: 10px; --radius-md: 16px; --radius-lg: 22px;
    --ease: cubic-bezier(.22,1,.36,1); --sidebar-width: 280px;
  }
  :root[data-theme="light"] {
    --bg: #f5f6fb; --bg-elevated: #fff; --sidebar-bg: #efeff8; --border: #e2e2ef;
    --text: #17171f; --text-muted: #6b6b7b; --text-faint: #9797a8; --accent-soft: rgba(108,92,231,.12);
    --assistant-bubble: #fff;
    --shadow-sm: 0 1px 2px rgba(20,20,40,.06); --shadow-md: 0 8px 24px rgba(20,20,40,.08); --shadow-lg: 0 16px 40px rgba(20,20,40,.16);
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; background: var(--bg); color: var(--text); font-family: var(--font-body); -webkit-font-smoothing: antialiased; overflow: hidden; transition: background .3s var(--ease), color .3s var(--ease); }
  button { font-family: inherit; cursor: pointer; border: none; background: none; color: inherit; }
  textarea, input { font-family: inherit; color: inherit; }
  svg { width: 18px; height: 18px; fill: none; stroke: currentColor; }
  .app { display: grid; grid-template-columns: var(--sidebar-width) 1fr; height: 100vh; }
  .sidebar { background: var(--sidebar-bg); border-right: 1px solid var(--border); display: flex; flex-direction: column; min-width: 0; }
  .sidebar-header { display: flex; align-items: center; justify-content: space-between; padding: 18px 16px 8px; }
  .brand { display: flex; align-items: center; gap: 10px; font-family: var(--font-display); font-weight: 700; font-size: 15px; }
  .brand-mark { width: 30px; height: 30px; border-radius: 9px; background: var(--accent-grad); display: flex; align-items: center; justify-content: center; color: #fff; font-family: var(--font-display); font-size: 15px; box-shadow: var(--shadow-sm); }
  .icon-btn { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; border-radius: 10px; color: var(--text-muted); transition: background .18s var(--ease), color .18s var(--ease), transform .18s var(--ease); }
  .icon-btn:hover { background: var(--accent-soft); color: var(--accent); }
  .icon-btn:active { transform: scale(.92); }
  .icon-btn.danger:hover { background: rgba(239,68,68,.12); color: var(--danger); }
  #openSidebarBtn { display: none; }
  .new-chat-btn { margin: 10px 16px 6px; padding: 11px 14px; border-radius: var(--radius-sm); background: var(--bg-elevated); border: 1px solid var(--border); display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 14px; box-shadow: var(--shadow-sm); transition: transform .18s var(--ease), box-shadow .18s var(--ease), border-color .18s var(--ease); }
  .new-chat-btn:hover { transform: translateY(-1px); box-shadow: var(--shadow-md); border-color: var(--accent); color: var(--accent); }
  .new-chat-btn svg { width: 16px; height: 16px; }
  .sidebar-search { margin: 6px 16px 10px; display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-elevated); border: 1px solid var(--border); color: var(--text-faint); }
  .sidebar-search:focus-within { border-color: var(--accent); color: var(--accent); }
  .sidebar-search svg { width: 15px; height: 15px; flex-shrink: 0; }
  .sidebar-search input { border: none; outline: none; background: none; width: 100%; font-size: 13.5px; color: var(--text); }
  .chat-list { flex: 1; overflow-y: auto; padding: 4px 10px 10px; display: flex; flex-direction: column; gap: 2px; }
  .chat-item { position: relative; display: flex; align-items: center; gap: 10px; padding: 10px; border-radius: var(--radius-sm); cursor: pointer; color: var(--text-muted); animation: itemIn .28s var(--ease) both; transition: background .16s var(--ease), color .16s var(--ease); }
  .chat-item:hover { background: var(--accent-soft); color: var(--text); }
  .chat-item.active { background: var(--accent-soft); color: var(--text); }
  .chat-item.active::before { content: ""; position: absolute; left: -6px; top: 50%; transform: translateY(-50%); width: 4px; height: 60%; border-radius: 4px; background: var(--accent-grad); }
  .chat-item-icon { width: 28px; height: 28px; border-radius: 8px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; background: var(--bg-elevated); color: var(--text-faint); }
  .chat-item-icon svg { width: 14px; height: 14px; }
  .chat-item-body { flex: 1; min-width: 0; }
  .chat-item-title { font-size: 13.5px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .chat-item-title input { width: 100%; background: var(--bg-elevated); border: 1px solid var(--accent); border-radius: 6px; padding: 3px 6px; font-size: 13px; outline: none; }
  .chat-item-meta { font-size: 11px; color: var(--text-faint); margin-top: 1px; }
  .chat-item-actions { display: flex; gap: 2px; opacity: 0; transform: translateX(4px); transition: opacity .16s var(--ease), transform .16s var(--ease); }
  .chat-item:hover .chat-item-actions, .chat-item.active .chat-item-actions { opacity: 1; transform: translateX(0); }
  .chat-item-actions button { width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; border-radius: 6px; color: var(--text-faint); }
  .chat-item-actions button:hover { background: var(--bg-elevated); color: var(--accent); }
  .chat-item-actions button.delete:hover { color: var(--danger); }
  .chat-item-actions svg { width: 13px; height: 13px; }
  .empty-history { text-align: center; padding: 40px 20px; color: var(--text-faint); }
  .empty-history p { margin: 0 0 4px; font-weight: 600; color: var(--text-muted); font-size: 13.5px; }
  .empty-history span { font-size: 12.5px; }
  .sidebar-footer { padding: 10px 16px 16px; border-top: 1px solid var(--border); }
  .theme-toggle { width: 100%; display: flex; align-items: center; gap: 10px; padding: 9px 10px; border-radius: var(--radius-sm); font-size: 13px; font-weight: 500; color: var(--text-muted); transition: background .16s var(--ease), color .16s var(--ease); }
  .theme-toggle:hover { background: var(--accent-soft); color: var(--text); }
  .icon-moon { display: none; }
  :root[data-theme="dark"] .icon-sun { display: none; }
  :root[data-theme="dark"] .icon-moon { display: block; }
  .main { display: flex; flex-direction: column; min-width: 0; height: 100%; background: var(--bg); }
  .topbar { display: flex; align-items: center; gap: 10px; padding: 14px 20px; border-bottom: 1px solid var(--border); flex-shrink: 0; }
  .chat-title-wrap { flex: 1; min-width: 0; }
  .chat-title { font-family: var(--font-display); font-size: 15px; font-weight: 600; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .messages { flex: 1; overflow-y: auto; padding: 24px 0 12px; scroll-behavior: smooth; }
  .welcome { max-width: 640px; margin: 6vh auto 0; text-align: center; padding: 0 24px; animation: fadeUp .5s var(--ease) both; }
  .welcome-mark { width: 56px; height: 56px; margin: 0 auto 18px; border-radius: 16px; background: var(--accent-grad); display: flex; align-items: center; justify-content: center; color: #fff; font-family: var(--font-display); font-size: 26px; box-shadow: var(--shadow-md); }
  .welcome h2 { font-family: var(--font-display); font-size: 24px; margin: 0 0 8px; }
  .welcome p { color: var(--text-muted); margin: 0 0 26px; font-size: 14.5px; }
  .suggestions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; }
  .suggestion-chip { padding: 10px 16px; border-radius: 999px; background: var(--bg-elevated); border: 1px solid var(--border); font-size: 13px; color: var(--text-muted); transition: transform .18s var(--ease), border-color .18s var(--ease), color .18s var(--ease), box-shadow .18s var(--ease); }
  .suggestion-chip:hover { transform: translateY(-2px); border-color: var(--accent); color: var(--accent); box-shadow: var(--shadow-sm); }
  .message-group { max-width: 760px; margin: 0 auto; padding: 4px 24px; display: flex; gap: 12px; animation: msgIn .32s var(--ease) both; }
  .message-group.user { flex-direction: row-reverse; }
  .avatar { width: 30px; height: 30px; border-radius: 9px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; font-size: 12.5px; font-weight: 700; color: #fff; margin-top: 2px; }
  .message-group.user .avatar { background: linear-gradient(135deg,#414158,#22222c); }
  .message-group.assistant .avatar { background: var(--accent-grad); }
  .bubble-col { display: flex; flex-direction: column; max-width: 78%; }
  .message-group.user .bubble-col { align-items: flex-end; }
  .bubble { padding: 11px 15px; border-radius: var(--radius-md); font-size: 14.5px; line-height: 1.55; white-space: pre-wrap; word-wrap: break-word; box-shadow: var(--shadow-sm); }
  .message-group.user .bubble { background: var(--user-bubble); color: #fff; border-bottom-right-radius: 6px; }
  .message-group.assistant .bubble { background: var(--assistant-bubble); color: var(--text); border: 1px solid var(--border); border-bottom-left-radius: 6px; }
  .message-group.assistant .bubble.error { border-color: var(--danger); color: var(--danger); }
  .msg-time { font-size: 10.5px; color: var(--text-faint); margin-top: 5px; padding: 0 4px; }
  .typing-dots { display: inline-flex; align-items: center; gap: 4px; padding: 13px 16px; background: var(--assistant-bubble); border: 1px solid var(--border); border-radius: var(--radius-md); border-bottom-left-radius: 6px; }
  .typing-dots span { width: 6px; height: 6px; border-radius: 50%; background: var(--text-faint); animation: bounce 1.1s infinite ease-in-out; }
  .typing-dots span:nth-child(2) { animation-delay: .15s; }
  .typing-dots span:nth-child(3) { animation-delay: .3s; }
  .composer { padding: 12px 24px 18px; flex-shrink: 0; }
  .composer-inner { max-width: 760px; margin: 0 auto; display: flex; align-items: flex-end; gap: 10px; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 8px 8px 8px 18px; box-shadow: var(--shadow-md); transition: border-color .2s var(--ease), box-shadow .2s var(--ease); }
  .composer-inner:focus-within { border-color: var(--accent); box-shadow: 0 0 0 4px var(--accent-soft), var(--shadow-md); }
  #messageInput { flex: 1; border: none; outline: none; background: none; resize: none; max-height: 200px; font-size: 14.5px; line-height: 1.5; padding: 8px 0; color: var(--text); }
  #messageInput::placeholder { color: var(--text-faint); }
  .send-btn { width: 38px; height: 38px; flex-shrink: 0; border-radius: 12px; background: var(--accent-grad); color: #fff; display: flex; align-items: center; justify-content: center; box-shadow: var(--shadow-sm); transition: transform .18s var(--ease), opacity .18s var(--ease); }
  .send-btn:disabled { opacity: .35; cursor: default; }
  .send-btn:not(:disabled):hover { transform: scale(1.06); }
  .composer-hint { text-align: center; font-size: 11px; color: var(--text-faint); margin-top: 8px; }
  .chat-list::-webkit-scrollbar, .messages::-webkit-scrollbar { width: 8px; }
  .chat-list::-webkit-scrollbar-thumb, .messages::-webkit-scrollbar-thumb { background: var(--border); border-radius: 8px; }
  @keyframes msgIn { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes itemIn { from { opacity: 0; transform: translateX(-6px); } to { opacity: 1; transform: translateX(0); } }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes bounce { 0%,60%,100% { transform: translateY(0); opacity: .5; } 30% { transform: translateY(-4px); opacity: 1; } }
  .sidebar-scrim { display: none; }
  @media (max-width: 880px) {
    .app { grid-template-columns: 1fr; }
    .sidebar { position: fixed; inset: 0 auto 0 0; width: min(var(--sidebar-width), 84vw); z-index: 30; transform: translateX(-100%); transition: transform .3s var(--ease); box-shadow: var(--shadow-lg); }
    .app.sidebar-open .sidebar { transform: translateX(0); }
    .sidebar-scrim { display: block; position: fixed; inset: 0; background: rgba(10,10,16,.45); opacity: 0; pointer-events: none; transition: opacity .3s var(--ease); z-index: 20; }
    .app.sidebar-open .sidebar-scrim { opacity: 1; pointer-events: auto; }
    #openSidebarBtn { display: flex; }
    .bubble-col { max-width: 88%; }
  }
  @media (min-width: 881px) { #collapseSidebarBtn { display: none; } }
</style>
</head>
<body>
  <div class="app" id="app">
    <div class="sidebar-scrim" id="sidebarScrim"></div>
    <aside class="sidebar" id="sidebar">
      <div class="sidebar-header">
        <div class="brand"><span class="brand-mark">N</span><span>Nado</span></div>
        <button class="icon-btn" id="collapseSidebarBtn" aria-label="Close sidebar">
          <svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12" stroke-width="2" stroke-linecap="round"/></svg>
        </button>
      </div>
      <button class="new-chat-btn" id="newChatBtn">
        <svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" stroke-width="2" stroke-linecap="round"/></svg>
        <span>New chat</span>
      </button>
      <div class="sidebar-search">
        <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7" stroke-width="2"/><path d="m21 21-4.3-4.3" stroke-width="2" stroke-linecap="round"/></svg>
        <input type="text" id="searchInput" placeholder="Search chats" autocomplete="off">
      </div>
      <nav class="chat-list" id="chatList">
        <div class="empty-history" id="emptyHistory" hidden><p>No chats yet</p><span>Start a new conversation to see it here</span></div>
      </nav>
      <div class="sidebar-footer">
        <button class="theme-toggle" id="themeToggle">
          <svg class="icon-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4" stroke-width="2"/><path stroke-width="2" stroke-linecap="round" d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
          <svg class="icon-moon" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8Z" stroke-width="2" stroke-linejoin="round"/></svg>
          <span id="themeToggleLabel">Light mode</span>
        </button>
      </div>
    </aside>
    <main class="main">
      <header class="topbar">
        <button class="icon-btn" id="openSidebarBtn" aria-label="Open sidebar">
          <svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16" stroke-width="2" stroke-linecap="round"/></svg>
        </button>
        <div class="chat-title-wrap"><h1 class="chat-title" id="chatTitle">Nado</h1></div>
        <button class="icon-btn danger" id="deleteChatBtn" aria-label="Delete chat" hidden>
          <svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
      </header>
      <section class="messages" id="messages">
        <div class="welcome" id="welcome">
          <div class="welcome-mark">N</div>
          <h2>Welcome to Nado</h2>
          <p>Start a new conversation and it'll show up in your history on the left.</p>
          <div class="suggestions">
            <button class="suggestion-chip" data-prompt="Give me three ideas for a weekend project.">Weekend project ideas</button>
            <button class="suggestion-chip" data-prompt="Explain quantum computing simply.">Explain quantum computing</button>
            <button class="suggestion-chip" data-prompt="Draft a friendly email asking for feedback.">Draft a feedback email</button>
          </div>
        </div>
      </section>
      <form class="composer" id="composerForm">
        <div class="composer-inner">
          <textarea id="messageInput" rows="1" placeholder="Message Nado..."></textarea>
          <button type="submit" class="send-btn" id="sendBtn" aria-label="Send" disabled>
            <svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
        </div>
        <div class="composer-hint">Enter to send &middot; Shift+Enter for a new line</div>
      </form>
    </main>
  </div>
<script>
(() => {
  const appEl = document.getElementById('app');
  const chatList = document.getElementById('chatList');
  const emptyHistory = document.getElementById('emptyHistory');
  const messagesEl = document.getElementById('messages');
  const welcomeEl = document.getElementById('welcome');
  const chatTitleEl = document.getElementById('chatTitle');
  const deleteChatBtn = document.getElementById('deleteChatBtn');
  const composerForm = document.getElementById('composerForm');
  const messageInput = document.getElementById('messageInput');
  const sendBtn = document.getElementById('sendBtn');
  const newChatBtn = document.getElementById('newChatBtn');
  const searchInput = document.getElementById('searchInput');
  const themeToggle = document.getElementById('themeToggle');
  const themeToggleLabel = document.getElementById('themeToggleLabel');
  const openSidebarBtn = document.getElementById('openSidebarBtn');
  const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
  const sidebarScrim = document.getElementById('sidebarScrim');

  let chats = [];
  let activeChatId = null;
  let isSending = false;

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    themeToggleLabel.textContent = theme === 'dark' ? 'Light mode' : 'Dark mode';
    localStorage.setItem('nado-theme', theme);
  }
  function initTheme() {
    const saved = localStorage.getItem('nado-theme');
    applyTheme(saved || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
  }
  themeToggle.addEventListener('click', () => {
    applyTheme(document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
  });

  function openSidebar() { appEl.classList.add('sidebar-open'); }
  function closeSidebar() { appEl.classList.remove('sidebar-open'); }
  openSidebarBtn.addEventListener('click', openSidebar);
  collapseSidebarBtn.addEventListener('click', closeSidebar);
  sidebarScrim.addEventListener('click', closeSidebar);

  function timeAgo(iso) {
    const diffMin = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (diffMin < 1) return 'Just now';
    if (diffMin < 60) return diffMin + 'm ago';
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return diffHr + 'h ago';
    const diffDay = Math.floor(diffHr / 24);
    if (diffDay < 7) return diffDay + 'd ago';
    return new Date(iso).toLocaleDateString();
  }
  function formatClock(iso) { return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
  function escapeHtml(str) { const d = document.createElement('div'); d.textContent = str; return d.innerHTML; }

  async function api(url, options = {}) {
    const res = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...options });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || ('Request failed (' + res.status + ')'));
    }
    if (res.status === 204) return null;
    return res.json();
  }

  function renderChatList() {
    const query = searchInput.value.trim().toLowerCase();
    const filtered = chats.filter(c => c.title.toLowerCase().includes(query));
    chatList.querySelectorAll('.chat-item').forEach(el => el.remove());
    emptyHistory.hidden = chats.length > 0;

    filtered.forEach((chat, idx) => {
      const item = document.createElement('div');
      item.className = 'chat-item' + (chat.id === activeChatId ? ' active' : '');
      item.dataset.id = chat.id;
      item.style.animationDelay = (Math.min(idx, 8) * 0.03) + 's';
      item.innerHTML = `
        <div class="chat-item-icon"><svg viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="chat-item-body">
          <div class="chat-item-title">${escapeHtml(chat.title)}</div>
          <div class="chat-item-meta">${timeAgo(chat.updated_at)}</div>
        </div>
        <div class="chat-item-actions">
          <button class="rename" aria-label="Rename"><svg viewBox="0 0 24 24"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
          <button class="delete" aria-label="Delete"><svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
        </div>`;
      item.addEventListener('click', (e) => {
        if (e.target.closest('.chat-item-actions')) return;
        selectChat(chat.id);
        closeSidebar();
      });
      item.querySelector('.delete').addEventListener('click', (e) => { e.stopPropagation(); handleDeleteChat(chat.id); });
      item.querySelector('.rename').addEventListener('click', (e) => { e.stopPropagation(); startRename(item, chat); });
      chatList.appendChild(item);
    });
  }

  function startRename(item, chat) {
    const titleEl = item.querySelector('.chat-item-title');
    const original = chat.title;
    titleEl.innerHTML = `<input type="text" value="${escapeHtml(original)}" maxlength="60">`;
    const input = titleEl.querySelector('input');
    input.focus(); input.select();
    const commit = async () => {
      const value = input.value.trim();
      if (value && value !== original) {
        try {
          const updated = await api(`/api/chats/${chat.id}`, { method: 'PATCH', body: JSON.stringify({ title: value }) });
          chat.title = updated.title;
          if (chat.id === activeChatId) chatTitleEl.textContent = updated.title;
        } catch (err) { console.error(err); }
      }
      renderChatList();
    };
    input.addEventListener('blur', commit);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
      if (e.key === 'Escape') { e.preventDefault(); renderChatList(); }
    });
  }

  async function handleDeleteChat(chatId) {
    const wasActive = chatId === activeChatId;
    try {
      await api(`/api/chats/${chatId}`, { method: 'DELETE' });
      chats = chats.filter(c => c.id !== chatId);
      renderChatList();
      if (wasActive) { activeChatId = null; showWelcome(); }
    } catch (err) { console.error(err); }
  }

  function showWelcome() {
    messagesEl.innerHTML = '';
    messagesEl.appendChild(welcomeEl);
    welcomeEl.hidden = false;
    chatTitleEl.textContent = 'Nado';
    deleteChatBtn.hidden = true;
    renderChatList();
  }

  function renderMessageBubble(message) {
    const group = document.createElement('div');
    group.className = `message-group ${message.role}`;
    const isUser = message.role === 'user';
    group.innerHTML = `
      <div class="avatar">${isUser ? 'You' : 'N'}</div>
      <div class="bubble-col">
        <div class="bubble${message.error ? ' error' : ''}"></div>
        <div class="msg-time">${formatClock(message.timestamp || new Date().toISOString())}</div>
      </div>`;
    group.querySelector('.bubble').textContent = message.content;
    return group;
  }

  function renderMessages(messages) {
    messagesEl.innerHTML = '';
    if (!messages.length) { messagesEl.appendChild(welcomeEl); welcomeEl.hidden = false; return; }
    messages.forEach(msg => messagesEl.appendChild(renderMessageBubble(msg)));
    scrollToBottom();
  }

  function scrollToBottom() { requestAnimationFrame(() => { messagesEl.scrollTop = messagesEl.scrollHeight; }); }

  function showTypingIndicator() {
    const row = document.createElement('div');
    row.className = 'message-group assistant';
    row.id = 'typingRow';
    row.innerHTML = `<div class="avatar">N</div><div class="bubble-col"><div class="typing-dots"><span></span><span></span><span></span></div></div>`;
    messagesEl.appendChild(row);
    scrollToBottom();
  }
  function removeTypingIndicator() { const row = document.getElementById('typingRow'); if (row) row.remove(); }

  async function selectChat(chatId) {
    activeChatId = chatId;
    renderChatList();
    deleteChatBtn.hidden = false;
    try {
      const chat = await api(`/api/chats/${chatId}`);
      chatTitleEl.textContent = chat.title;
      renderMessages(chat.messages);
    } catch (err) { console.error(err); }
  }

  async function loadChats() { chats = await api('/api/chats'); renderChatList(); }

  async function createNewChat() { activeChatId = null; showWelcome(); closeSidebar(); messageInput.focus(); }
  newChatBtn.addEventListener('click', createNewChat);
  deleteChatBtn.addEventListener('click', () => { if (activeChatId) handleDeleteChat(activeChatId); });
  searchInput.addEventListener('input', renderChatList);

  function autoResize() { messageInput.style.height = 'auto'; messageInput.style.height = Math.min(messageInput.scrollHeight, 200) + 'px'; }
  function updateSendState() { sendBtn.disabled = !messageInput.value.trim() || isSending; }
  messageInput.addEventListener('input', () => { autoResize(); updateSendState(); });
  messageInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); composerForm.requestSubmit(); }
  });
  document.querySelectorAll('.suggestion-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      messageInput.value = chip.dataset.prompt;
      autoResize(); updateSendState();
      composerForm.requestSubmit();
    });
  });

  composerForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const content = messageInput.value.trim();
    if (!content || isSending) return;
    isSending = true;
    messageInput.value = ''; autoResize(); updateSendState();

    try {
      let chatId = activeChatId;
      if (!chatId) {
        const chat = await api('/api/chats', { method: 'POST', body: JSON.stringify({}) });
        chats.unshift(chat);
        activeChatId = chat.id; chatId = chat.id;
        welcomeEl.hidden = true;
        messagesEl.innerHTML = '';
        deleteChatBtn.hidden = false;
      }
      messagesEl.appendChild(renderMessageBubble({ role: 'user', content, timestamp: new Date().toISOString() }));
      scrollToBottom();
      showTypingIndicator();

      const result = await api(`/api/chats/${chatId}/messages`, { method: 'POST', body: JSON.stringify({ content }) });
      removeTypingIndicator();

      if (result.error) {
        messagesEl.appendChild(renderMessageBubble({ role: 'assistant', content: result.error, error: true, timestamp: new Date().toISOString() }));
      } else {
        messagesEl.appendChild(renderMessageBubble(result.assistant_message));
        chatTitleEl.textContent = result.title;
        const chatRef = chats.find(c => c.id === chatId);
        if (chatRef) {
          chatRef.title = result.title;
          chatRef.updated_at = new Date().toISOString();
          chats = [chatRef, ...chats.filter(c => c.id !== chatId)];
        }
        renderChatList();
      }
      scrollToBottom();
    } catch (err) {
      console.error(err);
      removeTypingIndicator();
    } finally {
      isSending = false;
      updateSendState();
      messageInput.focus();
    }
  });

  initTheme();
  loadChats().then(() => showWelcome());
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template_string(HTML)


@app.route("/api/chats", methods=["GET"])
def list_chats():
    uid = _user_id()
    with _lock:
        db = _load_db()
        chats = _user_chats(db, uid)
    ordered = sorted(chats.values(), key=lambda c: c["updated_at"], reverse=True)
    return jsonify([_chat_summary(c) for c in ordered])


@app.route("/api/chats", methods=["POST"])
def create_chat():
    uid = _user_id()
    chat = {
        "id": uuid.uuid4().hex,
        "title": "New chat",
        "created_at": _now(),
        "updated_at": _now(),
        "messages": [],
    }
    with _lock:
        db = _load_db()
        _user_chats(db, uid)[chat["id"]] = chat
        _save_db(db)
    return jsonify(chat), 201


@app.route("/api/chats/<chat_id>", methods=["GET"])
def get_chat(chat_id):
    uid = _user_id()
    with _lock:
        db = _load_db()
        chat = _user_chats(db, uid).get(chat_id)
    if not chat:
        return jsonify({"error": "Chat not found"}), 404
    return jsonify(chat)


@app.route("/api/chats/<chat_id>", methods=["PATCH"])
def rename_chat(chat_id):
    uid = _user_id()
    title = (request.get_json(silent=True) or {}).get("title", "").strip()
    if not title:
        return jsonify({"error": "Title is required"}), 400
    with _lock:
        db = _load_db()
        chat = _user_chats(db, uid).get(chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404
        chat["title"] = title[:60]
        chat["updated_at"] = _now()
        _save_db(db)
    return jsonify(_chat_summary(chat))


@app.route("/api/chats/<chat_id>", methods=["DELETE"])
def delete_chat(chat_id):
    uid = _user_id()
    with _lock:
        db = _load_db()
        chats = _user_chats(db, uid)
        if chat_id not in chats:
            return jsonify({"error": "Chat not found"}), 404
        del chats[chat_id]
        _save_db(db)
    return "", 204


@app.route("/api/chats/<chat_id>/messages", methods=["POST"])
def post_message(chat_id):
    uid = _user_id()
    content = (request.get_json(silent=True) or {}).get("content", "").strip()
    if not content:
        return jsonify({"error": "Message content is required"}), 400

    with _lock:
        db = _load_db()
        chat = _user_chats(db, uid).get(chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404

        is_first_message = len(chat["messages"]) == 0
        chat["messages"].append({"role": "user", "content": content, "timestamp": _now()})
        if is_first_message:
            chat["title"] = _make_title(content)

        api_history = [{"role": m["role"], "content": m["content"]} for m in chat["messages"]]
        _save_db(db)

    reply, error = _ask_claude(api_history)

    with _lock:
        db = _load_db()
        chat = _user_chats(db, uid).get(chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404
        if error:
            _save_db(db)
            return jsonify({"error": error})
        assistant_message = {"role": "assistant", "content": reply, "timestamp": _now()}
        chat["messages"].append(assistant_message)
        chat["updated_at"] = _now()
        _save_db(db)

    return jsonify({"assistant_message": assistant_message, "title": chat["title"]})


if __name__ == "__main__":
    # debug=True auto-reloads on save, which is handy while you're editing over
    # SSH/Termux. Turn it off (or run behind gunicorn) once this is live.
    app.run(host="0.0.0.0", port=5000, debug=True)
