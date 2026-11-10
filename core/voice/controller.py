import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.commands.processor import process_command

WHISPER_DIR = ROOT / "engines" / "whisper.cpp"
WHISPER = WHISPER_DIR / "build" / "bin" / "whisper-cli"
MODEL = WHISPER_DIR / "models" / "ggml-small.bin"

AUDIO_DIR = ROOT / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

RAW_AUDIO = AUDIO_DIR / "recording.wav"
READY_AUDIO = AUDIO_DIR / "recording-16k.wav"


def record_audio():
    print("NEXUS: Recording shuru ho rahi hai.")
    print("Apni command bolein. Recording rokne ke liye ENTER dabayein.")

    process = subprocess.Popen([
        "pw-record",
        "--rate", "48000",
        "--channels", "1",
        str(RAW_AUDIO),
    ])

    try:
        input()
    finally:
        process.terminate()

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def convert_audio():
    subprocess.run([
        "ffmpeg",
        "-nostdin",
        "-y",
        "-loglevel", "error",
        "-i", str(RAW_AUDIO),
        "-ar", "16000",
        "-ac", "1",
        "-c:a", "pcm_s16le",
        str(READY_AUDIO),
    ], check=True)


def transcribe():
    result = subprocess.run([
        str(WHISPER),
        "-m", str(MODEL),
        "-f", str(READY_AUDIO),
        "-l", "ur",
        "-t", "4",
        "-nt",
        "-np",
    ], capture_output=True, text=True, check=True)

    return result.stdout.strip()


def main():
    if not WHISPER.is_file() or not MODEL.is_file():
        print("NEXUS: Whisper executable ya model missing hai.")
        return

    record_audio()

    if not RAW_AUDIO.is_file() or RAW_AUDIO.stat().st_size < 100:
        print("NEXUS: Recording nahi mili.")
        return

    convert_audio()

    print("NEXUS: Aapki awaaz process kar raha hoon...")

    recognized_text = transcribe()

    print(f"\nAapne kaha: {recognized_text}")

    response = process_command(recognized_text)

    print(f"\n{response}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"NEXUS Error: {error}")
