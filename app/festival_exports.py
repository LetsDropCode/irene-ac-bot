"""Fresh private roster exports, in memory only."""
from io import BytesIO
from html import escape
from textwrap import wrap
from app.flows.festival_plan import display

TITLES={"register":"Volunteer register","allocation":"Duty allocations","roster":"Shift roster",
        "vacancies":"Open positions","waiting":"Unassigned volunteers","attendance":"Race-day attendance",
        "history":"Registration and assignment history"}


def history_detail(event):
    d=event["detail"]
    def duties(key):
        return ", ".join(f"{slot}: {role}" for slot,role in (d.get(key) or {}).items()) or "None"
    if event["kind"]=="Attendance":
        return f"{d['name']} ({d['slot']}): {d['previous']} to {d['attendance']}"
    parts=[]
    if d.get("before") or d.get("after"):
        parts.append(duties("before")+" to "+duties("after"))
    if event["kind"]!="Assignment":
        parts.append(", ".join(d.get("roles") or d.get("previousRoles") or []))
    return " / ".join(parts) or "No duties"


def rows(d,kind,shift):
    shifts={s["id"]:s for s in d["shifts"]}
    people=d["people"]
    if kind=="roster" and shift not in shifts:
        raise ValueError("Select an enabled shift.")
    if kind=="history":
        return ["SAST","Event","Volunteer","Channel","Details"],[
            [e["occurred"][:19].replace("T"," "),e["kind"],str(e["volunteer"] or ""),e["channel"],history_detail(e)]
            for e in d["events"] if e["kind"] in {"Opening balance","Registration","Assignment","Preferences","Withdrawal","Attendance"}]
    if kind=="vacancies":
        return ["Shift","Report","Meeting point","Coordinator","Required","Filled","Open"],[
            [s["name"],s["report"],s["point"],s["lead"],s["needed"],s["filled"],s["vacant"]]
            for s in shifts.values() if s["vacant"]]
    if kind in ("register","waiting"):
        return ["ID","Volunteer","Phone","Availability","Preferences","Duties"],[
            [p["id"],p["name"],p["phone"],", ".join(p["preferences"]["slots"]),", ".join(p["preferences"]["roles"]),
             ", ".join(display(p["duties"],shifts).values()) or "Unassigned"] for p in people if kind=="register" or not p["duties"]]
    attendance=kind=="attendance"
    headers=["Volunteer","Phone","Period","Duty","Report","Meeting point"]+(["Attendance","Time SAST","Signature"] if attendance else ["Coordinator","Hours","Response"])
    responses={(o["volunteer"],o["slot"]):o["status"] for o in d.get("offers",[]) if o["status"] in ("Accepted","Pending")}
    marks={(o["volunteer"],o["slot"]):[o.get("attendance","Expected"),(o.get("recorded") or "")[11:19],""]
           for o in d.get("offers",[]) if o["status"] in ("Accepted","Pending")}
    result=[]
    for p in people:
        for slot,r in (p["duties"] or ({"":"Unassigned"} if attendance else {})).items():
            if kind=="roster" and r!=shift:
                continue
            s=shifts.get(r,{})
            result.append([p["name"],p["phone"],slot,s.get("name",r),s.get("report",""),s.get("point","")]+
                          (marks.get((p["id"],slot),["","",""]) if attendance else [s.get("lead",""),s.get("start","")+" - "+s.get("end",""),responses.get((p["id"],slot),"")]))
    if attendance:
        for o in d.get("offers",[]):
            if o["status"] not in ("Accepted","Pending") and o.get("recorded"):
                result.append([f"#{o['volunteer']}", "", o["slot"], o["label"], "", "",
                               o["attendance"]+" (archived)", o["recorded"][11:19], ""])
    return headers,sorted(result,key=lambda r:(r[3],r[0]))


def build(d,kind,shift,fmt):
    if kind not in TITLES or fmt not in ("pdf","xlsx"):
        raise ValueError("Invalid report.")
    headers,records=rows(d,kind,shift)
    title=("PRACTICE ONLY" if d["practice"] else "OFFICIAL")+"  |  Irene Festival Run 2027  |  "+TITLES[kind]
    if kind=="roster":
        s=next(s for s in d["shifts"] if s["id"]==shift)
        title+="  |  "+s["name"]+" "+s["start"]
    stamp=d["time"][:19].replace("T"," ")+" SAST  •  Committee use only"
    out=BytesIO()
    if fmt=="xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        book=Workbook()
        sheet=book.active
        sheet.title="Practice" if d["practice"] else "Official"
        sheet.sheet_view.showGridLines=False
        for i,v in enumerate([title,stamp],1):
            sheet.merge_cells(start_row=i,end_row=i,start_column=1,end_column=len(headers))
            sheet.cell(i,1,v)
        for r,values in enumerate([headers]+records,3):
            lines=1
            for j,v in enumerate(values,1):
                width=14 if headers[j-1] in ("ID","Report","Filled","Open","Required") else 27
                sheet.column_dimensions[get_column_letter(j)].width=width
                cell=sheet.cell(r,j,v)
                if isinstance(v,str):
                    cell.data_type="s"
                cell.alignment=Alignment(wrap_text=True,vertical="center")
                lines=max(lines,len(wrap(str(v),width-4)))
                if r%2==0:
                    cell.fill=PatternFill("solid",fgColor="EAF7F6")
            sheet.row_dimensions[r].height=max(32,lines*16+6)
        for i,color in enumerate(["984300" if d["practice"] else "342B82","344355","086960"],1):
            sheet.row_dimensions[i].height=32
            for cell in sheet[i]:
                cell.fill=PatternFill("solid",fgColor=color)
                cell.font=Font(bold=True,color="FFFFFF",size=13 if i==1 else 11)
        sheet.freeze_panes="B4"
        sheet.auto_filter.ref=f"A3:{get_column_letter(len(headers))}{len(records)+3}"
        sheet.print_title_rows="1:3"
        sheet.sheet_properties.pageSetUpPr.fitToPage=True
        sheet.page_setup.orientation="landscape"
        sheet.page_setup.fitToHeight=0
        sheet.oddHeader.center.text=title
        book.save(out)
    else:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, LongTable, TableStyle, Paragraph
        doc=SimpleDocTemplate(out,pagesize=landscape(A4),leftMargin=26,rightMargin=26,topMargin=58,bottomMargin=42)
        def page(canvas,doc):
            canvas.setFillColor(colors.HexColor("#984300" if d["practice"] else "#342B82"))
            canvas.setFont("Helvetica-Bold",13)
            canvas.drawString(32,558,title)
            canvas.setFont("Helvetica",9)
            canvas.drawString(32,24,stamp)
            canvas.drawRightString(810,24,str(doc.page))
        style=ParagraphStyle("body",fontSize=9,leading=12)
        weights=[.52 if h in ("ID","Report","Filled","Open","Required") else 2 if h=="Details" else 1 for h in headers]
        table=LongTable([headers]+[[Paragraph(escape(str(v)),style) for v in row] for row in records],
                        colWidths=[775*w/sum(weights) for w in weights],repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#086960")),
            ("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTSIZE",(0,0),(-1,0),9),
            ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.HexColor("#EAF7F6"),colors.white]),
            ("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]))
        doc.build([table],onFirstPage=page,onLaterPages=page)
    return out.getvalue()
