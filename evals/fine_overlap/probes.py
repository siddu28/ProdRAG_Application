"""Two-part questions anchored to actual breaks. These diagnostics are separate from the golden set."""
CASES = [
    ("architecture",6148,"How do namespaces and labels differ when scoping a cluster and grouping objects?",
     ("Namespace -","scoping access."),("Label -","objects.")),
    ("parallel_work_queue",3790,"In the parallel work queue Job manifest, what registry placeholder should I change, and what parallelism is set?",
     ("Note: Replace","registry path."),("name: job-wq-2","parallelism: 2")),
    ("cronjobs",2019,"What CPU and memory requests and limits does the PowerShell data processing Job specify?",
     ("requests:","cpu: 500m"),("memory: 200Mi","memory: 300Mi")),
    ("numa",6376,"Where is local memory relative to the CPU in NUMA, and how is memory on a different node accessed?",
     ("Local memory is located","same node as"),("the CPU and provides","through the interconnect.")),
    ("monitor_job",5830,"For the long-running Job used to observe the Active state, which API version and container image does its YAML use?",
     ("nano long-job.yaml","kind: Job"),("name: long-job","image: busybox:1.28")),
    ("job_management",1954,"Which three actions are listed for the Databricks jobs command group, and which REST endpoint does the get example map to?",
     ("command group enables","and\nget"),("databricks jobs get","GET/api/2.2/jobs/get")),
    ("cronjobs",1233,"What distinguishes Job workloads from Deployment workloads, and why is Always prohibited for their Pod restart policy?",
     ("Unlike Pods created","exit successfully."),("Always: Not allowed","completing).")),
    ("database",5672,"What does a query return compared with data mining, and why can the resulting models be more useful than raw data?",
     ("In contrast to a query","data in question."),("viewed as high level","than the raw data")),
    ("pods_autoscale",4738,"In the HPA example, what Service name and port are used, and what are the autoscaler's API version and resource name?",
     ("name: nginx-svc","port: 80"),("apiVersion: autoscaling/v2","name: nginx-hpa")),
    ("job_management",4271,"Which Databricks CLI trigger requires a pre-existing job, and what remains visible in the UI after a submit run?",
     ("databricks jobs run-now","already created."),("the job is not saved","as a job.")),
    ("monitor_job",4870,"How do I get detailed information on hello-job, and which fields in the output show completion requirements and events?",
     ("To get more detailed","kubectl describe job hello-job"),("Parallelism and completion","Events related to the job")),
    ("latex",1056,"What two ways of presenting mathematical expressions does the guide describe, and which delimiters are used inline?",
     ("There are two ways","inline or as an equation."),("between dollar signs","($).")),
]


def probes(texts):
    rows = []
    for i,(doc,point,question,left,right) in enumerate(CASES,1):
        text = texts[doc]
        evidence,quotes = [],[]
        for (start,end),a,b in ((left,point-500,point),(right,point,point+500)):
            x = text.index(start,a,b)
            y = text.index(end,x,b)+len(end)
            evidence.append(dict(document=doc,start=x,end=y))
            quotes.append(text[x:y])
        rows.append(dict(id=f"B{i:02}",domain=doc,question=question,evidence=evidence,
                         relevant_contexts=quotes,answerable=True,cut=point,
                         anchor="448/0" if i<=6 else "256/32"))
    return rows
