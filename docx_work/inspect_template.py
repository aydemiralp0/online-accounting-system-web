from docx import Document
from docx.oxml.ns import qn
p=r'C:\Users\HP\OneDrive\Desktop\web_projesi\docx_work\reference-template.docx'
d=Document(p)
b=d._element.body
ip=it=0
for child in b.iterchildren():
    if child.tag == qn('w:p'):
        x=d.paragraphs[ip]
        br=len(x._p.xpath('.//w:br[@w:type="page"]'))
        sect=bool(x._p.xpath('./w:pPr/w:sectPr'))
        print('P',ip,repr(x.text[:90]),'pagebreak',br,'sectPr',sect)
        ip+=1
    elif child.tag == qn('w:tbl'):
        x=d.tables[it]
        print('T',it,'rows',len(x.rows),'cols',len(x.columns))
        it+=1
    elif child.tag == qn('w:sectPr'):
        print('FINAL_SECTPR')
