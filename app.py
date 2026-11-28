import io
import os
import webbrowser
from threading import Timer

from flask import Flask, Response, jsonify, render_template, request
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB max upload

PRESETS = {
    "low": {"quality": 85, "max_dim": 2400},
    "medium": {"quality": 65, "max_dim": 1800},
    "high": {"quality": 40, "max_dim": 1200},
}

A4_PORTRAIT_PT = (595.28, 841.89)  # 72 DPI points
A4_DPI = 150
A4_PORTRAIT_PX = (int(8.27 * A4_DPI), int(11.69 * A4_DPI))  # 1240 x 1753


def _load_rgb_image(file_bytes: bytes) -> Image.Image:
    """Open image bytes, apply EXIF orientation, and convert to RGB."""
    img = Image.open(io.BytesIO(file_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        background.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _prepare_page_image(
    img: Image.Image,
    max_dim: int,
    quality: int,
    page_size: str,
) -> Image.Image:
    """Resize/re-encode image according to compression and page_size settings."""
    work = img.copy()

    if max_dim and max_dim > 0:
        w, h = work.size
        if max(w, h) > max_dim:
            work.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    if page_size == "a4":
        w, h = work.size
        target_w, target_h = (
            A4_PORTRAIT_PX if h >= w else (A4_PORTRAIT_PX[1], A4_PORTRAIT_PX[0])
        )
        scale = min((target_w - 40) / w, (target_h - 40) / h, 1.0)
        new_w, new_h = max(1, int(w * scale)), max(1, int(h * scale))
        if (new_w, new_h) != (w, h):
            work = work.resize((new_w, new_h), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (target_w, target_h), (255, 255, 255))
        offset = ((target_w - new_w) // 2, (target_h - new_h) // 2)
        canvas.paste(work, offset)
        work = canvas

    # Re-encode as JPEG in memory so Pillow embeds a compressed JPEG stream in PDF
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=quality, optimize=True, progressive=False)
    buf.seek(0)
    return Image.open(buf)


def _images_to_pdf_bytes(images: list[Image.Image], resolution: float = 150.0) -> bytes:
    """Save a list of PIL RGB images as a single PDF in memory."""
    out = io.BytesIO()
    first, rest = images[0], images[1:]
    first.save(
        out,
        format="PDF",
        save_all=True,
        append_images=rest,
        resolution=resolution,
    )
    return out.getvalue()


def _compress_pdf_streams(pdf_bytes: bytes) -> bytes:
    """Losslessly compress PDF content streams and deduplicate objects."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    for page in writer.pages:
        page.compress_content_streams()
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def build_compressed_pdf(
    file_bytes_list: list[bytes],
    quality: int = 65,
    max_dim: int = 1800,
    page_size: str = "fit",
) -> tuple[bytes, int, int, int]:
    """Convert raw image bytes to a merged, compressed PDF.

    Returns:
        (compressed_pdf_bytes, raw_images_size, uncompressed_pdf_size, page_count)
    """
    raw_images_size = sum(len(b) for b in file_bytes_list)
    rgb_images = [_load_rgb_image(b) for b in file_bytes_list]

    # Measure baseline uncompressed/high-quality PDF size for accurate savings stats
    baseline_pdf = _images_to_pdf_bytes(rgb_images)
    uncompressed_pdf_size = len(baseline_pdf)

    compressed_images = [
        _prepare_page_image(img, max_dim=max_dim, quality=quality, page_size=page_size)
        for img in rgb_images
    ]
    merged_pdf = _images_to_pdf_bytes(compressed_images)
    final_pdf = _compress_pdf_streams(merged_pdf)

    return final_pdf, raw_images_size, uncompressed_pdf_size, len(rgb_images)


def merge_pdfs(
    pdf_bytes_list: list[bytes],
    compress: bool = True,
) -> tuple[bytes, int, int]:
    """Merge multiple PDF byte payloads into a single PDF.

    Returns:
        (merged_pdf_bytes, total_input_size, total_page_count)
    """
    total_input_size = sum(len(b) for b in pdf_bytes_list)
    writer = PdfWriter()
    total_pages = 0

    for raw in pdf_bytes_list:
        reader = PdfReader(io.BytesIO(raw))
        for page in reader.pages:
            writer.add_page(page)
            total_pages += 1

    if compress:
        for page in writer.pages:
            page.compress_content_streams()
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), total_input_size, total_pages


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/api/convert", methods=["POST"])
def convert():
    files = request.files.getlist("files")
    if not files or all(f.filename == "" for f in files):
        return jsonify({"error": "No image files uploaded."}), 400

    preset = request.form.get("preset", "medium").lower()
    page_size = request.form.get("page_size", "fit").lower()
    if page_size not in ("fit", "a4"):
        page_size = "fit"

    if preset in PRESETS:
        quality = PRESETS[preset]["quality"]
        max_dim = PRESETS[preset]["max_dim"]
    else:
        try:
            quality = max(10, min(95, int(request.form.get("quality", 65))))
            max_dim = max(0, min(6000, int(request.form.get("max_dim", 1800))))
        except ValueError:
            return jsonify({"error": "Invalid custom compression parameters."}), 400

    file_bytes_list: list[bytes] = []
    for f in files:
        data = f.read()
        if not data:
            continue
        file_bytes_list.append(data)

    if not file_bytes_list:
        return jsonify({"error": "Uploaded files were empty."}), 400

    try:
        pdf_bytes, raw_size, uncomp_size, page_count = build_compressed_pdf(
            file_bytes_list,
            quality=quality,
            max_dim=max_dim,
            page_size=page_size,
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to process images: {exc}"}), 400

    headers = {
        "Content-Disposition": 'attachment; filename="merged_compressed.pdf"',
        "X-Raw-Size": str(raw_size),
        "X-Uncompressed-Pdf-Size": str(uncomp_size),
        "X-Compressed-Size": str(len(pdf_bytes)),
        "X-Page-Count": str(page_count),
    }
    return Response(pdf_bytes, mimetype="application/pdf", headers=headers)


@app.route("/api/merge-pdfs", methods=["POST"])
def merge_pdfs_route():
    files = request.files.getlist("files")
    if not files or all(f.filename == "" for f in files):
        return jsonify({"error": "No PDF files uploaded."}), 400

    compress = request.form.get("compress", "true").lower() != "false"
    pdf_bytes_list = [data for f in files if (data := f.read())]

    if not pdf_bytes_list:
        return jsonify({"error": "Uploaded files were empty."}), 400

    try:
        merged_bytes, orig_size, page_count = merge_pdfs(pdf_bytes_list, compress=compress)
    except Exception as exc:
        return jsonify({"error": f"Failed to merge PDFs: {exc}"}), 400

    headers = {
        "Content-Disposition": 'attachment; filename="merged.pdf"',
        "X-Original-Size": str(orig_size),
        "X-Merged-Size": str(len(merged_bytes)),
        "X-Page-Count": str(page_count),
    }
    return Response(merged_bytes, mimetype="application/pdf", headers=headers)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    if os.environ.get("NO_BROWSER") != "1":
        Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    app.run(host="127.0.0.1", port=port, debug=False)
