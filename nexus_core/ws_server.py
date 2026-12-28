"""NEXUS WebSocket server.

Existing HTTP server (mobile_server.py, port 8765) waisa hi rehta hai.
Ye us ke sath port 8766 par WebSocket chalata hai:
  ws://<laptop-ip>:8766/ws   Header: Authorization: Bearer <token>

Server har 2 second mein bhejta hai:
  {"type": "status", "ts": 1234567890000, "data": {.../api/status wala JSON...}}

App bhejti hai:
  {"type": "command", "text": "status"}
Server jawab deta hai:
  {"type": "reply", "reply": "..."}

Status aur command asal mein purane HTTP server se hi liye jate hain,
taake logic ek hi jagah rahe.
"""

import base64
import glob
import hashlib
import json
import os
import socket
import struct
import threading
import time
import urllib.request

HOST = os.environ.get("NEXUS_WS_HOST", "0.0.0.0")
PORT = int(os.environ.get("NEXUS_WS_PORT", "8766"))
TOKEN = os.environ.get("NEXUS_MOBILE_TOKEN", "")
HTTP_BASE = os.environ.get("NEXUS_HTTP_BASE", "http://127.0.0.1:8765").rstrip("/")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"



def _read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return ""


def battery_info():
    """Linux power_supply se battery status aur AC plugged parho."""
    ac_online = None
    battery = None
    for base in sorted(glob.glob("/sys/class/power_supply/*")):
        kind = _read_text(base + "/type")
        if kind in ("Mains", "USB"):
            online = _read_text(base + "/online")
            if online in ("0", "1"):
                ac_online = bool(ac_online) or online == "1"
        elif kind == "Battery" and battery is None:
            status = _read_text(base + "/status")
            capacity_text = _read_text(base + "/capacity")
            try:
                capacity = float(capacity_text)
            except Exception:
                capacity = None
            battery = (status, capacity)
    if battery is None:
        return None
    status, capacity = battery
    plugged = ac_online
    if plugged is None and status in ("Charging", "Not charging", "Full"):
        plugged = True
    return {
        "is_charging": status == "Charging",
        "battery_charging": status == "Charging",
        "ac_connected": plugged,
        "plugged": plugged,
        "charging_status": status,
        "battery_status": status,
        "battery_percent": capacity,
    }


def http_status():
    req = urllib.request.Request(
        HTTP_BASE + "/api/status",
        headers={"Authorization": "Bearer " + TOKEN},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    info = battery_info()
    if info and isinstance(data, dict):
        system = data.get("system")
        if not isinstance(system, dict):
            system = {}
            data["system"] = system
        for key, value in info.items():
            if value is not None:
                system[key] = value
    return data


def http_command(text):
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        HTTP_BASE + "/api/command",
        data=body,
        headers={
            "Authorization": "Bearer " + TOKEN,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("reply") or data.get("error") or "No reply"


def recv_exact(conn, count):
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = conn.recv(remaining)
        if not chunk:
            raise ConnectionError("closed")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def send_frame(conn, lock, opcode, payload):
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    header = bytearray()
    header.append(0x80 | opcode)
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    with lock:
        conn.sendall(bytes(header) + payload)


def send_json(conn, lock, obj):
    send_frame(conn, lock, 1, json.dumps(obj))


def read_frame(conn):
    first, second = recv_exact(conn, 2)
    fin = bool(first & 0x80)
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    if length == 126:
        length = struct.unpack("!H", recv_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", recv_exact(conn, 8))[0]
    mask = recv_exact(conn, 4) if masked else b""
    payload = recv_exact(conn, length) if length else b""
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def handshake(conn):
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 16384:
        chunk = conn.recv(4096)
        if not chunk:
            return False
        data += chunk
    text = data.decode("iso-8859-1", errors="ignore")
    lines = text.split("\r\n")
    path = lines[0].split(" ")[1] if lines and len(lines[0].split(" ")) > 1 else ""
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()

    if headers.get("upgrade", "").lower() != "websocket":
        conn.sendall(b"HTTP/1.1 426 Upgrade Required\r\nContent-Length: 9\r\n\r\nNEXUS WS\n")
        return False

    token = ""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token and "token=" in path:
        token = path.split("token=", 1)[1].split("&")[0]

    if not TOKEN or token != TOKEN:
        conn.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
        return False

    key = headers.get("sec-websocket-key", "")
    accept = base64.b64encode(
        hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    ).decode("ascii")
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n"
        "\r\n"
    )
    conn.sendall(response.encode("ascii"))
    return True


def status_loop(conn, lock, alive):
    while alive.is_set():
        try:
            data = http_status()
            send_json(conn, lock, {"type": "status", "ts": int(time.time() * 1000), "data": data})
        except Exception as exc:
            try:
                send_json(conn, lock, {"type": "error", "error": f"status unavailable: {exc}"})
            except Exception:
                break
        alive.wait(2.0)


def handle_client(conn, addr):
    print(f"WS connect {addr}", flush=True)
    lock = threading.Lock()
    alive = threading.Event()
    alive.set()
    try:
        conn.settimeout(30)
        if not handshake(conn):
            return
        conn.settimeout(None)
        threading.Thread(target=status_loop, args=(conn, lock, alive), daemon=True).start()

        fragments = b""
        while alive.is_set():
            fin, opcode, payload = read_frame(conn)
            if opcode == 8:  # close
                break
            if opcode == 9:  # ping
                send_frame(conn, lock, 10, payload)
                continue
            if opcode == 10:  # pong
                continue
            if opcode in (1, 2, 0):
                fragments += payload
                if not fin:
                    continue
                message = fragments.decode("utf-8", errors="ignore")
                fragments = b""
                try:
                    obj = json.loads(message)
                    text = obj.get("text", "") if isinstance(obj, dict) else message
                except Exception:
                    text = message
                text = str(text).strip()
                if not text:
                    continue

                def run_command(cmd=text):
                    try:
                        reply = http_command(cmd)
                    except Exception as exc:
                        reply = f"Command failed: {exc}"
                    try:
                        send_json(conn, lock, {"type": "reply", "reply": reply})
                    except Exception:
                        alive.clear()

                threading.Thread(target=run_command, daemon=True).start()
    except Exception as exc:
        print(f"WS disconnect {addr}: {exc}", flush=True)
    finally:
        alive.clear()
        try:
            conn.close()
        except Exception:
            pass


def main():
    if not TOKEN:
        print("NEXUS_MOBILE_TOKEN set nahi hai. Pehle ~/.config/nexus.env source karo.", flush=True)
        raise SystemExit(1)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(5)
    print(f"NEXUS WebSocket listening on ws://{HOST}:{PORT}/ws", flush=True)
    print(f"Status source: {HTTP_BASE}/api/status", flush=True)
    while True:
        conn, addr = server.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()
