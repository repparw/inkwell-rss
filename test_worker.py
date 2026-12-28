import io
import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import miniflux as m


def fake(i):
    return {
        "id": i,
        "title": "Café & reading <notes> " + str(i),
        "published_at": "2026-12-27T12:00:00Z",
        "author": "Field journal",
        "feed_id": 10,
        "feed": {"title": "Field journal"},
        "status": "unread",
        "content": "<p>Worth a look</p><script>private</script>",
    }


class Worker(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        m.HOME = Path(temp.name)
        self.addCleanup(patch.stopall)
        patch.object(m, "PROFILE", None).start()
        patch.object(m, "DATA", m.HOME).start()
        patch.object(m, "ACCOUNTS", m.HOME / "accounts").start()

    @patch("miniflux.request")
    def test_signup_and_isolation(self, request):
        request.return_value = {"id": 9}
        for name in ("first", "second", "first"):
            m.signup(io.StringIO(f"{name}\nhttps://{name}.example/\nkey-{name}\n"))
        self.assertEqual(len(list(m.ACCOUNTS.iterdir())), 2)
        m.select_profile("1")
        m.HOME.mkdir(parents=True)
        m.mark("11", "read")
        m.select_profile("2")
        m.HOME.mkdir(parents=True)
        self.assertFalse(m.pending())
        m.mark("11", "unread")
        m.flush()
        self.assertEqual(request.call_args.args[0]["base"], "https://second.example")
        self.assertEqual(
            request.call_args.args[2], {"entry_ids": [11], "status": "unread"}
        )
        m.select_profile("1")
        self.assertEqual(m.pending(), {"11": "read"})
        with self.assertRaises(ValueError):
            m.select_profile("../")
        with self.assertRaises(ValueError):
            m.signup(io.StringIO("name\nhttp://example.com\nkey\n"))

    @patch("miniflux.select_profile")
    @patch.dict("os.environ", {"INK_ACCOUNT": "1"})
    @patch("miniflux.urllib.request.build_opener")
    def test_remote_subscription(self, opener, select):
        m.PROFILE = {"base": "https://reader.example", "token": "dummy"}
        opener.return_value.open.return_value.__enter__.return_value.read.side_effect = [
            b'{"feed_id":10}',
            b'[{"title":"Field Notes","id":10}]',
            b'{"entries":[]}',
        ]
        m.main(["add", "https://field.example/rss"])
        post = opener.return_value.open.call_args_list[0].args[0]
        self.assertEqual(post.full_url, "https://reader.example/v1/feeds")
        self.assertEqual(post.get_method(), "POST")
        self.assertEqual(post.data, b'{"feed_url": "https://field.example/rss"}')
        self.assertEqual(m.rows("feeds")[0][0], "10")
        self.assertEqual((m.HOME / "added").read_text(), "10")
        self.assertEqual(m.route("10-unread"), "feeds/10/entries?status=unread&")
        self.assertEqual(
            m.route("starred-unread"), "entries?starred=true&status=unread&"
        )
        with self.assertRaises(ValueError):
            m.main(["add", "file:///tmp/rss"])

    @patch("miniflux.api")
    def test_offline(self, api):
        api.side_effect = [{"entries": [fake(1)]}]
        m.sync("latest")
        self.assertEqual(api.call_count, 1)
        epub = m.HOME / "1.epub"
        with ZipFile(epub) as z:
            for name in z.namelist():
                if name != "mimetype":
                    ElementTree.fromstring(z.read(name))
            body = z.read("article.xhtml")
            self.assertNotIn(b"private", body)
            self.assertIn(b"Worth a look", body)
        m.mark("1", "read")
        self.assertEqual(m.rows("latest")[0][1], "read")
        api.side_effect = OSError()
        with self.assertRaises(OSError):
            m.sync("latest")
        self.assertEqual(m.pending(), {"1": "read"})
        self.assertTrue(epub.exists())
        m.mark("1", "unread")
        api.side_effect = [{}, {"entries": [fake(1)]}]
        m.sync("latest")
        self.assertEqual(
            api.call_args_list[-2].args[1], {"entry_ids": [1], "status": "unread"}
        )
        self.assertFalse(m.pending())

    @patch("miniflux.api")
    def test_cleanup(self, api):
        api.side_effect = [
            {"entries": [fake(2)]},
            {"entries": [fake(2)]},
            {"entries": []},
            {"entries": []},
        ]
        m.sync("latest")
        m.sync("starred")
        m.sync("latest")
        self.assertTrue((m.HOME / "2.epub").exists())
        m.sync("starred")
        self.assertFalse((m.HOME / "2.epub").exists())

    def test_config(self):
        with self.assertRaises(ValueError):
            m.api("me")
        self.assertIsNone(m.NoRedirect().redirect_request())


if __name__ == "__main__":
    main()
