import base64
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

import websocket
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = "gpt-realtime-2.1-mini"
URL = f"wss://api.openai.com/v1/realtime?model={MODEL}"

MAX_SECONDS = 120

MIC = "nexus_aec_mic"
SPEAKER = "nexus_aec_speaker"

if not API_KEY:
    raise SystemExit("OPENAI_API_KEY missing in .env")

stop_event = threading.Event()
send_lock = threading.Lock()

ws = None
recorder = None
player = None
interrupted_responses = set()


from nexus_core.voice_tools_v3 import TOOLS, execute_voice_tool


finished_audio_responses = set()


def check_audio_devices():
    sources = subprocess.check_output(
        ["pactl", "list", "short", "sources"],
        text=True,
    )
    sinks = subprocess.check_output(
        ["pactl", "list", "short", "sinks"],
        text=True,
    )

    if MIC not in sources or SPEAKER not in sinks:
        raise RuntimeError(
            "AEC devices missing. Load the echo-cancel module first."
        )


def send_event(event):
    with send_lock:
        ws.send(json.dumps(event))


class AudioPlayer:
    def __init__(self, response_id, item_id, content_index, previous=None):
        self.response_id = response_id
        self.item_id = item_id
        self.content_index = content_index
        self.previous = previous

        self.chunks = queue.Queue()
        self.stopped = threading.Event()
        self.process = None

        self.started_at = None
        self.bytes_written = 0
        self.bytes_received = 0

        self.worker = threading.Thread(
            target=self.run,
            daemon=True,
        )
        self.worker.start()

    def add(self, data):
        if not self.stopped.is_set():
            self.bytes_received += len(data)
            self.chunks.put(data)

    def finish(self):
        self.chunks.put(None)

    def estimated_played_ms(self):
        if self.started_at is None:
            return 0

        elapsed_ms = max(
            0,
            int((time.monotonic() - self.started_at) * 1000)
            - 180,
        )

        written_ms = self.bytes_written // 48

        # Never request truncation beyond this item's received audio.
        received_ms = self.bytes_received // 48
        safe_limit_ms = max(0, received_ms - 300)
        return min(elapsed_ms, written_ms, safe_limit_ms)

    def interrupt(self):
        played_ms = self.estimated_played_ms()

        self.stopped.set()

        # Wake the playback worker if it is waiting for audio.
        self.chunks.put(None)

        if self.process and self.process.poll() is None:
            self.process.kill()

        # Also stop an earlier item awaiting completion.
        if self.previous is not None:
            self.previous.interrupt()

        if threading.current_thread() is not self.worker:
            self.worker.join(timeout=0.2)

        return played_ms

    def run(self):
        try:
            # Preserve playback order within one AI response.
            if self.previous is not None:
                self.previous.worker.join()

            if self.stopped.is_set():
                return

            self.process = subprocess.Popen(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel", "error",
                    "-f", "s16le",
                    "-ar", "24000",
                    "-ac", "1",
                    "-re",
                    "-i", "pipe:0",
                    "-f", "pulse",
                    SPEAKER,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )

            while not self.stopped.is_set():
                chunk = self.chunks.get()

                if chunk is None:
                    break

                if self.started_at is None:
                    self.started_at = time.monotonic()

                self.process.stdin.write(chunk)
                self.bytes_written += len(chunk)

            if self.process.stdin:
                if not self.stopped.is_set():
                    # One second of PCM16 silence at 24 kHz, mono.
                    # Allow the audio output to drain naturally.
                    self.process.stdin.write(bytes(48000))
                    print(
                        "[PLAYBACK] Added 1 second trailing silence.",
                        flush=True,
                    )

                self.process.stdin.close()

            if self.process.poll() is None:
                print(
                    "[PLAYBACK] Waiting for audio to finish...",
                    flush=True,
                )
                self.process.wait(timeout=90)

            print(
                "[PLAYBACK] Finished:",
                "received_ms=", self.bytes_received // 48,
                "written_ms=", self.bytes_written // 48,
                "exit_code=", self.process.returncode,
                flush=True,
            )

        except (BrokenPipeError, OSError):
            pass

        except subprocess.TimeoutExpired:
            if self.process:
                self.process.kill()

        except Exception as exc:
            print("Playback error:", exc, flush=True)

        finally:
            if self.process and self.process.poll() is None:
                self.process.kill()
                self.process.wait()


def microphone_stream():
    global recorder

    recorder = subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel", "error",
            "-f", "pulse",
            "-i", MIC,
            "-ac", "1",
            "-ar", "24000",
            "-acodec", "pcm_s16le",
            "-f", "s16le",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    print("🎤 Live microphone enabled.", flush=True)

    while not stop_event.is_set():
        chunk = recorder.stdout.read(1920)

        if not chunk:
            print("Microphone stream ended.", flush=True)
            stop_event.set()
            break

        try:
            send_event({
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(chunk).decode(),
            })
        except Exception:
            stop_event.set()
            break


def interrupt_playback():
    global player

    if player is None:
        return

    if not player.worker.is_alive():
        player = None
        return

    old = player
    player = None

    played_ms = old.interrupt()
    interrupted_responses.add(old.response_id)

    print(
        f"[AUDIO] response={old.response_id} "
        f"item={old.item_id} "
        f"received={old.bytes_received // 48}ms "
        f"written={old.bytes_written // 48}ms "
        f"truncate={played_ms}ms",
        flush=True,
    )

    if old.item_id:
        send_event({
            "type": "conversation.item.truncate",
            "item_id": old.item_id,
            "content_index": old.content_index,
            "audio_end_ms": played_ms,
        })

    print("🛑 NEXUS interrupted.", flush=True)


def bluetooth_runtime_ok():
    """Check Bluetooth connection and selected audio output."""
    try:
        default_sink = subprocess.check_output(
            ["pactl", "get-default-sink"],
            text=True,
            timeout=3,
        ).strip()

        if not default_sink.startswith("bluez_output."):
            return False

        sinks = subprocess.check_output(
            ["pactl", "list", "short", "sinks"],
            text=True,
            timeout=3,
        )

        if default_sink not in [
            line.split()[1]
            for line in sinks.splitlines()
            if len(line.split()) >= 2
        ]:
            return False

        connected = subprocess.check_output(
            ["bluetoothctl", "devices", "Connected"],
            text=True,
            timeout=3,
        ).upper()

        address = default_sink.removeprefix(
            "bluez_output."
        ).split(".")[0].upper()

        return address in connected

    except (OSError, subprocess.SubprocessError):
        return False


try:
    check_audio_devices()

    # Prevent starting the voice session without Bluetooth audio.
    sinks = subprocess.check_output(
        ["pactl", "list", "short", "sinks"],
        text=True,
    )

    default_sink = subprocess.check_output(
        ["pactl", "get-default-sink"],
        text=True,
    ).strip()

    if not default_sink.startswith("bluez_output."):
        raise RuntimeError(
            "Bluetooth headphones are not the default output. "
            "Connect headphones and select them as default."
        )

    if default_sink not in sinks:
        raise RuntimeError(
            "Bluetooth audio device unavailable."
        )

    print("✅ Bluetooth output verified.")
    print("NEXUS v3.7: Connecting...")

    ws = websocket.create_connection(
        URL,
        header=[f"Authorization: Bearer {API_KEY}"],
        timeout=10,
        enable_multithread=True,
    )

    send_event({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": MODEL,
            "output_modalities": ["audio"],
            "instructions": (
                "You are NEXUS, a friendly personal AI assistant. "
                "Understand Urdu and English. "
                "Always reply in natural Pakistani Urdu by default. ""Speak Urdu conversationally, using simple everyday words. ""Avoid Hindi vocabulary and unnecessary English words. ""If the user explicitly requests English, switch to English. "
                "Speak naturally, without rushing. "
                "Complete your sentences. "
                "If the user interrupts, listen to the new request. "
                "You can read laptop performance and Wi-Fi status using the provided read-only tools. For laptop performance and Wi-Fi status questions, call the appropriate tool immediately before speaking. Do not announce that you are checking. After receiving the tool result, give one complete natural Urdu answer based on the actual measurements. Never invent system readings. Do not claim to have tested internet connectivity when only Wi-Fi was checked. You cannot change system settings or execute commands."
            ),
            "tools": TOOLS,
            "tool_choice": "auto",
            "audio": {
                "input": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": 24000,
                    },
                    "transcription": {
                        "model": "whisper-1",
                    },
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.8,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 700,
                        "create_response": True,
                        "interrupt_response": True,
                    },
                },
                "output": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": 24000,
                    },
                    "voice": "marin",
                },
            },
        },
    })

    while True:
        event = json.loads(ws.recv())

        if event.get("type") == "session.updated":
            break

        if event.get("type") == "error":
            raise RuntimeError(event["error"])

    print("✅ NEXUS v3.7 Ready!")
    print("🎧 WebRTC AEC enabled")
    print("🎤 Full-duplex microphone enabled")
    print("🛑 Voice interruption test enabled")
    print("⏱️ Maximum test: 60 seconds")
    print("Exit: Ctrl+C")

    mic_thread = threading.Thread(
        target=microphone_stream,
        daemon=True,
    )
    mic_thread.start()

    started = time.monotonic()
    next_bt_check = started
    ws.settimeout(0.5)

    while not stop_event.is_set():
        now = time.monotonic()

        if now - started >= MAX_SECONDS:
            print("Test limit reached.")
            break

        if now >= next_bt_check:
            next_bt_check = now + 2

            if not bluetooth_runtime_ok():
                print(
                    "WARNING: Bluetooth disconnected or output changed.",
                    flush=True,
                )
                print("Stopping NEXUS for audio safety.")
                break

        try:
            event = json.loads(ws.recv())

        except websocket.WebSocketTimeoutException:
            continue

        kind = event.get("type")

        if kind == "input_audio_buffer.speech_started":
            print("🎤 Speech detected.", flush=True)
            interrupt_playback()

        elif kind == "input_audio_buffer.speech_stopped":
            print("🧠 Processing your question...", flush=True)

        elif kind == "conversation.item.input_audio_transcription.completed":
            print(
                "HEARD:",
                repr(event.get("transcript", "")),
                flush=True,
            )

        elif kind == "response.output_audio.delta":
            response_id = event.get("response_id")

            if response_id in interrupted_responses:
                continue

            if (player is None
                    or player.response_id != response_id
                    or player.item_id != event.get("item_id")):
                previous_player = None

                if player is not None:
                    same_response = player.response_id == response_id

                    print(
                        "[PLAYER SWITCH]",
                        "same_response=", same_response,
                        "old_item=", player.item_id,
                        "new_item=", event.get("item_id"),
                        flush=True,
                    )

                    if (
                        same_response
                        or player.response_id in finished_audio_responses
                    ):
                        previous_player = player
                        player.finish()
                        print(
                            "[AUDIO] Previous response queued "
                            "for complete playback.",
                            flush=True,
                        )
                    else:
                        player.interrupt()

                player = AudioPlayer(
                    response_id=response_id,
                    item_id=event.get("item_id"),
                    content_index=event.get("content_index", 0),
                    previous=previous_player,
                )

                print("🔊 NEXUS speaking...", flush=True)

            player.add(base64.b64decode(event["delta"]))

        elif kind == "response.done":
            response = event.get("response", {})
            response_id = response.get("id")
            status = response.get("status")

            print("AI response:", status, flush=True)

            if status == "completed" and response_id:
                finished_audio_responses.add(response_id)

            if player is not None:
                if player.response_id == response_id:
                    player.finish()

            if status == "completed":
                calls = [
                    item
                    for item in response.get("output", [])
                    if item.get("type") == "function_call"
                    and item.get("status") == "completed"
                ]

                if calls:
                    for call in calls:
                        name = call.get("name", "")
                        call_id = call.get("call_id")

                        if not call_id:
                            print("[TOOL] Missing call_id")
                            continue

                        print(
                            "[TOOL] Executing:",
                            name,
                            flush=True,
                        )

                        raw_arguments = call.get("arguments", "{}")

                        try:
                            arguments = json.loads(
                                raw_arguments
                            ) if raw_arguments else {}
                        except json.JSONDecodeError:
                            print(
                                "[TOOL] Invalid arguments JSON:",
                                raw_arguments,
                                flush=True,
                            )
                            arguments = {}

                        print(
                            "[TOOL] Arguments:",
                            arguments,
                            flush=True,
                        )

                        result = execute_voice_tool(
                            name,
                            arguments,
                        )

                        print(
                            "[TOOL] Result:",
                            result,
                            flush=True,
                        )

                        send_event({
                            "type": "conversation.item.create",
                            "item": {
                                "type": "function_call_output",
                                "call_id": call_id,
                                "output": result,
                            },
                        })

                    send_event({
                        "type": "response.create"
                    })

            if status not in ("completed", "cancelled"):
                print("Details:", response.get("status_details"))

        elif kind == "conversation.item.truncated":
            print(
                "[SYNC] Server confirmed audio truncation:",
                event.get("audio_end_ms"),
                "ms",
                flush=True,
            )

        elif kind == "error":
            print("API ERROR:", event.get("error"), flush=True)

except KeyboardInterrupt:
    print("\nNEXUS stopped by user.")

except Exception as exc:
    print("NEXUS ERROR:", exc)

finally:
    stop_event.set()

    if recorder and recorder.poll() is None:
        recorder.terminate()
        try:
            recorder.wait(timeout=2)
        except subprocess.TimeoutExpired:
            recorder.kill()

    if player:
        player.interrupt()

    if ws:
        ws.close()

    print("NEXUS session closed.")
