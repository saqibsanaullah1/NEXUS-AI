import getpass
import json
import websocket

MODEL = "gpt-realtime-2.1-mini"

api_key = getpass.getpass("OpenAI API Key: ")

url = f"wss://api.openai.com/v1/realtime?model={MODEL}"

def on_message(ws, message):
    event = json.loads(message)
    event_type = event.get("type")

    if event_type == "session.created":
        print("✅ NEXUS: Realtime API connected!")
        print("Session created successfully.")
        ws.close()

    elif event_type == "error":
        error = event.get("error", {})
        print("API Error:", error.get("message", error))
        ws.close()

def on_error(ws, error):
    print("Connection error:", error)

def on_close(ws, code, reason):
    print(f"Connection closed: {code} — {reason}")

ws = websocket.WebSocketApp(
    url,
    header=[f"Authorization: Bearer {api_key}"],
    on_message=on_message,
    on_error=on_error,
    on_close=on_close,
)

ws.run_forever(ping_interval=20, ping_timeout=10)
