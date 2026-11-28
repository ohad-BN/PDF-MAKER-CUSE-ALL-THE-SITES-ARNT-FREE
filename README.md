# PDF Maker (Cause All The Sites Aren't Free)

A fast, local, 100% free web app to convert JPG images into a compressed PDF and unite multiple PDFs into one—running entirely on your machine with no upload limits, watermarks, or paywalls.

## Features

- **JPG → Compressed PDF**
  - Drag & drop multiple `.jpg` / `.jpeg` (plus `.png` / `.webp`) images
  - Reorder pages via drag-and-drop or arrow buttons
  - Compression presets (**Low**, **Medium**, **High**) or **Custom** (JPEG quality + max dimension)
  - Page size options: **Fit to Image** or **A4 (Auto-Rotate)**
  - Lossless PDF stream compression & object deduplication via `pypdf`
  - Shows before/after file sizes and percentage saved
- **Merge PDFs**
  - Drag & drop multiple PDFs and reorder them before merging
  - Optional stream compression & object deduplication on the merged output

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the app:
   ```bash
   python app.py
   ```
   Your browser will open automatically at `http://127.0.0.1:5000`.

## Running Tests

```bash
python -m unittest -v test_app.py
```
