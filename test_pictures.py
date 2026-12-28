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
