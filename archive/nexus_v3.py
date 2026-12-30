import base64
import json
import os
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

# Pehle test ke liye maximum 90 seconds.
MAX_SECONDS = 90

if not API_KEY:
    raise SystemExit("ERROR: OPENAI_API_KEY missing in .env")

stop = threading.Event()
mute_input = threading.Event()
resume_input_at = 0.0
send_lock = threading.Lock()
player = None
recorder = None
ws = None


def send_event(event):
    with send_lock:
        ws.send(json.dumps(event))


def start_player():
    return subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel", "error",
            "-f", "s16le",
            "-ar", "24000",
            "-ac", "1",
            "-i", "pipe:0",
            "-f", "pulse",
            "nexus_aec_speaker",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )


def stop_player():
    global player
    if player:
        if player.poll() is None:
            player.kill()
        if player.stdin:
            try:
                player.stdin.close()
            except OSError:
                pass
        try:
            player.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        player = None


def stream_microphone():
    global recorder

    recorder = subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel", "error",
            "-f", "pulse",
            "-i", "nexus_aec_mic",
            "-ac", "1",
            "-ar", "24000",
            "-acodec", "pcm_s16le",
            "-f", "s16le",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    print("🎤 Microphone active. Aap baat kar sakte hain.", flush=True)

    # 40ms mono PCM16 at 24kHz.
    while not stop.is_set():
        chunk = recorder.stdout.read(1920)

        if not chunk:
            print("\nMicrophone stream stopped.")
            stop.set()
            break

        if mute_input.is_set():
            continue

        if time.monotonic() < resume_input_at:
            continue

        try:
            send_event({
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(chunk).decode("ascii"),
            })
        except Exception:
            stop.set()
            break


try:
    print("NEXUS: Connecting...")

    ws = websocket.create_connection(
        URL,
        header=[f"Authorization: Bearer {API_KEY}"],
        timeout=5,
    )

    send_event({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": MODEL,
            "output_modalities": ["audio"],
            "instructions": (
                "You are NEXUS, a friendly AI assistant. "
                "Understand English and Urdu. "
                "Reply in clear, natural English unless asked otherwise. "
                "Speak at a relaxed, slightly slower pace. "
                "Keep answers short and conversational. "
                "You cannot control the computer in this test."
            ),
            "audio": {
                "input": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": 24000,
                    },
                    "transcription": {
                        "model": "whisper-1"
                    },
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 700,
                        "create_response": True,
                        "interrupt_response": False,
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
            raise RuntimeError(event.get("error"))

    print("✅ NEXUS Live Session Ready!")
    print("🎧 Output: System default headphones/speaker")
    print("⏱️ Test limit: 90 seconds")
    print("🛑 Exit: Ctrl+C")

    thread = threading.Thread(
        target=stream_microphone,
        daemon=True,
    )
    thread.start()

    started = time.monotonic()
    ws.settimeout(0.5)

    while not stop.is_set():
        if time.monotonic() - started >= MAX_SECONDS:
            print("\nTest time limit reached.")
            break

        try:
            event = json.loads(ws.recv())
        except websocket.WebSocketTimeoutException:
            continue

        kind = event.get("type")

        if kind == "input_audio_buffer.speech_started":
            print("\n🎤 Listening...", flush=True)
            # Diagnostic mode: do not stop NEXUS playback.
            # Smart interruption will be implemented separately.

        elif kind == "input_audio_buffer.speech_stopped":
            mute_input.set()
            print("🧠 Thinking... (microphone paused)", flush=True)

        elif kind == "conversation.item.input_audio_transcription.completed":
            print("HEARD:", repr(event.get("transcript", "")), flush=True)

        elif kind == "conversation.item.input_audio_transcription.failed":
            print("TRANSCRIPTION ERROR:", event.get("error"), flush=True)

        elif kind == "response.output_audio.delta":
            mute_input.set()
            if player is None or player.poll() is not None:
                stop_player()
                player = start_player()
                print("🔊 NEXUS speaking...", flush=True)

            data = base64.b64decode(event["delta"])

            try:
                player.stdin.write(data)
                player.stdin.flush()
            except (BrokenPipeError, OSError):
                stop_player()

        elif kind == "response.done":
            response = event.get("response", {})

            print(
                "\n[DEBUG] AI response status:",
                response.get("status"),
                flush=True
            )

            print(
                "[DEBUG] Response details:",
                response.get("status_details"),
                flush=True
            )

            print(
                "[DEBUG] Audio player running:",
                player is not None and player.poll() is None,
                flush=True
            )

            # Wait until the local audio player has finished.
            if player and player.poll() is None:
                if player.stdin and not player.stdin.closed:
                    player.stdin.close()

                try:
                    player.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    player.kill()
                    player.wait()

                player = None

            # Allow the last sound to leave the audio device.
            time.sleep(0.5)

            # Discard old microphone audio before listening again.
            send_event({"type": "input_audio_buffer.clear"})

            resume_input_at = time.monotonic() + 0.3
            mute_input.clear()
            print("🎤 NEXUS ready for next question.", flush=True)
            status = response.get("status")

            if status not in ("completed", "cancelled"):
                print("Response status:", status)
                print("Details:", response.get("status_details"))

        elif kind == "error":
            print("API ERROR:", event.get("error"))
            break

except KeyboardInterrupt:
    print("\nNEXUS stopped by user.")

except Exception as error:
    print("\nNEXUS ERROR:", error)

finally:
    stop.set()

    if recorder and recorder.poll() is None:
        recorder.terminate()
        try:
            recorder.wait(timeout=2)
        except subprocess.TimeoutExpired:
            recorder.kill()

    stop_player()

    if ws:
        ws.close()

    print("NEXUS session closed.")
