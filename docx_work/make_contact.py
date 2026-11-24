from PIL import Image,ImageDraw
from pathlib import Path
p=Path(r'C:\Users\HP\OneDrive\Desktop\web_projesi\docx_work\report-render')
fs=sorted(p.glob('page-*.png'))
w,h=255,360
sheet=Image.new('RGB',(4*w,((len(fs)+3)//4)*(h+24)),'#ddd')
d=ImageDraw.Draw(sheet)
for i,f in enumerate(fs):
    im=Image.open(f).convert('RGB'); im.thumbnail((w-8,h-8))
    x=(i%4)*w+4; y=(i//4)*(h+24)+20
    sheet.paste(im,(x,y)); d.text((x,y-16),f'Page {i+1}',fill='black')
sheet.save(p/'contact-sheet.png')
print('rendered pages:',len(fs),p/'contact-sheet.png')
