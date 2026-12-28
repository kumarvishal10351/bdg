import json
import os
import random
import string
import time
import urllib.error
import urllib.parse
import urllib.request


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN is missing. Set it in .env or environment variables.")

API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "").strip()
TICKETS_FILE = "tickets.json"

# Per-user conversation state: chat_id -> {"step": ..., "data": {...}}
SESSIONS = {}


def api_call(method, payload=None, timeout=35):
    url = f"{API_BASE}/{method}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_message(chat_id, text, reply_markup=None, parse_mode="HTML"):
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        return api_call("sendMessage", payload)
    except Exception as e:
        print(f"sendMessage error for {chat_id}: {e}")


def send_photo(chat_id, photo_file_id, caption, parse_mode="HTML"):
    payload = {
        "chat_id": chat_id,
        "photo": photo_file_id,
        "caption": caption,
        "parse_mode": parse_mode,
    }
    try:
        return api_call("sendPhoto", payload)
    except Exception as e:
        print(f"sendPhoto error for {chat_id}: {e}")


def main_menu_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "💳 Deposit Not Received", "callback_data": "issue_deposit"}],
            [{"text": "💸 Withdrawal Not Received", "callback_data": "issue_withdraw"}],
            [{"text": "🌐 Official BDG Links", "callback_data": "official_links"}],
        ]
    }


def save_ticket(ticket):
    tickets = []
    if os.path.exists(TICKETS_FILE):
        try:
            with open(TICKETS_FILE, "r", encoding="utf-8") as f:
                tickets = json.load(f)
        except Exception:
            tickets = []
    tickets.append(ticket)
    with open(TICKETS_FILE, "w", encoding="utf-8") as f:
        json.dump(tickets, f, indent=2, ensure_ascii=False)


def gen_ticket_id():
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return f"BDG-{suffix}"


def start_issue_flow(chat_id, issue_type):
    SESSIONS[chat_id] = {
        "step": "uid",
        "data": {"type": issue_type},
    }
    label = "Deposit Not Received" if issue_type == "deposit" else "Withdrawal Not Received"
    send_message(
        chat_id,
        f"🎫 <b>{label}</b>\n\n"
        "Please enter your <b>BDG Game User ID (UID)</b>:\n"
        "<i>(Type /cancel anytime to restart)</i>",
    )


def handle_text(chat_id, user, text):
    text = text.strip()
    if text.startswith("/start"):
        parts = text.split(maxsplit=1)
        arg = parts[1].strip().lower() if len(parts) > 1 else ""
        if arg == "deposit":
            start_issue_flow(chat_id, "deposit")
            return
        if arg == "withdraw":
            start_issue_flow(chat_id, "withdraw")
            return
        SESSIONS.pop(chat_id, None)
        name = user.get("first_name", "Player")
        send_message(
            chat_id,
            f"👋 Welcome <b>{name}</b> to <b>BDG Official Support Bot</b>!\n\n"
            "Select an option below to submit your Deposit or Withdrawal ticket.\n"
            "⏱ Most tickets are resolved within <b>3–10 minutes</b>.",
            reply_markup=main_menu_keyboard(),
        )
        return

    if text == "/cancel":
        SESSIONS.pop(chat_id, None)
        send_message(
            chat_id,
            "❌ Ticket cancelled. Choose an option below:",
            reply_markup=main_menu_keyboard(),
        )
        return

    sess = SESSIONS.get(chat_id)
    if not sess:
        send_message(
            chat_id,
            "Please choose an option below to get started:",
            reply_markup=main_menu_keyboard(),
        )
        return

    step = sess["step"]
    data = sess["data"]

    if step == "uid":
        data["uid"] = text
        sess["step"] = "amount"
        send_message(chat_id, "💰 Enter the <b>Amount (₹)</b>:")
    elif step == "amount":
        data["amount"] = text
        sess["step"] = "utr"
        prompt = (
            "🔢 Enter your <b>12-digit UTR / Reference Number</b> (or Order ID):"
            if data["type"] == "deposit"
            else "🔢 Enter your <b>Withdrawal Order Number</b>:"
        )
        send_message(chat_id, prompt)
    elif step == "utr":
        data["reference"] = text
        sess["step"] = "details"
        send_message(
            chat_id,
            "📎 Send a <b>Screenshot</b> or type any extra details (or send <code>skip</code>):",
        )
    elif step == "details":
        data["details"] = "" if text.lower() == "skip" else text
        finalize_ticket(chat_id, user, data)


def finalize_ticket(chat_id, user, data):
    ticket_id = gen_ticket_id()
    record = {
        "ticket_id": ticket_id,
        "chat_id": chat_id,
        "username": user.get("username", ""),
        "type": data.get("type"),
        "uid": data.get("uid"),
        "amount": data.get("amount"),
        "reference": data.get("reference"),
        "details": data.get("details", ""),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_ticket(record)
    SESSIONS.pop(chat_id, None)

    issue_label = "Deposit Not Received" if data["type"] == "deposit" else "Withdrawal Not Received"
    send_message(
        chat_id,
        f"✅ <b>Ticket Submitted Successfully!</b>\n\n"
        f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
        f"📌 <b>Issue:</b> {issue_label}\n"
        f"🆔 <b>User ID:</b> <code>{data.get('uid')}</code>\n"
        f"💰 <b>Amount:</b> ₹{data.get('amount')}\n"
        f"🔢 <b>Reference:</b> <code>{data.get('reference')}</code>\n\n"
        "⏳ Our team is reviewing your request. Most tickets are solved in <b>3–10 minutes</b>.",
        reply_markup=main_menu_keyboard(),
    )

    if ADMIN_CHAT_ID:
        uname = f"@{user.get('username')}" if user.get("username") else f"ID:{chat_id}"
        admin_text = (
            f"📩 <b>New BDG Ticket</b>\n\n"
            f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
            f"📌 <b>Issue:</b> {issue_label}\n"
            f"👤 <b>From:</b> {uname} (<code>{chat_id}</code>)\n"
            f"🆔 <b>Game UID:</b> <code>{data.get('uid')}</code>\n"
            f"💰 <b>Amount:</b> ₹{data.get('amount')}\n"
            f"🔢 <b>Reference:</b> <code>{data.get('reference')}</code>\n"
            f"📝 <b>Details:</b> {data.get('details') or '-'}\n"
            f"🕒 <b>Time:</b> {record['created_at']}"
        )
        if data.get("photo_file_id"):
            send_photo(ADMIN_CHAT_ID, data["photo_file_id"], admin_text)
        else:
            send_message(ADMIN_CHAT_ID, admin_text)


def handle_callback(cb):
    cb_id = cb["id"]
    msg = cb.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    data = cb.get("data", "")
    try:
        api_call("answerCallbackQuery", {"callback_query_id": cb_id})
    except Exception:
        pass

    if not chat_id:
        return
    if data == "issue_deposit":
        start_issue_flow(chat_id, "deposit")
    elif data == "issue_withdraw":
        start_issue_flow(chat_id, "withdraw")
    elif data == "official_links":
        send_message(
            chat_id,
            "🌐 <b>Official BDG Links</b>\n\n"
            "1️⃣ <b>BDG Game:</b> https://bdg3.cc//#/register?invitationCode=8143320885067\n"
            "2️⃣ <b>BDG WIN:</b> https://bdgwin89.com/#/register?invitationCode=7516816233314",
            reply_markup=main_menu_keyboard(),
        )


def main():
    me = api_call("getMe")
    bot_user = me.get("result", {}).get("username", "unknown")
    print(f"BDG Support Bot running as @{bot_user} ...")
    offset = 0
    while True:
        try:
            res = api_call("getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                if "callback_query" in upd:
                    handle_callback(upd["callback_query"])
                elif "message" in upd:
                    msg = upd["message"]
                    chat_id = msg["chat"]["id"]
                    user = msg.get("from", {})
                    if "text" in msg:
                        handle_text(chat_id, user, msg["text"])
                    elif "photo" in msg and chat_id in SESSIONS and SESSIONS[chat_id]["step"] == "details":
                        data = SESSIONS[chat_id]["data"]
                        data["photo_file_id"] = msg["photo"][-1]["file_id"]
                        data["details"] = f"[Photo attached] {msg.get('caption', '')}".strip()
                        finalize_ticket(chat_id, user, data)
        except urllib.error.URLError as e:
            print("Network error, retrying in 3s:", e)
            time.sleep(3)
        except Exception as e:
            print("Loop error:", e)
            time.sleep(2)


if __name__ == "__main__":
    main()
