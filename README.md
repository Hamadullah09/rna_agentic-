# RNA-Agent

**Four AI agents that research, run and verify RNA 3D structure predictions, and show you how they work it out.**

RNA molecules fold into 3D shapes that decide what they do. Viruses that matter in Pakistan, such as hepatitis C, dengue and polio, are RNA viruses, and their folded RNA elements are drug and vaccine targets. Deep-learning predictors can now guess these shapes, but picking the right one for a new RNA is slow, manual work: read the papers, check whether a similar structure already exists, prepare alignments, run several models on a GPU, then score each one against a solved structure without leaking the answer. It takes a researcher days to weeks and is easy to get wrong.

RNA-Agent turns that into a conversation. Paste a sequence or name a target, and a team of agents does the work while you watch them hand it to each other.

> Built for the **GDG DevFest Pakistan 2026 Buildathon: Agents of Change**.

## The agents

```text
                 ┌──────────────┐
                 │ Coordinator  │  plans, delegates, writes the answer (Gemini)
                 └──────┬───────┘
            task ┌──────┴───────┐ task
                 ▼              ▼
          ┌────────────┐  ┌────────────┐
          │ Literature │  │  Features  │  run in parallel
          └─────┬──────┘  └──┬──────┬──┘
     candidates │   inputs   │      │ reference sealed
                ▼            ▼      ▼
             ┌──────────────┐   ┌────────────┐
             │  Experiment  │──▶│ Evaluation │──▶ Coordinator
             └──────────────┘◀──└────────────┘
                     "rerun with the MSA" / "result rejected"
```

| Agent | What it does | Tools |
|---|---|---|
| **Coordinator** | Reads the request, plans the run, delegates, writes the final answer in the user's language (English, Urdu or Roman Urdu) | Gemini |
| **Literature** | Searches PubMed for every candidate predictor and condenses what each needs as input and how it performs | PubMed E-utilities, Gemini |
| **Features** | Profiles the sequence, searches RCSB PDB for templates released **before** the target (a fair, leakage-aware benchmark), loads the alignment (MSA), seals the reference structure | RCSB PDB search API |
| **Experiment** | Runs every predictor, sequence-only first; reruns on request | GPU run cache (Kaggle), local runner |
| **Evaluation** | Opens the reference only after all predictions finish, re-scores every structure itself (superposition, RMSD, GDT-TS, lDDT, US-align TM-score), rejects results whose numbers don't hold up, and sends work back | NumPy metrics, US-align |

The agents check each other's work. Two things that happen on real data in the demo:

- **Evaluation asks for a rerun.** On 9CFN, the best sequence-only TM-score is about 0.39, below the 0.45 same-fold threshold. Features reported an MSA, so Evaluation sends a feedback message back to Experiment: rerun every model with it. Then it compares the two conditions.
- **Evaluation rejects a bad result.** On 8HZL, the RhoFold+ structure file is identical to the solved structure (RMSD 0.00 Å after superposition), while the GPU run reported 16.13 Å. Evaluation flags it as possible leakage or a corrupted artifact and drops it from the ranking. Every other score is re-computed and matches what the GPU run reported.

Every message between agents is streamed to the browser and drawn live in the **Agent activity** panel, including the data that was passed.

## What's real and what's replayed

- PubMed and RCSB PDB searches run live on every request.
- Scoring runs live: the Evaluation agent superposes each predicted structure on the solved one and recomputes the metrics.
- The four predictors (RhoFold+, NuFold, trRosettaRNA2, Protenix) need GPUs. Their predictions for the benchmark targets were produced earlier on Kaggle GPUs and are **replayed** by the Experiment agent. The UI says so.
- For a new sequence with no solved structure, accuracy can't be measured. The agents say so, then give a run plan with GPU-time and memory estimates and benchmark-based expectations.

## Google Cloud

| Service | Used for |
|---|---|
| **Gemini on Vertex AI** | Coordinator answers, literature summaries (model chosen by `GEMINI_MODEL`, with fallbacks) |
| **Cloud Run** | Hosts the app: web UI, API and the agent event stream in one container |
| **Cloud Build + Artifact Registry** | Builds the container from source on every deploy |
| **Cloud SQL for PostgreSQL** | Conversations and the full agent message log of every run |
| **Secret Manager** | Database credentials |

## Run locally

Requires Python 3.11+.

```bash
git clone https://github.com/Hamadullah09/rna_agentic-.git rna-agent
cd rna-agent
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # add GEMINI_API_KEY for written answers
uvicorn app.api:app --port 8000
```

Open http://127.0.0.1:8000. Without a Gemini key the agents still run end to end, and the Coordinator writes a structured summary instead.

Try:

```text
Run the agents on 9CFN
Benchmark 8HZL and verify every reported score
Is this sequence template-sparse? GGGAAACUCCCAGGAUUCGAUCCUGGGAGUUUCCC
9CFN pe agents chalao aur result Roman Urdu mein samjhao
```

## Deploy to Cloud Run

In Cloud Shell:

```bash
git clone https://github.com/Hamadullah09/rna_agentic-.git rna-agent && cd rna-agent
bash deploy/cloudrun.sh
```

The script enables the APIs, grants the Cloud Run service account access to Vertex AI, Cloud SQL and Secret Manager, creates a small PostgreSQL instance, builds the container with Cloud Build and deploys it. See [deploy/README.md](deploy/README.md).

## Project layout

```text
web/                 the web app (plain HTML/CSS/JS, served by FastAPI)
app/web_api.py       streaming chat (Server-Sent Events), conversations, structures
graph/pipeline.py    the four-agent LangGraph pipeline
graph/events.py      the agent message bus streamed to the UI
graph/workflow.py    question answering through the same agents
agents/              literature, PDB/template, feature, experiment, evaluation agents; Gemini client
evaluation/          superposition, metrics, US-align TM-score, benchmark cache
database/            SQLAlchemy models (SQLite locally, PostgreSQL on Cloud SQL)
deploy/              Cloud Run deployment
ui/streamlit_app.py  the original research workspace (benchmark management, Kaggle jobs)
```

The original FastAPI research endpoints (`/chat`, `/pdb/search`, `/experiments`, `/evaluations`, `/benchmarks/...`) are unchanged. Interactive API docs: `/docs`.

## Tests

```bash
pytest -q
```

The suite uses fakes and does not call Gemini, PubMed, RCSB or Kaggle. On Windows, three tests that need the Linux US-align binary or POSIX process groups are expected to fail; they pass in the Linux container.

## Limits

- The benchmark has two template-sparse targets with references. Treat model rankings as indicative.
- None of the four predictors reaches the 0.45 same-fold TM-score on these targets, which is itself the finding: template-sparse RNA remains hard.
- Answers are grounded in the agents' findings, but check important results before relying on them.
