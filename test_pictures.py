import io
import struct
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import miniflux
import pictures


class Illustrations(TestCase):
    def test_limits(self):
        header = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
        for size in [(1, 1), (6000, 100), (5000, 5000)]:
            self.assertIsNone(pictures.inspect(header + struct.pack(">II", *size)))
        self.assertEqual(
            pictures.inspect(header + struct.pack(">II", 1024, 800)), "png"
        )
        self.assertIsNone(pictures.inspect(b"<html>not a jpeg</html>"))

    @patch("pictures.subprocess.run")
    def test_private_addresses(self, run):
        for url in (
            "file:///etc/hosts",
            "http://example.org/1",
            "https://user@example.org/",
            "https://127.0.0.1/x",
            "https://10.0.0.1/",
        ):
            self.assertIsNone(pictures.download(url))
        run.assert_not_called()

    @patch("miniflux.pictures.download")
    def test_epub(self, download):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(miniflux, "DATA", Path(d)),
        ):
            args = (
                "9",
                "Example",
                "Sample",
                '<p>One</p><img src="/photo.jpg" alt="a &amp; b"><p>Two</p>',
                "https://example.org/post",
            )
            payload, _ = miniflux.book(*args)
            download.assert_not_called()
            dest = Path(d) / "9.epub"
            dest.write_bytes(payload)
            (Path(d) / "images").touch()
            download.return_value = ("jpeg", b"example")
            payload, _ = miniflux.book(*args, dest=dest)
            download.assert_called_once_with("https://example.org/photo.jpg")
            with ZipFile(io.BytesIO(payload)) as z:
                self.assertEqual(z.read("image0.jpeg"), b"example")
                self.assertIn(b"image/jpeg", z.read("book.opf"))
                x = ElementTree.fromstring(z.read("article.xhtml"))
                self.assertEqual(x.find(".//{*}img").attrib["alt"], "a & b")
            dest.write_bytes(payload)
            self.assertIsNone(miniflux.book(*args, dest=dest)[0])
            download.return_value = None
            payload, _ = miniflux.book(*args)
            with ZipFile(io.BytesIO(payload)) as z:
                self.assertIn(b"Two", z.read("article.xhtml"))
                self.assertIn(b"a &amp; b", z.read("article.xhtml"))

    @patch("miniflux.pictures.download")
    def test_sync_resumes_images_without_refetching(self, download):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(miniflux, "DATA", Path(d)),
        ):
            (Path(d) / "images").touch()
            dest = Path(d) / "9.epub"
            urls = [f"https://example.org/{i}.png" for i in range(10)]
            body = "".join(f'<img src="{url}">' for url in urls) + "<p>End.</p>"
            args = ("9", "Title", "Feed", body)
            download.side_effect = lambda url: ("png", url.encode())
            first, _ = miniflux.book(*args, dest=dest)
            dest.write_bytes(first)
            with ZipFile(dest) as z:
                self.assertIn(b"End.", z.read("article.xhtml"))
            second, _ = miniflux.book(*args, dest=dest)
            self.assertIsNotNone(second)
            dest.write_bytes(second)
            self.assertIsNone(miniflux.book(*args, dest=dest)[0])
            self.assertEqual([c.args[0] for c in download.call_args_list], urls)
            with ZipFile(dest) as z:
                page = ElementTree.fromstring(z.read("article.xhtml"))
                blobs = [
                    z.read(i.attrib["src"]).decode() for i in page.findall(".//{*}img")
                ]
                self.assertEqual(blobs, urls)

    def test_exhausted_sync_does_not_cache_text_as_complete(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(miniflux, "DATA", Path(d)),
        ):
            (Path(d) / "images").touch()
            dest = Path(d) / "7.epub"
            args = ("7", "Title", "Feed", '<img src="https://example.org/test.jpg">')
            with patch.object(pictures, "remaining", 0):
                dest.write_bytes(miniflux.book(*args, dest=dest)[0])
                self.assertIsNone(miniflux.book(*args, dest=dest)[0])
            with patch("pictures.download", return_value=("jpeg", b"photo")):
                resumed, _ = miniflux.book(*args, dest=dest)
            self.assertIsNotNone(resumed)
            with ZipFile(io.BytesIO(resumed)) as z:
                self.assertEqual(z.read("image0.jpeg"), b"photo")

    @patch("pictures.deadline", None)
    @patch(
        "pictures.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    @patch("pictures.subprocess.run")
    def test_file_too_large_for_remaining_allowance(self, run, addresses):
        run.return_value.returncode = 63
        run.return_value.stdout = b""
        for remaining in (pictures.MAX_SYNC, 4096):
            with patch.object(pictures, "remaining", remaining):
                self.assertIsNone(pictures.download("https://example.org/a.png"))
                self.assertEqual(pictures.exhausted(), remaining < pictures.MAX_FILE)

    @patch("pictures.download")
    def test_repair_older_epub_keeps_good_images_within_book_limit(self, download):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(miniflux, "DATA", Path(d)),
        ):
            (Path(d) / "images").touch()
            dest = Path(d) / "1.epub"
            args = (
                "1",
                "Title",
                "Feed",
                '<img src="/a"><img src="/b">',
                "https://example.org",
            )
            download.side_effect = [None, ("png", b"existing")]
            dest.write_bytes(miniflux.book(*args)[0])
            with ZipFile(dest, "a") as z:
                # Previous builds had only the checksum, minutes and cursor.
                z.comment = z.comment.rsplit(b":", 1)[0]
            download.reset_mock()
            download.side_effect = None
            download.return_value = ("png", b"recovered")
            with patch.object(pictures, "MAX_BOOK", 12):
                repaired, _ = miniflux.book(*args, dest=dest)
            download.assert_called_once_with("https://example.org/a")
            with ZipFile(io.BytesIO(repaired)) as z:
                self.assertEqual(z.read("image1.png"), b"existing")
                self.assertNotIn("image0.png", z.namelist())
