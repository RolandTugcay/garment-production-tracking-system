from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from pathlib import Path

root=Path.cwd(); out=root/'output'/'pdf'/'sample_purchase_order_metro_stitchwear_rrj_198700.pdf'
navy=colors.HexColor('#17324D'); blue=colors.HexColor('#2E6F95'); light=colors.HexColor('#EAF1F5'); line=colors.HexColor('#D4DEE5'); ink=colors.HexColor('#23313D'); muted=colors.HexColor('#637381')
s=getSampleStyleSheet()
s.add(ParagraphStyle(name='POTitle',parent=s['Title'],fontName='Helvetica-Bold',fontSize=23,leading=27,textColor=navy,alignment=TA_RIGHT))
s.add(ParagraphStyle(name='MutedSmall',parent=s['Normal'],fontName='Helvetica',fontSize=8.3,leading=11.5,textColor=muted))
s.add(ParagraphStyle(name='BodySmall',parent=s['Normal'],fontName='Helvetica',fontSize=9.3,leading=13,textColor=ink))
s.add(ParagraphStyle(name='Section',parent=s['Normal'],fontName='Helvetica-Bold',fontSize=10,leading=13,textColor=navy,spaceAfter=5))
s.add(ParagraphStyle(name='RightMuted',parent=s['MutedSmall'],alignment=TA_RIGHT))
W,H=A4

def footer(c,doc):
 c.saveState(); c.setStrokeColor(line); c.setLineWidth(.5); c.line(18*mm,17*mm,W-18*mm,17*mm); c.setFont('Helvetica',8); c.setFillColor(muted); c.drawString(18*mm,11.5*mm,'SAMPLE PURCHASE ORDER - FOR DEMONSTRATION'); c.drawRightString(W-18*mm,11.5*mm,f'Page {doc.page}'); c.restoreState()

doc=SimpleDocTemplate(str(out),pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=16*mm,bottomMargin=23*mm,title='Sample Purchase Order - Metro Stitchwear Industries - RRJ 198700',author='Sample Data Generator')
story=[]
header=Table([[Paragraph('GARMENT PRODUCTION<br/><font size="9" color="#637381">PURCHASE ORDER SAMPLE</font>',s['Section']),Paragraph('PURCHASE ORDER',s['POTitle'])],[Paragraph('RRJ tee style reference and sample size-color order',s['MutedSmall']),Paragraph('<b>PO No.</b> PO-2026-0043&nbsp;&nbsp;&nbsp;&nbsp;<b>Status</b> Received',s['RightMuted'])]],colWidths=[doc.width*.52,doc.width*.48])
header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('ALIGN',(1,0),(1,-1),'RIGHT'),('BOTTOMPADDING',(0,0),(-1,-1),5),('LINEBELOW',(0,-1),(-1,-1),1.2,blue)]))
story += [header,Spacer(1,8*mm)]
info=Table([[Paragraph('CUSTOMER',s['Section']),Paragraph('ORDER DETAILS',s['Section'])],[Paragraph('<b>Metro Stitchwear Industries</b><br/>Garment contracting customer',s['BodySmall']),Paragraph('<b>Order date:</b> 04 Dec 2026<br/><b>Requested delivery:</b> 25 Dec 2026<br/><b>Currency:</b> PHP',s['BodySmall'])]],colWidths=[doc.width*.52,doc.width*.48])
info.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),light),('BACKGROUND',(1,0),(1,-1),colors.HexColor('#F6F8FA')),('BOX',(0,0),(-1,-1),.6,line),('INNERGRID',(0,0),(-1,-1),.4,line),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),9),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
story += [info,Spacer(1,7*mm),Paragraph('ORDERED ITEM',s['Section'])]
item=Table([[Paragraph('<b>Style</b>',s['MutedSmall']),Paragraph('<b>Item code</b>',s['MutedSmall']),Paragraph('<b>Color</b>',s['MutedSmall']),Paragraph('<b>Reference price</b>',s['MutedSmall'])],[Paragraph('RRJ Men\'s Basic Tees<br/>Semibody Fitting',s['BodySmall']),Paragraph('198700',s['BodySmall']),Paragraph('Iron Gray',s['BodySmall']),Paragraph('PHP 799.75',s['BodySmall'])]],colWidths=[doc.width*.42,doc.width*.16,doc.width*.18,doc.width*.24])
item.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),light),('BOX',(0,0),(-1,-1),.6,line),('INNERGRID',(0,0),(-1,-1),.4,line),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
story += [item,Spacer(1,6*mm),Paragraph('SIZE BREAKDOWN - IRON GRAY',s['Section'])]
qty=[30,60,80,60,40,30]; sizes=['S','M','L','XL','2XL','3XL']; total=sum(qty); price=799.75
rows=[['Size']+sizes+['Total'],['Quantity']+[str(n) for n in qty]+[str(total)]]
t=Table(rows,colWidths=[doc.width*.15]+[doc.width*.105]*6+[doc.width*.22])
t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTNAME',(0,1),(-1,1),'Helvetica-Bold'),('BACKGROUND',(0,1),(-1,1),light),('TEXTCOLOR',(0,1),(-1,1),ink),('ALIGN',(0,0),(-1,-1),'CENTER'),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('GRID',(0,0),(-1,-1),.45,line),('FONTSIZE',(0,0),(-1,-1),8.5),('TOPPADDING',(0,0),(-1,-1),9),('BOTTOMPADDING',(0,0),(-1,-1),9)]))
story += [t,Spacer(1,5*mm)]
amount=total*price
summary=Table([[Paragraph('<b>Quantity ordered</b>',s['BodySmall']),f'{total} pcs',Paragraph('<b>Unit price</b>',s['BodySmall']),'PHP 799.75',Paragraph('<b>Order total</b>',s['BodySmall']),Paragraph(f'<b>PHP {amount:,.2f}</b>',s['BodySmall'])]],colWidths=[doc.width*.17,doc.width*.13,doc.width*.13,doc.width*.16,doc.width*.16,doc.width*.25])
summary.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#F6F8FA')),('BOX',(0,0),(-1,-1),.7,line),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('ALIGN',(1,0),(1,0),'RIGHT'),('ALIGN',(3,0),(3,0),'RIGHT'),('ALIGN',(5,0),(5,0),'RIGHT'),('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),9),('BOTTOMPADDING',(0,0),(-1,-1),9),('FONTSIZE',(0,0),(-1,-1),8.3)]))
story += [summary,Spacer(1,5*mm),Paragraph('<b>Sample assumptions:</b> 300 pieces with the size distribution above. Sizes are illustrative and should be confirmed for this style before production. Unit price uses the RRJ website listing price as a reference, not a confirmed garment-contracting quote.',s['MutedSmall']),Spacer(1,3*mm),Paragraph('<b>Product reference:</b> <link href="https://www.rrj.com.ph/collections/2023-mens-collections/products/rrj-mens-basic-tees-semibody-fitting-198700-iron-gray" color="#2E6F95">RRJ product listing - style 198700, Iron Gray</link>',s['MutedSmall']),Spacer(1,11*mm)]
sign=Table([['',''],['____________________________','____________________________'],['Authorized by','Supplier acknowledgment']],colWidths=[doc.width/2,doc.width/2])
sign.setStyle(TableStyle([('ALIGN',(0,0),(-1,-1),'CENTER'),('TEXTCOLOR',(0,2),(-1,2),muted),('FONTSIZE',(0,2),(-1,2),8),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)])); story.append(sign)
doc.build(story,onFirstPage=footer,onLaterPages=footer)
print(out)
