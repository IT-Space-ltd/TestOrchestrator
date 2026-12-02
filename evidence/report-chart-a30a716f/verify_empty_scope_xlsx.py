"""Verify empty-scope XLSX PNG fallback and health-page section removal on the installed build."""
import io
import json
import re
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


def login():
    s=requests.Session(); s.verify=False
    r=s.get(BASE+"/login",timeout=15)
    csrf=re.search(r'name="csrf_token"[^>]*value="([^"]+)"',r.text).group(1)
    r=s.post(BASE+"/login",data={"csrf_token":csrf,"username":"Admin","password":"admin123"},
             headers={"Referer":BASE+"/login","Origin":BASE},allow_redirects=False,timeout=15)
    if r.status_code not in (302,303): raise RuntimeError("login failed")
    return s


def main():
    s=login()
    page=s.get(BASE+"/reports?report_type=trends&days=30",headers={"Referer":BASE+"/reports"},timeout=20)
    csrf=re.search(r'data-csrf="([^"]+)"',page.text).group(1)
    data={"csrf_token":csrf,"report_type":"trends","days":"30","project_id":"no-such-project"}
    r=s.post(BASE+"/reports/export/xlsx",data=data,headers={"Referer":BASE+"/reports","Origin":BASE},timeout=60)
    result={"xlsx_status":r.status_code}
    failures=[]
    if r.status_code != 200:
        failures.append(f"empty xlsx HTTP {r.status_code}")
        result["error"]=r.text[:500]
    else:
        path=OUT/"trends-empty.xlsx"; path.write_bytes(r.content)
        wb=load_workbook(io.BytesIO(r.content)); ws=wb["Charts"]
        result.update({"native_chart_count":len(ws._charts),"embedded_image_count":len(ws._images),"image_sizes":[]})
        for idx,image in enumerate(ws._images,1):
            blob=image._data(); target=OUT/f"trends-empty-xlsx-image-{idx}.png"; target.write_bytes(blob)
            with Image.open(io.BytesIO(blob)) as im: result["image_sizes"].append(list(im.size))
        if len(ws._charts) != 0 or len(ws._images) != 3:
            failures.append(f"empty-scope fallback mismatch native={len(ws._charts)} images={len(ws._images)}")
    health=s.get(BASE+"/system/health",headers={"Referer":BASE+"/"},timeout=20)
    result["health_status"]=health.status_code
    result["scheduled_chart_rendering_section_present"]=("Scheduled report chart rendering" in health.text)
    result["kaleido_text_present"]=("Kaleido" in health.text or "kaleido" in health.text)
    if result["scheduled_chart_rendering_section_present"]:
        failures.append("scheduled chart rendering settings section still present")
    result["failures"]=failures
    (OUT/"empty-scope-and-health.json").write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    return 1 if failures else 0
if __name__=='__main__': raise SystemExit(main())
