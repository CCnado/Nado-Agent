import json
import time
import uuid
import random
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

DATA_FILE = Path(app.instance_path) / "chats.json"
DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
_lock = threading.Lock()


def _now():
    return datetime.utcnow().isoformat() + "Z"


def _load():
    if not DATA_FILE.exists():
        return {"chats": []}
    with DATA_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def _save(data):
    with DATA_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _find_chat(data, chat_id):
    return next((c for c in data["chats"] if c["id"] == chat_id), None)


def _chat_summary(chat):
    return {
        "id": chat["id"],
        "title": chat["title"],
        "created_at": chat["created_at"],
        "updated_at": chat["updated_at"],
        "message_count": len(chat["messages"]),
    }


# A small set of canned responses so the UI has something believable to
# animate against. Swap generate_reply() for a real model call when wiring
# this up to an actual LLM backend.
_REPLY_BANK = [
    "That's an interesting point! Here's how I'd think about it: {echo}",
    "Got it. Based on what you're describing, a good next step would be to break it down further.",
    "I hear you. Let me summarize: {echo}",
    "Sure thing — I can help with that. Could you tell me a bit more about the context?",
    "Here's a quick take: {echo}. Let me know if you'd like me to go deeper.",
    "Thanks for sharing that. A few things stand out to me here.",
]


def generate_reply(message: str) -> str:
    echo = message.strip()
    if len(echo) > 80:
        echo = echo[:77] + "..."
    template = random.choice(_REPLY_BANK)
    return template.format(echo=echo)


def make_title(message: str) -> str:
    title = " ".join(message.strip().split())
    if len(title) > 40:
        title = title[:37] + "..."
    return title or "New chat"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/chats", methods=["GET"])
def list_chats():
    with _lock:
        data = _load()
    chats = sorted(data["chats"], key=lambda c: c["updated_at"], reverse=True)
    return jsonify([_chat_summary(c) for c in chats])


@app.route("/api/chats", methods=["POST"])
def create_chat():
    payload = request.get_json(silent=True) or {}
    title = payload.get("title") or "New chat"
    with _lock:
        data = _load()
        chat = {
            "id": uuid.uuid4().hex,
            "title": title,
            "created_at": _now(),
            "updated_at": _now(),
            "messages": [],
        }
        data["chats"].append(chat)
        _save(data)
    return jsonify(chat), 201


@app.route("/api/chats/<chat_id>", methods=["GET"])
def get_chat(chat_id):
    with _lock:
        data = _load()
        chat = _find_chat(data, chat_id)
    if not chat:
        return jsonify({"error": "Chat not found"}), 404
    return jsonify(chat)


@app.route("/api/chats/<chat_id>", methods=["PATCH"])
def rename_chat(chat_id):
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Title is required"}), 400
    with _lock:
        data = _load()
        chat = _find_chat(data, chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404
        chat["title"] = title[:60]
        chat["updated_at"] = _now()
        _save(data)
    return jsonify(_chat_summary(chat))


@app.route("/api/chats/<chat_id>", methods=["DELETE"])
def delete_chat(chat_id):
    with _lock:
        data = _load()
        chat = _find_chat(data, chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404
        data["chats"] = [c for c in data["chats"] if c["id"] != chat_id]
        _save(data)
    return "", 204


@app.route("/api/chats/<chat_id>/messages", methods=["POST"])
def post_message(chat_id):
    payload = request.get_json(silent=True) or {}
    content = (payload.get("content") or "").strip()
    if not content:
        return jsonify({"error": "Message content is required"}), 400

    with _lock:
        data = _load()
        chat = _find_chat(data, chat_id)
        if not chat:
            return jsonify({"error": "Chat not found"}), 404

        is_first_message = len(chat["messages"]) == 0
        user_message = {
            "id": uuid.uuid4().hex,
            "role": "user",
            "content": content,
            "timestamp": _now(),
        }
        chat["messages"].append(user_message)
        if is_first_message:
            chat["title"] = make_title(content)

        # Small simulated "thinking" delay so the typing indicator on the
        # frontend has something real to wait on.
        time.sleep(random.uniform(0.4, 1.1))

        assistant_message = {
            "id": uuid.uuid4().hex,
            "role": "assistant",
            "content": generate_reply(content),
            "timestamp": _now(),
        }
        chat["messages"].append(assistant_message)
        chat["updated_at"] = _now()
        _save(data)

    return jsonify({
        "user_message": user_message,
        "assistant_message": assistant_message,
        "title": chat["title"],
    })


if __name__ == "__main__":
    app.run(debug=True)
