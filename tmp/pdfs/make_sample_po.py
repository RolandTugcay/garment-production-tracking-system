from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from pathlib import Path

root = Path.cwd()
out = root / 'output' / 'pdf' / 'sample_purchase_order_northline_apparel.pdf'
navy = colors.HexColor('#17324D')
blue = colors.HexColor('#2E6F95')
light = colors.HexColor('#EAF1F5')
line = colors.HexColor('#D4DEE5')
ink = colors.HexColor('#23313D')
muted = colors.HexColor('#637381')

styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name='TitlePO', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=23, leading=27, textColor=navy, alignment=TA_RIGHT, spaceAfter=0))
styles.add(ParagraphStyle(name='SmallMuted', parent=styles['Normal'], fontName='Helvetica', fontSize=8.5, leading=12, textColor=muted))
styles.add(ParagraphStyle(name='BodyCustom', parent=styles['Normal'], fontName='Helvetica', fontSize=9.5, leading=13, textColor=ink))
styles.add(ParagraphStyle(name='SectionCustom', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10, leading=13, textColor=navy, spaceAfter=5))
styles.add(ParagraphStyle(name='RightSmall', parent=styles['SmallMuted'], alignment=TA_RIGHT))

page_w, page_h = A4

def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(line)
    canvas.setLineWidth(.5)
    canvas.line(18*mm, 17*mm, page_w-18*mm, 17*mm)
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(muted)
    canvas.drawString(18*mm, 11.5*mm, 'SAMPLE PURCHASE ORDER - FOR DEMONSTRATION')
    canvas.drawRightString(page_w-18*mm, 11.5*mm, f'Page {doc.page}')
    canvas.restoreState()

doc = SimpleDocTemplate(str(out), pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=17*mm, bottomMargin=23*mm, title='Sample Purchase Order - Northline Apparel Manufacturing Inc.', author='Sample Data Generator')
story = []
header = Table([
    [Paragraph('GARMENT PRODUCTION<br/><font size="9" color="#637381">PURCHASE ORDER SAMPLE</font>', styles['SectionCustom']), Paragraph('PURCHASE ORDER', styles['TitlePO'])],
    [Paragraph('Apparel order details and size-color breakdown', styles['SmallMuted']), Paragraph('<b>PO No.</b> PO-2026-0042&nbsp;&nbsp;&nbsp;&nbsp;<b>Status</b> Received', styles['RightSmall'])]
], colWidths=[doc.width*0.52, doc.width*0.48])
header.setStyle(TableStyle([
    ('VALIGN',(0,0),(-1,-1),'TOP'), ('ALIGN',(1,0),(1,-1),'RIGHT'),
    ('BOTTOMPADDING',(0,0),(-1,-1),5), ('LINEBELOW',(0,-1),(-1,-1),1.2,blue),
]))
story += [header, Spacer(1, 9*mm)]

info = Table([
    [Paragraph('CUSTOMER', styles['SectionCustom']), Paragraph('ORDER DETAILS', styles['SectionCustom'])],
    [Paragraph('<b>Northline Apparel Manufacturing Inc.</b><br/>Garment contracting customer', styles['BodyCustom']),
     Paragraph('<b>Order date:</b> 04 Dec 2026<br/><b>Requested delivery:</b> 25 Dec 2026<br/><b>Currency:</b> PHP', styles['BodyCustom'])]
], colWidths=[doc.width*0.52, doc.width*0.48])
info.setStyle(TableStyle([
    ('BACKGROUND',(0,0),(0,-1),light), ('BACKGROUND',(1,0),(1,-1),colors.HexColor('#F6F8FA')),
    ('BOX',(0,0),(-1,-1),.6,line), ('INNERGRID',(0,0),(-1,-1),.4,line),
    ('VALIGN',(0,0),(-1,-1),'TOP'), ('LEFTPADDING',(0,0),(-1,-1),9), ('RIGHTPADDING',(0,0),(-1,-1),9),
    ('TOPPADDING',(0,0),(-1,-1),8), ('BOTTOMPADDING',(0,0),(-1,-1),8),
]))
story += [info, Spacer(1, 8*mm), Paragraph('ORDERED ITEM', styles['SectionCustom'])]
item = Table([
    [Paragraph('<b>Style</b>', styles['SmallMuted']), Paragraph('<b>Item code</b>', styles['SmallMuted']), Paragraph('<b>Unit price</b>', styles['SmallMuted'])],
    [Paragraph('Bench Men\'s Round Neck T-Shirt', styles['BodyCustom']), Paragraph('BUC0173', styles['BodyCustom']), Paragraph('PHP 50.00', styles['BodyCustom'])],
], colWidths=[doc.width*.58, doc.width*.19, doc.width*.23])
item.setStyle(TableStyle([
    ('BACKGROUND',(0,0),(-1,0),light), ('BOX',(0,0),(-1,-1),.6,line), ('INNERGRID',(0,0),(-1,-1),.4,line),
    ('VALIGN',(0,0),(-1,-1),'MIDDLE'), ('LEFTPADDING',(0,0),(-1,-1),8), ('RIGHTPADDING',(0,0),(-1,-1),8),
    ('TOPPADDING',(0,0),(-1,-1),7), ('BOTTOMPADDING',(0,0),(-1,-1),7), ('ALIGN',(2,1),(2,1),'RIGHT'),
]))
story += [item, Spacer(1, 7*mm), Paragraph('SIZE AND COLOR BREAKDOWN', styles['SectionCustom'])]
data = [['Color', 'S', 'M', 'L', 'XL', 'Total', 'Unit Price', 'Line Total']]
color_sizes = [
    ('Black', [20,40,40,20]),
    ('White', [20,40,40,20]),
    ('Navy', [10,20,20,10]),
]
for color, sizes in color_sizes:
    qty = sum(sizes)
    data.append([color, *[str(x) for x in sizes], str(qty), 'PHP 50.00', f'PHP {qty*50:,.2f}'])
data.append(['TOTAL', '50', '100', '100', '50', '300', '', 'PHP 15,000.00'])
col_widths=[doc.width*.17, doc.width*.075, doc.width*.075, doc.width*.075, doc.width*.075, doc.width*.10, doc.width*.20, doc.width*.23]
t = Table(data, colWidths=col_widths, repeatRows=1)
t.setStyle(TableStyle([
    ('BACKGROUND',(0,0),(-1,0),navy), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
    ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),8.2),
    ('FONTNAME',(0,1),(-1,-2),'Helvetica'), ('TEXTCOLOR',(0,1),(-1,-1),ink),
    ('BACKGROUND',(0,-1),(-1,-1),light), ('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),
    ('ALIGN',(1,0),(-1,-1),'RIGHT'), ('ALIGN',(0,0),(0,-1),'LEFT'),
    ('VALIGN',(0,0),(-1,-1),'MIDDLE'), ('GRID',(0,0),(-1,-1),.45,line),
    ('LEFTPADDING',(0,0),(-1,-1),5), ('RIGHTPADDING',(0,0),(-1,-1),5),
    ('TOPPADDING',(0,0),(-1,-1),8), ('BOTTOMPADDING',(0,0),(-1,-1),8),
]))
story += [t, Spacer(1, 6*mm)]
summary = Table([
    [Paragraph('<b>Quantity ordered</b>', styles['BodyCustom']), '300 pcs', Paragraph('<b>Order total</b>', styles['BodyCustom']), Paragraph('<b>PHP 15,000.00</b>', styles['BodyCustom'])]
], colWidths=[doc.width*.25, doc.width*.20, doc.width*.25, doc.width*.30])
summary.setStyle(TableStyle([
    ('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#F6F8FA')), ('BOX',(0,0),(-1,-1),.7,line),
    ('VALIGN',(0,0),(-1,-1),'MIDDLE'), ('ALIGN',(1,0),(1,0),'RIGHT'), ('ALIGN',(3,0),(3,0),'RIGHT'),
    ('LEFTPADDING',(0,0),(-1,-1),8), ('RIGHTPADDING',(0,0),(-1,-1),8),
    ('TOPPADDING',(0,0),(-1,-1),9), ('BOTTOMPADDING',(0,0),(-1,-1),9),
]))
story += [summary, Spacer(1, 7*mm), Paragraph('<b>Notes:</b> Sample order data. Confirm garment specifications, delivery details, and quantities before production.', styles['SmallMuted']), Spacer(1, 13*mm)]

sign = Table([
    ['', ''],
    ['____________________________', '____________________________'],
    ['Authorized by', 'Supplier acknowledgment'],
], colWidths=[doc.width/2, doc.width/2])
sign.setStyle(TableStyle([
    ('ALIGN',(0,0),(-1,-1),'CENTER'), ('TEXTCOLOR',(0,2),(-1,2),muted), ('FONTSIZE',(0,2),(-1,2),8),
    ('TOPPADDING',(0,0),(-1,-1),4), ('BOTTOMPADDING',(0,0),(-1,-1),4),
]))
story.append(sign)
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(out)
