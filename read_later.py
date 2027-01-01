"""Build a reviewed article or linked summary. Only --send contacts the reader."""

import argparse
import hashlib
import json
import subprocess
from html import escape
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

import miniflux
import pictures
import rss


def canonical(url):
    parts = urlsplit(rss.url_ok(url))
    query = []
    for param in parts.query.split("&"):
        key = unquote_plus(param.partition("=")[0]).lower()
        if not key.startswith("utm_") and key not in {"gclid", "fbclid"}:
            query.append(param)
    host = parts.netloc.lower()
    if parts.port == 443:
        host = host.removesuffix(":443")
    return parts._replace(
        netloc=host, path=parts.path or "/", query="&".join(query), fragment=""
    ).geturl()


def required(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not miniflux.clean(value):
        raise ValueError(f"Missing {key}")
    return miniflux.clean(value)


def build(path):
    article = json.loads(path.read_bytes())
    url = canonical(required(article, "url"))
    title = required(article, "title")
    author = required(article, "author")
    source = required(article, "source")
    uid = rss.ident("read-later\n" + url)
    html = [f'<p><a href="{escape(url)}">{escape(source)}</a></p>']
    files = []
    size = words = 0
    if "blocks" in article:
        rights = required(article, "rights")
        blocks = article["blocks"]
        if not isinstance(blocks, list) or "summary" in article:
            raise ValueError("Supply either a summary or licensed blocks")
    else:
        html.append("<h2>Summary</h2>")
        blocks = [required(article, "summary")]
        rights = None
    for block in blocks:
        if isinstance(block, str):
            text = miniflux.clean(block)
            words += len(text.split())
            html.append(f"<p>{escape(text)}</p>")
        elif "heading" in block:
            html.append("<h2>" + escape(required(block, "heading")) + "</h2>")
        else:
            credit = required(block, "credit")
            alt = required(block, "alt")
            image = (path.parent / required(block, "image")).resolve()
            if image.parent != path.parent.resolve() or not image.is_file():
                raise ValueError("Keep licensed images beside the article")
            with image.open("rb") as stream:
                data = stream.read(pictures.MAX_FILE + 1)
            size += len(data)
            kind = pictures.inspect(data) if len(data) >= 24 else None
            if not kind or len(data) > pictures.MAX_FILE or size > pictures.MAX_BOOK:
                raise ValueError("Invalid or oversized illustration")
            name = f"image{len(files)}.{kind}"
            files.append((name, data))
            html.append(
                f'<p><img style="width:100%" src="{name}" alt="{escape(alt)}"/></p>'
                f"<p><em>{escape(alt)} {escape(credit)}</em></p>"
            )
    if not words:
        raise ValueError("Missing article text")
    if rights:
        html.append(f"<p><em>{escape(rights)}</em></p>")
    payload, minutes = miniflux.epub(
        uid,
        title,
        author,
        "".join(html),
        files,
        max(1, round(words / 220)),
        uid.encode(),
        publisher=source,
        url=url,
    )
    if len(payload) > rss.MAX_TRANSFER:
        raise ValueError("Article exceeds 6 MiB")
    meta = {
        "title": title,
        "url": url,
        "minutes": minutes,
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    return uid, meta, payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("article", type=Path)
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    uid, meta, payload = build(args.article)
    output = args.article.with_name(uid + ".epub")
    miniflux.write(output, payload)
    print(output, flush=True)
    if args.send:
        subprocess.run(
            [
                "inkwell-ssh",
                "--wifi",
                "/usr/bin/python3 -IB /usr/local/apps/rss/rss.py receive",
            ],
            input=json.dumps(meta).encode() + b"\n" + payload,
            check=True,
        )


if __name__ == "__main__":
    main()
