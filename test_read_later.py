import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import miniflux as m
import read_later as later
from test_worker import fake


class ReadLater(TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(tmp) / "device"
        self.enterContext(patch.object(m, "HOME", self.home))
        self.enterContext(patch.object(m, "DATA", self.home))
        self.enterContext(patch.object(m, "PROFILE", {}))
        self.article = {
            "url": "https://EXAMPLE.org:443/story?x=1&utm_medium=share#top",
            "title": "New & old",
            "author": "A Writer",
            "source": "Paper",
            "summary": "A note about <robots>.",
        }
        self.feed = {"id": 7, "feed_url": m.READ_LATER_URL, "title": "Read Later"}

    @patch("miniflux.request")
    def test_enqueue_asleep_sync_then_resend(self, request):
        request.side_effect = [
            [],
            {"created": 1},
            [self.feed],
            {"total": 0, "entries": []},
            {"id": 9},
        ]
        self.assertEqual(later.enqueue({}, self.article), 9)
        self.assertFalse(self.home.exists())
        self.assertIn(b'miniflux:disabled="true"', request.call_args_list[1].args[2])
        _, path, entry = request.call_args.args
        self.assertEqual(path, "feeds/7/entries/import")
        self.assertEqual(entry["status"], "unread")
        self.assertEqual(entry["url"], "https://example.org/story?x=1")
        saved = {**fake(9), **entry, "feed": self.feed}
        self.home.mkdir()
        request.side_effect = [{"entries": [saved]}]
        m.sync("latest")
        epub = self.home / "9.epub"
        with ZipFile(epub) as z:
            metadata = ET.fromstring(z.read("book.opf"))
            self.assertEqual(metadata.findtext(".//{*}creator"), "A Writer")
            self.assertEqual(metadata.findtext(".//{*}source"), entry["url"])
            doc = ET.fromstring(z.read("article.xhtml"))
            self.assertEqual(doc.find(".//{*}a").get("href"), entry["url"])
            for text in ("Summary", "Paper", self.article["summary"]):
                self.assertIn(text, "".join(doc.itertext()))
        m.mark("9", "read")
        request.side_effect = OSError()
        with self.assertRaises(OSError):
            m.sync("latest")
        self.assertTrue(epub.exists())
        self.assertEqual(m.pending(), {"9": "read"})
        saved["status"] = "read"
        request.side_effect = [{}, {"entries": [saved]}]
        m.sync("latest")
        self.assertFalse(m.pending())
        self.assertEqual(m.rows("latest")[0][1], "read")
        self.article["url"] = "https://example.org/story?x=1&fbclid=abc"
        request.side_effect = [
            [self.feed],
            {
                "total": 2,
                "entries": [{"id": 10, "url": "https://example.org/story?x=2"}],
            },
            {"total": 1, "entries": [saved]},
        ]
        self.assertEqual(later.enqueue({}, self.article), 9)
        self.assertIn("before_entry_id=10", request.call_args.args[1])

    @patch("miniflux.api")
    def test_long_sleep(self, api):
        recent = [fake(i) for i in range(1, m.LIMIT + 1)]
        saved = {**fake(100), **later.prepare(self.article), "feed": self.feed}
        recent[0] = dict(saved, id=101)
        api.side_effect = [{"entries": recent}, {"entries": [recent[0], saved]}]
        self.home.mkdir()
        m.sync("unread")
        self.assertIn("status=unread", api.call_args.args[0])
        self.assertEqual(len(m.rows("unread")), m.LIMIT + 1)
        old = self.home / "100.epub"
        self.assertTrue(old.exists())
        api.side_effect = [{"entries": recent}, OSError()]
        with self.assertRaises(OSError):
            m.sync("unread")
        self.assertTrue(old.exists())

    @patch.dict("os.environ", {"INK_ACCOUNT": "1"})
    @patch("miniflux.select_profile")
    @patch("miniflux.Path.is_file", return_value=True)
    @patch("miniflux.subprocess.run")
    @patch("miniflux.api")
    def test_wake_waits_for_wifi(self, api, run, exists, profile):
        api.return_value = {"entries": []}
        run.return_value.returncode = 1
        with self.assertRaises(OSError):
            m.main(["sync", "latest"])
        api.assert_not_called()
        run.return_value.returncode = 0
        m.main(["sync", "latest"])
        api.assert_called_once()

    def test_explicit_rights_and_credits(self):
        self.article.pop("summary")
        image = {"image": "https://example.org/figure.png", "alt": "Chart"}
        self.article["blocks"] = ["Paragraph", image]
        with self.assertRaisesRegex(ValueError, "rights"):
            later.prepare(self.article)
        self.article["rights"] = "CC0"
        with self.assertRaisesRegex(ValueError, "credit"):
            later.prepare(self.article)
        image["credit"] = "Author, CC0"
        self.assertIn("Author, CC0", later.prepare(self.article)["content"])
        image["image"] = "file:///private.jpg"
        with self.assertRaises(ValueError):
            later.prepare(self.article)
