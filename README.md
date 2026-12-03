# RNA-Agent

**A team of AI agents that figures out which computer model best predicts the 3D shape of an RNA molecule, checks each other's work, and lets you watch every step.**

**Live app:** https://rna-agent-565880382592.us-central1.run.app

Built for the **GDG DevFest Pakistan 2026 Buildathon: Agents of Change**.

![RNA-Agent home screen: a chat on the left and the agent team on the right](docs/images/home.jpg)

---

## Contents

1. [The idea in two minutes](#the-idea-in-two-minutes) (no biology needed)
2. [What RNA-Agent does](#what-rna-agent-does)
3. [Meet the agents](#meet-the-agents)
4. [Watch one run, step by step](#watch-one-run-step-by-step)
5. [The agents catch mistakes](#the-agents-catch-mistakes)
6. [How to read the scores](#how-to-read-the-scores)
7. [Why use agents at all?](#why-use-agents-at-all)
8. [What is live and what is replayed](#what-is-live-and-what-is-replayed)
9. [Built with](#built-with)
10. [How it works inside](#how-it-works-inside)
11. [Accessibility and inclusion](#accessibility-and-inclusion)
12. [Run it yourself](#run-it-yourself)
13. [Honest limits](#honest-limits)
14. [Glossary](#glossary)

---

## The idea in two minutes

### What is RNA?

Every living cell keeps its instructions in **DNA**, like a master cookbook locked in a library. When the cell needs one recipe, it copies it onto a working card and carries the card out to the kitchen. That copy is **RNA**.

RNA is written with just four letters: **A, C, G and U**. A piece of RNA is a string of these letters, for example:

```text
GGGAAACUCCCAGGAUUCGAUCCUGGGAGUUUCCC
```

This string is called the **sequence**. Its length is counted in **nucleotides (nt)**, one per letter. The example above is 35 nt long.

### Why its shape matters

An RNA string does not stay straight. Like a strip of paper folded into origami, it **folds into a 3D shape**, and the shape decides what it does. Some folded RNAs switch genes on and off. Some help build proteins. Some are part of viruses.

Many viruses that hurt people, including **hepatitis C, dengue and polio** (all with a heavy burden in Pakistan), carry their genes as RNA. Folded parts of their RNA control how the virus copies itself, which makes those shapes targets for new medicines. To design a drug that fits a shape, you first need to know the shape.

### Why the shape is hard to get

There are two ways to learn an RNA's shape:

1. **Measure it in a lab** (X-ray crystallography or cryo-electron microscopy). This is accurate, but it takes months and a lot of money. Every solved shape goes into a public library called the **Protein Data Bank (PDB)**. It holds far fewer RNA shapes than protein shapes.
2. **Predict it on a computer.** AI models such as RhoFold+, NuFold, trRosettaRNA2 and Protenix read the letters and guess the 3D shape in minutes on a graphics card (GPU).

The catch: these predictors are good when the new RNA looks like one already solved (a **template**). They struggle when nothing similar has been solved before. Scientists call that **template-sparse**, and it is exactly the case that matters most for new discoveries.

So for a new RNA, a researcher has to answer: **which predictor should I trust, and how far?** Today that means reading papers, searching the PDB for templates, gathering related sequences, running each model on a GPU, then scoring each prediction against a solved shape, while making sure no model was secretly given the answer. It takes days to weeks, and mistakes slip through.

---

## What RNA-Agent does

You type a question in a chat, the way you would ask a colleague:

- *Run the agents on 9CFN* (a solved 59-nt RNA with no earlier template)
- *Benchmark 8HZL and verify every reported score*
- *Is this sequence template-sparse? GGGAAACUCC…* (your own RNA)
- *9CFN pe agents chalao aur result Roman Urdu mein samjhao*

A team of five AI agents then does the research workflow above in about 15–25 seconds. While they work, the right-hand panel draws **every message they send each other**, as it happens. When they finish, you get:

- a plain-language answer (in English, Urdu or Roman Urdu, matching how you asked),
- a table comparing the four predictors,
- a 3D viewer that lays each prediction over the real, lab-measured shape,
- the papers and database records the answer is based on.

![The agents at work: the Coordinator has handed tasks to Literature and Features, and Features has sealed the reference structure](docs/images/agents-working.jpg)

---

## Meet the agents

Think of a small research lab: a lead, a librarian, a lab technician, a machine operator and an independent examiner.

| Agent | Role in the lab | What it actually does | Tools it uses |
|---|---|---|---|
| **Coordinator** | Lab lead | Reads your request, plans the run, hands out tasks, and writes the final answer in your language. | Gemini on Google Cloud (Vertex AI) |
| **Literature** | Librarian | Searches PubMed, the database of medical and biology papers, for every candidate predictor, and summarises what each one needs and how well it does. | PubMed (NCBI) search, Gemini |
| **Features** | Lab technician | Studies the RNA letters. Searches the PDB for similar shapes **released before** the target, because anything newer would be cheating. Loads related sequences (the MSA). Then **locks away the answer** (the lab-measured shape) so no one can peek. | RCSB PDB search API |
| **Experiment** | Machine operator | Runs all four predictors: first with the letters only, then again with extra information if asked. | GPU predictions made earlier on Kaggle (see [what is replayed](#what-is-live-and-what-is-replayed)) |
| **Evaluation** | Independent examiner | Unlocks the answer only after every prediction is in. Lays each prediction over the real shape, recomputes every score itself, rejects results that don't add up, and **sends work back** when results are weak. | NumPy geometry, US-align |

```mermaid
flowchart TD
    You([You ask a question]) --> C[Coordinator]
    C -- task --> L[Literature]
    C -- task --> F[Features]
    L -- candidate predictors --> E[Experiment]
    F -- template status and MSA --> E
    F -. answer locked away .-> V[Evaluation]
    E -- predictions --> V
    V -- "feedback: rerun with the MSA, or result rejected" --> E
    V -- verified ranking --> C
    C --> Out([Answer, table and 3D view])
```

Literature and Features work **at the same time**. Experiment starts only when both are done. Evaluation can loop back to Experiment.

---

## Watch one run, step by step

Here is what happens when you click **Run the agents on 9CFN**. 9CFN is a 59-letter RNA whose shape was measured in 2025.

1. **Coordinator** splits the job: it asks Literature to find evidence on the predictors and Features to prepare the inputs. Both start at once.
2. **Literature** searches PubMed for RhoFold+, NuFold, trRosettaRNA2 and Protenix, finds 8 relevant papers, and passes the candidate list to Experiment.
3. **Features** searches the PDB live for similar shapes released before 9CFN. It finds none it may use, so this RNA is **template-sparse**: the hard case. It also loads 11 related sequences (the MSA). Then it sends Evaluation a message: *"Reference structure sealed. Open it only after every prediction has finished."*
4. **Experiment** runs all four predictors using the letters only.
5. **Evaluation** opens the sealed answer, lays each prediction over it and recomputes every score. The best (NuFold) reaches a TM-score of 0.39, below the 0.45 line that means "same overall shape". So it sends Experiment a **feedback** message: *"Rerun all models with the MSA."*
6. **Experiment** reruns everything with the extra sequences. **Evaluation** scores them again. The MSA helps trRosettaRNA2 (0.26 to 0.29) and Protenix (0.32 to 0.35), but not NuFold (0.39 to 0.38).
7. **Coordinator** writes the answer, shown below. In total: about 10 agent-to-agent messages in 15–25 seconds.

![The finished answer: no model reaches the same-fold threshold, NuFold scores best, and the activity panel shows every message](docs/images/answer.jpg)

Click any message in the activity panel and open **What was passed** to see the exact data one agent handed to the next.

---

## The agents catch mistakes

Ask the agents to **benchmark 8HZL** (a 99-letter RNA). For one predictor, RhoFold+, the stored prediction file turns out to be **identical to the real shape**: the error is 0.00 Å after overlaying, yet the original GPU run reported 16.13 Å.

A prediction that matches the answer perfectly while its own log reports a large error means the file was swapped or the answer leaked into it. Evaluation flags it, explains why, and **drops it from the ranking**. The problem had gone unnoticed in our own benchmark data until the Evaluation agent flagged it.

![Results table with the RhoFold+ result marked Rejected](docs/images/comparison-table.jpg)

![3D viewer overlaying a prediction (green) on the real shape (grey), next to Evaluation's feedback messages](docs/images/viewer-and-feedback.jpg)

Every other score is recomputed by Evaluation itself and checked against what the GPU run reported.

---

## How to read the scores

| Score | What it measures | How to read it |
|---|---|---|
| **TM-score** | How similar the overall fold is, from 0 to 1 | **Above 0.45** means the prediction has the same overall shape as the real one, a threshold from published RNA benchmark studies. Higher is better. |
| **RMSD** | Average distance between matching points after the best overlay, in ångströms (1 Å is one ten-billionth of a metre) | Lower is better. Large RNAs can have a high RMSD even when the fold is roughly right, which is why TM-score is the headline number. |
| **GDT-TS** and **lDDT** | Other agreement scores used in structure-prediction contests | Higher is better. |

The headline result for both test RNAs is honest and important: **none of the four predictors reaches 0.45 on these template-sparse RNAs.** The app reports that plainly instead of hiding it.

---

## Why use agents at all?

The same steps could run as one long script. Splitting them into agents gives:

- **A real leakage barrier.** Features seals the answer, and only Evaluation opens it, after all predictions exist. In one big script, nothing stops a step from reading the answer too early.
- **Independent checking.** Evaluation does not trust the numbers it receives. It recomputes them, and it can reject a result or send work back. That is how the 8HZL problem was found.
- **The right tool for each job.** Literature talks to PubMed, Features to the PDB, Evaluation to geometry code. Each agent is small and easy to test.
- **Transparency.** Because the agents talk through messages, every handoff can be shown to the user. You can see why the answer is what it is.

---

## What is live and what is replayed

Being clear about this matters, so the app says it too.

| Step | Live on every request? |
|---|---|
| PubMed literature search | Yes |
| RCSB PDB template search | Yes |
| Scoring: overlay, RMSD, GDT-TS, lDDT, US-align TM-score | Yes, Evaluation recomputes everything |
| Gemini answers and literature notes | Yes |
| Running the four predictors | **Replayed.** They need large GPUs. Their predictions for the test RNAs were made earlier on Kaggle GPUs and are loaded by the Experiment agent. The UI labels them as replayed. |

For a **new sequence** with no measured shape, accuracy cannot be scored, and the agents say so. Instead they check the template status and the literature, then give a run plan with GPU-time and memory estimates from past runs and what to expect based on the benchmark.

---

## Built with

| Part | Technology | Why |
|---|---|---|
| Agent orchestration | **LangGraph** | A graph of agents with parallel branches (Literature and Features together) and a feedback loop (Evaluation back to Experiment). |
| Language model | **Gemini 3 Flash on Vertex AI** (`google-genai` SDK) | Writes answers and literature notes. It runs under Cloud Run's service account, so the app holds no API keys. Other Gemini models are tried in order if one is unavailable. |
| Backend | **FastAPI**, Uvicorn | REST API, plus a **Server-Sent Events** stream that pushes each agent message to the browser the moment it is sent. |
| Science data | **PubMed E-utilities**, **RCSB PDB Search API** | Live literature and template search. |
| Structure scoring | **NumPy** (Kabsch superposition, RMSD, GDT-TS, lDDT), sequence alignment, **US-align** (TM-score, compiled from source in the container) | Evaluation's independent re-scoring. |
| Predictors | **RhoFold+**, **NuFold**, **trRosettaRNA2**, **Protenix** | Four current RNA 3D predictors, run on Kaggle GPUs. |
| Database | **SQLAlchemy** on **PostgreSQL 16** (Cloud SQL); SQLite when run locally | Every conversation and the full agent message log of every run, so any past run can be reopened and replayed. |
| Frontend | Plain **HTML, CSS and JavaScript**, with no framework and no build step | A hand-drawn SVG agent graph with moving message packets, a canvas 3D viewer, and a small safe Markdown renderer. |
| Hosting | **Docker**, **Cloud Run**, **Cloud Build**, **Artifact Registry**, **Secret Manager** | One container serves the web app, the API and the event stream, and scales to zero when idle. |

### Google Cloud services

| Service | Used for |
|---|---|
| Vertex AI (Gemini) | Coordinator answers and Literature summaries |
| Cloud Run | Hosting the app |
| Cloud Build and Artifact Registry | Building the container from source on every deploy |
| Cloud SQL for PostgreSQL | Conversations and agent message logs |
| Secret Manager | Database credentials |

---

## How it works inside

```mermaid
sequenceDiagram
    participant B as Browser
    participant API as FastAPI (/api/chat)
    participant G as LangGraph pipeline
    participant Bus as Agent message bus
    participant DB as PostgreSQL

    B->>API: your message
    API->>G: start the run
    G->>Bus: each agent posts status, tool calls and messages
    Bus-->>B: streamed live (Server-Sent Events)
    G->>API: final answer and results
    API->>DB: save the conversation and every agent message
    API-->>B: answer, table, 3D structures
```

- **Routing.** A message that contains an RNA sequence, or asks to run a target, starts the full pipeline. A question about an earlier run is answered from that run's facts. A general question goes to the question-answering agents.
- **Message protocol.** Agents exchange four kinds of message: `task` (do this), `handoff` (here is my output), `result` (final findings) and `feedback` (rerun or rejected). The UI colours them differently.
- **Verification rules.** A recomputed RMSD must match the reported one within 0.15 Å. A prediction closer than 0.5 Å to the real shape is rejected as suspicious. If the best sequence-only TM-score is below 0.45 and an MSA exists, Evaluation asks for a rerun with it.
- **Replay.** Saved runs keep their full message log, so any past conversation can be reopened and its agent activity replayed step by step.

---

## Accessibility and inclusion

- **Answers in your language.** Ask in English, Urdu script or Roman Urdu, and the Coordinator replies the same way, keeping scientific names and numbers exact.
- **Plain words first.** Results lead with a one-line conclusion, then the details. Scores come with a short explanation under the table.
- **Motion you control.** Respects the system "reduce motion" setting. Skip and Replay buttons control the animation, and "Show every step" adds the low-level tool calls only if you want them.
- **Light and dark themes** that follow your device, and a layout that works on phones.

---

## Run it yourself

### Use the live app

Open https://rna-agent-565880382592.us-central1.run.app and click one of the example prompts. No sign-up is needed.

### Run locally

Requires Python 3.11 or newer.

```bash
git clone https://github.com/Hamadullah09/rna_agentic-.git rna-agent
cd rna-agent
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # add GEMINI_API_KEY for written answers
uvicorn app.api:app --port 8000
```

Open http://127.0.0.1:8000. Without a Gemini key the agents still run end to end, and the Coordinator writes a structured summary instead of a free-text answer.

### Deploy to Google Cloud Run

```bash
PROJECT_ID=your-project-id bash deploy/cloudrun.sh
```

The script turns on the needed Google Cloud APIs, creates a small PostgreSQL database, stores its password in Secret Manager, builds the container with Cloud Build and deploys it. See [deploy/README.md](deploy/README.md).

### Project layout

```text
web/                 the web app (HTML, CSS, JavaScript), served by FastAPI
app/web_api.py       chat streaming (Server-Sent Events), conversations, 3D structures
graph/pipeline.py    the multi-agent LangGraph pipeline
graph/events.py      the agent message bus streamed to the browser
graph/workflow.py    question answering through the same agents
agents/              literature, PDB/template, feature, experiment and evaluation agents; Gemini client
evaluation/          superposition, metrics, US-align TM-score, benchmark data access
database/            database models (SQLite locally, PostgreSQL on Cloud SQL)
deploy/              Cloud Run deployment script and guide
data/cache/          the two test RNAs, their real shapes and the stored predictions
ui/streamlit_app.py  the original research workspace (benchmark management, Kaggle jobs)
```

The original research system that produced the benchmark (template-search gates, Kaggle GPU job runners and its REST API: `/chat`, `/pdb/search`, `/experiments`, `/evaluations`, `/benchmarks/...`) is still included and documented in [docs/architecture.md](docs/architecture.md) and [docs/api.md](docs/api.md). Interactive API docs: `/docs`.

### Tests

```bash
pytest -q
```

The tests use stand-ins and never call Gemini, PubMed, RCSB or Kaggle. They check, among other things, that Literature and Features both finish before Experiment starts, that Evaluation asks for the MSA rerun on 9CFN, and that it rejects the bad 8HZL file. On Windows, three older tests that need Linux-only tools are expected to fail; they pass in the Linux container.

---

## Honest limits

- The benchmark has **two** template-sparse RNAs with measured shapes. Treat the model rankings as indicative, not final.
- The four predictors are **replayed** from earlier GPU runs, not run live. Attaching a GPU backend (for example Cloud Run GPUs) is the next step.
- The answers are grounded in what the agents found, but check important results before relying on them.

---

## Glossary

| Term | Meaning |
|---|---|
| **RNA** | A molecule that carries a copy of genetic instructions, written in the letters A, C, G and U. Many RNAs fold into 3D shapes that do jobs in the cell. |
| **Nucleotide (nt)** | One letter of an RNA sequence. A 59-nt RNA has 59 letters. |
| **Sequence** | The string of letters that makes up an RNA. |
| **3D structure** | The folded shape of the molecule in space. |
| **PDB** | The Protein Data Bank, the public library of lab-measured 3D shapes of proteins and RNA. |
| **Template** | An already solved shape similar to your RNA, which predictors can copy from. |
| **Template-sparse** | No useful template exists, so predictors must work from scratch: the hard case. |
| **MSA** (multiple sequence alignment) | Related RNA sequences from other organisms, lined up letter by letter. Patterns in them hint at which parts pair up, so they can help predictors. |
| **Predictor** | An AI model that guesses the 3D shape from the letters. |
| **Benchmark** | A fair test where predictions are compared with known answers. |
| **Leakage** | When a model, or a step, sees the answer before it should, which makes the results look better than they are. |
| **TM-score** | Overall shape similarity from 0 to 1. Above 0.45 means the same fold. |
| **RMSD** | Average distance between matching points after overlaying two shapes, in ångströms. Lower is better. |
| **Agent** | An AI program with one job, its own tools, and the ability to send messages to other agents. |
