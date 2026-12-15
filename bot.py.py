if lower_cmd == "check again":
LAST_PHONE_BY_CHAT.pop(chat_id, None)
PENDING_MODE_BY_CHAT.pop(chat_id, None)
await safe_reply_text(update.message, "Give me phone number (example: +8801700000000 or 01700000000)")
return

mode_map = {
"deep scan": "deep",
"social & messenger": "social",
"breach & leak check": "breach",
}

if lower_cmd in mode_map:
chosen_mode = mode_map[lower_cmd]
saved_phone = LAST_PHONE_BY_CHAT.get(chat_id)
if saved_phone:
parsed = parse_phone_number(saved_phone)
if parsed:
await run_phone_mode(update.message, parsed, chosen_mode, start_ts)
return
PENDING_MODE_BY_CHAT[chat_id] = chosen_mode
await safe_reply_text(update.message, "Give me phone number (example: +8801700000000 or 01700000000)")
return

parsed_info = parse_phone_number(raw_text)
if not parsed_info:
await safe_reply_text(update.message, "Invalid number. Give me phone number (example: +8801700000000 or 01700000000)")
return

LAST_PHONE_BY_CHAT[chat_id] = parsed_info["e164"]
queued_mode = PENDING_MODE_BY_CHAT.pop(chat_id, "deep")
await run_phone_mode(update.message, parsed_info, queued_mode, start_ts)


def start_health_server() -> None:
port = int(os.getenv("PORT", "10000"))

class HealthHandler(BaseHTTPRequestHandler):
def do_GET(self) -> None:
self.send_response(200)
self.end_headers()
self.wfile.write(b"OK")

def log_message(self, format: str, *args: Any) -> None:
return

server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
threading.Thread(target=server.serve_forever, daemon=True).start()


def main() -> None:
start_health_server()
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
app = (
Application.builder()
.token(BOT_TOKEN)
.read_timeout(30)
.write_timeout(30)
.connect_timeout(20)
.build()
)
app.add_handler(CommandHandler("start", start_cmd))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
print("Number OSINT Bot running on Render...")
app.run_polling(drop_pending_updates=True, timeout=20)


if name == "main":
main()
