import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import read_later
import rss


class ReadLater(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(rss, "HOME", self.root / "rss"))
        self.article = {
            "url": "https://EXAMPLE.org:443/story?x=1&utm_medium=share#top",
            "title": "New & old",
            "author": "A Writer",
            "source": "Paper",
            "summary": "An original observation about <robots>.",
        }

    def build(self):
        path = self.root / "article.json"
        path.write_text(json.dumps(self.article))
        return read_later.build(path)

    def transfer(self):
        uid, meta, data = self.build()
        return uid, json.dumps(meta).encode() + b"\n" + data

    def test_linked_summary(self):
        _, meta, data = self.build()
        self.assertEqual(meta["url"], "https://example.org/story?x=1")
        with ZipFile(io.BytesIO(data)) as z:
            metadata = ET.fromstring(z.read("book.opf"))
            for key, value in [
                ("creator", "A Writer"),
                ("publisher", "Paper"),
                ("source", meta["url"]),
                ("title", "New & old"),
            ]:
                self.assertEqual(metadata.findtext(".//{*}" + key), value)
            doc = ET.fromstring(z.read("article.xhtml"))
            self.assertEqual(doc.find(".//{*}a").get("href"), meta["url"])
            self.assertEqual(doc.findtext(".//{*}h2"), "Summary")
            self.assertIn(self.article["summary"], "".join(doc.itertext()))
            self.assertIsNone(doc.find(".//{*}img"))

    def test_explicit_rights_and_credits(self):
        self.article.pop("summary")
        self.article["blocks"] = ["Paragraph", {"image": "figure.png", "alt": "Chart"}]
        with self.assertRaisesRegex(ValueError, "rights"):
            self.build()
        self.article["rights"] = "CC0"
        with self.assertRaisesRegex(ValueError, "credit"):
            self.build()
        self.article["blocks"][1].update(credit="Author, CC0", image="../private.jpg")
        with self.assertRaisesRegex(ValueError, "beside"):
            self.build()

    @patch("rss.fetch", side_effect=AssertionError("local feed contacted a server"))
    @patch("rss.idle_home", return_value=True)
    def test_resend_after_read_and_refresh(self, idle, fetch):
        uid, wire = self.transfer()
        rss.receive(io.BytesIO(wire))
        dest = rss.HOME / (uid + ".epub")
        original = dest.read_bytes()
        rss.action("mark", uid, "read")
        self.assertEqual(rss.action("sync", "latest"), 0)
        self.article.update(
            url="https://example.org/story?x=1&fbclid=abc", summary="Changed"
        )
        self.assertEqual(
            rss.receive(io.BytesIO(self.transfer()[1])), "Already delivered"
        )
        self.assertEqual(dest.read_bytes(), original)
        self.assertFalse((rss.HOME / "unread.tsv").read_bytes())
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 1)
        self.article["url"] = "https://example.org/story?x=2"
        self.assertNotEqual(uid, self.build()[0])

    def test_no_write_on_busy_or_incomplete_transfer(self):
        _, wire = self.transfer()
        with patch("rss.idle_home", return_value=False), self.assertRaises(SystemExit):
            rss.receive(io.BytesIO(wire))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            rss.receive(io.BytesIO(wire[:-1]))
        self.assertFalse(rss.HOME.exists())

    def test_cover_and_foreground(self):
        hall = self.root / "hall"
        hall.write_text("0")
        self.assertFalse(rss.idle_home(self.root, hall))
        (self.root / "1").mkdir()
        (self.root / "1/stat").write_text("1 (home) S 0")
        self.assertTrue(rss.idle_home(self.root, hall))
        hall.write_text("1")
        self.assertFalse(rss.idle_home(self.root, hall))
        hall.write_text("0")
        (self.root / "2").mkdir()
        for proc in ("2 (another app) S 1", "2 (books) S 77"):
            (self.root / "2/stat").write_text(proc)
            self.assertFalse(rss.idle_home(self.root, hall))
