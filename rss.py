"""Direct RSS and Atom subscriptions. No Miniflux credentials or server required."""

import fcntl
import hashlib
import html
import io
import json
import sys
import urllib.request
import zipfile
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from miniflux import book, clean, images_on, write

HOME = Path("/mnt/us/inkwell-rss")
MAX_BYTES = 2 * 1024 * 1024
MAX_FEEDS = 24
PER_FEED = 15


def ident(s):
    return str(int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big"))


READ_LATER = ident("inkwell:read-later")
MAX_TRANSFER = 6 * 1024 * 1024


def url_ok(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or len(url) > 1024
    ):
        raise ValueError("Use HTTPS without embedded credentials")
    return url


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, url_ok(newurl))


def fetch(url):
    request = urllib.request.Request(
        url_ok(url),
        headers={
            "User-Agent": "Inkwell-Feeds/1",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
        },
    )
    with urllib.request.build_opener(SecureRedirect).open(
        request, timeout=12
    ) as response:
        return response.read(MAX_BYTES + 1)


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def value(node, *names):
    for name in names:
        for child in node:
            if local(child.tag) == name:
                if name == "link" and child.get("href"):
                    return child.get("href")
                text = " ".join(child.itertext()).strip()
                if text:
                    return text
    return ""


def timestamp(raw):
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            dt = parse(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC).isoformat()
        except (ValueError, TypeError, OverflowError):
            pass
    return ""


class FeedTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("Feed DTDs are not supported")


def parse(url, data):
    if len(data) > MAX_BYTES:
        raise ValueError("Feed exceeds 2 MiB")
    root = ET.fromstring(data, parser=ET.XMLParser(target=FeedTree()))
    kind = local(root.tag)
    if kind == "feed":
        channel = root
    elif kind in ("rss", "rdf"):
        channel = next((c for c in root if local(c.tag) == "channel"), None)
        if channel is None:
            raise ValueError("Missing RSS channel")
    else:
        raise ValueError("Expected RSS or Atom")
    source = (
        clean(html.unescape(value(channel, "title")))[:70]
        or urlsplit(url).hostname[:70]
    )
    items = {}
    for entry in root if kind == "rdf" else channel:
        if local(entry.tag) not in ("item", "entry"):
            continue
        link = value(entry, "link")
        title = (
            clean(html.unescape(value(entry, "title")))[:220]
            or link[:220]
            or "Untitled"
        )
        date = timestamp(value(entry, "published", "pubdate", "date", "updated"))
        uid = ident(url + "\n" + (value(entry, "guid", "id") or link or title + date))
        body = value(entry, "encoded", "content", "description", "summary")
        if not body:
            body = "<p>This feed only provides a link.</p>"
        if link.startswith(("http://", "https://")):
            body += "<p>" + html.escape(link[:500]) + "</p>"
        items[uid] = (title, date, body)
        if len(items) >= PER_FEED:
            break
    return source, items


def state():
    path = HOME / "subscriptions.json"
    return json.loads(path.read_bytes()) if path.exists() else {}


def download(url, old):
    source, items = parse(url, fetch(url))
    entries = {}
    for uid, (title, date, body) in items.items():
        prev = old.get(uid, {})
        dest = HOME / (uid + ".epub")
        fingerprint = ident(title + body + str(images_on()))
        if prev.get("version") != fingerprint or not dest.is_file():
            payload, minutes = book(uid, title, source, body, url)
            write(dest, payload)
        else:
            minutes = prev["minutes"]
        entries[uid] = {
            "title": title,
            "date": date,
            "minutes": minutes,
            "version": fingerprint,
            "read": prev.get("read", False),
        }
    return {"url": url, "title": source, "entries": entries}


def save(feeds, *, prune=True):
    def table(name, rows):
        write(
            HOME / (name + ".tsv"),
            "".join("\t".join(row) + "\n" for row in rows).encode(),
        )

    write(HOME / "subscriptions.json", json.dumps(feeds).encode())
    index = []
    allrows = []
    keep = set()
    for key, feed in feeds.items():
        rows = []
        for uid, entry in feed["entries"].items():
            keep.add(uid)
            row = [
                uid,
                "read" if entry["read"] else "unread",
                str(entry["minutes"]) + " min",
                entry["date"][:10] or "Undated",
                feed["title"],
                entry["title"],
            ]
            rows.append(row)
            allrows.append((entry["date"], row))
        # Stable ordering preserves source order for undated items.
        rows.sort(
            key=lambda row, data=feed["entries"]: data[row[0]]["date"], reverse=True
        )
        table(key, rows)
        unread = sum(r[1] == "unread" for r in rows)
        index.append(
            [
                key,
                "unread" if unread else "read",
                f"{unread} new",
                f"{len(rows)} items",
                clean(urlsplit(feed["url"]).hostname)[:70],
                feed["title"],
            ]
        )
    table("feeds", index)
    latest = [row for _, row in sorted(allrows, key=lambda v: v[0], reverse=True)]
    table("latest", latest[:60])
    table("unread", [r for r in latest if r[1] == "unread"][:60])
    if not prune:
        return
    for path in HOME.iterdir():
        if path.stem.isdecimal() and (
            (path.suffix == ".epub" and path.stem not in keep)
            or (path.suffix == ".tsv" and path.stem not in feeds)
        ):
            path.unlink()


def idle_home(
    proc=Path("/proc"),
    hall=Path("/sys/devices/system/wario_hall/wario_hall0/hall_detect"),
):
    if hall.read_text().strip() != "0":
        return False
    homes, parents = [], set()
    for path in proc.glob("[0-9]*/stat"):
        try:
            stat = path.read_text()
        except FileNotFoundError:
            continue
        name, _, fields = stat.rpartition(")")
        name = name.partition("(")[2]
        if name in {"rss", "books", "settings", "arxiv"}:
            return False
        if name == "home":
            homes.append(path.parent.name)
        parents.add(fields.split()[1])
    return len(homes) == 1 and homes[0] not in parents


def receive(stream):
    data = stream.read(MAX_TRANSFER + 1)
    if len(data) > MAX_TRANSFER:
        raise ValueError("Article exceeds 6 MiB")
    # Read the source and the existing book cache comment from the reviewed EPUB.
    with zipfile.ZipFile(io.BytesIO(data)) as book_file:
        if (
            sum(i.file_size for i in book_file.infolist()) > MAX_TRANSFER
            or book_file.testzip()
        ):
            raise ValueError("Oversized or damaged EPUB")
        package = ET.fromstring(
            book_file.read("book.opf"), parser=ET.XMLParser(target=FeedTree())
        )
        title = clean(package.findtext(".//{*}title"))[:220]
        url = url_ok(package.findtext(".//{*}source", ""))
        uid = ident("read-later\n" + url)
        version, minutes = book_file.comment.split(b":")
        if not title or version != uid.encode() or not minutes.isdigit():
            raise ValueError("Expected a Read Later EPUB")

    # A slow sender must not hold the local feed worker lock during transfer.
    with open(__file__, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not idle_home():
            raise ValueError("Leave the cover open and return to Home before sending")
        feeds = state()
        if READ_LATER not in feeds and len(feeds) >= MAX_FEEDS:
            raise ValueError("No free feed slot")
        feed = feeds.setdefault(
            READ_LATER,
            {"title": "Read Later", "url": "inkwell:read-later", "entries": {}},
        )
        entries = feed["entries"]
        path = HOME / (uid + ".epub")
        if uid in entries and path.is_file():
            return "Already delivered"
        if uid not in entries and len(entries) >= 60:
            raise ValueError("Read Later is full")
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Article filename already in use")
        entries[uid] = {
            "title": title,
            "date": datetime.now(UTC).isoformat(),
            "minutes": int(minutes),
            "read": entries.get(uid, {}).get("read", False),
        }
        HOME.mkdir(parents=True, exist_ok=True)
        write(path, data)
        save(feeds, prune=False)
        return "Delivered to Read Later"


def action(cmd, arg="", status=""):
    HOME.mkdir(parents=True, exist_ok=True)
    feeds = state()
    if cmd == "mark" and status in ("read", "unread"):
        for feed in feeds.values():
            if arg in feed["entries"]:
                feed["entries"][arg]["read"] = status == "read"
    elif cmd == "remove" and arg in feeds:
        del feeds[arg]
    elif cmd == "add":
        url = arg.strip()
        if "://" not in url:
            url = "https://" + url
        key = ident(url_ok(url))
        if len(feeds) >= MAX_FEEDS and key not in feeds:
            return 8
        feeds[key] = download(url, feeds.get(key, {}).get("entries", {}))
    elif cmd == "sync":
        if not feeds:
            return 9
        failures = 0
        keys = [arg] if arg in feeds else list(feeds)
        keys = [key for key in keys if key != READ_LATER]
        for key in keys:
            try:
                f = feeds[key]
                feeds[key] = download(f["url"], f["entries"])
            except (OSError, ValueError, ET.ParseError, LookupError):
                failures += 1
        save(feeds)
        if failures:
            return 2 if failures == len(keys) else 7
        return 0
    else:
        raise ValueError("Invalid action")
    save(feeds)
    if cmd == "add":
        write(HOME / "added", key.encode())
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["receive"]:
        try:
            print(receive(sys.stdin.buffer))
            sys.exit(0)
        except (
            OSError,
            ValueError,
            KeyError,
            ET.ParseError,
            zipfile.BadZipFile,
        ) as exc:
            sys.exit(str(exc))
    try:
        with open(__file__, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            sys.exit(action(*sys.argv[1:]))
    except OSError:
        sys.exit(2)
    except (ValueError, ET.ParseError, LookupError):
        sys.exit(5)
