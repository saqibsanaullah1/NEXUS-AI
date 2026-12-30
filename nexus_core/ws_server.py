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
import hmac
import json
import os
import socket
import sqlite3
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import urllib.request

HOST = os.environ.get("NEXUS_WS_HOST", "0.0.0.0")
PORT = int(os.environ.get("NEXUS_WS_PORT", "8766"))
# P1-F: WebSocket hardening constants
MAX_FRAME_SIZE = 65536      # 64 KB max inbound frame
MAX_CLIENTS = 5             # max concurrent WS clients
PING_INTERVAL = 30          # seconds between server pings
PONG_TIMEOUT = 15           # seconds to wait for pong before closing
# GPT N-04: bounded command workers (no thread-per-command)
MAX_COMMAND_WORKERS = 4
MAX_COMMAND_QUEUE = 32
MAX_COMMANDS_PER_CLIENT = 2
_command_slots = threading.BoundedSemaphore(MAX_COMMAND_QUEUE)
_command_pool = ThreadPoolExecutor(max_workers=MAX_COMMAND_WORKERS, thread_name_prefix="ws-cmd")
TOKEN = os.environ.get("NEXUS_MOBILE_TOKEN", "")
HTTP_BASE = os.environ.get("NEXUS_HTTP_BASE", "http://127.0.0.1:8765").rstrip("/")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
HISTORY_DB = os.environ.get(
    "NEXUS_HISTORY_DB",
    os.path.expanduser("~/.local/share/nexus-ai/history.db"),
)



def _read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return ""


def battery_info():
    """Linux power_supply se battery status; Windows ke liye psutil fallback."""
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
        try:
            import psutil
            b = psutil.sensors_battery()
        except Exception:
            b = None
        if b is None:
            return None
        ac_online = b.power_plugged
        battery = ("Charging" if b.power_plugged else "Discharging", b.percent)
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


_COMPONENT_LABELS = {
    "memory": "RAM",
    "ram": "RAM",
    "cpu": "CPU",
    "disk": "Disk",
    "battery": "Battery",
    "internet": "Internet",
    "wifi": "Wi-Fi",
    "network": "Network",
    "system": "System",
}


def _event_epoch_ms(value):
    """ISO text timestamp ko epoch milliseconds mein badlo."""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return int(dt.timestamp() * 1000)
    except Exception:
        return int(time.time() * 1000)


def _map_event(row_id, event_id, timestamp, component, event_type, message, details):
    comp_key = str(component or "system").strip().lower()
    comp = _COMPONENT_LABELS.get(comp_key, comp_key.replace("_", " ").title())
    kind = str(event_type or "").strip().lower()
    if kind == "alert":
        title = comp + " alert"
        level = "Critical" if "critical" in str(message).lower() else "Warning"
    elif kind in ("recovered", "recovery"):
        title = comp + " recovered"
        level = "Info"
    else:
        title = comp + " " + (kind or "event")
        level = "Info"
    detail = str(message or "").strip()
    if details:
        detail = (detail + "\n" + str(details).strip()).strip()
    return {
        "id": event_id or ("sys-" + str(row_id)),
        "timestamp": _event_epoch_ms(timestamp),
        "title": title,
        "detail": detail,
        "level": level,
        "component": comp,
        "event_type": kind,
        "source": "laptop-monitor",
    }


def recent_events(limit=50):
    """system_events + pending outbox se pichle 24 ghante ke events.

    v5.3 monitor outbox se system_events mein deliver karke row delete
    kar deta hai, is liye asal history system_events hai. Outbox bhi
    parhte hain taake jo event abhi deliver nahi hua wo bhi app ko
    mil jaye. App event id se dedupe karti hai.
    """
    if not os.path.exists(HISTORY_DB):
        return []
    cutoff = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    events = {}
    try:
        db = sqlite3.connect("file:" + HISTORY_DB + "?mode=ro", uri=True, timeout=2)
        try:
            try:
                rows = db.execute(
                    "SELECT id, event_id, timestamp, component, event_type,"
                    " message, details FROM system_events"
                    " WHERE timestamp >= ? ORDER BY id DESC LIMIT ?",
                    (cutoff, limit),
                ).fetchall()
                for row in rows:
                    ev = _map_event(*row)
                    events[ev["id"]] = ev
            except sqlite3.Error:
                pass
            try:
                rows = db.execute(
                    "SELECT outbox_id, event_id, timestamp, component,"
                    " event_type, message, details FROM event_outbox"
                    " WHERE timestamp >= ? ORDER BY outbox_id DESC LIMIT ?",
                    (cutoff, limit),
                ).fetchall()
                for row in rows:
                    ev = _map_event(*row)
                    events.setdefault(ev["id"], ev)
            except sqlite3.Error:
                pass
        finally:
            db.close()
    except Exception:
        return []
    return sorted(events.values(), key=lambda e: e["timestamp"], reverse=True)[:limit]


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
    if isinstance(data, dict):
        data["pending_events"] = recent_events()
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
    rsv = first & 0x70
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    # GPT N-03: RFC 6455 frame validation
    if rsv != 0:
        raise ValueError("Reserved bits set (rsv != 0)")
    if not masked:
        raise ValueError("Client frame must be masked (RFC 6455)")
    if opcode in (8, 9, 10):
        # Control frames: must be FIN, payload <= 125
        if not fin:
            raise ValueError("Control frame must be FIN")
        if length > 125:
            raise ValueError("Control frame payload > 125")
    if length == 126:
        length = struct.unpack("!H", recv_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", recv_exact(conn, 8))[0]
    if length > MAX_FRAME_SIZE:
        raise ValueError(f"Frame too large: {length} > {MAX_FRAME_SIZE}")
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

    # GPT S-02: strict WebSocket handshake validation
    if headers.get("upgrade", "").lower() != "websocket":
        conn.sendall(b"HTTP/1.1 426 Upgrade Required\r\nContent-Length: 9\r\n\r\nNEXUS WS\n")
        return False
    if "upgrade" not in [t.strip() for t in headers.get("connection", "").lower().split(",")]:
        conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 14\r\n\r\nBad connection")
        return False
    if headers.get("sec-websocket-version", "") != "13":
        conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 15\r\n\r\nBad WS version")
        return False
    if not path.startswith("/ws"):
        conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\nNot found")
        return False

    key = headers.get("sec-websocket-key", "")
    if len(key) != 24:
        conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 13\r\n\r\nBad WS key len")
        return False

    token = ""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    # Security: no query-string token fallback (app uses Authorization header)
    # ?token= would leak in logs and browser history

    if not TOKEN or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        conn.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
        return False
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


def status_loop(conn, lock, stop):
    while not stop.is_set():
        try:
            data = http_status()
            send_json(conn, lock, {"type": "status", "ts": int(time.time() * 1000), "data": data})
        except Exception as exc:
            try:
                send_json(conn, lock, {"type": "error", "error": f"status unavailable: {exc}"})
            except Exception:
                break
        stop.wait(2.0)


def drop(conn):
    """shutdown() blocked recv/sendall ko jagata hai; sirf close() nahi jagata."""
    try:
        conn.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def ping_loop(conn, lock, stop, pong_event):
    """P1-F: server-side ping every PING_INTERVAL; close if no pong within PONG_TIMEOUT."""
    while not stop.wait(PING_INTERVAL):
        try:
            pong_event.clear()
            send_frame(conn, lock, 9, b"nexus-ping")  # opcode 9 = ping
            if not pong_event.wait(PONG_TIMEOUT):
                print("WS ping timeout — closing stale connection", flush=True)
                drop(conn)
                return
        except Exception:
            drop(conn)
            return


def handle_client(conn, addr):
    print(f"WS connect {addr}", flush=True)
    lock = threading.Lock()
    stop = threading.Event()
    pong_event = threading.Event()
    client_slots = threading.BoundedSemaphore(MAX_COMMANDS_PER_CLIENT)
    try:
        conn.settimeout(10)
        # Poore handshake ki deadline, warna idle sockets slot rok lete hain.
        deadline = threading.Timer(10, drop, args=(conn,))
        deadline.start()
        try:
            ok = handshake(conn)
        finally:
            deadline.cancel()
        if not ok:
            return
        conn.settimeout(None)
        threading.Thread(target=status_loop, args=(conn, lock, stop), daemon=True).start()
        threading.Thread(target=ping_loop, args=(conn, lock, stop, pong_event), daemon=True).start()

        fragments = b""
        while not stop.is_set():
            fin, opcode, payload = read_frame(conn)
            if opcode == 8:  # close
                break
            if opcode == 9:  # ping
                send_frame(conn, lock, 10, payload)
                continue
            if opcode == 10:  # pong
                # GPT N-02: match payload with ping (b"nexus-ping")
                if payload == b"nexus-ping":
                    pong_event.set()
                continue
            if opcode in (1, 2, 0):
                # GPT N-03: cumulative fragment size limit
                if len(fragments) + len(payload) > MAX_FRAME_SIZE:
                    raise ValueError(f"Cumulative message too large: {len(fragments) + len(payload)}")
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

                # GPT N-04: bounded command worker pool (no thread exhaustion)
                def run_command(cmd=text):
                    try:
                        reply = http_command(cmd)
                    except Exception as exc:
                        reply = f"Command failed: {exc}"
                    try:
                        send_json(conn, lock, {"type": "reply", "reply": reply})
                    except Exception:
                        drop(conn)

                def busy():
                    try:
                        send_json(conn, lock, {"type": "reply", "reply": "Server busy hai, thori der baad try karein."})
                    except Exception:
                        drop(conn)

                # Ek client saare workers na rok sake, aur queue bounded rahe.
                if not client_slots.acquire(blocking=False):
                    busy()
                    continue
                if not _command_slots.acquire(blocking=False):
                    client_slots.release()
                    busy()
                    continue

                def done(_future, slots=client_slots):
                    slots.release()
                    _command_slots.release()

                _command_pool.submit(run_command).add_done_callback(done)
    except Exception as exc:
        print(f"WS disconnect {addr}: {exc}", flush=True)
    finally:
        stop.set()
        try:
            conn.close()
        except Exception:
            pass


def main():
    if len(TOKEN) < 16:
        print("NEXUS_MOBILE_TOKEN set nahi ya 16 harf se chhota hai. Pehle ~/.config/nexus.env source karo.", flush=True)
        raise SystemExit(1)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(5)
    print(f"NEXUS WebSocket listening on ws://{HOST}:{PORT}/ws", flush=True)
    print(f"Status source: {HTTP_BASE}/api/status", flush=True)
    active_clients: set = set()
    active_lock = threading.Lock()

    def _handle_wrapper(conn, addr):
        try:
            handle_client(conn, addr)
        finally:
            with active_lock:
                active_clients.discard(addr)

    while True:
        conn, addr = server.accept()
        with active_lock:
            if len(active_clients) >= MAX_CLIENTS:
                print(f"WS max clients ({MAX_CLIENTS}) reached — rejecting {addr}", flush=True)
                try:
                    conn.close()
                except Exception:
                    pass
                continue
            active_clients.add(addr)
        threading.Thread(
            target=_handle_wrapper, args=(conn, addr), daemon=True
        ).start()


if __name__ == "__main__":
    main()
