"""Analyze scheduler-produced custom-report files from the frozen installed build."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

from openpyxl import load_workbook
from PIL import Image

# Reuse the PDF decoder without depending on the source-tree test module.
import importlib.util
spec = importlib.util.spec_from_file_location(
    "immediate_verify", Path(__file__).with_name("verify_immediate_exports.py"))
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

OUT = Path(__file__).resolve().parent / "scheduled"
EXPECTED = 8

def analyze_docx(path):
    data = path.read_bytes(); media=[]
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in sorted(n for n in zf.namelist() if n.startswith("word/media/")):
            blob=zf.read(name)
            target=path.with_name(f"scheduled-docx-{Path(name).name}")
            target.write_bytes(blob)
            item={"name":name,"bytes":len(blob),"png":blob.startswith(b"\x89PNG")}
            try:
                with Image.open(io.BytesIO(blob)) as im: item["size"]=list(im.size)
            except Exception as exc: item["image_error"]=str(exc)
            media.append(item)
    return {"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),"signature_zip":data.startswith(b"PK"),"media_count":len(media),"media":media}

def analyze_xlsx(path):
    data=path.read_bytes(); wb=load_workbook(io.BytesIO(data)); ws=wb["Charts"]
    return {"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),"signature_zip":data.startswith(b"PK"),
            "native_chart_count":len(ws._charts),"native_chart_types":[type(c).__name__ for c in ws._charts],
            "native_series_counts":[len(c.series) for c in ws._charts],"embedded_image_count":len(ws._images),
            "metadata_chart_lines":[row[0].value for row in wb["Metadata"].iter_rows(max_col=1) if row[0].value and "chart" in str(row[0].value).lower()]}

def main():
    pdf=OUT/"scheduled-custom.pdf"; docx=OUT/"scheduled-custom.docx"; xlsx=OUT/"scheduled-custom.xlsx"
    pdf_a=mod.analyze_pdf(pdf)
    summary={"expected_chart_slots":EXPECTED,
             "pdf":pdf_a,"docx":analyze_docx(docx),"xlsx":analyze_xlsx(xlsx)}
    failures=[]
    if pdf_a["image_count_raw"] != EXPECTED: failures.append(f"pdf images {pdf_a['image_count_raw']} != {EXPECTED}")
    if summary["docx"]["media_count"] != EXPECTED: failures.append(f"docx media {summary['docx']['media_count']} != {EXPECTED}")
    total=summary["xlsx"]["native_chart_count"]+summary["xlsx"]["embedded_image_count"]
    if total != EXPECTED: failures.append(f"xlsx representations {total} != {EXPECTED}")
    summary["failures"]=failures
    (OUT/"summary.json").write_text(json.dumps(summary,indent=2))
    print(json.dumps({"pdf_images":pdf_a["image_count_raw"],"docx_media":summary["docx"]["media_count"],
                      "xlsx_native":summary["xlsx"]["native_chart_count"],"xlsx_images":summary["xlsx"]["embedded_image_count"],
                      "failures":failures},indent=2))
    return 1 if failures else 0
if __name__=='__main__': raise SystemExit(main())
