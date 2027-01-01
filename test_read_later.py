import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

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

    def test_linked_summary(self):
        _, data = self.build()
        url = "https://example.org/story?x=1"
        with ZipFile(io.BytesIO(data)) as z:
            metadata = ET.fromstring(z.read("book.opf"))
            for key, value in [
                ("creator", "A Writer"),
                ("publisher", "Paper"),
                ("source", url),
                ("title", "New & old"),
            ]:
                self.assertEqual(metadata.findtext(".//{*}" + key), value)
            doc = ET.fromstring(z.read("article.xhtml"))
            self.assertEqual(doc.find(".//{*}a").get("href"), url)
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
        uid, data = self.build()
        rss.receive(io.BytesIO(data))
        dest = rss.HOME / (uid + ".epub")
        original = dest.read_bytes()
        rss.action("mark", uid, "read")
        self.assertEqual(rss.action("sync", "latest"), 0)
        self.article.update(
            url="https://example.org/story?x=1&fbclid=abc", summary="Changed"
        )
        self.assertEqual(rss.receive(io.BytesIO(self.build()[1])), "Already delivered")
        self.assertEqual(dest.read_bytes(), original)
        self.assertFalse((rss.HOME / "unread.tsv").read_bytes())
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 1)
        self.article["url"] = "https://example.org/story?x=2"
        self.assertNotEqual(uid, self.build()[0])

    @patch("rss.idle_home", return_value=True)
    @patch(
        "rss.fetch",
        return_value=b"<rss><channel><title>Other</title><item><title>Story</title></item></channel></rss>",
    )
    def test_mixed_feeds(self, fetch, idle):
        url = "https://example.org/other"
        rss.action("add", url)
        uid, data = self.build()
        rss.receive(io.BytesIO(data))
        self.assertEqual(rss.action("sync", "latest"), 0)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [url, url])
        self.assertIn(uid, (rss.HOME / "latest.tsv").read_text())
        rss.action("remove", rss.READ_LATER)
        self.assertEqual(list(rss.state()), [rss.ident(url)])
        self.assertEqual(len(list(rss.HOME.glob("*.epub"))), 1)

    def test_no_write_on_busy_or_incomplete_transfer(self):
        _, data = self.build()
        with (
            patch("rss.idle_home", return_value=False),
            self.assertRaisesRegex(ValueError, "Home"),
        ):
            rss.receive(io.BytesIO(data))
        with self.assertRaises((BadZipFile, ValueError)):
            rss.receive(io.BytesIO(data[:-100]))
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
