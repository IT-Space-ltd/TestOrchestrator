#!/usr/bin/env python3
"""Build versioned User/Administrator manual PDFs from the Markdown sources.

The print stylesheet is part of the documentation source. It is deliberately
strict about tables: fixed layout inside the printable width, wrapped long
words/code, repeated headers, and no illegible micro-shrinking.
"""
import argparse, html, re, subprocess, sys
from pathlib import Path
import markdown
from pypdf import PdfReader, PdfWriter
from pypdf.generic import Fit

CSS = r'''
@page { size: A4; margin: 16mm 14mm 17mm 14mm; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 10.2pt; line-height: 1.42; color: #17202a; }
h1 { font-size: 22pt; line-height: 1.15; margin: 0 0 8mm; border-bottom: 2px solid #345; padding-bottom: 3mm; }
h2 { font-size: 16pt; margin: 8mm 0 3mm; padding-top: 2mm; border-top: 1px solid #c8d0d8; break-after: avoid; }
h3 { font-size: 12.5pt; margin: 5mm 0 2mm; break-after: avoid; }
h4 { font-size: 10.8pt; margin: 4mm 0 1.5mm; break-after: avoid; }
p, li { overflow-wrap: break-word; }
ul, ol { padding-left: 6mm; }
li { margin: 0.8mm 0; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 0.88em; background: #f2f4f6; padding: 0 0.15em; overflow-wrap: anywhere; }
pre { font-family: "DejaVu Sans Mono", monospace; font-size: 8pt; line-height: 1.3; white-space: pre-wrap; overflow-wrap: anywhere; background: #f4f6f8; border: 1px solid #d5dbe1; padding: 2.5mm; border-radius: 2mm; break-inside: avoid; }
pre code { background: transparent; padding: 0; }
blockquote { margin-left: 0; padding-left: 4mm; border-left: 3px solid #7b93a8; color: #394b59; }
table { width: 100%; max-width: 100%; table-layout: fixed; border-collapse: collapse; margin: 3mm 0 4mm; font-size: 8.2pt; line-height: 1.28; break-inside: auto; }
thead { display: table-header-group; }
tfoot { display: table-footer-group; }
tr { break-inside: avoid; break-after: auto; }
th, td { border: 0.35pt solid #8996a1; padding: 1.35mm 1.5mm; vertical-align: top; text-align: left; white-space: normal; overflow-wrap: anywhere; word-break: break-word; hyphens: auto; }
th { background: #e8eef3; font-weight: 700; }
img { display: block; max-width: 100%; max-height: 160mm; object-fit: contain; margin: 2.5mm auto; border: 0.4pt solid #aab4bd; break-inside: avoid; }
a { color: #163f68; text-decoration: none; overflow-wrap: anywhere; }
hr { border: 0; border-top: 1px solid #b9c3cc; margin: 6mm 0; }
.small, small { font-size: 8.5pt; }
'''

def render(md_path: Path, html_path: Path, title: str):
    text = md_path.read_text(encoding="utf-8")
    # Mermaid sources are for the GitHub web renderer; the print edition carries
    # the rendered PNG copies instead, so the raw diagram source is dropped here
    # rather than dumped as pages of illegible code.
    text = re.sub(r'```mermaid\n.*?```\n', '', text, flags=re.S)
    body = markdown.markdown(text, extensions=['tables','fenced_code','toc','attr_list','def_list','footnotes','sane_lists'])
    ids=set(re.findall(r'id="([^"]+)"',body))
    missing=[]
    for anchor in re.findall(r'href="#([^"]+)"',body):
        if anchor not in ids and anchor not in missing:
            missing.append(anchor)
    if missing:
        raise RuntimeError(f'{md_path}: unresolved internal links: {", ".join(missing)}')
    doc = f'''<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title><style>{CSS}</style></head><body>{body}</body></html>'''
    html_path.write_text(doc, encoding="utf-8")

def toc_titles(md_path: Path):
    titles={}
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m=re.match(r'- \[(.+?)\]\(#([^)]+)\)',line.strip())
        if m:
            title=re.sub(r'[*`]','',m.group(1))
            titles[m.group(2)]=title
    return titles


def add_pdf_outlines(pdf: Path, md_path: Path):
    reader=PdfReader(str(pdf))
    writer=PdfWriter()
    writer.append(reader)
    page_index={}
    for idx,page in enumerate(reader.pages):
        ref=page.indirect_reference
        if ref:
            page_index[(ref.idnum,ref.generation)]=idx
    titles=toc_titles(md_path)
    added=0
    for name,dest in reader.trailer['/Root'].get('/Dests',{}).items():
        title=titles.get(str(name).lstrip('/'))
        if not title:
            continue
        ref=dest[0]
        page=page_index.get((ref.idnum,ref.generation))
        if page is None:
            continue
        left=dest[2] if len(dest)>2 else None
        top=dest[3] if len(dest)>3 else None
        writer.add_outline_item(title,page,fit=Fit.xyz(left=left,top=top,zoom=0))
        added += 1
    if not added:
        raise RuntimeError(f'no PDF outlines could be added for {pdf}')
    tmp=pdf.with_suffix('.outlined.pdf')
    with open(tmp,'wb') as f:
        writer.write(f)
    tmp.replace(pdf)
    return added


def build(repo: Path, outdir: Path):
    outdir.mkdir(parents=True, exist_ok=True)
    import json as _json
    _ver = _json.loads((repo/'release'/'release.json').read_text(encoding="utf-8"))['version']
    jobs=[('User-Manual.md',f'Arktos-Cryosphere-{_ver}-User-Manual.pdf',f'Arktos Cryosphere {_ver} — User Manual'),('Admin-Manual.md',f'Arktos-Cryosphere-{_ver}-Admin-Manual.pdf',f'Arktos Cryosphere {_ver} — Administrator Manual')]
    results=[]
    for srcname,pdfname,title in jobs:
        src=repo/'Manuals-Doc'/srcname
        html_path=repo/'Manuals-Doc'/(srcname[:-3]+'.print.html')
        render(src,html_path,title)
        pdf=outdir/pdfname
        code = "from playwright.sync_api import sync_playwright; import sys;\n" + \
               "with sync_playwright() as p:\n" + \
               " b=p.chromium.launch(headless=True); page=b.new_page(viewport={'width':1440,'height':900}); page.goto(sys.argv[1],wait_until='networkidle'); page.pdf(path=sys.argv[2],format='A4',print_background=True,prefer_css_page_size=True,display_header_footer=True,header_template='<div></div>',footer_template='<div style=\"font-size:8px;width:100%;text-align:center;color:#667\"><span class=\"pageNumber\"></span> / <span class=\"totalPages\"></span></div>',margin={'top':'0','bottom':'0','left':'0','right':'0'}); b.close()"
        subprocess.run([sys.executable,'-c',code,html_path.resolve().as_uri(),str(pdf)],check=True)
        outlines=add_pdf_outlines(pdf,src)
        info=subprocess.check_output(['pdfinfo',str(pdf)],text=True,encoding="utf-8")
        pages=int(re.search(r'^Pages:\s+(\d+)',info,re.M).group(1))
        results.append((pdf,pages,outlines))
    return results

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--repo',default='.'); ap.add_argument('--outdir',required=True)
    a=ap.parse_args()
    for pdf,pages,outlines in build(Path(a.repo).resolve(),Path(a.outdir).resolve()): print(pdf,pages,'outlines',outlines)
