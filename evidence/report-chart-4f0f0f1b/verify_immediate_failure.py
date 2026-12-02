"""Probe immediate export failure while the packaged font is intentionally absent."""
import json
import re
from pathlib import Path
import requests, urllib3
urllib3.disable_warnings()
BASE='https://127.0.0.1:8445'
OUT=Path(__file__).resolve().parent/'immediate'
OUT.mkdir(parents=True,exist_ok=True)
s=requests.Session(); s.verify=False
r=s.get(BASE+'/login',timeout=15)
csrf=re.search(r'name="csrf_token"[^>]*value="([^"]+)"',r.text).group(1)
r=s.post(BASE+'/login',data={'csrf_token':csrf,'username':'Admin','password':'admin123'},headers={'Referer':BASE+'/login','Origin':BASE},allow_redirects=False,timeout=15)
page=s.get(BASE+'/reports?report_type=trends&days=30',headers={'Referer':BASE+'/'},timeout=15)
csrf=re.search(r'data-csrf="([^"]+)"',page.text).group(1)
r=s.post(BASE+'/reports/export/pdf',data={'csrf_token':csrf,'report_type':'trends','days':'30'},headers={'Referer':BASE+'/reports','Origin':BASE},timeout=30)
result={'status':r.status_code,'content_type':r.headers.get('content-type',''),'bytes':len(r.content),'body_prefix':r.text[:500],'is_pdf':r.content.startswith(b'%PDF-')}
(OUT/'immediate-font-missing-failure.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
ok = (r.status_code == 500 and not r.content.startswith(b'%PDF-')
      and "Report chart rendering failed" in r.text and "Cause:" in r.text)
raise SystemExit(0 if ok else 1)
