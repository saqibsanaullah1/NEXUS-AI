import shutil
import subprocess
import sys


def _linux_notify(title, message, urgency):
    if not shutil.which("notify-send"):
        return False
    try:
        result = subprocess.run(
            ["notify-send", "-a", "NEXUS AI", "-u", urgency, "-t", "8000", title, message],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _windows_notify(title, message):
    try:
        from winotify import Notification
        toast = Notification(app_id="NEXUS AI", title=title, msg=message)
        toast.show()
        return True
    except Exception:
        pass
    try:
        from plyer import notification
        notification.notify(title=title, message=message, app_name="NEXUS AI", timeout=8)
        return True
    except Exception:
        return False


def _termux_notify(title, message):
    if not shutil.which("termux-notification"):
        return False
    try:
        subprocess.run(
            ["termux-notification", "--title", title, "--content", message],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def send_notification(title, message, urgency="normal"):
    if sys.platform == "win32":
        return _windows_notify(title, message)
    if sys.platform.startswith("linux"):
        if shutil.which("termux-notification"):
            return _termux_notify(title, message)
        return _linux_notify(title, message, urgency)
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
