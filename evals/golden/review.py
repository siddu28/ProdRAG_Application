"""Make a filterable, offline review copy. Does not change the dataset."""
from collections import Counter
from datetime import datetime
import json
from textwrap import wrap

from build import HERE, ROOT, read_corpus, build, digest
from tokenizers import Tokenizer
import xlsxwriter


def export():
    build(check=True)
    docs, texts, chunks = read_corpus()
    samples = json.loads((HERE / "golden_dataset.json").read_bytes())["rag_samples"]
    tokfile = ROOT / "storage/models/bge/tokenizer.json"
    assert digest(tokfile.read_bytes()) == json.loads((HERE/"manifest.json").read_bytes())["tokenizer_sha256"]
    tok = Tokenizer.from_file(str(tokfile))
    tok.no_truncation()
    tok.no_padding()
    book = xlsxwriter.Workbook(HERE / "review.xlsx", {"strings_to_urls":False, "strings_to_formulas":False})
    book.set_properties({"title":"Enterprise RAG | Evidence review", "created":datetime(2026,12,27)})
    heading = book.add_format(dict(bold=True,font_color="#FFFFFF",bg_color="#12354C",font_size=15,valign="vcenter",indent=1))
    note = book.add_format(dict(font_color="#1D4855",bg_color="#DCF1EA",valign="vcenter",indent=1,text_wrap=True))
    header = book.add_format(dict(bold=True,font_color="white",bg_color="#146B69",valign="vcenter",indent=1))
    fills = [book.add_format(dict(text_wrap=True,valign="vcenter",bg_color=color,font_color="#17344A",indent=1,font_size=10))
             for color in ["#FFFFFF","#EFF5F9","#FFF1D6"]]

    def sheet(name, title, caption, headers, widths, rows, frozen):
        ws = book.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(85)
        ws.set_tab_color("#13776E" if name!="Test" else "#C97727")
        ws.merge_range(0,0,0,len(headers)-1,title,heading)
        ws.merge_range(1,0,1,len(headers)-1,caption,note)
        ws.set_row(0,36)
        ws.set_row(1,32)
        ws.set_row(2,27)
        ws.write_row(2,0,headers,header)
        ws.freeze_panes(3,frozen)
        for col,width in enumerate(widths):
            ws.set_column(col,col,width)
        for i,row in enumerate(rows,3):
            lines = max(sum(max(1,len(wrap(line,max(5,int(width*.88)-3)))) for line in str(v).split("\n"))
                        for v,width in zip(row,widths))
            ws.set_row(i,min(400,max(32,lines*15+10)))
            ws.write_row(i,0,row,fills[2 if "unanswerable" in row else i%2])
        ws.autofilter(2,0,len(rows)+2,len(headers)-1)
        ws.set_landscape()
        ws.fit_to_pages(1,0)
        ws.repeat_rows(0,2)

    audit = []
    for name,doc in docs.items():
        counts = Counter(s["split"] for s in samples if s["domain"]==name)
        sizes = [len(tok.encode(texts[name][a:b]).ids) for a,b in chunks[name]]
        unit = "slide" if name=="architecture" else "page"
        audit.append([name,doc["path"].split("/")[-1],len(doc["units"]) or "—",doc["tokens"],len(sizes),
                      sum(n>512 for n in sizes),max(sizes),counts["development"],counts["test"],
                      ", ".join(str(u[unit]) for u in doc["units"] if not u["chars"]) or "—"])
    sheet("Corpus","01   /   Corpus audit     •     11 sources     /     100 questions",
          "All files are valid sources. Chunk counts use 1,000 characters with 120 overlap. Sizes include BGE special tokens. Dev includes the pilot.",
          ["Source","File","Pages or slides","Tokens","Chunks","Over 512","Max size","Dev","Test","Empty units"],
          [26,54,18,14,12,14,15,10,10,17],audit,1)
    for split in ["development","test"]:
        part = [s for s in samples if s["split"]==split]
        rows, evidence = [], []
        for s in part:
            sid = "Q%03d" % s["id"]
            rows.append([sid,s["domain"],s["question"],s["reference"],s["category"],s["difficulty"],
                         "Yes" if s["pilot"] else "—",len(s["evidence"])])
            for e,txt in zip(s["evidence"],s["relevant_contexts"]):
                loc = " / ".join(k+" "+", ".join(map(str,e[k])) for k in ("page","slide") if k in e)
                evidence.append([sid,e["document"],loc or "—","–".join(map(str,e["lines"])),e["start"],e["end"],txt])
        name = "Development" if split=="development" else "Test"
        sheet(name, name+"     /     "+str(len(rows))+" questions",
              "Amber rows test abstention. Match the question ID to the evidence sheet. "+
              ("Filter Pilot to Yes for the first 20 questions." if split=="development" else "Reserve these cases for final evaluation."),
              ["ID","Source","Question","Reference answer","Category","Difficulty","Pilot","Spans"],
              [11,26,54,63,22,15,12,12],rows,2)
        sheet(name+" evidence",name+"     /     "+str(len(evidence))+" source passages",
              "The exact source text retains extraction artifacts. Lines, PDF pages and slides start at 1. Character offsets start at 0 and exclude the end.",
              ["ID","Source","Location","Lines","Start","End","Evidence"],[11,26,20,16,12,12,103],evidence,2)
    book.close()


if __name__ == "__main__":
    export()
