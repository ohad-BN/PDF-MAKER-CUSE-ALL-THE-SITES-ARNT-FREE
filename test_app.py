import io
import random
import unittest

from PIL import Image
from pypdf import PdfReader

from app import app


def make_test_jpg(width: int = 2400, height: int = 1800, seed: int = 1) -> bytes:
    """Create a noisy/textured RGB JPEG so compression savings are realistic."""
    rng = random.Random(seed)
    img = Image.new("RGB", (width, height))
    pixels = img.load()
    # Draw blocks of varied color to keep generation fast while still complex
    for y in range(0, height, 20):
        for x in range(0, width, 20):
            color = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
            for dy in range(min(20, height - y)):
                for dx in range(min(20, width - x)):
                    pixels[x + dx, y + dy] = color
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


class TestJpgToCompressedPdf(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "ok")

    def test_merge_and_compress_multiple_jpgs(self):
        jpg1 = make_test_jpg(2400, 1800, seed=1)
        jpg2 = make_test_jpg(1800, 2400, seed=2)

        res = self.client.post(
            "/api/convert",
            data={
                "preset": "medium",
                "page_size": "fit",
                "files": [
                    (io.BytesIO(jpg1), "page1.jpg"),
                    (io.BytesIO(jpg2), "page2.jpg"),
                ],
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, "application/pdf")

        reader = PdfReader(io.BytesIO(res.data))
        self.assertEqual(len(reader.pages), 2)

        uncompressed_size = int(res.headers["X-Uncompressed-Pdf-Size"])
        compressed_size = int(res.headers["X-Compressed-Size"])
        self.assertEqual(compressed_size, len(res.data))
        self.assertLess(compressed_size, uncompressed_size)

    def test_a4_page_size_and_custom_preset(self):
        jpg = make_test_jpg(1600, 1200, seed=3)
        res = self.client.post(
            "/api/convert",
            data={
                "preset": "custom",
                "quality": "45",
                "max_dim": "1200",
                "page_size": "a4",
                "files": [(io.BytesIO(jpg), "slide.jpg")],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 200)
        reader = PdfReader(io.BytesIO(res.data))
        self.assertEqual(len(reader.pages), 1)
        box = reader.pages[0].mediabox
        # Landscape image on A4 should be wider than tall
        self.assertGreater(float(box.width), float(box.height))

    def test_no_files_returns_400(self):
        res = self.client.post("/api/convert", data={}, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 400)

    def test_merge_multiple_pdfs(self):
        # Create two separate PDFs (2 pages + 1 page = 3 pages)
        from pypdf import PdfWriter

        def make_pdf(num_pages: int) -> bytes:
            w = PdfWriter()
            for _ in range(num_pages):
                w.add_blank_page(width=300, height=400)
            buf = io.BytesIO()
            w.write(buf)
            return buf.getvalue()

        pdf1 = make_pdf(2)
        pdf2 = make_pdf(1)

        res = self.client.post(
            "/api/merge-pdfs",
            data={
                "compress": "true",
                "files": [
                    (io.BytesIO(pdf1), "first.pdf"),
                    (io.BytesIO(pdf2), "second.pdf"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, "application/pdf")
        self.assertEqual(res.headers["X-Page-Count"], "3")

        reader = PdfReader(io.BytesIO(res.data))
        self.assertEqual(len(reader.pages), 3)

    def test_merge_pdfs_no_files_returns_400(self):
        res = self.client.post("/api/merge-pdfs", data={}, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
