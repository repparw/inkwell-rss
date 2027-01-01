import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZipFile

import rss

RSS = b"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Weekend Review</title><item><title>Low light, long walks</title><guid>one</guid><pubDate>Sat, 26 Dec 2026 15:00:00 GMT</pubDate><description>Short extract</description><content:encoded><![CDATA[<p>A longer story.</p><script>BAD</script>]]></content:encoded></item></channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Field Notes</title><entry><title>A design notebook</title><id>two</id><updated>2026-12-28T12:00:00Z</updated><content type="html">&lt;p&gt;The entire entry.&lt;/p&gt;</content></entry></feed>"""


class Feeds(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rss.HOME = Path(tmp.name)

    @patch("rss.fetch", side_effect=[RSS, ATOM, OSError(), ATOM])
    def test_subscribe_and_sync(self, _):
        for host in ("one.example", "https://two.example/feed"):
            self.assertEqual(rss.action("add", host), 0)
        uid = (rss.HOME / "latest.tsv").read_text().split("\t")[0]
        self.assertEqual(uid, rss.ident("https://two.example/feed\ntwo"))
        rss.action("mark", uid, "read")
        self.assertEqual(rss.action("sync", "latest"), 7)
        self.assertNotIn(uid, (rss.HOME / "unread.tsv").read_text())
        for path in rss.HOME.glob("*.epub"):
            with ZipFile(path) as f:
                body = f.read("article.xhtml")
                self.assertNotIn(b"BAD", body)
                self.assertNotIn(b"Short extract", body)
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 2)
        self.assertEqual(rss.action("remove", rss.ident("https://one.example")), 0)
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 1)

    @patch("rss.fetch", return_value=RSS.replace(b"</p>", b'</p><img src="/pic.jpg">'))
    def test_local_refresh_resumes_images_and_keeps_read_state(self, fetch):
        with patch("miniflux.DATA", rss.HOME):
            (rss.HOME / "images").touch()
            with patch("pictures.remaining", 0):
                rss.action("add", "one.example")
            path = next(rss.HOME.glob("*.epub"))
            rss.action("mark", path.stem, "read")
            with patch(
                "pictures.download", return_value=("jpeg", b"photo")
            ) as download:
                rss.action("sync", "latest")
                rss.action("sync", "latest")
                download.assert_called_once_with("https://one.example/pic.jpg")
            with ZipFile(path) as z:
                self.assertEqual(z.read("image0.jpeg"), b"photo")
            self.assertNotIn(path.stem, (rss.HOME / "unread.tsv").read_text())

    def test_embedded_html_doctype(self):
        embedded = RSS.replace(b"<p>A longer", b"<!DOCTYPE html><p>A longer")
        self.assertEqual(len(rss.parse("https://one.example", embedded)[1]), 1)

    def test_invalid_input(self):
        for url in ["http://example.com", "file:///tmp/f", "https://key@example.com"]:
            with self.assertRaises(ValueError):
                rss.url_ok(url)
        for raw in [
            b"<!DOCTYPE rss><rss/>",
            b"<html>Not a feed</html>",
            b"x" * (rss.MAX_BYTES + 1),
        ]:
            with self.assertRaises(ValueError):
                rss.parse("https://example.com", raw)

    @patch("rss.fetch", side_effect=[RSS, RSS, OSError()])
    def test_offline(self, _):
        rss.action("add", "one.example")
        rss.action("add", "one.example")
        self.assertEqual(len(rss.state()), 1)
        self.assertEqual(rss.action("sync", "latest"), 2)
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 1)


if __name__ == "__main__":
    main()
