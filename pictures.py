"""Bounded offline illustrations. No cookies, account headers or redirects."""

import ipaddress
import socket
import struct
import subprocess
import time
from urllib.parse import urlsplit

MAX_FILE = 2 * 1024 * 1024
MAX_BOOK = 5 * 1024 * 1024
MAX_SYNC = 14 * 1024 * 1024
remaining = MAX_SYNC
deadline = None


class TemporaryFailure(Exception):
    """A later refresh may be able to fetch this image."""


def inspect(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        kind = "png"
    elif data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        i = 2
        while i + 9 < len(data) and data[i] == 255:
            if data[i + 1] in (192, 193, 194):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                kind = "jpeg"
                break
            n = int.from_bytes(data[i + 2 : i + 4], "big")
            if n < 2:
                return None
            i += 2 + n
        else:
            return None
    else:
        return None
    if min(w, h) < 48 or max(w, h) > 5200 or w * h > 8500000:
        return None
    return kind


def exhausted():
    return remaining < 1024 or (deadline is not None and time.monotonic() >= deadline)


def download(url):
    global remaining, deadline
    if deadline is None:
        deadline = time.monotonic() + 25
    if exhausted() or len(url) > 2048:
        return None
    try:
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or u.username is not None
            or u.port not in (443, None)
            or not u.hostname
            or not u.hostname.isascii()
            or u.hostname.endswith(".")
            or any(
                c not in "abcdefghijklmnopqrstuvwxyz0123456789-." for c in u.hostname
            )
            or "." not in u.hostname
            or u.hostname.endswith(
                (".local", ".internal", ".localhost", ".lan", "gravatar.com")
            )
        ):
            return None
        addrs = socket.getaddrinfo(u.hostname, 443, socket.AF_INET, socket.SOCK_STREAM)
        addr = addrs[0][4][0]
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast:
            return None
        limit = min(MAX_FILE, remaining)
        # Pin the address checked above. curl still verifies the original host's TLS certificate.
        result = subprocess.run(
            [
                "/usr/bin/curl",
                "-q",
                "--silent",
                "--fail",
                "--write-out",
                "%{stderr}%{http_code}",
                "--globoff",
                "--noproxy",
                "*",
                "--resolve",
                f"{u.hostname}:443:{addr}",
                "--proto",
                "=https",
                "--max-time",
                "6",
                "--max-filesize",
                str(limit),
                "-H",
                "Accept: image/jpeg, image/png",
                "--",
                url,
            ],
            check=False,
            capture_output=True,
            timeout=8,
        )
        remaining -= len(result.stdout)
        if result.returncode == 63 and limit < MAX_FILE:
            # curl hit the remaining sync allowance, not the per-file limit.
            remaining = 0
        # With --fail, curl uses 22 for both permanent and transient HTTP errors.
        if result.returncode == 22 and result.stderr in (
            b"408",
            b"429",
            b"500",
            b"502",
            b"503",
            b"504",
        ):
            raise TemporaryFailure
        if result.returncode in (6, 7, 18, 28, 52, 55, 56):
            raise TemporaryFailure
        if result.returncode or len(result.stdout) > limit:
            return None
        kind = inspect(result.stdout)
        if kind:
            return kind, result.stdout
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        raise TemporaryFailure from error
    except socket.gaierror as error:
        if error.errno == socket.EAI_AGAIN:
            raise TemporaryFailure from error
        return None
    except (OSError, ValueError, IndexError, struct.error):
        return None
    return None
