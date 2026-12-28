import base64
import os
from dotenv import load_dotenv
import json
import subprocess
import wave
from pathlib import Path

import websocket

ROOT = Path.home() / "NEXUS-AI"
INPUT = ROOT / "audio" / "recording.wav"
OUTPUT = ROOT / "audio" / "nexus-realtime-reply.wav"

MODEL = "gpt-realtime-2.1-mini"
URL = f"wss://api.openai.com/v1/realtime?model={MODEL}"

if not INPUT.exists():
    raise SystemExit("Recording missing: " + str(INPUT))

load_dotenv(ROOT / ".env")

key = os.getenv("OPENAI_API_KEY")

if not key:
    raise SystemExit("NEXUS Error: OPENAI_API_KEY missing in .env")


print("NEXUS: Preparing microphone recording...")

audio = subprocess.run(
    [
        "ffmpeg", "-nostdin", "-v", "error",
        "-i", str(INPUT),
        "-ar", "24000",
        "-ac", "1",
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-"
    ],
    capture_output=True,
    check=True
).stdout

ws = None

try:
    print("NEXUS: Connecting to OpenAI...")

    ws = websocket.create_connection(
        URL,
        header=[f"Authorization: Bearer {key}"],
        timeout=30
    )

    def send(event):
        ws.send(json.dumps(event))

    def receive():
        return json.loads(ws.recv())

    send({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": MODEL,
            "output_modalities": ["audio"],
            "instructions": (
                "You are NEXUS, a friendly personal AI assistant. "
                "Speak natural, clear English with a warm, calm tone. "
                "Keep replies brief. This is a voice quality test. "
                "You cannot operate the computer in this test."
            ),
            "audio": {
                "input": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": 24000
                    },
                    "turn_detection": None
                },
                "output": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": 24000
                    },
                    "voice": "marin"
                }
            }
        }
    })

    while True:
        event = receive()

        if event["type"] == "session.updated":
            break

        if event["type"] == "error":
            raise RuntimeError(event["error"])

    print("NEXUS: Sending your voice...")

    for start in range(0, len(audio), 9600):
        chunk = audio[start:start + 9600]

        send({
            "type": "input_audio_buffer.append",
            "audio": base64.b64encode(chunk).decode()
        })

    send({"type": "input_audio_buffer.commit"})
    send({"type": "response.create"})

    output_audio = bytearray()

    print("NEXUS: Generating voice response...")

    while True:
        event = receive()
        event_type = event.get("type")

        if event_type == "response.output_audio.delta":
            output_audio.extend(
                base64.b64decode(event["delta"])
            )

        elif event_type == "error":
            raise RuntimeError(event["error"])

        elif event_type == "response.done":
            response = event.get("response", {})

            if response.get("status") != "completed":
                print("Response status:", response.get("status"))
                print("Details:", response.get("status_details"))

            break

    if not output_audio:
        raise RuntimeError("No audio was returned.")

    with wave.open(str(OUTPUT), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(output_audio)

    print("NEXUS: Playing response...")

    subprocess.run(
        ["pw-play", str(OUTPUT)],
        check=True
    )

finally:
    if ws:
        ws.close()
