from docx import Document
from docx.oxml.ns import qn
from pathlib import Path
p=Path(r'C:\Users\HP\OneDrive\Desktop\web_projesi\Online_Accounting_System_Interim_Report.docx')
d=Document(p)
print('size',p.stat().st_size,'mtime',p.stat().st_mtime)
for i,t in enumerate(d.tables[:3]):
 print('table',i,[[c.text for c in row.cells] for row in t.rows])
for i,p in enumerate(d.paragraphs[:12]): print('p',i,repr(p.text), 'space', p.paragraph_format.space_after.pt if p.paragraph_format.space_after else None)
print('body kids')
for i,child in enumerate(d._element.body.iterchildren()):
 if child.tag==qn('w:p'): print(i,'P',repr(''.join(child.itertext())[:50]))
 elif child.tag==qn('w:tbl'): print(i,'T')
 elif child.tag==qn('w:sectPr'): print(i,'SECTPR')
