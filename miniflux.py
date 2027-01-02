"""Sync one shelf at a time. Mutations require an explicit user action."""

import hashlib
import html
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pictures

DATA = Path("/mnt/us/inkwell-rss")
HOME = DATA
SHELVES = {
    "latest": "entries?",
    "unread": "entries?status=unread&",
    "starred": "entries?starred=true&",
}
LIMIT = 30
IMAGE_RETRIES = 2
ACCOUNTS = Path("/usr/local/apps/rss/accounts")
PROFILE = None


def write(path, data):
    tmp = path.with_suffix(path.suffix + ".new")
    with tmp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def clean(value):
    return " ".join(
        re.sub(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]",
            "",
            str(value or ""),
        ).split()
    )


class Text(HTMLParser):
    blocks = frozenset(
        [
            "address",
            "article",
            "aside",
            "blockquote",
            "br",
            "div",
            "dl",
            "dt",
            "dd",
            "figcaption",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "hr",
            "li",
            "ol",
            "p",
            "pre",
            "section",
            "table",
            "tr",
            "ul",
        ]
    )

    def __init__(self):
        super().__init__()
        self.parts = []
        self.images = []
        self.hide = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "svg", "iframe", "noscript"):
            self.hide += 1
        if not self.hide:
            if tag == "img":
                a = dict(attrs)
                if (
                    a.get("src")
                    and a.get("width") not in ("1", "0")
                    and a.get("height") not in ("1", "0")
                ):
                    self.parts.append("\n\x01" + str(len(self.images)) + "\n")
                    self.images.append((a["src"], clean(a.get("alt"))[:240]))
            if tag in self.blocks:
                self.parts.append("\n")
            if tag == "li":
                self.parts.append("• ")
            if tag in ("td", "th"):
                self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "svg", "iframe", "noscript"):
            self.hide = max(0, self.hide - 1)
        if not self.hide and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hide:
            self.parts.append(data.replace("\x01", "").replace("\n", " "))


def images_on():
    return (DATA / "images").is_file()


def fetch_image(url, index, retries):
    failures = retries.pop(index, 0)
    try:
        result = pictures.download(url)
    except pictures.TemporaryFailure:
        if failures < IMAGE_RETRIES:
            retries[index] = failures + 1
        return None
    if not result and pictures.exhausted():
        # A sync limit can interrupt a retry without using up the attempt.
        retries[index] = failures
    return result


def book(uid, title, source, body, base_url="", dest=None):
    enabled = images_on()
    version = (
        hashlib.sha256(json.dumps([3, title, source, body, base_url, enabled]).encode())
        .hexdigest()
        .encode()
    )
    # The cursor tracks unattempted images. Transient failures before it
    # retry independently, so one slow host cannot block later pictures.
    resume = 0
    retries = {}
    cached = {}
    if dest and dest.is_file():
        try:
            with zipfile.ZipFile(dest) as z:
                checksum, minutes, state = z.comment.split(b":", 2)
                if checksum == version:
                    cursor, separator, failures = state.partition(b":")
                    if not separator:
                        # Older caches recorded no failures. Recheck only missing images.
                        cursor = b"0"
                    if (not cursor and not failures) or pictures.exhausted():
                        return None, int(minutes)
                    budget = pictures.MAX_BOOK
                    for info in z.infolist():
                        match = re.fullmatch(
                            r"image([0-9]+)\.(jpeg|png)", info.filename
                        )
                        if match and info.file_size <= min(budget, pictures.MAX_FILE):
                            cached[int(match[1])] = (match[2], z.read(info))
                            budget -= info.file_size
                    if failures:
                        retries = {int(k): int(v) for k, v in json.loads(failures)}
                    resume = int(cursor) if cursor else None
        except (OSError, zipfile.BadZipFile, ValueError, RuntimeError, TypeError):
            cached.clear()
            retries.clear()
    deferred = b""
    attempts = 0
    parser = Text()
    parser.feed(body[:600000])
    parser.close()
    fragments = []
    files = []
    manifest = ""
    seen = set()
    words = 0
    space = pictures.MAX_BOOK - sum(len(blob) for _, blob in cached.values())
    for raw in "".join(parser.parts).splitlines():
        if (
            raw.startswith("\x01")
            and raw[1:].isdecimal()
            and int(raw[1:]) < len(parser.images)
        ):
            index = int(raw[1:])
            src, alt = parser.images[index]
            try:
                url = urljoin(base_url, src)
                parsed = urlsplit(url)
            except ValueError:
                continue
            key = (
                (parsed.hostname, parsed.path)
                if parsed.path.lower().endswith((".jpg", ".jpeg", ".png"))
                else url
            )
            if key in seen:
                retries.pop(index, None)
                continue
            result = cached.get(index)
            fresh = resume is not None and index >= resume
            if enabled and not result and (fresh or index in retries):
                if not space:
                    retries.pop(index, None)
                elif attempts >= 8 or pictures.exhausted():
                    if fresh and not deferred:
                        deferred = str(index).encode()
                else:
                    attempts += 1
                    result = fetch_image(url, index, retries)
                    if result and len(result[1]) > space:
                        result = None
                    if result:
                        space -= len(result[1])
            if result:
                seen.add(key)
                kind, blob = result
                name = f"image{index}.{kind}"
                manifest += f'<item id="img{len(files)}" href="{name}" media-type="image/{kind}"/>'
                files.append((name, blob))
                fragments.append(f'<p><img src="{name}" alt="{html.escape(alt)}"/></p>')
            elif alt:
                fragments.append("<p><em>" + html.escape(alt) + "</em></p>")
        else:
            paragraph = clean(raw)
            if paragraph:
                words += len(paragraph.split())
                fragments.append("<p>" + html.escape(paragraph) + "</p>")
    minutes = max(1, round(words / 220))
    content = "".join(fragments) or "<p>No readable text in this entry.</p>"
    title, source = html.escape(title), html.escape(source)
    data = io.BytesIO()
    with zipfile.ZipFile(
        data, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
    ) as z:
        failures = json.dumps(list(retries.items())).encode() if retries else b""
        z.comment = b":".join((version, str(minutes).encode(), deferred, failures))
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr(
            "META-INF/container.xml",
            """<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""",
        )
        for name, blob in files:
            z.writestr(name, blob, compress_type=zipfile.ZIP_STORED)
        z.writestr(
            "book.opf",
            f"""<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">miniflux-{uid}</dc:identifier><dc:title>{title}</dc:title><dc:creator>{source}</dc:creator><dc:language>en</dc:language></metadata><manifest><item id="a" href="article.xhtml" media-type="application/xhtml+xml"/><item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>{manifest}</manifest><spine toc="toc"><itemref idref="a"/></spine></package>""",
        )
        z.writestr(
            "toc.ncx",
            f"""<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head><meta name="dtb:uid" content="miniflux-{uid}"/></head><docTitle><text>{title}</text></docTitle><navMap><navPoint id="p" playOrder="1"><navLabel><text>{title}</text></navLabel><content src="article.xhtml"/></navPoint></navMap></ncx>""",
        )
        z.writestr(
            "article.xhtml",
            f"""<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title><style>h1{{font-size:1.4em;text-align:left}}p{{margin:.6em 0}}img{{max-width:100%;max-height:85%;height:auto}}</style></head><body><h1>{title}</h1><p><em>{source}</em></p>{content}</body></html>""",
        )
    return data.getvalue(), minutes


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_url(value):
    u = urlsplit(value)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or any(c.isspace() for c in value)
    ):
        raise ValueError("Enter an HTTPS URL")
    return value


def signup(stream):
    name, base, token = [stream.readline().strip() for _ in range(3)]
    if (
        not name
        or len(name) > 40
        or not token
        or not token.isascii()
        or not token.isprintable()
    ):
        raise ValueError("Invalid account details")
    base = check_url(base.rstrip("/"))
    if urlsplit(base).query or urlsplit(base).fragment:
        raise ValueError("Invalid server")
    details = {"base": base, "token": token}
    account = request(details, "me")
    details["user"] = int(account["id"])
    # Account slots keep the API key off the shared drive.
    for slot in range(1, 7):
        folder = ACCOUNTS / str(slot)
        path = folder / "account.json"
        if path.exists():
            prev = json.loads(path.read_bytes())
            if (prev["base"], prev["user"]) != (base, details["user"]):
                continue
        folder.mkdir(exist_ok=True, parents=True, mode=0o700)
        write(path, json.dumps(details).encode())
        write(folder / "label", clean(name).encode())
        return
    raise ValueError("No free account slots")


def select_profile(slot):
    global PROFILE, HOME
    if slot not in ("1", "2", "3", "4", "5", "6"):
        raise ValueError("Invalid profile")
    HOME = DATA / "profiles" / slot
    PROFILE = json.loads((ACCOUNTS / slot / "account.json").read_bytes())


def api(path, update=None):
    if PROFILE is None:
        raise ValueError("Choose an account")
    return request(PROFILE, path, update)


def request(account, path, update=None):
    req = urllib.request.Request(
        check_url(account["base"]) + "/v1/" + path,
        method=("POST" if path == "feeds" else "PUT") if update else "GET",
        data=json.dumps(update).encode() if update else None,
        headers={
            "X-Auth-Token": account["token"],
            "Content-Type": "application/json",
            "User-Agent": "Inkwell-Miniflux/1",
        },
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as resp:
        raw = resp.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Response too large")
        return json.loads(raw) if raw else {}


def pending():
    path = HOME / "pending.json"
    return json.loads(path.read_bytes()) if path.exists() else {}


def rows(shelf):
    path = HOME / (shelf + ".tsv")
    return (
        [s.split("\t") for s in path.read_text().splitlines()] if path.exists() else []
    )


def save(shelf, records):
    write(
        HOME / (shelf + ".tsv"),
        "".join("\t".join(row) + "\n" for row in records).encode(),
    )


def cache_keys():
    return {p.stem for p in HOME.glob("*.tsv") if p.stem != "feeds"}


def refresh_feeds():
    feeds = api("feeds")
    rows_ = []
    for feed in sorted(feeds, key=lambda f: f["title"].casefold()):
        rows_.append(
            [
                str(int(feed["id"])),
                "read",
                "-",
                "-",
                "Miniflux",
                clean(feed["title"])[:180] or "Untitled",
            ]
        )
    save("feeds", rows_)


def route(shelf):
    key = shelf.removesuffix("-unread")
    if key.isdecimal():
        path = f"feeds/{int(key)}/entries?"
    else:
        path = SHELVES[key]
    if shelf != key:
        path += "status=unread&"
    return path


def mark(uid, status):
    assert uid.isdecimal() and status in ("read", "unread")
    queue = pending()
    queue[uid] = status
    write(HOME / "pending.json", json.dumps(queue).encode())
    for s in cache_keys():
        records = rows(s)
        if any(row[0] == uid for row in records):
            for row in records:
                if row[0] == uid:
                    row[1] = status
            save(s, records)


def flush():
    queue = pending()
    for status in ("read", "unread"):
        ids = [int(uid) for uid, v in queue.items() if v == status]
        if ids:
            api("entries", {"entry_ids": ids, "status": status})
            queue = {k: v for k, v in queue.items() if v != status}
            write(HOME / "pending.json", json.dumps(queue).encode())


def sync(shelf):
    path = route(shelf)
    flush()
    records = []
    path = path + f"order=published_at&direction=desc&limit={LIMIT}"
    entries = api(path)["entries"]
    for entry in entries[:LIMIT]:
        uid = str(int(entry["id"]))
        dest = HOME / (uid + ".epub")
        title = clean(entry["title"])[:220] or "Untitled"
        source = clean(entry["feed"]["title"])[:70] or "Miniflux"
        date = clean(entry["published_at"])[:10]
        status = "read" if entry["status"] == "read" else "unread"
        body = entry.get("content") or ""
        payload, minutes = book(uid, title, source, body, entry.get("url", ""), dest)
        if payload is not None:
            write(dest, payload)
        duration = f"{minutes} min"
        records.append([uid, status, duration, date, source, title])
    # Propagate read state into cached views of the same entries.
    statuses = {r[0]: r[1] for r in records}
    for key in cache_keys() - {shelf}:
        cached = rows(key)
        changed = False
        for r in cached:
            if r[0] in statuses and r[1] != statuses[r[0]]:
                r[1] = statuses[r[0]]
                changed = True
        if changed:
            save(key, cached)
    save(shelf, records)
    keep = {row[0] for s in cache_keys() for row in rows(s)}
    for f in HOME.glob("*.epub"):
        if f.stem.isdecimal() and f.stem not in keep:
            f.unlink()


def main(args):
    if args == ["signup"]:
        os.umask(0o077)
        signup(sys.stdin)
        return
    select_profile(os.environ["INK_ACCOUNT"])
    HOME.mkdir(parents=True, exist_ok=True)
    if len(args) == 2 and args[0] == "add":
        url = args[1].strip()
        if "://" not in url:
            url = "https://" + url
        reply = api("feeds", {"feed_url": check_url(url)})
        try:
            refresh_feeds()
            new_id = str(int(reply["feed_id"]))
            sync(new_id)
            write(HOME / "added", new_id.encode())
        except (OSError, ValueError, KeyError):
            sys.exit(10)
    elif args == ["index"]:
        refresh_feeds()
    elif args == ["flush"]:
        flush()
    elif len(args) == 2 and args[0] == "sync":
        sync(args[1])
    elif len(args) == 3 and args[0] == "mark":
        mark(*args[1:])
    else:
        raise ValueError("Unknown action")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except urllib.error.HTTPError as err:
        sys.exit(3 if err.code in (401, 403) else 4)
    except (OSError, urllib.error.URLError):
        sys.exit(2)
    except (ValueError, KeyError, TypeError, IndexError):
        sys.exit(5)
