from http.server import BaseHTTPRequestHandler
import html
import http.client
import json
import os
import random
import re
import string
import threading
import time

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "").strip()
THREAD_LOCAL = threading.local()


def _get_conn():
    conn = getattr(THREAD_LOCAL, "conn", None)
    if conn is None:
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=15)
        THREAD_LOCAL.conn = conn
    return conn


def api_call(method, payload=None):
    if not BOT_TOKEN:
        return {"ok": False, "description": "BOT_TOKEN not set"}
    path = f"/bot{BOT_TOKEN}/{method}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = (
        {"Content-Type": "application/json", "Connection": "keep-alive"}
        if body
        else {"Connection": "keep-alive"}
    )
    for attempt in range(2):
        conn = _get_conn()
        try:
            conn.request("POST" if body else "GET", path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            THREAD_LOCAL.conn = None
            if attempt == 1:
                return {"ok": False}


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
    res = api_call("sendMessage", payload)
    if not res.get("ok") and parse_mode:
        payload.pop("parse_mode", None)
        res = api_call("sendMessage", payload)
    return res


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
    res = api_call("sendPhoto", payload)
    if not res.get("ok") and parse_mode:
        payload.pop("parse_mode", None)
        res = api_call("sendPhoto", payload)
    return res


def main_menu_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "💳 Deposit Not Received", "callback_data": "issue_deposit"}],
            [{"text": "💸 Withdrawal Not Received", "callback_data": "issue_withdraw"}],
            [{"text": "💬 Send a Message / Concern", "callback_data": "issue_message"}],
            [{"text": "🌐 Official BDG Links", "callback_data": "official_links"}],
        ]
    }


def after_utr_keyboard(state_code):
    return {
        "inline_keyboard": [
            [{"text": "💬 Write Message / Concern", "callback_data": f"msg_utr|{state_code}"}],
            [{"text": "⏭️ Skip & Submit Ticket", "callback_data": f"skip_utr|{state_code}"}],
        ]
    }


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


def gen_ticket_id():
    return "BDG-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


def start_issue_flow(chat_id, issue_type):
    label = "Deposit Not Received" if issue_type == "deposit" else "Withdrawal Not Received"
    tag = "D" if issue_type == "deposit" else "W"
    send_message(
        chat_id,
        f"🎫 <b>{label}</b>\n\n"
        "Please enter your <b>BDG Game User ID (UID)</b>:\n"
        f"<i>[Step: {tag}:uid]</i>",
        reply_markup={"force_reply": True, "selective": True},
    )


def start_message_flow(chat_id):
    send_message(
        chat_id,
        "💬 <b>Send Your Message / Concern</b>\n\n"
        "Please write your concern clearly in your own words "
        "(you can also include your Game UID or attach a screenshot).\n"
        "<i>[Step: M:msg]</i>",
        reply_markup={"force_reply": True, "selective": True},
    )


def finalize_ticket(chat_id, user, data):
    ticket_id = gen_ticket_id()
    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or "Player"
    created_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())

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
            f"🆔 <b>User ID:</b> <code>{html.escape(str(data.get('uid', '-')))}</code>\n"
            f"💰 <b>Amount:</b> ₹{html.escape(str(data.get('amount', '-')))}\n"
            f"🔢 <b>Reference:</b> <code>{html.escape(str(data.get('reference', '-')))}</code>"
            f"{msg_line}\n\n"
            "⏳ Our team is reviewing your request. Most tickets are solved in <b>3–10 minutes</b>.",
            reply_markup=main_menu_keyboard(),
        )

    if ADMIN_CHAT_ID:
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
                f"🎮 <b>Game UID:</b> <code>{html.escape(str(data.get('uid', '-')))}</code>\n"
                f"💰 <b>Amount:</b> ₹{html.escape(str(data.get('amount', '-')))}\n"
                f"🔢 <b>Reference:</b> <code>{html.escape(str(data.get('reference', '-')))}</code>\n"
                f"📝 <b>Message / Details:</b> {html.escape(data.get('details') or '-')}\n"
                f"🕒 <b>Time:</b> {created_at}\n\n"
                f"💡 <i>Reply to this message or tap a button below to notify the user.</i>"
            )
        kb = admin_ticket_keyboard(ticket_id, chat_id)
        if data.get("photo_file_id"):
            send_photo(ADMIN_CHAT_ID, data["photo_file_id"], admin_text, reply_markup=kb)
        else:
            send_message(ADMIN_CHAT_ID, admin_text, reply_markup=kb)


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
        send_message(target_id, f"💬 <b>BDG Support Reply:</b>\n\n{html.escape(parts[2])}")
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


def parse_step_tag(replied_text):
    m = re.search(r"\[Step:\s*([^\]]+)\]", replied_text or "")
    return m.group(1).strip() if m else ""


def handle_message(msg):
    if handle_admin_reply(msg):
        return
    chat_id = msg["chat"]["id"]
    user = msg.get("from", {})
    text = (msg.get("text") or "").strip()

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
        send_message(chat_id, "❌ Cancelled. Choose an option below:", reply_markup=main_menu_keyboard())
        return

    replied = msg.get("reply_to_message") or {}
    step_tag = parse_step_tag(replied.get("text") or replied.get("caption") or "")

    if step_tag:
        parts = step_tag.split("|")
        kind = parts[0]  # e.g. D:uid, W:amt, M:msg
        if kind in ("D:uid", "W:uid") and text:
            t_char = kind[0]
            uid = text[:40].replace("|", "")
            send_message(
                chat_id,
                f"💰 Enter the <b>Amount (₹)</b>:\n<i>[Step: {t_char}:amt|{uid}]</i>",
                reply_markup={"force_reply": True, "selective": True},
            )
            return
        if kind in ("D:amt", "W:amt") and text:
            t_char = kind[0]
            uid = parts[1] if len(parts) > 1 else "-"
            amt = text[:20].replace("|", "")
            prompt = (
                "🔢 Enter your <b>12-digit UTR / Reference Number</b> (or Order ID):"
                if t_char == "D"
                else "🔢 Enter your <b>Withdrawal Order Number</b>:"
            )
            send_message(
                chat_id,
                f"{prompt}\n<i>[Step: {t_char}:utr|{uid}|{amt}]</i>",
                reply_markup={"force_reply": True, "selective": True},
            )
            return
        if kind in ("D:utr", "W:utr") and text:
            t_char = kind[0]
            uid = parts[1] if len(parts) > 1 else "-"
            amt = parts[2] if len(parts) > 2 else "-"
            ref = text[:40].replace("|", "")
            state_code = f"{t_char}|{uid}|{amt}|{ref}"
            if len(state_code.encode("utf-8")) <= 52:
                kb = after_utr_keyboard(state_code)
            else:
                kb = {"force_reply": True, "selective": True}
            send_message(
                chat_id,
                "📎 Would you like to add a <b>message / concern</b> or <b>screenshot</b>?\n\n"
                f"Tap a button below, or reply with your message / screenshot:\n<i>[Step: {t_char}:det|{uid}|{amt}|{ref}]</i>",
                reply_markup=kb,
            )
            return
        if kind in ("D:det", "W:det"):
            issue_type = "deposit" if kind[0] == "D" else "withdraw"
            data = {
                "type": issue_type,
                "uid": parts[1] if len(parts) > 1 else "-",
                "amount": parts[2] if len(parts) > 2 else "-",
                "reference": parts[3] if len(parts) > 3 else "-",
                "details": "" if text.lower() == "skip" else text,
            }
            if "photo" in msg:
                data["photo_file_id"] = msg["photo"][-1]["file_id"]
                data["details"] = f"[Photo attached] {msg.get('caption', '')}".strip()
            finalize_ticket(chat_id, user, data)
            return
        if kind == "M:msg":
            data = {"type": "message", "details": text}
            if "photo" in msg:
                data["photo_file_id"] = msg["photo"][-1]["file_id"]
                data["details"] = f"[Photo attached] {msg.get('caption', '')}".strip()
            finalize_ticket(chat_id, user, data)
            return

    send_message(
        chat_id,
        "Please choose an option below to get started:",
        reply_markup=main_menu_keyboard(),
    )


def handle_callback(cb):
    cb_id = cb["id"]
    api_call("answerCallbackQuery", {"callback_query_id": cb_id})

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
    elif data.startswith("msg_utr|"):
        state_code = data.split("|", 1)[1]
        send_message(
            chat_id,
            f"💬 Please type your <b>message / concern</b> clearly in your own words (or send a screenshot):\n<i>[Step: {state_code[0]}:det|{state_code[2:]}]</i>",
            reply_markup={"force_reply": True, "selective": True},
        )
    elif data.startswith("skip_utr|"):
        _, t_char, uid, amt, ref = data.split("|", 4)
        finalize_ticket(
            chat_id,
            user,
            {
                "type": "deposit" if t_char == "D" else "withdraw",
                "uid": uid,
                "amount": amt,
                "reference": ref,
                "details": "",
            },
        )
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


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "bot": "Bdgofficialassitant_bot"}).encode("utf-8"))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            upd = json.loads(raw.decode("utf-8"))
            if "callback_query" in upd:
                handle_callback(upd["callback_query"])
            elif "message" in upd:
                handle_message(upd["message"])
        except Exception as e:
            print("Webhook error:", e, flush=True)

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')
