from docx import Document
p=r'C:\Users\HP\OneDrive\Desktop\web_projesi\docx_work\reference-template.docx'
d=Document(p)
for name in ['Normal','Heading 1','Heading 2','Caption','List Paragraph']:
 s=d.styles[name]
 print(name,'font',s.font.name,'size',s.font.size.pt if s.font.size else None,'bold',s.font.bold,'align',s.paragraph_format.alignment,'spacing',s.paragraph_format.line_spacing,'before',s.paragraph_format.space_before.pt if s.paragraph_format.space_before else None,'after',s.paragraph_format.space_after.pt if s.paragraph_format.space_after else None)
for i in [10,11,13,40,43,51,52,63,66,67,68,73,74,78,83,86,96,100]:
 p=d.paragraphs[i]
 print(i,repr(p.text[:50]),p.style.name,[(r.font.name,r.font.size.pt if r.font.size else None,r.bold) for r in p.runs[:2]])
for i,s in enumerate(d.sections):
 print('section',i,s.page_width.inches,s.page_height.inches,s.left_margin.inches,s.top_margin.inches,'start',s.start_type,'footers',len(s.footer.paragraphs))
