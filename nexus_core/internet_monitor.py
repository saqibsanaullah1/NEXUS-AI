import json
import socket
import ssl
import time
from datetime import datetime


def check_internet():
    start = time.monotonic()

    result = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "dns_working": False,
        "https_working": False,
        "internet_available": False,
        "latency_ms": None,
        "error": None,
    }

    host = "www.cloudflare.com"

    try:
        addresses = socket.getaddrinfo(
            host, 443, type=socket.SOCK_STREAM
        )
        result["dns_working"] = True

    except (socket.gaierror, OSError) as exc:
        result["error"] = f"DNS lookup failed: {type(exc).__name__}"
        return result

    try:
        context = ssl.create_default_context()

        with socket.create_connection(
            (host, 443), timeout=3
        ) as connection:
            connection.settimeout(3)

            with context.wrap_socket(
                connection, server_hostname=host
            ) as secure_connection:

                request = (
                    f"HEAD / HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    f"Connection: close\r\n\r\n"
                )

                secure_connection.sendall(
                    request.encode("ascii")
                )

                response = secure_connection.recv(1024)

        if response.startswith(b"HTTP/"):
            result["https_working"] = True
            result["internet_available"] = True
            result["latency_ms"] = round(
                (time.monotonic() - start) * 1000, 1
            )
        else:
            result["error"] = "Unexpected HTTPS response"

    except (OSError, ssl.SSLError) as exc:
        result["error"] = (
            f"HTTPS check failed: {type(exc).__name__}"
        )

    return result


if __name__ == "__main__":
    print("\n=== NEXUS INTERNET MONITOR ===")
    print(json.dumps(check_internet(), indent=2))
