"""Verify scheduler-generated files through the authenticated download endpoint."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()
BASE="https://127.0.0.1:8445"
DB="/home/szefi/to-chart-verify-bd1/data/testorchestrator.db"
OUT=Path(__file__).resolve().parent/"scheduled"

def login():
 s=requests.Session(); s.verify=False
 r=s.get(BASE+"/login",timeout=15)
 csrf=re.search(r'name="csrf_token"[^>]*value="([^"]+)"',r.text).group(1)
 r=s.post(BASE+"/login",data={"csrf_token":csrf,"username":"Admin","password":"admin123"},headers={"Referer":BASE+"/login","Origin":BASE},allow_redirects=False,timeout=15)
 if r.status_code not in (302,303): raise RuntimeError("login failed")
 return s

def main():
 s=login(); con=sqlite3.connect(DB)
 rows=con.execute("select id,file_path,status from report_runs where status='complete' order by created_at").fetchall()
 con.close()
 result={"downloads":[]}; failures=[]
 for run_id,file_path,status in rows:
  r=s.get(BASE+f"/reports/runs/{run_id}/download",headers={"Referer":BASE+"/reports"},timeout=30)
  disk=Path("/home/szefi/to-chart-verify-bd1/data")/file_path
  disk_bytes=disk.read_bytes() if disk.exists() else b""
  item={"run_id":run_id,"file_path":file_path,"http_status":r.status_code,
        "download_sha256":hashlib.sha256(r.content).hexdigest() if r.status_code==200 else "",
        "disk_sha256":hashlib.sha256(disk_bytes).hexdigest() if disk_bytes else "",
        "bytes":len(r.content),"matches_disk":r.content==disk_bytes}
  result["downloads"].append(item)
  if r.status_code != 200 or r.content != disk_bytes:
   failures.append(f"download mismatch {run_id}")
 result["failures"]=failures
 (OUT/"download-summary.json").write_text(json.dumps(result,indent=2))
 print(json.dumps({"downloads":len(result["downloads"]),"failures":failures},indent=2))
 return 1 if failures else 0
if __name__=='__main__': raise SystemExit(main())
