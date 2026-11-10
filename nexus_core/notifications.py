import shutil
import subprocess


def send_notification(title, message, urgency="normal"):
    if not shutil.which("notify-send"):
        return False

    try:
        result = subprocess.run(
            [
                "notify-send",
                "-a", "NEXUS AI",
                "-u", urgency,
                "-t", "8000",
                title,
                message,
            ],
            capture_output=True,
            timeout=5,
            check=False,
        )

        return result.returncode == 0

    except (OSError, subprocess.TimeoutExpired):
        return False


if __name__ == "__main__":
    success = send_notification(
        "NEXUS AI",
        "Smart Notification System successfully activated."
    )

    print(
        "✅ Notification command successful"
        if success
        else "❌ Notification command failed"
    )
