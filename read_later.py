"""Queue a reviewed article in Miniflux for the next reader sync."""

import argparse
import json
import os
from html import escape
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

import miniflux


def canonical(url):
    parts = urlsplit(miniflux.check_url(url))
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


def prepare(article):
    url = canonical(required(article, "url"))
    title = required(article, "title")
    author = required(article, "author")
    source = required(article, "source")
    body = [f"<p>{escape(source)}</p>"]
    if "blocks" not in article:
        body.append("<p>Summary</p><p>" + escape(required(article, "summary")) + "</p>")
    else:
        rights = required(article, "rights")
        blocks = article["blocks"]
        if not isinstance(blocks, list) or "summary" in article:
            raise ValueError("Supply either a summary or licensed blocks")
        if not any(isinstance(b, str) and b.strip() for b in blocks):
            raise ValueError("Missing article text")
        for block in blocks:
            if isinstance(block, str):
                body.append(f"<p>{escape(miniflux.clean(block))}</p>")
            elif "heading" in block:
                body.append("<h2>" + escape(required(block, "heading")) + "</h2>")
            else:
                credit = escape(required(block, "credit"))
                alt = escape(required(block, "alt"))
                src = escape(miniflux.check_url(required(block, "image")))
                body.append(f'<img src="{src}" alt="{alt}"/><p>{credit}</p>')
        body.append(f"<p>{escape(rights)}</p>")
    content = "".join(body)
    if len(content) > 600000:
        raise ValueError("Article exceeds the reader's text limit")
    return {
        "url": url,
        "title": title,
        "author": author,
        "content": content,
        "status": "unread",
        "tags": [miniflux.READ_LATER_TAG],
    }


def queue_id(account):
    # OPML can create a private, non-polling feed without hosting an RSS endpoint.
    def lookup():
        return next(
            (
                f["id"]
                for f in miniflux.request(account, "feeds")
                if f["feed_url"] == miniflux.READ_LATER_URL
            ),
            None,
        )

    existing = lookup()
    if existing:
        return existing
    opml = f"""<opml version="2.0" xmlns:miniflux="https://miniflux.app/opml">
    <body><outline type="rss" text="Read Later" xmlUrl="{miniflux.READ_LATER_URL}"
    miniflux:disabled="true"/></body></opml>"""
    miniflux.request(account, "import", opml.encode())
    created = lookup()
    if not created:
        raise ValueError("Miniflux did not create the Read Later feed")
    return created


def enqueue(account, article):
    entry = prepare(article)
    path = f"feeds/{queue_id(account)}/entries"
    # Miniflux reapplies status even on duplicate imports. Check all pages first.
    cursor = ""
    while True:
        page = miniflux.request(
            account, path + "?order=id&direction=desc&limit=30" + cursor
        )
        for old in page["entries"]:
            if old["url"] == entry["url"]:
                return old["id"]
        if len(page["entries"]) >= page["total"] or not page["entries"]:
            break
        cursor = f"&before_entry_id={page['entries'][-1]['id']}"
    return miniflux.request(account, path + "/import", entry)["id"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("article", type=Path)
    path = parser.parse_args().article
    account = {
        "base": os.environ["MINIFLUX_URL"].rstrip("/"),
        "token": os.environ["MINIFLUX_API_KEY"],
    }
    print(enqueue(account, json.loads(path.read_bytes())))
