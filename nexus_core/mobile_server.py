import hmac
import json
import os
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nexus_core.internet_monitor import check_internet
from nexus_core.network_monitor import get_network_status
from nexus_core.system_monitor import get_system_status
from nexus_core.proactive_monitor_v5_3 import __version__ as BACKEND_VERSION
from nexus_core.process_analyzer import analyze_processes
from nexus_core import event_store

TOKEN = os.environ.get("NEXUS_MOBILE_TOKEN", "")
_internet_cache = {"time": 0, "value": None}

def _safe(func):
    try:
        return func()
    except Exception as exc:
        return {"error": type(exc).__name__}

def _refresh_internet():
    _internet_cache["value"] = _safe(check_internet)
    _internet_cache["time"] = time.time()
    _internet_cache["running"] = False

def _internet():
    stale = time.time() - _internet_cache["time"] > 10
    if stale and not _internet_cache.get("running"):
        _internet_cache["running"] = True
        threading.Thread(
            target=_refresh_internet, daemon=True
        ).start()

    if _internet_cache["value"] is None:
        return {"status": "checking"}
    return _internet_cache["value"]

def build_status():
    system = _safe(get_system_status)
    network = _safe(get_network_status)

    if isinstance(system, dict) and "error" not in system:
        system = {
            key: system.get(key)
            for key in (
                "cpu_percent", "ram_percent",
                "ram_available_gb", "disk_percent",
                "disk_free_gb", "battery_percent",
            )
        }

    if isinstance(network, dict) and "error" not in network:
        network = {
            "wifi_enabled": network.get("wifi_enabled"),
            "wifi_connected": network.get("wifi_connected"),
            "adapter_detected": bool(network.get("wifi_devices")),
            "default_route_available":
                network.get("default_route_available"),
        }

    return {
        "system": system,
        "network": network,
        "internet": _internet(),
        "timestamp": int(time.time()),
        "version": BACKEND_VERSION,
    }

PAGE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NEXUS</title>
<meta name="theme-color" content="#0b0f14">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest.json">
<link rel="icon" href="/icon-192.png">
<link rel="apple-touch-icon" href="/icon-192.png">
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,sans-serif;background:#0b0f14;color:#e8eef4;height:100dvh;display:flex;flex-direction:column}
header{padding:14px 16px;background:#111820;border-bottom:1px solid #1f2a36;display:flex;align-items:center;gap:10px}
.dot{width:10px;height:10px;border-radius:50%;background:#2ecc71;flex:none}
h1{font-size:18px;letter-spacing:2px}
#sub{font-size:12px;color:#8fa3b5}
#chat{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:10px}
.msg{max-width:82%;padding:10px 14px;border-radius:16px;line-height:1.45;font-size:15px;white-space:pre-wrap;word-break:break-word}
.me{align-self:flex-end;background:#1f6feb;color:#fff;border-bottom-right-radius:4px}
.bot{align-self:flex-start;background:#1a232e;border-bottom-left-radius:4px}
#chips{display:flex;gap:8px;overflow-x:auto;padding:10px 12px;background:#0b0f14}
.chip{flex:none;padding:8px 14px;border-radius:999px;border:1px solid #2a3947;background:#141d27;color:#cfe0ee;font-size:13px}
footer{display:flex;gap:8px;padding:12px;background:#111820;border-top:1px solid #1f2a36}
#cmd{flex:1;padding:13px 16px;border-radius:999px;border:1px solid #2a3947;background:#0b0f14;color:#fff;font-size:16px;outline:none}
#send{width:48px;height:48px;border-radius:50%;border:0;background:#1f6feb;color:#fff;font-size:19px;flex:none}
</style></head><body>
<header><div class="dot" id="dot"></div><div style="flex:1"><h1>NEXUS</h1><div id="sub">Connecting...</div></div>
<button onclick="clearChat()" style="background:none;border:1px solid #2a3947;color:#8fa3b5;border-radius:8px;padding:6px 10px">Clear</button></header>
<div id="chat"></div>
<div id="chips"></div>
<footer>
<input id="cmd" placeholder="Type a command..." autocomplete="off">
<button id="send" onclick="send()">&#10148;</button>
</footer>
<script>
let token = localStorage.getItem("nexus_token");
if (!token) { token = prompt("Token likho"); localStorage.setItem("nexus_token", token); }
const chat = document.getElementById("chat");
let history = JSON.parse(localStorage.getItem("nexus_chat") || "[]");
function save() { localStorage.setItem("nexus_chat", JSON.stringify(history.slice(-100))); }
function add(text, cls, keep = true) {
  const d = document.createElement("div");
  d.className = "msg " + cls; d.textContent = text;
  chat.appendChild(d); chat.scrollTop = chat.scrollHeight;
  if (keep) { history.push({text: text, cls: cls}); save(); }
  return d;
}
function clearChat() { history = []; save(); chat.innerHTML = ""; add("Chat cleared.", "bot"); }
async function sendText(text) {
  if (!text.trim()) return;
  add(text, "me");
  const wait = add("...", "bot", false);
  try {
    const r = await fetch("/api/command", {
      method: "POST",
      headers: {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
      body: JSON.stringify({text: text})
    });
    const j = await r.json();
    wait.textContent = j.reply || j.error || "No reply";
  } catch (e) { wait.textContent = "Connection lost"; }
  history.push({text: wait.textContent, cls: "bot"}); save();
  chat.scrollTop = chat.scrollHeight;
}
function send() {
  const box = document.getElementById("cmd");
  sendText(box.value); box.value = ""; box.focus();
}
document.getElementById("cmd").addEventListener("keydown", e => { if (e.key === "Enter") send(); });
["help","status","battery","time","cpu","ram","disk","wifi"].forEach(c => {
  const b = document.createElement("button");
  b.className = "chip"; b.textContent = c;
  b.onclick = () => sendText(c);
  document.getElementById("chips").appendChild(b);
});
async function load() {
  try {
    const r = await fetch("/api/status", {headers: {"Authorization": "Bearer " + token}});
    const j = await r.json(); const s = j.system || {};
    let sub = "Online  |  CPU " + s.cpu_percent + "%  |  RAM " + s.ram_percent + "%";
    if (s.battery_percent != null) sub += "  |  Battery " + s.battery_percent + "%";
    document.getElementById("sub").textContent = sub;
    document.getElementById("dot").style.background = "#2ecc71";
  } catch (e) {
    document.getElementById("sub").textContent = "Offline";
    document.getElementById("dot").style.background = "#e74c3c";
  }
}
if (history.length) { const old = history; history = []; old.forEach(m => add(m.text, m.cls)); }
else add("Hello. Type a command or tap one below.", "bot");
load(); setInterval(load, 3000);
</script></body></html>"""


def handle_command(text):
    t = text.lower().strip()
    if t in ("hi", "hello", "hey"):
        return "Hello. Type 'help' to see commands."
    if t == "help":
        return "Commands: time, date, battery, cpu, ram, disk, internet, wifi, status, top, logs (alias: alerts)"
    if t == "time":
        return time.strftime("Time is %I:%M %p")
    if t == "date":
        return time.strftime("Today is %A, %d %B %Y")

    st = build_status()
    sys = st.get("system") or {}
    net = st.get("network") or {}
    net_status = st.get("internet") or {}

    if t == "battery":
        b = sys.get('battery_percent')
        return f"Battery: {b}%" if b is not None else "No battery detected."
    if t == "cpu":
        return f"CPU usage: {sys.get('cpu_percent')}%"
    if t in ("ram", "memory"):
        return f"RAM usage: {sys.get('ram_percent')}%, available: {sys.get('ram_available_gb')} GB"
    if t == "disk":
        return f"Disk usage: {sys.get('disk_percent')}%, free: {sys.get('disk_free_gb')} GB"
    if t == "internet":
        if not isinstance(net_status, dict):
            return f"Internet: {net_status}"
        if "internet_available" not in net_status:
            return "Internet: abhi check ho raha hai, dobara poochein."
        avail = net_status.get("internet_available")
        dns = net_status.get("dns_working")
        https = net_status.get("https_working")
        lat = net_status.get("latency_ms")
        err = net_status.get("error")
        state = "Available" if avail else "Unavailable"
        parts = [f"DNS={'OK' if dns else 'FAIL'}", f"HTTPS={'OK' if https else 'FAIL'}"]
        if lat is not None:
            parts.append(f"{lat}ms")
        line = f"Internet: {state} ({', '.join(parts)})"
        if err and not avail:
            line += f" — {err}"
        return line
    if t in ("wifi", "network"):
        return f"WiFi enabled: {net.get('wifi_enabled')}, connected: {net.get('wifi_connected')}"
    if t == "status":
        out = (f"CPU {sys.get('cpu_percent')}%, RAM {sys.get('ram_percent')}%, "
               f"Disk {sys.get('disk_percent')}%")
        if sys.get('battery_percent') is not None:
            out += f", Battery {sys.get('battery_percent')}%"
        return out
    if t == "top":
        try:
            report = analyze_processes(limit=3)
            lines = []
            cpu_procs = report.get("top_cpu_processes") or []
            ram_procs = report.get("top_ram_processes") or []
            if cpu_procs:
                lines.append("Top CPU: " + ", ".join(f"{p['name']} (PID {p['pid']})" for p in cpu_procs))
            else:
                lines.append("Top CPU: (none)")
            if ram_procs:
                lines.append("Top RAM: " + ", ".join(f"{p['name']} (PID {p['pid']})" for p in ram_procs))
            else:
                lines.append("Top RAM: (none)")
            return "\n".join(lines)
        except Exception as exc:
            return f"Top error: {type(exc).__name__}"
    if t in ("logs", "alerts"):
        try:
            conn = event_store._connect() if hasattr(event_store, "_connect") else None
            if conn is not None:
                try:
                    rows = conn.execute(
                        "SELECT timestamp, component, event_type, message FROM system_events ORDER BY id DESC LIMIT 5"
                    ).fetchall()
                finally:
                    conn.close()
            else:
                import sqlite3
                rows = []
                db_path = getattr(event_store, "DB_PATH", None)
                if db_path:
                    c = sqlite3.connect(Path(db_path))
                    try:
                        rows = c.execute(
                            "SELECT timestamp, component, event_type, message FROM system_events ORDER BY id DESC LIMIT 5"
                        ).fetchall()
                    finally:
                        c.close()
            if not rows:
                return "No alerts/events found."
            lines = ["Recent alerts (last 5):"]
            for ts, comp, etype, msg in rows:
                short_ts = ts.split("T")[-1] if "T" in ts else ts
                lines.append(f"[{short_ts}] {comp}/{etype}: {msg}")
            return "\n".join(lines)
        except Exception as exc:
            return f"Logs error: {type(exc).__name__}"
    return "Unknown command. Type 'help'."

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/manifest.json":
            self._send(200, json.dumps({
                "name": "NEXUS", "short_name": "NEXUS",
                "start_url": "/", "display": "standalone",
                "background_color": "#0b0f14", "theme_color": "#0b0f14",
                "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"}, {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
            }), "application/manifest+json")
            return
        if self.path in ("/icon-192.png", "/icon-512.png"):
            data = open(Path(__file__).parent / "assets" / self.path.lstrip("/"), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/icon.svg":
            self._send(200, '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
                            '<rect width="512" height="512" rx="110" fill="#0b0f14"/>'
                            '<text x="256" y="360" font-size="320" font-family="sans-serif" '
                            'font-weight="bold" fill="#1f6feb" text-anchor="middle">N</text></svg>',
                       "image/svg+xml")
            return
        if self.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
            return

        if self.path != "/api/status":
            self._send(404, '{"error":"not found"}', "application/json")
            return

        given = self.headers.get("Authorization", "")
        if not hmac.compare_digest(given.encode(), ("Bearer " + TOKEN).encode()):
            self._send(401, '{"error":"unauthorized"}', "application/json")
            return

        self._send(
            200,
            json.dumps(build_status()),
            "application/json",
        )

    def do_POST(self):
        if self.path != "/api/command":
            self._send(404, '{"error":"not found"}', "application/json")
            return
        given = self.headers.get("Authorization", "")
        if not hmac.compare_digest(given.encode(), ("Bearer " + TOKEN).encode()):
            self._send(401, '{"error":"unauthorized"}', "application/json")
            return
        # GPT S-01: strict Content-Length validation
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (ValueError, TypeError):
            self._send(400, '{"error":"invalid Content-Length"}', "application/json")
            return
        if length < 0:
            self._send(400, '{"error":"negative Content-Length"}', "application/json")
            return
        if length > 10000:
            self._send(413, '{"error":"request too large"}', "application/json")
            return
        try:
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            obj = json.loads(body)
        except Exception:
            self._send(400, '{"error":"invalid JSON"}', "application/json")
            return
        if not isinstance(obj, dict):
            self._send(400, '{"error":"JSON must be object"}', "application/json")
            return
        text = str(obj.get("text", "")).strip()
        if not text:
            self._send(400, '{"error":"command khali hai"}', "application/json")
            return
        print("PHONE COMMAND:", text, flush=True)
        reply = handle_command(text)
        self._send(200, json.dumps({"reply": reply}), "application/json")

    def log_message(self, *args):
        pass

def main():
    if len(TOKEN) < 16:
        raise SystemExit(
            "Pehle NEXUS_MOBILE_TOKEN set karo, kam az kam 16 harf."
        )

    host = os.environ.get("NEXUS_MOBILE_HOST", "127.0.0.1")
    port = int(os.environ.get("NEXUS_MOBILE_PORT", "8765"))

    print(f"NEXUS mobile server: http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()

if __name__ == "__main__":
    main()
