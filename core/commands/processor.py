import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.system.status import get_system_status


def normalize_text(text):
    """Normalize Urdu and Roman Urdu commands."""
    text = text.lower().strip()

    replacements = {
        "سیبیو": "cpu",
        "سی پی یو": "cpu",
        "سیپیو": "cpu",
        "رام": "ram",
        "ریم": "ram",
        "نیکسس": "nexus",
        "نکسس": "nexus",
        "لیپ ٹاپ": "laptop",
        "لپٹوپ": "laptop",
    }

    for original, replacement in replacements.items():
        text = text.replace(original, replacement)

    return text


def process_command(text):
    command = normalize_text(text)

    system_keywords = (
        "status",
        "سٹیٹس",
        "سٹیٹس",
        "حالت",
        "ram",
        "cpu",
        "memory",
    )

    if any(keyword in command for keyword in system_keywords):
        status = get_system_status()

        return (
            f"NEXUS: Aapke laptop mein "
            f"{status['ram_total']} GiB total RAM hai, "
            f"jismein {status['ram_available']} GiB available hai. "
            f"CPU mein {status['cpu_threads']} logical threads hain."
        )

    return "NEXUS: Main abhi yeh command nahi samajh saka."


if __name__ == "__main__":
    user_command = " ".join(sys.argv[1:])

    if not user_command:
        user_command = input("Aapki command: ")

    print(process_command(user_command))
