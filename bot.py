import html
import http.client
import json
import os
import random
import re
import string
import threading
import time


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

ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "").strip()
TICKETS_FILE = "tickets.json"

# Per-user conversation state: chat_id -> {"step": ..., "data": {...}}
SESSIONS = {}
FILE_LOCK = threading.Lock()
THREAD_LOCAL = threading.local()


def _get_conn():
    conn = getattr(THREAD_LOCAL, "conn", None)
    if conn is None:
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=35)
        THREAD_LOCAL.conn = conn
    return conn


def api_call(method, payload=None):
    path = f"/bot{BOT_TOKEN}/{method}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json", "Connection": "keep-alive"} if body else {"Connection": "keep-alive"}
    for attempt in range(2):
        conn = _get_conn()
        try:
            conn.request("POST" if body else "GET", path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            if not data.get("ok") and attempt == 0:
                print(f"Telegram API {method} warning: {raw}", flush=True)
            return data
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            THREAD_LOCAL.conn = None
            if attempt == 1:
                raise


def send_message(chat_id, text, reply_markup=None, parse_mode="HTML"):
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        res = api_call("sendMessage", payload)
        if not res.get("ok") and parse_mode:
            payload.pop("parse_mode", None)
            res = api_call("sendMessage", payload)
        return res
    except Exception as e:
        print(f"sendMessage error for {chat_id}: {e}", flush=True)


def send_photo(chat_id, photo_file_id, caption, reply_markup=None, parse_mode="HTML"):
    payload = {
        "chat_id": chat_id,
        "photo": photo_file_id,
        "caption": caption,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        res = api_call("sendPhoto", payload)
        if not res.get("ok") and parse_mode:
            payload.pop("parse_mode", None)
            res = api_call("sendPhoto", payload)
        return res
    except Exception as e:
        print(f"sendPhoto error for {chat_id}: {e}", flush=True)


def main_menu_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "💳 Deposit Not Received", "callback_data": "issue_deposit"}],
            [{"text": "💸 Withdrawal Not Received", "callback_data": "issue_withdraw"}],
            [{"text": "💬 Send a Message / Concern", "callback_data": "issue_message"}],
            [{"text": "🌐 Official BDG Links", "callback_data": "official_links"}],
        ]
    }


def after_utr_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "💬 Write Message / Concern", "callback_data": "msg_after_utr"}],
            [{"text": "⏭️ Skip & Submit Ticket", "callback_data": "skip_details"}],
        ]
    }


def save_ticket(ticket):
    with FILE_LOCK:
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


def start_message_flow(chat_id):
    SESSIONS[chat_id] = {
        "step": "concern_message",
        "data": {"type": "message"},
    }
    send_message(
        chat_id,
        "💬 <b>Send Your Message / Concern</b>\n\n"
        "Please write your concern clearly in your own words "
        "(you can also include your Game UID or attach a screenshot).\n"
        "<i>(Type /cancel anytime to go back)</i>",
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
        if arg == "message":
            start_message_flow(chat_id)
            return
        SESSIONS.pop(chat_id, None)
        name = html.escape(user.get("first_name", "Player"))
        send_message(
            chat_id,
            f"👋 Welcome <b>{name}</b> to <b>BDG Official Support Bot</b>!\n\n"
            "Select an option below to submit your Deposit or Withdrawal ticket.\n"
            "⏱ Most tickets are resolved within <b>3–10 minutes</b>.",
            reply_markup=main_menu_keyboard(),
        )
        return

    if text == "/myid":
        send_message(chat_id, f"🆔 Your Telegram Chat ID is: <code>{chat_id}</code>")
        return

    if text == "/cancel":
        SESSIONS.pop(chat_id, None)
        send_message(
            chat_id,
            "❌ Cancelled. Choose an option below:",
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
            "📎 Would you like to add a <b>message / concern</b> or <b>screenshot</b>?\n\n"
            "Tap a button below, or send your message / screenshot directly:",
            reply_markup=after_utr_keyboard(),
        )
    elif step in ("details", "concern_message"):
        data["details"] = "" if text.lower() == "skip" else text
        finalize_ticket(chat_id, user, data)


def admin_ticket_keyboard(ticket_id, user_chat_id):
    return {
        "inline_keyboard": [
            [
                {"text": "✅ Resolved", "callback_data": f"ack_ok|{ticket_id}|{user_chat_id}"},
                {"text": "⏳ Processing", "callback_data": f"ack_proc|{ticket_id}|{user_chat_id}"},
            ],
            [
                {"text": "❌ Invalid UTR / Rejected", "callback_data": f"ack_rej|{ticket_id}|{user_chat_id}"},
            ],
        ]
    }


def _forward_to_admin(ticket_id, chat_id, user, full_name, data, issue_label, created_at):
    if not ADMIN_CHAT_ID:
        return
    safe_name = html.escape(full_name)
    user_link = f'<a href="tg://user?id={chat_id}">{safe_name}</a>'
    uname = f"@{html.escape(user['username'])}" if user.get("username") else "Not set"
    if data.get("type") == "message":
        admin_text = (
            f"💬 <b>New BDG User Message</b>\n\n"
            f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
            f"👤 <b>User:</b> {user_link}\n"
            f"🆔 <b>Telegram User ID:</b> <code>{chat_id}</code>\n"
            f"📛 <b>Username:</b> {uname}\n"
            f"📝 <b>Message:</b> {html.escape(data.get('details') or '-')}\n"
            f"🕒 <b>Time:</b> {created_at}\n\n"
            f"💡 <i>Reply to this message or tap a button below to respond.</i>"
        )
    else:
        admin_text = (
            f"📩 <b>New BDG Ticket</b>\n\n"
            f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
            f"📌 <b>Issue:</b> {issue_label}\n"
            f"👤 <b>User:</b> {user_link}\n"
            f"🆔 <b>Telegram User ID:</b> <code>{chat_id}</code>\n"
            f"📛 <b>Username:</b> {uname}\n"
            f"🎮 <b>Game UID:</b> <code>{html.escape(str(data.get('uid')))}</code>\n"
            f"💰 <b>Amount:</b> ₹{html.escape(str(data.get('amount')))}\n"
            f"🔢 <b>Reference:</b> <code>{html.escape(str(data.get('reference')))}</code>\n"
            f"📝 <b>Message / Details:</b> {html.escape(data.get('details') or '-')}\n"
            f"🕒 <b>Time:</b> {created_at}\n\n"
            f"💡 <i>Reply to this message or tap a button below to notify the user.</i>"
        )
    kb = admin_ticket_keyboard(ticket_id, chat_id)
    if data.get("photo_file_id"):
        send_photo(ADMIN_CHAT_ID, data["photo_file_id"], admin_text, reply_markup=kb)
    else:
        send_message(ADMIN_CHAT_ID, admin_text, reply_markup=kb)


def finalize_ticket(chat_id, user, data):
    ticket_id = gen_ticket_id()
    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or "Player"
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    record = {
        "ticket_id": ticket_id,
        "chat_id": chat_id,
        "name": full_name,
        "username": user.get("username", ""),
        "type": data.get("type"),
        "uid": data.get("uid"),
        "amount": data.get("amount"),
        "reference": data.get("reference"),
        "details": data.get("details", ""),
        "created_at": created_at,
    }
    SESSIONS.pop(chat_id, None)

    if data.get("type") == "message":
        issue_label = "General Message / Concern"
        send_message(
            chat_id,
            f"✅ <b>Message Sent to BDG Support!</b>\n\n"
            f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
            f"📝 <b>Your Message:</b> {html.escape(data.get('details') or '-')}\n\n"
            "⏳ Our team will review your message and reply shortly.",
            reply_markup=main_menu_keyboard(),
        )
    else:
        issue_label = "Deposit Not Received" if data["type"] == "deposit" else "Withdrawal Not Received"
        msg_line = f"\n📝 <b>Message:</b> {html.escape(data.get('details'))}" if data.get("details") else ""
        send_message(
            chat_id,
            f"✅ <b>Ticket Submitted Successfully!</b>\n\n"
            f"🎫 <b>Ticket ID:</b> <code>{ticket_id}</code>\n"
            f"📌 <b>Issue:</b> {issue_label}\n"
            f"🆔 <b>User ID:</b> <code>{html.escape(str(data.get('uid')))}</code>\n"
            f"💰 <b>Amount:</b> ₹{html.escape(str(data.get('amount')))}\n"
            f"🔢 <b>Reference:</b> <code>{html.escape(str(data.get('reference')))}</code>"
            f"{msg_line}\n\n"
            "⏳ Our team is reviewing your request. Most tickets are solved in <b>3–10 minutes</b>.",
            reply_markup=main_menu_keyboard(),
        )

    threading.Thread(target=save_ticket, args=(record,), daemon=True).start()
    threading.Thread(
        target=_forward_to_admin,
        args=(ticket_id, chat_id, user, full_name, data, issue_label, created_at),
        daemon=True,
    ).start()


def handle_admin_reply(msg):
    chat_id = msg["chat"]["id"]
    if str(chat_id) != ADMIN_CHAT_ID:
        return False

    text = msg.get("text", "").strip()
    if text.startswith("/reply "):
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or not parts[1].lstrip("-").isdigit():
            send_message(chat_id, "Usage: <code>/reply &lt;chat_id&gt; &lt;message&gt;</code>")
            return True
        target_id = int(parts[1])
        body = parts[2]
        send_message(target_id, f"💬 <b>BDG Support Reply:</b>\n\n{html.escape(body)}")
        send_message(chat_id, f"✅ Reply sent to <code>{target_id}</code>.")
        return True

    replied = msg.get("reply_to_message")
    if replied:
        src = replied.get("text") or replied.get("caption") or ""
        m_cid = re.search(r"(?:Telegram User ID|Chat ID):\s*(\d+)", src)
        m_tid = re.search(r"Ticket ID:\s*(BDG-[A-Z0-9]+)", src)
        if m_cid:
            target_id = int(m_cid.group(1))
            tid = m_tid.group(1) if m_tid else "Support"
            if "photo" in msg:
                cap = msg.get("caption", "")
                caption = f"💬 <b>Support Reply ({tid}):</b>" + (f"\n\n{html.escape(cap)}" if cap else "")
                send_photo(target_id, msg["photo"][-1]["file_id"], caption)
            elif text:
                send_message(target_id, f"💬 <b>Support Reply ({tid}):</b>\n\n{html.escape(text)}")
            send_message(chat_id, f"✅ Reply sent to user (<code>{target_id}</code>) for <code>{tid}</code>.")
            return True
    return False


def _answer_cb_async(cb_id):
    try:
        api_call("answerCallbackQuery", {"callback_query_id": cb_id})
    except Exception:
        pass


def handle_callback(cb):
    cb_id = cb["id"]
    threading.Thread(target=_answer_cb_async, args=(cb_id,), daemon=True).start()

    msg = cb.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    user = cb.get("from", {})
    data = cb.get("data", "")

    if not chat_id:
        return
    if data == "issue_deposit":
        start_issue_flow(chat_id, "deposit")
    elif data == "issue_withdraw":
        start_issue_flow(chat_id, "withdraw")
    elif data == "issue_message":
        start_message_flow(chat_id)
    elif data == "msg_after_utr":
        sess = SESSIONS.get(chat_id)
        if sess and sess.get("step") == "details":
            send_message(
                chat_id,
                "💬 Please write your <b>message / concern</b> clearly in your own words (or send a screenshot):",
            )
        else:
            start_message_flow(chat_id)
    elif data == "skip_details":
        sess = SESSIONS.get(chat_id)
        if sess and sess.get("step") == "details":
            sess["data"]["details"] = ""
            finalize_ticket(chat_id, user, sess["data"])
    elif data.startswith(("ack_ok|", "ack_proc|", "ack_rej|")) and str(chat_id) == ADMIN_CHAT_ID:
        action, ticket_id, target_str = data.split("|", 2)
        target_id = int(target_str)
        if action == "ack_ok":
            user_msg = f"✅ <b>Ticket {ticket_id} Resolved!</b>\n\nYour Deposit / Withdrawal request has been processed and credited. Thank you for playing on <b>BDG</b>!"
            status_label = "Resolved ✅"
        elif action == "ack_proc":
            user_msg = f"⏳ <b>Ticket {ticket_id} In Progress</b>\n\nOur team is verifying your transaction with the payment gateway. Please allow a few more minutes."
            status_label = "Processing ⏳"
        else:
            user_msg = f"❌ <b>Ticket {ticket_id} Update</b>\n\nWe could not verify the UTR / Order number provided. Please double-check your details and submit a new ticket with a clear screenshot."
            status_label = "Rejected ❌"
        send_message(target_id, user_msg)
        send_message(chat_id, f"📣 Sent <b>{status_label}</b> update to user <code>{target_id}</code> for <code>{ticket_id}</code>.")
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
    print(f"BDG Support Bot running as @{bot_user} ...", flush=True)
    offset = 0
    while True:
        try:
            res = api_call("getUpdates", {"offset": offset, "timeout": 25})
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                if "callback_query" in upd:
                    threading.Thread(target=handle_callback, args=(upd["callback_query"],), daemon=True).start()
                elif "message" in upd:
                    msg = upd["message"]
                    if handle_admin_reply(msg):
                        continue
                    chat_id = msg["chat"]["id"]
                    user = msg.get("from", {})
                    if "text" in msg:
                        threading.Thread(target=handle_text, args=(chat_id, user, msg["text"]), daemon=True).start()
                    elif "photo" in msg and chat_id in SESSIONS and SESSIONS[chat_id]["step"] in ("details", "concern_message"):
                        data = SESSIONS[chat_id]["data"]
                        data["photo_file_id"] = msg["photo"][-1]["file_id"]
                        data["details"] = f"[Photo attached] {msg.get('caption', '')}".strip()
                        threading.Thread(target=finalize_ticket, args=(chat_id, user, data), daemon=True).start()
        except Exception as e:
            print("Loop error, retrying in 2s:", e, flush=True)
            time.sleep(2)


if __name__ == "__main__":
    main()
