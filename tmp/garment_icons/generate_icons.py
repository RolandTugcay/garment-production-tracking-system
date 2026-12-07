from PIL import Image, ImageDraw
from pathlib import Path
import math, zipfile
ROOT=Path.cwd(); OUT=ROOT/'output'/'garment_type_icons'; TMP=ROOT/'tmp'/'garment_icons'
S=3; CAN=300; W=10*S; BLACK=(0,0,0); WHITE=(255,255,255)
class Icon:
 def __init__(self): self.im=Image.new('RGB',(CAN*S,CAN*S),WHITE); self.d=ImageDraw.Draw(self.im)
 def xy(self,p): return (round(p[0]*S),round(p[1]*S))
 def path(self,ops,width=10,closed=False):
  pts=[]; cur=(0,0); start=(0,0)
  for op in ops:
   c=op[0]
   if c=='M': cur=(op[1],op[2]); start=cur; pts.append(cur)
   elif c=='L': cur=(op[1],op[2]); pts.append(cur)
   elif c=='C':
    p0=cur; p1=(op[1],op[2]); p2=(op[3],op[4]); p3=(op[5],op[6])
    for i in range(1,21):
     t=i/20; u=1-t; pts.append((u**3*p0[0]+3*u*u*t*p1[0]+3*u*t*t*p2[0]+t**3*p3[0],u**3*p0[1]+3*u*u*t*p1[1]+3*u*t*t*p2[1]+t**3*p3[1]))
    cur=p3
   elif c=='Q':
    p0=cur; p1=(op[1],op[2]); p2=(op[3],op[4])
    for i in range(1,17):
     t=i/16; u=1-t; pts.append((u*u*p0[0]+2*u*t*p1[0]+t*t*p2[0],u*u*p0[1]+2*u*t*p1[1]+t*t*p2[1]))
    cur=p2
   elif c=='Z':
    if pts and pts[-1]!=start: pts.append(start)
    cur=start
  if len(pts)>1: self.d.line([self.xy(p) for p in pts],fill=BLACK,width=width*S,joint='curve')
 def polygon(self,pts,width=10): self.d.line([self.xy(p) for p in pts+[pts[0]]],fill=BLACK,width=width*S,joint='curve')
 def circle(self,cx,cy,r,width=7,fill=WHITE):
  box=[(cx-r)*S,(cy-r)*S,(cx+r)*S,(cy+r)*S]; self.d.ellipse(box,fill=fill,outline=BLACK,width=width*S)
 def rect(self,x1,y1,x2,y2,width=7): self.d.rectangle([x1*S,y1*S,x2*S,y2*S],outline=BLACK,width=width*S)
 def save(self,name): self.im.resize((300,300),Image.Resampling.LANCZOS).save(OUT/(name+'.jpg'),quality=96,subsampling=0,optimize=True)

def p(M,*rest): return [('M',*M),*rest]
def L(x,y): return ('L',x,y)
def C(a,b,c): return ('C',*a,*b,*c)
def Z(): return ('Z',)

def top(i,kind='short',neck='round',crop=False,openfront=False,hood=False):
 ybottom=218 if crop else 262
 if kind=='tank': outer=p((108,50),C((93,50),(85,52),(75,57)),L(18,105),L(45,153),L(76,139),L(76,ybottom-7),C((76,ybottom),(110,ybottom+4),(150,ybottom+4)),C((190,ybottom+4),(224,ybottom),(224,ybottom-7)),L(224,139),L(255,153),L(282,105),L(225,57),C((215,52),(207,50),(192,50)),C((181,65),(168,72),(150,72)),C((132,72),(119,65),(108,50)),Z())
 elif kind=='long': outer=p((108,50),C((95,51),(86,55),(76,60)),L(18,111),L(5,177),L(50,190),L(76,132),L(76,ybottom-7),C((76,ybottom),(111,ybottom+4),(150,ybottom+4)),C((189,ybottom+4),(224,ybottom),(224,ybottom-7)),L(224,132),L(250,190),L(296,177),L(282,111),L(224,60),C((214,55),(205,51),(192,50)),C((181,66),(168,72),(150,72)),C((132,72),(119,66),(108,50)),Z())
 elif kind=='jacket': outer=p((108,48),C((94,50),(84,55),(75,60)),L(18,110),L(5,160),L(51,178),L(76,132),L(76,ybottom-7),C((76,ybottom),(112,ybottom+4),(150,ybottom+4)),C((188,ybottom+4),(224,ybottom),(224,ybottom-7)),L(224,132),L(249,178),L(295,160),L(282,110),L(225,60),C((216,55),(206,50),(192,48)),C((181,66),(168,72),(150,72)),C((132,72),(119,66),(108,48)),Z())
 else: outer=p((108,50),C((95,51),(85,55),(75,60)),L(18,105),L(45,153),L(76,139),L(76,ybottom-7),C((76,ybottom),(111,ybottom+4),(150,ybottom+4)),C((189,ybottom+4),(224,ybottom),(224,ybottom-7)),L(224,139),L(255,153),L(282,105),L(225,60),C((215,55),(205,51),(192,50)),C((181,66),(168,72),(150,72)),C((132,72),(119,66),(108,50)),Z())
 i.path(outer,11)
 if hood:
  i.path(p((111,57),C((108,31),(123,13),(150,17)),C((177,13),(192,31),(189,57))),10)
  i.path(p((111,48),C((126,66),(138,76),(150,79)),C((164,76),(176,66),(189,48))),7)
 elif neck=='v': i.path(p((108,51),L(150,99),L(192,51)),9)
 elif neck=='polo':
  i.path(p((108,51),L(129,74),L(150,61),L(171,74),L(192,51)),8)
  i.path(p((144,65),L(144,104),L(156,104),L(156,65),Z()),6)
  i.circle(150,79,1.7,3); i.circle(150,93,1.7,3)
 elif neck=='collar':
  i.path(p((108,51),L(127,78),L(150,63),L(173,78),L(192,51)),8)
  i.path(p((127,78),L(150,91),L(173,78)),6)
 elif neck=='henley':
  i.path(p((108,51),C((120,70),(136,78),(150,78)),C((165,78),(180,70),(192,51))),8)
  i.path(p((150,77),L(150,110)),6)
  for y in (88,99): i.circle(150,y,1.5,3)
 else: i.path(p((108,51),C((117,70),(133,80),(150,80)),C((167,80),(183,70),(192,51))),8)
 if kind=='long':
  i.path(p((9,175),L(49,187)),6); i.path(p((251,187),L(292,175)),6)
 if kind=='tank':
  i.path(p((82,86),L(82,137)),6); i.path(p((218,86),L(218,137)),6)
 if crop: i.path(p((78,218),C((110,225),(190,225),(222,218))),6)
 else: i.path(p((78,249),C((115,255),(185,255),(222,249))),6)
 if openfront:
  i.path(p((150,63),L(150,ybottom)),7)
  for y in range(100,ybottom-15,20): i.circle(150,y,1.8,3)
 if neck=='collar' or neck=='polo':
  i.path(p((120,83),L(126,99)),5)
 if kind=='jacket':
  for x in (96,204):
   i.path(p((x,144),L(x,180),L(x+26,180),L(x+26,144)),5)

def pants(i,kind='trousers'):
 if kind in ('shorts','cargoshorts'):
  i.path(p((86,43),L(214,43),L(225,123),L(218,209),L(155,209),L(150,130),L(145,209),L(82,209),L(75,123),Z()),11)
  i.path(p((77,121),L(150,132),L(223,121)),7)
  i.path(p((82,209),L(218,209)),6)
  if kind=='cargoshorts':
   for x in (76,184): i.path(p((x,140),L(x+33,140),L(x+31,177),L(x+2,177),Z()),6)
 else:
  i.path(p((89,42),L(211,42),L(225,111),L(208,263),L(153,263),L(150,137),L(145,263),L(91,263),L(75,111),Z()),11)
  i.path(p((89,43),L(90,63),L(210,63),L(211,43)),6)
  i.path(p((150,63),C((153,78),(146,92),(150,110)),L(150,137)),6)
  i.path(p((150,137),C((130,119),(108,118),(82,120))),5)
  i.path(p((150,137),C((170,119),(192,118),(218,120))),5)
  for x in (102,126,174,198): i.path(p((x,45),L(x,61)),5)
  if kind in ('jeans','chinos','cargo'):
   i.path(p((86,69),L(127,71),L(120,109),L(94,116),Z()),5)
   i.path(p((214,69),L(173,71),L(180,109),L(206,116),Z()),5)
  if kind=='jeans':
   i.path(p((90,69),L(83,54),L(106,53)),5); i.path(p((210,69),L(217,54),L(194,53)),5)
   i.path(p((86,125),L(98,253)),4); i.path(p((214,125),L(202,253)),4)
  if kind=='cargo':
   for x in (72,187): i.path(p((x,139),L(x+37,139),L(x+34,181),L(x+3,181),Z()),6)
  if kind=='joggers':
   i.path(p((93,254),L(150,254)),8); i.path(p((151,254),L(207,254)),8)
  if kind=='leggings':
   i.path(p((108,64),L(112,250)),4); i.path(p((192,64),L(188,250)),4)

def dress(i,kind='dress'):
 # generic shoulder and bodice with flared skirt silhouette
 if kind=='maxi': bottom=270
 elif kind=='mini': bottom=228
 else: bottom=250
 i.path(p((110,49),C((97,50),(87,54),(78,60)),L(40,97),L(59,124),L(83,111),L(91,142),L(71,bottom),C((105,bottom+7),(195,bottom+7),(229,bottom)),L(209,142),L(217,111),L(241,124),L(260,97),L(222,60),C((213,54),(203,50),(190,49)),C((181,67),(167,73),(150,73)),C((133,73),(119,67),(110,49)),Z()),11)
 i.path(p((110,50),C((120,69),(135,78),(150,78)),C((165,78),(180,69),(190,50))),7)
 if kind=='polo':
  i.path(p((110,50),L(127,77),L(150,65),L(173,77),L(190,50)),7); i.path(p((150,68),L(150,104)),5)
 if kind=='maxi': i.path(p((74,237),C((117,246),(184,246),(226,237))),5)
 if kind=='mini': i.path(p((73,217),C((118,224),(182,224),(227,217))),5)
 i.path(p((92,142),C((120,149),(180,149),(208,142))),6)
 if kind=='jumpsuit':
  i.path(p((150,150),L(150,bottom)),5); i.path(p((150,150),C((127,170),(110,180),(95,185))),5); i.path(p((150,150),C((173,170),(190,180),(205,185))),5)

def shirt_details(i,kind):
 # details on buttoned and specialty shirts
 if kind in ('button-down-shirt','dress-shirt','flannel-shirt','uniform-shirt','pajama-shirt'):
  i.path(p((150,65),L(150,259)),6)
  for y in range(95,245,23): i.circle(150,y,1.5,3)
  i.path(p((112,93),L(138,103),L(132,132),L(103,126),Z()),5)
  if kind in ('dress-shirt','uniform-shirt'): i.path(p((188,93),L(162,103),L(168,132),L(197,126),Z()),5)
  if kind=='flannel-shirt':
   for x in (92,112,132,168,188,208): i.path(p((x,150),L(x,239)),3)
   for y in (158,180,202,224): i.path(p((82,y),L(218,y)),3)
 if kind=='graphic-tshirt':
  i.rect(111,108,189,175,5); i.path(p((121,160),L(140,133),L(156,152),L(172,124),L(180,160)),6)
 if kind=='polo-shirt':
  i.path(p((150,99),L(150,256)),5)
  for y in (113,135,157): i.circle(150,y,1.5,3)

def outerwear(i,kind):
 top(i,kind='jacket',neck='collar' if kind=='denim-jacket' else 'round',openfront=True)
 # jacket collar and center opening
 if kind in ('bomber-jacket','varsity-jacket'):
  i.path(p((108,51),L(128,77),L(150,63),L(172,77),L(192,51)),7)
  i.path(p((78,246),C((115,254),(185,254),(222,246))),7)
  i.path(p((9,168),L(49,180)),7); i.path(p((251,180),L(291,168)),7)
 if kind=='denim-jacket':
  i.path(p((110,101),L(140,111),L(132,144),L(101,138),Z()),5); i.path(p((190,101),L(160,111),L(168,144),L(199,138),Z()),5)
  i.path(p((78,115),L(222,115)),5)
 if kind=='windbreaker':
  i.path(p((78,78),L(18,105),L(45,153)),5); i.path(p((222,78),L(282,105),L(255,153)),5)
 if kind=='vest':
  # overlay sleeveless vest silhouette
  i.path(p((111,52),L(88,88),L(102,119),L(128,101),L(150,135),L(172,101),L(198,119),L(212,88),L(189,52)),8)

def hoodie(i,zipper=False):
 top(i,kind='jacket' if zipper else 'short',neck='round',hood=True,openfront=zipper)
 # hood seam / drawstrings / kangaroo pocket
 i.path(p((112,38),C((128,53),(139,58),(150,59)),C((161,58),(172,53),(188,38))),6)
 i.path(p((122,81),L(127,111)),5); i.path(p((178,81),L(173,111)),5)
 if not zipper:
  i.path(p((105,176),L(195,176),L(203,218),C((178,228),(122,228),(97,218)),Z()),7)

def icon(name):
 i=Icon()
 if name in ('roundneck-tshirt','v-neck-tshirt','polo-shirt','long-sleeve-tshirt','tank-top','crop-top','henley-shirt','graphic-tshirt','sweatshirt','button-down-shirt','dress-shirt','flannel-shirt','uniform-shirt'):
  if name=='long-sleeve-tshirt': top(i,'long','round')
  elif name=='tank-top': top(i,'tank','round')
  elif name=='crop-top': top(i,'short','round',crop=True)
  elif name=='v-neck-tshirt': top(i,'short','v')
  elif name=='polo-shirt': top(i,'short','polo'); shirt_details(i,name)
  elif name=='henley-shirt': top(i,'short','henley')
  elif name=='sweatshirt':
   top(i,'long','round'); i.path(p((9,175),L(49,187)),7); i.path(p((251,187),L(292,175)),7); i.path(p((78,246),C((115,254),(185,254),(222,246))),8)
  elif name in ('button-down-shirt','dress-shirt','flannel-shirt','uniform-shirt'):
   top(i,'short','collar'); shirt_details(i,name)
  else: top(i,'short','round'); shirt_details(i,name)
 elif name in ('hoodie','zip-up-hoodie'): hoodie(i,name=='zip-up-hoodie')
 elif name in ('bomber-jacket','varsity-jacket','denim-jacket','windbreaker','vest'): outerwear(i,name)
 elif name in ('jeans','straight-leg-trousers','chinos','cargo-pants','joggers','leggings','shorts','cargo-shorts'): pants(i,{'straight-leg-trousers':'trousers','cargo-pants':'cargo','cargo-shorts':'cargoshorts'}.get(name,name))
 elif name in ('mini-dress','maxi-dress','dress','polo-dress'):
  dress(i,{'mini-dress':'mini','maxi-dress':'maxi','polo-dress':'polo'}.get(name,'dress'))
 elif name=='skirt':
  i.path(p((94,55),L(206,55),L(228,260),C((178,270),(122,270),(72,260)),Z()),11); i.path(p((94,73),L(206,73)),6)
 elif name=='denim-skirt':
  i.path(p((94,55),L(206,55),L(230,260),C((177,270),(123,270),(70,260)),Z()),11); i.path(p((94,73),L(206,73)),6); i.path(p((150,74),L(150,261)),5); i.circle(150,65,2,4)
 elif name=='swimsuit':
  i.path(p((102,50),C((125,63),(139,69),(150,69)),C((161,69),(175,63),(198,50)),L(214,82),L(195,123),L(207,147),L(194,250),C((174,232),(164,218),(150,210)),C((136,218),(126,232),(106,250)),L(93,147),L(105,123),L(86,82),Z()),11)
  i.path(p((93,143),C((121,155),(179,155),(207,143))),6)
 elif name in ('coveralls','jumpsuit'):
  i.path(p((104,49),C((91,52),(84,58),(75,63)),L(40,102),L(61,134),L(84,119),L(90,143),L(78,259),L(143,259),L(150,154),L(157,259),L(222,259),L(210,143),L(216,119),L(239,134),L(260,102),L(225,63),C((216,58),(209,52),(196,49)),C((182,67),(166,73),(150,73)),C((134,73),(118,67),(104,49)),Z()),11)
  i.path(p((104,50),C((116,70),(134,80),(150,80)),C((166,80),(184,70),(196,50))),7); i.path(p((150,80),L(150,257)),6); i.path(p((105,101),L(138,111),L(135,139),L(102,133),Z()),5); i.path(p((195,101),L(162,111),L(165,139),L(198,133),Z()),5); i.circle(150,103,2,4)
 elif name=='pajama-set':
  # tee + pants mini overlapping in same icon
  top(i,'short','v',crop=True); i.path(p((177,170),L(236,170),L(244,238),L(218,238),L(207,202),L(203,238),L(179,238),Z()),8); i.path(p((183,181),L(239,181)),5)
 elif name=='apron':
  i.path(p((119,71),C((125,49),(175,49),(181,71)),L(224,253),L(76,253),Z()),11); i.path(p((119,71),C((109,100),(107,135),(111,168))),7); i.path(p((181,71),C((191,100),(193,135),(189,168))),7); i.path(p((113,156),L(187,156),L(186,201),L(114,201),Z()),7)
 elif name=='lab-coat':
  top(i,'long','collar',openfront=True); i.path(p((127,76),L(150,107),L(173,76)),7); i.path(p((150,107),L(150,258)),6); i.path(p((92,143),L(130,143),L(126,177),L(89,177),Z()),5); i.path(p((170,143),L(207,143),L(211,177),L(174,177),Z()),5)
 elif name=='sports-jersey':
  top(i,'short','v'); i.path(p((89,78),L(119,62)),5); i.path(p((211,78),L(181,62)),5); i.path(p((121,120),L(179,120),L(179,191),L(121,191),Z()),7); i.path(p((132,138),L(168,138)),6); i.path(p((132,157),L(168,157)),6)
 else: top(i)
 i.save(name)

names=['roundneck-tshirt','v-neck-tshirt','polo-shirt','long-sleeve-tshirt','tank-top','crop-top','henley-shirt','graphic-tshirt','blouse','button-down-shirt','dress-shirt','flannel-shirt','sweatshirt','hoodie','zip-up-hoodie','bomber-jacket','varsity-jacket','denim-jacket','windbreaker','vest','jeans','straight-leg-trousers','chinos','cargo-pants','joggers','leggings','shorts','cargo-shorts','skirt','denim-skirt','dress','mini-dress','maxi-dress','polo-dress','jumpsuit','coveralls','pajama-set','sports-jersey','swimsuit','apron','lab-coat','uniform-shirt']
for n in names: icon(n)
zip_path=ROOT/'output'/'garment_type_icons.zip'
with zipfile.ZipFile(zip_path,'w',compression=zipfile.ZIP_DEFLATED) as z:
 for n in names: z.write(OUT/(n+'.jpg'),arcname=n+'.jpg')
print('count',len(names),'zip',zip_path)

