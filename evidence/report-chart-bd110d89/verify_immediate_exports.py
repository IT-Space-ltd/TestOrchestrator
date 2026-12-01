"""Installed-build immediate report export verification for artifact bd110d89.

Uses the running frozen HTTPS service only for authentication/export generation;
analysis decodes the produced files locally. Writes machine-readable summary JSON.
"""
import hashlib
import io
import json
import re
import sys
import zlib
import zipfile
from pathlib import Path

import requests
import urllib3
from openpyxl import load_workbook
from PIL import Image

urllib3.disable_warnings()
BASE = "https://127.0.0.1:8445"
OUT = Path(__file__).resolve().parent / "immediate"
OUT.mkdir(parents=True, exist_ok=True)
REPORTS = [
    ("trends", 3),
    ("failure-analysis", 1),
    ("framework-comparison", 1),
    ("utilization", 1),
    ("schedule-reliability", 1),
    ("failures", 1),
    ("audit-compliance", 1),
]


def pdf_rgb_images(pdf_bytes):
    images = []
    for match in re.finditer(rb"<<(?P<dict>.*?)>>\s*stream\r?\n", pdf_bytes, re.S):
        dictionary = match.group("dict")
        if b"/Subtype /Image" not in dictionary:
            continue
        width = int(re.search(rb"/Width (\d+)", dictionary).group(1))
        height = int(re.search(rb"/Height (\d+)", dictionary).group(1))
        start = match.end()
        end = pdf_bytes.index(b"endstream", start)
        raw = zlib.decompress(pdf_bytes[start:end].rstrip(b"\r\n"))
        bpp = 3
        stride = width * bpp
        if len(raw) != height * (stride + 1):
            images.append({"width": width, "height": height, "decode": "unsupported-filter-length"})
            continue
        pos = 0
        prev = bytearray(stride)
        pixels = bytearray()
        for _row in range(height):
            filter_type = raw[pos]; pos += 1
            row = bytearray(raw[pos:pos + stride]); pos += stride
            if filter_type == 1:
                for i in range(bpp, stride): row[i] = (row[i] + row[i - bpp]) & 0xff
            elif filter_type == 2:
                for i in range(stride): row[i] = (row[i] + prev[i]) & 0xff
            elif filter_type == 3:
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((left + prev[i]) // 2)) & 0xff
            elif filter_type == 4:
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    up = prev[i]
                    upper_left = prev[i - bpp] if i >= bpp else 0
                    pval = left + up - upper_left
                    pa, pb, pc = abs(pval - left), abs(pval - up), abs(pval - upper_left)
                    predictor = left if pa <= pb and pa <= pc else (up if pb <= pc else upper_left)
                    row[i] = (row[i] + predictor) & 0xff
            elif filter_type != 0:
                raise AssertionError(f"unsupported PNG predictor {filter_type}")
            pixels.extend(row)
            prev = row
        images.append({"width": width, "height": height, "pixels": bytes(pixels)})
    return images


def login():
    s = requests.Session(); s.verify = False
    r = s.get(BASE + "/login", timeout=15)
    r.raise_for_status()
    csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text).group(1)
    r = s.post(BASE + "/login", data={
        "csrf_token": csrf, "username": "Admin", "password": "admin123"},
        headers={"Referer": BASE + "/login", "Origin": BASE}, allow_redirects=False, timeout=15)
    if r.status_code not in (302, 303):
        raise RuntimeError(f"login failed: {r.status_code} {r.text[:200]}")
    return s


def export(s, report_type, fmt, csrf):
    data = {"csrf_token": csrf, "report_type": report_type, "days": "30"}
    r = s.post(f"{BASE}/reports/export/{fmt}", data=data,
               headers={"Referer": BASE + "/reports", "Origin": BASE}, timeout=60)
    path = OUT / f"{report_type}.{fmt}"
    if r.status_code == 200:
        path.write_bytes(r.content)
    else:
        path.with_suffix(path.suffix + ".error.txt").write_text(r.text[:4000])
    return r, path


def analyze_pdf(path):
    data = path.read_bytes()
    images = pdf_rgb_images(data)
    decoded = []
    for index, img in enumerate(images, 1):
        item = {k: v for k, v in img.items() if k != "pixels"}
        if "pixels" in img:
            item["decode"] = "ok"
            item["colors"] = {
                "passed_green": bytes((46, 125, 50)) in img["pixels"],
                "failed_red": bytes((198, 40, 40)) in img["pixels"],
                "duration_blue": bytes((21, 101, 192)) in img["pixels"],
            }
            Image.frombytes("RGB", (img["width"], img["height"]), img["pixels"]).save(
                path.with_name(f"{path.stem}-pdf-image-{index}.png"))
        decoded.append(item)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "signature_pdf": data.startswith(b"%PDF-"), "image_count_raw": data.count(b"/Subtype /Image"),
            "images": decoded}


def analyze_docx(path):
    data = path.read_bytes()
    media = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in sorted(n for n in zf.namelist() if n.startswith("word/media/")):
            blob = zf.read(name)
            target = path.with_name(f"{path.stem}-docx-{Path(name).name}")
            target.write_bytes(blob)
            item = {"name": name, "bytes": len(blob), "png": blob.startswith(b"\x89PNG")}
            try:
                with Image.open(io.BytesIO(blob)) as im:
                    item["size"] = list(im.size)
            except Exception as exc:
                item["image_error"] = str(exc)
            media.append(item)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "signature_zip": data.startswith(b"PK"), "media_count": len(media), "media": media}


def analyze_xlsx(path):
    data = path.read_bytes()
    wb = load_workbook(io.BytesIO(data))
    charts_ws = wb["Charts"] if "Charts" in wb.sheetnames else None
    chart_types = []
    series_counts = []
    if charts_ws is not None:
        for chart in charts_ws._charts:
            chart_types.append(type(chart).__name__)
            series_counts.append(len(chart.series))
        for index, image in enumerate(charts_ws._images, 1):
            try:
                blob = image._data()
                target = path.with_name(f"{path.stem}-xlsx-image-{index}.png")
                target.write_bytes(blob)
            except Exception:
                pass
    meta_values = []
    if "Metadata" in wb.sheetnames:
        meta_values = [row[0].value for row in wb["Metadata"].iter_rows(max_col=1) if row[0].value]
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "signature_zip": data.startswith(b"PK"), "sheets": wb.sheetnames,
            "native_chart_count": len(charts_ws._charts) if charts_ws is not None else 0,
            "native_chart_types": chart_types, "native_series_counts": series_counts,
            "embedded_image_count": len(charts_ws._images) if charts_ws is not None else 0,
            "metadata_chart_lines": [x for x in meta_values if "chart" in str(x).lower()]}


def main():
    s = login()
    summary = {"base": BASE, "reports": {}}
    failures = []
    for report_type, expected in REPORTS:
        page = s.get(BASE + f"/reports?report_type={report_type}&days=30",
                     headers={"Referer": BASE + "/reports"}, timeout=30)
        csrf_match = re.search(r'data-csrf="([^"]+)"', page.text)
        csrf = csrf_match.group(1) if csrf_match else ""
        item = {"ui_status": page.status_code,
                "ui_plotly_slots": page.text.count("data-plotly-fig"),
                "expected_slots": expected, "exports": {}}
        for fmt in ("pdf", "docx", "xlsx"):
            response, path = export(s, report_type, fmt, csrf)
            entry = {"status": response.status_code, "file": str(path)}
            if response.status_code == 200:
                if fmt == "pdf": entry.update(analyze_pdf(path))
                elif fmt == "docx": entry.update(analyze_docx(path))
                else: entry.update(analyze_xlsx(path))
                if fmt == "pdf" and entry["image_count_raw"] != expected:
                    failures.append(f"{report_type}/{fmt}: images {entry['image_count_raw']} != {expected}")
                if fmt == "docx" and entry["media_count"] != expected:
                    failures.append(f"{report_type}/{fmt}: media {entry['media_count']} != {expected}")
                if fmt == "xlsx" and entry["native_chart_count"] + entry["embedded_image_count"] != expected:
                    failures.append(f"{report_type}/{fmt}: representations {entry['native_chart_count']}+{entry['embedded_image_count']} != {expected}")
            else:
                entry["error"] = response.text[:500]
                failures.append(f"{report_type}/{fmt}: HTTP {response.status_code}")
            item["exports"][fmt] = entry
        summary["reports"][report_type] = item
    summary["failures"] = failures
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({"reports": len(REPORTS), "failures": failures}, indent=2))
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
