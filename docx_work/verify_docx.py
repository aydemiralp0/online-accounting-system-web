from docx import Document
from zipfile import ZipFile
from pathlib import Path
p=Path(r'C:\Users\HP\OneDrive\Desktop\web_projesi\Online_Accounting_System_Interim_Report.docx')
d=Document(p)
txt='\n'.join(x.text for x in d.paragraphs)+'\n'+'\n'.join(c.text for t in d.tables for row in t.rows for c in row.cells)
print('words',len(txt.split()),'page breaks',sum(len(x._p.xpath('.//w:br[@w:type="page"]')) for x in d.paragraphs),'sections',len(d.sections),'tables',len(d.tables))
print('first paragraphs',[(i,p.text[:55],p.paragraph_format.page_break_before) for i,p in enumerate(d.paragraphs[:25])])
z=ZipFile(p); print('package parts',len(z.namelist()),'media',[n for n in z.namelist() if n.startswith('word/media/')])
print('placeholder checks',[(s,s.lower() in txt.lower()) for s in ['Write your abstract here','Example Sub-Section','Alice','Filename.py','Raw Data:','student number: ____________________']])
