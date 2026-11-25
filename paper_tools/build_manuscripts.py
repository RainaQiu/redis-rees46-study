from pathlib import Path
from copy import deepcopy
import csv, hashlib, json, math, re, zipfile
from decimal import Decimal, ROUND_HALF_UP
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION_START
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor, black
import pypdfium2 as pdfium

WORK=Path(__file__).resolve().parent
PROJECT=WORK.parent
STUDY=PROJECT/'rees46-redis-study'
SOURCE=PROJECT/'papers/archive/Redis_Cache_Aside_Cosmetics_First_Draft_IEEE.docx'
FIG=PROJECT/'papers/figures';FIG.mkdir(exist_ok=True)

def load_csv(name):
    with (STUDY/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

main=load_csv('results/analysis/main_p95_table.csv')
windows=load_csv('results/analysis/c4_window_table.csv')
M={(r['scale'],r['query_type'],r['query_path']):r for r in main}
W={(int(r['window_days']),r['query_path']):r for r in windows}

colors={'raw':HexColor('#0072B2'),'preagg':HexColor('#D55E00'),'cache':HexColor('#009E73')}
paths=['raw','preagg','cache'];labels={'raw':'Raw','preagg':'Preagg','cache':'Cache'}

def f3(value):
    # Suppress binary representation residue at a decimal half-way boundary.
    return str(Decimal(f'{float(value):.12g}').quantize(Decimal('.001'),rounding=ROUND_HALF_UP))

def marker(c,x,y,path):
    c.setFillColor(colors[path]);c.setStrokeColor(colors[path])
    if path=='raw':c.circle(x,y,2.2,fill=1,stroke=0)
    elif path=='preagg':c.rect(x-2.1,y-2.1,4.2,4.2,fill=1,stroke=0)
    else:
        p=c.beginPath();p.moveTo(x,y+2.7);p.lineTo(x-2.5,y-2);p.lineTo(x+2.5,y-2);p.close();c.drawPath(p,fill=1,stroke=0)

def legend(c,y):
    for i,path in enumerate(paths):
        x=57+64*i;marker(c,x,y,path);c.setFillColor(black);c.setFont('Helvetica',8);c.drawString(x+6,y-2.4,labels[path])

def panel(c,bottom,height,records,categories,title,lo,hi):
    left,right=38,239;top=bottom+height
    c.setFont('Helvetica-Bold',8.5);c.setFillColor(black);c.drawString(left,top+8,title)
    def yy(v):return bottom+(math.log10(v)-math.log10(lo))/(math.log10(hi)-math.log10(lo))*height
    c.setLineWidth(.35)
    for exp in range(int(math.log10(lo)),int(math.log10(hi))+1):
        v=10**exp;y=yy(v);c.setStrokeColor(HexColor('#D9D9D9'));c.line(left,y,right,y);c.setFillColor(black);c.setFont('Helvetica',7);c.drawRightString(left-5,y-2.4,f'{v:g}')
    xx=[left+24+i*(right-left-48)/(len(categories)-1) for i in range(len(categories))]
    for x,label in zip(xx,categories):c.setFont('Helvetica',8);c.drawCentredString(x,bottom-12,label)
    for pi,path in enumerate(paths):
        pts=[]
        for x,group in zip(xx,records):
            r=group[path];xp=x+(pi-1)*5;ym=yy(float(r['p95_median_ms']));ymin=yy(float(r['p95_min_ms']));ymax=yy(float(r['p95_max_ms']))
            c.setStrokeColor(colors[path]);c.setLineWidth(.7);c.line(xp,ymin,xp,ymax);c.line(xp-2,ymin,xp+2,ymin);c.line(xp-2,ymax,xp+2,ymax);pts.append((xp,ym))
        c.setLineWidth(.85)
        for p,q in zip(pts,pts[1:]):c.line(*p,*q)
        for x,y in pts:marker(c,x,y,path)

def scientific_figures():
    c=canvas.Canvas(str(FIG/'p95_main.pdf'),pagesize=(248,258));legend(c,247)
    panel(c,150,70,[{p:M[(s,'q1',p)] for p in paths} for s in ['S','M','L']],['S','M','L'],'Q1  Brand summary',.01,100)
    panel(c,36,70,[{p:M[(s,'q2',p)] for p in paths} for s in ['S','M','L']],['S','M','L'],'Q2  Product ranking',.1,100)
    c.saveState();c.translate(9,136);c.rotate(90);c.setFillColor(black);c.setFont('Helvetica',8);c.drawCentredString(0,0,'P95 latency (ms, log scale)');c.restoreState();c.save()
    c=canvas.Canvas(str(FIG/'p95_windows.pdf'),pagesize=(248,165));legend(c,153)
    panel(c,30,94,[{p:W[(days,p)] for p in paths} for days in [7,90]],['7 days','90 days'],'L / Q2',.1,100)
    c.saveState();c.translate(9,78);c.rotate(90);c.setFillColor(black);c.setFont('Helvetica',8);c.drawCentredString(0,0,'P95 latency (ms, log scale)');c.restoreState();c.save()
    c=canvas.Canvas(str(FIG/'freshness.pdf'),pagesize=(248,155));left,bottom,right,top=39,34,240,135
    for pct in [0,50,100]:
        y=bottom+(top-bottom)*pct/100;c.setStrokeColor(HexColor('#D9D9D9'));c.setLineWidth(.35);c.line(left,y,right,y);c.setFillColor(black);c.setFont('Helvetica',7);c.drawRightString(left-6,y-2,str(pct))
    for x,pct,label,color,count in [(89,0,'TTL-only','#D55E00','0 / 20'),(189,100,'Invalidation','#009E73','20 / 20')]:
        c.setFillColor(HexColor(color));c.rect(x-22,bottom,44,max(1,(top-bottom)*pct/100),stroke=0,fill=1);c.setFillColor(black);c.setFont('Helvetica',8);c.drawCentredString(x,bottom-14,label);c.drawCentredString(x,bottom+(top-bottom)*pct/100+7,count)
    c.saveState();c.translate(10,86);c.rotate(90);c.setFont('Helvetica',8);c.drawCentredString(0,0,'Correct responses (%)');c.restoreState();c.save()
    for f in FIG.glob('*.pdf'):
        pdf=pdfium.PdfDocument(f);pdf[0].render(scale=4.1667).to_pil().save(f.with_suffix('.png'))

def references():
    d=Document(SOURCE)
    refs={int(re.match(r'\[(\d+)\]',p.text).group(1)):p.text.split('] ',1)[1] for p in d.paragraphs if p.style.name=='IEEE Reference'}
    refs[1]='T. Schmidt, A. Kipf, D. Horn, G. Saxena, and T. Kraska, “Predicate caching: Query-driven secondary indexing for cloud data warehouses,” in Companion of the 2024 International Conference on Management of Data (SIGMOD-Companion ’24), 2024, pp. 347–359, doi: 10.1145/3626246.3653395.'
    refs[2]='B. Atikoglu, Y. Xu, E. Frachtenberg, S. Jiang, and M. Paleczny, “Workload analysis of a large-scale key-value store,” in Proc. ACM SIGMETRICS/PERFORMANCE Joint Int. Conf. Measurement and Modeling of Computer Systems, 2012, pp. 53–64, doi: 10.1145/2254756.2254766.'
    refs[4]=refs[4].replace('The CacheLib Caching Engine: Design and Experiences at Scale','The CacheLib caching engine: Design and experiences at scale')
    refs[5]=refs[5].replace('Implementing Data Cubes Efficiently','Implementing data cubes efficiently')
    refs[6]='B. Gurumurthy, V. R. Bidarkar, D. Broneske, T. Pionteck, and G. Saake, “Exploiting shared sub-expression and materialized view reuse for multi-query optimization,” Information Systems Frontiers, vol. 28, no. 3, pp. 941–956, 2026, doi: 10.1007/s10796-024-10506-w.'
    refs[7]='J. Yang, Y. Zhang, Z. Qiu, Y. Yue, and K. V. Rashmi, “FIFO queues are all you need for cache eviction,” in Proc. 29th ACM Symp. Operating Systems Principles (SOSP ’23), 2023, pp. 130–149, doi: 10.1145/3600006.3613147.'
    refs[8]=refs[8].replace('Optimizing Cache Management for Large In-Memory Key-Value Systems','Optimizing cache management for large in-memory key-value systems')
    refs[9]=refs[9].replace('Visualization-Aware Time Series Min-Max Caching with Error Bound Guarantees','Visualization-aware time series min-max caching with error bound guarantees')
    for row in json.loads((WORK/'refs_b.json').read_text(encoding='utf-8'))['references']:refs[row['original_id']]=row['ieee']
    refs[10]='Redis, “Redis cache-aside,” Redis Documentation. Accessed: Nov. 25, 2026. [Online]. Available: https://redis.io/docs/latest/develop/use-cases/cache-aside/.'
    refs[20]='REES46, “Free datasets with eCommerce behavior data,” Cosmetics, Oct. 2019–Feb. 2020. Accessed: Nov. 25, 2026. [Online]. Available: https://rees46.com/en/datasets.'
    refs[21]='SQLite, “EXPLAIN QUERY PLAN,” SQLite Documentation. Accessed: Nov. 25, 2026. [Online]. Available: https://www.sqlite.org/eqp.html.'
    return {k:v.replace('\xa0',' ') for k,v in refs.items()}

REFS=references()
en=(WORK/'paper_en.md').read_text(encoding='utf-8')
order=list(dict.fromkeys(int(x) for x in re.findall(r'\[(\d+)\]',en)))
assert set(order)==set(range(1,22)),order
REFMAP={old:new for new,old in enumerate(order,1)}

def clean(text):
    text=re.sub(r'\[(\d+)\]',lambda m:f'[{REFMAP[int(m.group(1))]}]',text)
    return text.replace('**','').replace('`','')

def table_content(kind,lang):
    cn=lang=='cn'
    if kind=='DATASET':
        header=['规模' if cn else 'Scale','事件数' if cn else 'Events','购买事件' if cn else 'Purchases','品牌日表' if cn else 'Brand\ndaily','商品日表' if cn else 'Product\ndaily']
        rows=[['S','499,293','30,978','6,257','29,856'],['M','4,998,564','310,975','15,346','247,625'],['L','20,692,840','1,287,007','21,863','737,673']]
        return 'I',('数据规模及日级表行数' if cn else 'DATASET SIZES AND DAILY SUMMARY ROW COUNTS'),header,rows,[.4,.85,.73,.72,.72]
    if kind=='PATHS':
        return 'II',('三条读取路径' if cn else 'THREE READ PATHS'),(['路径','访问数据','比较目的'] if cn else ['Path','Data access','Purpose']),([
            ['B0','原始事件','未预计算的成本'],['B1','日级汇总','预聚合效果'],['B2','Redis；未命中读 B1','缓存增量效果']] if cn else [['B0','Raw events','No precomputation'],['B1','Daily summaries','Pre-aggregation'],['B2','Redis; B1 on a miss','Incremental caching']]),[.4,1.55,1.47]
    if kind=='MAIN':
        rows=[]
        for q in ['q1','q2']:
            for s in ['S','M','L']:
                rows.append([f'{s}/{q.upper()}']+[' / '.join(f'{float(M[(s,q,p)][col]):.3f}' for col in ['p50_median_ms','p95_median_ms']) for p in paths])
        return 'III',('P50 / P95 五轮中位数（ms）' if cn else 'FIVE-ROUND P50 / P95 MEDIANS (ms)'),['Scale/Q','Raw','Preagg','Cache'],rows,[.55,.96,.96,.95]
    if kind=='PAIRED':
        rows=[]
        for q in ['q1','q2']:
            for s in ['S','M','L']:
                r=M[(s,q,'cache')];rows.append([f'{s}/{q.upper()}']+[f"{float(r[f'p95_paired_change_{stat}_pct']):+.2f}".replace('-','−') for stat in ['median','min','max']])
        return 'IV',('Cache 相对 Preagg 的配对 P95 变化（%）' if cn else 'PAIRED P95 CHANGE RELATIVE TO PREAGG (%)'),(['Scale/Q','中位数','最小值','最大值'] if cn else ['Scale/Q','Median','Minimum','Maximum']),rows,[.6,.94,.94,.94]
    if kind=='WINDOW':
        rows=[]
        for days in [7,90]:rows.append([str(days)]+[f3(W[(days,p)]['p95_median_ms']) for p in paths]+[f'{float(W[(days,"cache")]["p95_paired_change_median_pct"]):+.2f}'.replace('-','−')])
        return 'V',('L/Q2 窗口 P95（ms）与配对变化（%）' if cn else 'L/Q2 WINDOW P95 (ms) AND PAIRED CHANGE (%)'),(['天数','Raw','Preagg','Cache','变化%'] if cn else ['Days','Raw','Preagg','Cache','Change %']),rows,[.4,.7,.7,.7,.92]
    if kind=='FRESHNESS':
        names=['T0 首次读取','T0 再次读取','T1 后 TTL-only','失效后首次读取','回填后再次读取'] if cn else ['T0 first read','T0 repeat','After T1: TTL-only','After invalidation','After refill: repeat']
        return 'VI',('20 个受影响键的刷新响应' if cn else 'REFRESH RESPONSES FOR 20 AFFECTED KEYS'),(['阶段','命中','SQL调用','正确'] if cn else ['Phase','Hits','SQL calls','Correct']),[[n]+list(map(str,v)) for n,v in zip(names,[(0,20,20),(20,0,20),(20,0,0),(0,20,20),(20,0,20)])],[1.72,.5,.7,.5]
    raise KeyError(kind)

def rf(run,lang,size=None):
    run.font.name='Times New Roman';run.font.color.rgb=RGBColor(0,0,0)
    if size:run.font.size=Pt(size)
    fonts=run._element.get_or_add_rPr().get_or_add_rFonts()
    for key in ['ascii','hAnsi','cs']:fonts.set(qn('w:'+key),'Times New Roman')
    fonts.set(qn('w:eastAsia'),'SimSun' if lang=='cn' else 'Times New Roman')

def add_text(doc,text,style='Normal',lang='en'):
    p=doc.add_paragraph(style=style);p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY if style in ['Normal','IEEE Abstract'] else None
    # Keep the original source's emphasis only for RQ/abstract labels.
    chunks=re.split(r'(\*\*.*?\*\*)',text)
    for chunk in chunks:
        r=p.add_run(clean(chunk));rf(r,lang)
        if chunk.startswith('**'):r.bold=True
    return p

def add_table(doc,kind,lang):
    number,title,headers,rows,widths=table_content(kind,lang)
    cap=doc.add_paragraph();cap.alignment=WD_ALIGN_PARAGRAPH.CENTER;cap.paragraph_format.first_line_indent=Pt(0);cap.paragraph_format.space_before=Pt(5);cap.paragraph_format.space_after=Pt(2);cap.paragraph_format.keep_with_next=True
    r=cap.add_run(('表 ' if lang=='cn' else 'TABLE ')+number+'\n'+title);rf(r,lang,8);r.bold=False
    t=doc.add_table(rows=1,cols=len(headers));t.autofit=False
    for col,w in zip(t.columns,widths):col.width=Inches(w)
    tPr=t._tbl.tblPr
    borders=OxmlElement('w:tblBorders')
    for name in ['top','bottom']:
        e=OxmlElement('w:'+name);e.set(qn('w:val'),'single');e.set(qn('w:sz'),'5');e.set(qn('w:color'),'000000');borders.append(e)
    for name in ['left','right','insideH','insideV']:
        e=OxmlElement('w:'+name);e.set(qn('w:val'),'nil');borders.append(e)
    old=tPr.find(qn('w:tblBorders'))
    if old is not None:tPr.remove(old)
    tPr.append(borders)
    margins=OxmlElement('w:tblCellMar')
    for name in ['top','bottom','left','right']:
        e=OxmlElement('w:'+name);e.set(qn('w:w'),'35');e.set(qn('w:type'),'dxa');margins.append(e)
    tPr.append(margins)
    all_rows=[headers]+rows
    for row_i,values in enumerate(all_rows):
        row=t.rows[0] if row_i==0 else t.add_row()
        trPr=row._tr.get_or_add_trPr();no=OxmlElement('w:cantSplit');trPr.append(no)
        if row_i==0:trPr.append(OxmlElement('w:tblHeader'))
        for cell,text,width in zip(row.cells,values,widths):
            cell.width=Inches(width);p=cell.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.CENTER if kind!='PATHS' else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_after=Pt(1);p.paragraph_format.space_before=Pt(1);p.paragraph_format.line_spacing=1
            r=p.add_run(str(text));rf(r,lang,8 if lang=='en' else 8.5);r.bold=row_i==0
            p.paragraph_format.keep_with_next=row_i<len(all_rows)-1
            if row_i==0:
                b=OxmlElement('w:tcBorders');line=OxmlElement('w:bottom');line.set(qn('w:val'),'single');line.set(qn('w:sz'),'4');b.append(line);cell._tc.get_or_add_tcPr().append(b)
    doc.add_paragraph().paragraph_format.space_after=Pt(0)

def add_figure(doc,kind,lang):
    config={
      'MAIN':('p95_main',1,'P95 across scales and queries. Points show medians of round P95 values; whiskers span the minimum and maximum.','不同规模与查询的 P95。点为各轮 P95 的中位数，线段为最小至最大值。'),
      'WINDOW':('p95_windows',2,'P95 for L/Q2 with seven- and 90-day windows using the same brands.','相同品牌下 L/Q2 的 7 天与 90 天窗口 P95。'),
      'FRESHNESS':('freshness',3,'Agreement with updated SQL truth among 20 affected keys after refresh.','刷新后 20 个受影响键与最新 SQL 真值的一致率。')}
    name,num,en,cn=config[kind]
    p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.keep_with_next=True;p.paragraph_format.space_before=Pt(4);p.paragraph_format.space_after=Pt(2)
    p.add_run().add_picture(str(FIG/(name+'.png')),width=Inches(3.4))
    cap=doc.add_paragraph();cap.paragraph_format.first_line_indent=Pt(0);cap.paragraph_format.space_after=Pt(5);r=cap.add_run((f'图 {num}　'+cn) if lang=='cn' else f'Fig. {num}. '+en);rf(r,lang,8)

def patch_preserve(source,temp,dest):
    editable={'word/document.xml','word/_rels/document.xml.rels','word/styles.xml','word/settings.xml','[Content_Types].xml','docProps/core.xml','docProps/app.xml'}
    with zipfile.ZipFile(source) as orig,zipfile.ZipFile(temp) as new,zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as out:
        for name in orig.namelist():out.writestr(name,new.read(name) if name in editable else orig.read(name))
        for name in new.namelist():
            if name not in orig.namelist():out.writestr(name,new.read(name))
    with zipfile.ZipFile(source) as orig,zipfile.ZipFile(dest) as final:
        assert all(orig.read(n)==final.read(n) for n in orig.namelist() if n not in editable)

def build(lang):
    doc=Document(SOURCE);first_section=deepcopy(doc.sections[0]._sectPr)
    for child in list(doc._element.body):
        if child.tag!=qn('w:sectPr'):doc._element.body.remove(child)
    for s in doc.styles:
        if s.type==1:
            s.font.color.rgb=RGBColor(0,0,0)
    normal=doc.styles['Normal'];normal.font.name='Times New Roman';normal.font.size=Pt(10 if lang=='en' else 10.5)
    normal.paragraph_format.space_after=Pt(3);normal.paragraph_format.line_spacing=1
    for name in ['Normal','IEEE Abstract','IEEE Section','IEEE Subsection','IEEE Reference','IEEE Index']:
        st=doc.styles[name];fonts=st.element.get_or_add_rPr().get_or_add_rFonts();fonts.set(qn('w:eastAsia'),'SimSun' if lang=='cn' else 'Times New Roman')
    title_style=doc.styles['Title'];title_style.font.name='Times New Roman';title_style.font.size=Pt(24 if lang=='en' else 22);title_style.font.color.rgb=RGBColor(0,0,0)
    title_style.paragraph_format.space_after=Pt(12);title_style.paragraph_format.first_line_indent=Pt(0)
    for b in title_style.element.xpath('.//w:pBdr'):b.getparent().remove(b)
    for c in title_style.element.xpath('.//w:color'):
        for k in list(c.attrib):
            if k!=qn('w:val'):del c.attrib[k]
        c.set(qn('w:val'),'000000')
    text=(WORK/f'paper_{lang}.md').read_text(encoding='utf-8');lines=text.splitlines()
    p=doc.add_paragraph(style='Title');p.alignment=WD_ALIGN_PARAGRAPH.CENTER;r=p.add_run(lines[0][2:]);rf(r,lang,24 if lang=='en' else 22)
    for author,size in [('Raina Qiu',11),('Carnegie Mellon University  •  yuluq@andrew.cmu.edu',9)]:
        p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_after=Pt(3);rf(p.add_run(author),lang,size)
    br=doc.add_paragraph();br.paragraph_format.space_after=Pt(0);br.paragraph_format.line_spacing=1;br.paragraph_format.first_line_indent=Pt(0);br._p.get_or_add_pPr().append(first_section)
    abstract=False
    for line in lines[1:]:
        line=line.strip()
        if not line:continue
        if line in ['## Abstract','## 摘要']:abstract=True;continue
        if line.startswith('## '):
            abstract=False;p=add_text(doc,line[3:].upper() if lang=='en' else line[3:],'IEEE Section',lang);p.paragraph_format.keep_with_next=True;p.paragraph_format.first_line_indent=Pt(0);continue
        if line.startswith('### '):
            p=add_text(doc,line[4:],'IEEE Subsection',lang);p.paragraph_format.keep_with_next=True;p.paragraph_format.first_line_indent=Pt(0);continue
        if line.startswith('@@TABLE_'):add_table(doc,line[len('@@TABLE_'):-2],lang);continue
        if line.startswith('@@FIG_'):add_figure(doc,line[len('@@FIG_'):-2],lang);continue
        if line.startswith('**Index Terms') or line.startswith('**关键词'):
            p=add_text(doc,line,'IEEE Index',lang);p.paragraph_format.first_line_indent=Pt(0);continue
        if abstract:
            p=add_text(doc,('**Abstract—** ' if lang=='en' else '**摘要—** ')+line,'IEEE Abstract',lang);p.paragraph_format.first_line_indent=Pt(0);continue
        add_text(doc,line,'Normal',lang)
    p=add_text(doc,'REFERENCES' if lang=='en' else '参考文献','IEEE Section',lang);p.paragraph_format.keep_with_next=True;p.paragraph_format.first_line_indent=Pt(0)
    for old in order:
        p=add_text(doc,f'[{REFMAP[old]}] '+REFS[old],'IEEE Reference',lang)
        # References already carry final numbers: prevent remapping their leading label twice.
        p.clear();r=p.add_run(f'[{REFMAP[old]}] '+REFS[old]);rf(r,lang,8)
        p.paragraph_format.keep_with_next=False
        p.paragraph_format.keep_together=True
    # A terminal continuous section balances the final IEEE reference columns.
    doc.add_section(WD_SECTION_START.CONTINUOUS)
    doc.core_properties.title=lines[0][2:];doc.core_properties.subject='Redis Cache-Aside evaluation on REES46';doc.core_properties.author='Raina Qiu'
    temp=WORK/f'built_{lang}.docx';doc.save(temp)
    final=PROJECT/'papers'/f'Redis_Cache_Aside_Cosmetics_Final_IEEE_{lang.upper()}.docx'
    patch_preserve(SOURCE,temp,final)
    # Save readable final-language sources for archival, outside the main output folder.
    md=clean(text)
    for match in list(re.finditer(r'@@TABLE_(\w+)@@',md))[::-1]:
        n,title,headers,rows,_=table_content(match.group(1),lang)
        block=f'**Table {n}. {title}**\n\n'+'| '+' | '.join(x.replace('\n',' ') for x in headers)+' |\n| '+' | '.join('---' for _ in headers)+' |\n'+'\n'.join('| '+' | '.join(row)+' |' for row in rows)
        md=md[:match.start()]+block+md[match.end():]
    for key,name in [('MAIN','p95_main'),('WINDOW','p95_windows'),('FRESHNESS','freshness')]:md=md.replace(f'@@FIG_{key}@@',f'![{name}](figures/{name}.png)')
    md+='\n\n## References\n\n'+'\n\n'.join(f'[{REFMAP[old]}] '+REFS[old] for old in order)+'\n'
    (PROJECT/'papers'/f'manuscript_{lang}.md').write_text(md,encoding='utf-8')
    return final

scientific_figures()
outputs=[build(lang) for lang in ['cn','en']]
with zipfile.ZipFile(SOURCE) as z:
    inventory={n:{'bytes':len(z.read(n)),'sha256':hashlib.sha256(z.read(n)).hexdigest()} for n in z.namelist()}
(WORK/'template_inventory.json').write_text(json.dumps(inventory,indent=2),encoding='utf-8')
(WORK/'reference_number_map.json').write_text(json.dumps(REFMAP,indent=2),encoding='utf-8')
print('\n'.join(map(str,outputs)))
