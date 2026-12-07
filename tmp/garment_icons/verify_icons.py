from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
import zipfile
root=Path.cwd(); folder=root/'output'/'garment_type_icons'; files=sorted(folder.glob('*.jpg'))
assert len(files)==42, len(files)
for f in files:
 im=Image.open(f); assert im.format=='JPEG' and im.size==(300,300), (f,im.format,im.size)
with zipfile.ZipFile(root/'output'/'garment_type_icons.zip') as z:
 assert len(z.namelist())==42
 assert all(n.endswith('.jpg') and '/' not in n for n in z.namelist())
thumb=130; cellw=155; cellh=164; cols=6; rows=(len(files)+cols-1)//cols
sheet=Image.new('RGB',(cols*cellw,rows*cellh),'white'); d=ImageDraw.Draw(sheet)
for idx,f in enumerate(files):
 x=(idx%cols)*cellw; y=(idx//cols)*cellh
 im=Image.open(f).resize((thumb,thumb),Image.Resampling.LANCZOS); sheet.paste(im,(x+(cellw-thumb)//2,y))
 label=f.stem
 # wrap hyphen-separated names into 2 lines if needed
 words=label.split('-'); lines=[''];
 for w in words:
  nxt=(lines[-1]+'-'+w) if lines[-1] else w
  if len(nxt)>20: lines.append(w)
  else: lines[-1]=nxt
 for j,line in enumerate(lines[:2]): d.text((x+4,y+thumb+2+j*13),line,fill='black')
sheet.save(root/'tmp'/'garment_icons'/'contact_sheet.jpg',quality=94)
print('checked',len(files),'JPEGs at 300x300; ZIP entries',len(z.namelist()))
