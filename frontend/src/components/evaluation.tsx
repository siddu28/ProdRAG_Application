"use client";
import {useState} from "react";
import {ArrowDownToLine,BookOpen,ChartNoAxesColumn,ChevronDown,SlidersHorizontal} from "lucide-react";
import snapshot from "@/lib/evaluation.json";
import {Button} from "./ui/button";
import "./evaluation.css";

type Study=keyof typeof snapshot.studies|"Retrieval settings";
type Row={label:string;[key:string]:string|number};
const {meta,studies}=snapshot;
const sections:Record<string,Study[]>={
 "Hybrid search":["Hybrid"],"Chunk experiments":["Chunk size","Overlap","Fine overlap","Boundary probes","Pilot","Baseline","Retrieval settings"],
 "RAGAS":["Validation","Finalists","Judge sample"],"Latency & tokens":["Speed"]
};
const notes:Record<Study,[string,string,string,string]>={
 Hybrid:["Hybrid retrieval","27 answerable · 30 test questions","Native RRF combines dense and BM25 rankings. Both hybrid methods found relevant evidence for every answerable question. RRF alone ranked the first relevant result higher on average.","hybrid/results/final/summary.json"],
 Baseline:["02 · Original retrieval","18 answerable · 20 pilot questions","Compare the original vector order with reranked results at the same K. Larger K can improve recall while lowering precision.","baseline/results/metrics.csv"],
 Pilot:["03 · Chunk sizes","18 answerable · 20 pilot questions","The pilot tested four token limits against the original splitter. At K = 5, 256/32 recovered the most relevant chunks.","chunking/results/comparison.csv"],
 "Chunk size":["04 · Development set","63 answerable · 70 development questions","The pilot and 50 additional questions narrowed the field. 448/56 covered more evidence, 256/32 balanced coverage and cost, and 128/16 used fewer tokens.","development/results/comparison.csv"],
 Overlap:["05 · Overlap sweep","63 answerable · 70 development questions","448/0 led coverage at K = 5. More overlap sometimes spent retrieval slots on repeated text. The targets are upper bounds, so actual overlap varies.","overlap/results/comparison.csv"],
 "Retrieval settings":["06 · Retrieval settings","63 answerable · 70 development questions","Explore 384 saved combinations. Depth is the candidate pool, K is the final passage limit and the budget caps the packed context. Timings come from the original runs.","retrieval/results/comparison.csv"],
 "Fine overlap":["06.1 · Small overlaps","63 answerable · 70 development questions","448/16 reached complete evidence on 60 of 63 questions. Its mean coverage advantage over 448/0 was only 0.07 percentage points. Both advanced to further review.","fine_overlap/results/comparison.csv"],
 "Boundary probes":["06.1 · Boundary checks","12 diagnostic questions","These probes target evidence split across chunk boundaries. 448/16 retained all required evidence on 12 of 12, compared with 10 of 12 at zero overlap.","fine_overlap/results/comparison.csv"],
 Finalists:["07 · Answer comparison","18 judged · 20 development questions per setting","256/32 scored higher on faithfulness, correctness and relevancy. Context recall tied. Both settings abstained on two unsupported questions. The small sample leaves uncertainty about the size of the advantage.","answers/results/reduced/metrics.csv"],
 Validation:["08 · Held-out validation","27 judged · 30 test questions","The selected 256/32 splitter used FlashRank on 30 candidates, K = 10 and a 2,400-token budget. All 108 core judge scores were recorded. The model abstained on all three unsupported cases.","heldout/results/metrics.csv"],
 "Judge sample":["Hybrid answer comparison","6 matched judge questions · 3 separate controls","All methods used the same six answerable questions. Dense and RRF declined all three unsupported requests. Selective MiniLM declined two. This is a smaller sample than Phase 8.","hybrid/results/final/summary.json"],
 Speed:["Retrieval and generation cost","30 retrieval timings · 9 answers per method","Hybrid RRF had the fastest median retrieval. Dense had a lower p95 and faster mean retrieval plus generation on the answer sample. Times exclude the UI, routing, memory, guardrails and rate-limit waits.","hybrid/results/final/summary.json"]
};
const metrics:Record<string,[string,string,string?]>={
 recall:["Recall","Share of all labeled relevant chunks found in the top K. Finding two of three gives 66.67%."],
 recall5:["Recall@5","Share of relevant chunks among the gold set recovered within the first five results."],
 precision:["Precision","Relevant results divided by K. One relevant chunk in ten gives 10%, even if it fully answers the question."],
 hit:["Hit rate","Fraction of questions with at least one relevant result in the top K."],
 mrr:["MRR","Mean reciprocal rank of the first relevant result. Rank two scores 0.5. A miss scores zero.","score"],
 ndcg:["nDCG","Discounted gain rewards relevant results near the top, normalized against an ideal ranking.","score"],
 evidence_coverage:["Evidence coverage","Average fraction of annotated evidence characters found in the top K, counting repeated spans once."],
 coverage:["Packed coverage","Average fraction of annotated evidence kept after applying the context budget."],
 complete:["Complete evidence","Fraction of questions where the context retains all annotated evidence."],
 id_precision:["ID precision","Relevant passage IDs divided by actual packed passages, accounting for clipped passages."],
 id_recall:["ID recall","Fraction of gold passage IDs retained in packed context. The visible chunk must cover at least 20% of an annotated span."],
 faithfulness:["Faithfulness","How much of the answer is supported by the retrieved context. Unsupported additions lower the score.","score"],
 correctness:["Answer correctness","Compares factual claims and semantic similarity with the reference answer.","score"],
 context_recall:["Context recall","Share of reference claims the judge can attribute to the retrieved context.","score"],
 relevancy:["Answer relevancy","Measures how closely a question generated from the answer matches the original question using BGE embeddings.","score"],
 abstained:["Abstention","Share of the three unsupported questions where the model declined to invent an answer."],
 actual_overlap:["Mean overlap","Average number of tokens shared by adjacent chunks after respecting text boundaries.","tokens"],
 chunks:["Index chunks","Total chunks stored for this evaluation configuration.","count"],
 tokens:["Mean context","Average BGE tokens in the retrieved context. Model input includes additional prompt text.","tokens"],
 mean:["Mean retrieval","Average retrieval time across all 30 questions.","ms"],
 p50:["Median retrieval","Half of the measured retrieval times are at or below this value.","ms"],
 p95:["P95 retrieval","The 95th percentile shows the slower end of the retrieval timings.","ms"],
 retrieval_ms:["Mean retrieval","Mean retrieval time across the 30 validation questions.","ms"],
 generation_ms:["Mean generation","Average time spent generating each answer.","ms"],
 total_ms:["Combined time","Mean of retrieval plus generation for the same nine questions per method.","ms"],
 input_tokens:["Input tokens","Mean prompt tokens sent to the answer model.","tokens"],
 output_tokens:["Output tokens","Mean response tokens reported by the answer model.","tokens"]
};
const judge=["faithfulness","correctness","context_recall","relevancy"];
const speed=["mean","p50","p95","generation_ms","total_ms","input_tokens","output_tokens"];
const ranked=["recall","precision","hit","mrr","ndcg","evidence_coverage","coverage","complete","tokens","actual_overlap","chunks","p50","p95"];
function format(key:string,value:number){
 const unit=metrics[key][2];
 if(!unit)return (value*100).toFixed(2)+"%";
 if(unit==="score")return value.toFixed(4);
 return value.toLocaleString("en-US",{maximumFractionDigits:2})+(unit==="count"?"":" "+unit)
}
function title(key:string,study:Study){
 const suffix=["Hybrid","Fine overlap","Boundary probes"].includes(study)?"@10":["Chunk size","Overlap","Pilot"].includes(study)?"@5":"";
 if(study==="Validation"&&["precision","recall"].includes(key))return "ID "+key;
 return metrics[key][0]+(["recall","precision","hit","mrr","ndcg","evidence_coverage"].includes(key)?suffix:"")
}
function download(rows:Row[],keys:string[],study:Study,settings:string){
 const csv=[["Study","Configuration","Sample","Retrieval settings",...keys.map(k=>title(k,study))],...rows.map(r=>[study,r.label,notes[study][1],settings,...keys.map(k=>r[k])])].map(row=>row.join(",")).join("\r\n");
 const url=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));
 const link=document.createElement("a");link.href=url;link.download="synaptra-"+study.replaceAll(" ","-")+".csv";link.click();URL.revokeObjectURL(url)
}
function Comparison({study}:{study:Study}){
 const [depth,setDepth]=useState("30"),[stage,setStage]=useState("reranked"),[k,setK]=useState("10"),[budget,setBudget]=useState("2400");
 const rows:Row[]=study==="Retrieval settings"?snapshot.tuning.filter(r=>r[1]===stage&&r[2]===+depth&&r[3]===+k&&r[4]===+budget)
 .map(([label,,,,,coverage,complete,tokens,p50,p95])=>({label:String(label),coverage,complete,tokens,p50,p95})):studies[study];
 const keys=(study==="Hybrid"?["recall","recall5","precision","hit","mrr","ndcg","coverage","complete","id_precision","id_recall"]:
 study==="Speed"?speed:study==="Validation"?[...judge,"precision","recall","coverage","complete","abstained","input_tokens","output_tokens","retrieval_ms","generation_ms"]:
 study==="Finalists"?[...judge,"id_precision","id_recall","coverage","input_tokens","output_tokens"]:study==="Judge sample"?judge:ranked).filter(key=>key in rows[0]);
 const [metric,setMetric]=useState(study==="Boundary probes"?"complete":["Overlap","Chunk size"].includes(study)?"evidence_coverage":study==="Fine overlap"?"coverage":study==="Speed"?"p50":keys[0]);
 const [heading,sample,note,path]=notes[study];
 const max=Math.max(1,...rows.map(r=>+r[metric]));
 const low=["ms","tokens"].includes(metrics[metric][2]||"");
 const best=(low?Math.min:Math.max)(...rows.map(r=>+r[metric]));
 const controls:[string,string,(s:string)=>void,string[]][]=[
  ["Ranking",stage,setStage,["vector","reranked"]],["Candidates",depth,setDepth,["10","15","20","30"]],
  ["Final K",k,setK,["3","5","7","10"]],["Token cap",budget,setBudget,["0","1200","1800","2400"]]
 ];
 return <>
  <section className="box benchmark">
   <div className="eval-heading"><div><h2>{heading}</h2><p>{sample}</p></div>
    <Button variant="outline" onClick={()=>download(rows,keys,study,study==="Retrieval settings"?stage+" / depth "+depth+" / K "+k+" / budget "+budget:"")}><ArrowDownToLine size={16}/>CSV</Button>
   </div>
   {study==="Retrieval settings"&&<div className="tuning">{controls.map(([label,value,change,choices])=><label key={label}>{label}<select value={value} onChange={e=>change(e.target.value)}>{choices.map(c=><option key={c} value={c}>{c==="0"?"No cap":c}</option>)}</select></label>)}</div>}
   {study==="Validation"?<div className="judge-grid">{judge.map(key=><div key={key}><span>{title(key,study)}</span><strong>{format(key,+rows[0][key])}</strong><div className="rail"><div style={{width:(+rows[0][key]*100)+"%"}}/></div></div>)}</div>:<>
    <div className="eval-metric"><label><SlidersHorizontal size={16}/>Metric<select aria-label="Metric" value={metric} onChange={e=>setMetric(e.target.value)}>{keys.map(key=><option key={key} value={key}>{title(key,study)}</option>)}</select></label>
    <span>{metric==="chunks"||metric==="actual_overlap"?"Measured values":low?"Lower uses less":"Higher is better"}</span></div>
    <div className="bars" aria-live="polite">{rows.map(r=><div className="measure-row" key={r.label} data-best={+r[metric]===best}>
     <span>{r.label}</span><div className="rail"><div style={{width:(100*+r[metric]/max)+"%"}}/></div><strong>{format(metric,+r[metric])}</strong>
    </div>)}</div>
    <p className="metric-tip">{metrics[metric][1]}</p>
   </>}
   <div className="finding"><ChartNoAxesColumn size={19}/>{note}</div>
   <div className="evaluation-grid"><table>
    <thead><tr><th>Metric</th>{rows.map(r=><th key={r.label}>{r.label}</th>)}</tr></thead>
    <tbody>{keys.map(key=><tr key={key} data-selected={study!=="Validation"&&metric===key}>
     <th>{study==="Validation"?title(key,study):<button onClick={()=>setMetric(key)}>{title(key,study)}</button>}</th>
     {rows.map(r=><td key={r.label}>{format(key,+r[key])}</td>)}
    </tr>)}</tbody>
   </table></div>
   <p className="run-source">Source · evals/{path}</p>
  </section>
  {study==="Hybrid"&&<details className="box eval-more"><summary>Which questions explain the recall gain?<ChevronDown size={18}/></summary>
   {snapshot.changes.map(([id,dense,hybrid])=><div key={id}><strong>Q{id.toString().padStart(3,"0")} · {id===9?"Log forwarding on every matching node":"Waiting five minutes for a named Job"}</strong><p>Recall@10 · Dense {format("recall",dense)} → Hybrid {format("recall",hybrid)}</p></div>)}
   <p>These two questions account for the full recall difference. The other 25 tied. The test split had already been used for chunking validation.</p></details>}
  <details className="box eval-more"><summary><BookOpen size={18}/>Metric definitions<ChevronDown size={18}/></summary>
   {keys.map(key=><div key={key}><strong>{title(key,study)}</strong><p>{metrics[key][1]}</p></div>)}
  </details>
 </>
}
export default function Evaluation(){
 const [section,setSection]=useState("Hybrid search");
 const [study,setStudy]=useState<Study>("Hybrid");
 return <div className="evaluation">
  <div className="sectiontitle"><div><h1>Evaluation</h1><p>Offline benchmarks · Frozen corpus · {meta.documents} documents</p></div>
   <details className="eval-about"><summary>Study design <ChevronDown size={15}/></summary><p>Phase 1 combined all six primary files and five additional PDFs. Of 100 golden questions, 70 were used for development and 30 for testing. The 20-question pilot is part of development. Retrieval scores exclude unsupported questions. The answer model was Groq GPT-OSS 20B, with GPT-OSS 120B judging and local BGE embeddings. These results exclude live chat routing, memory, caching and guardrails.</p></details>
  </div>
  <section className="eval-hero"><div><div className="eyebrow"><span/>Selected configuration</div><h2>Hybrid search <em>· RRF</em></h2><p>BGE + BM25 · 30 candidates per branch · No reranking</p></div>
   <div className="config-values">{[["Size / overlap",meta.selected],["Final K","10"],["Token budget",meta.budget.toLocaleString("en-US")]].map(([label,value])=><div key={label}><strong>{value}</strong><span>{label}</span></div>)}</div>
  </section>
  <div className="study-nav">{Object.keys(sections).map(name=><button key={name} aria-pressed={name===section} onClick={()=>{setSection(name);setStudy(sections[name][0])}}>{name}</button>)}</div>
  {sections[section].length>1&&<div className="study-pills">{sections[section].map(name=><button key={name} aria-pressed={name===study} onClick={()=>setStudy(name)}>{name}</button>)}</div>}
  <Comparison key={study} study={study}/>
 </div>
}
