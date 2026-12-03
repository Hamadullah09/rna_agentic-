# Buildathon submission kit

Copy these into the GDG DevFest Pakistan 2026 Buildathon form. Fill in the bracketed parts.

## Project name

RNA-Agent

## One-line description

Four AI agents that research, run and verify RNA 3D structure predictions, and show you every handoff between them as it happens.

## Description (about 150 words)

Choosing a structure predictor for a new RNA (for example a regulatory element of hepatitis C, dengue or polio, all RNA viruses with a heavy burden in Pakistan) is days to weeks of manual work: literature review, template searches, alignment prep, GPU runs and careful scoring against solved structures without leaking the answer.

RNA-Agent rebuilds that workflow with a multi-agent system on LangGraph. A Coordinator plans and delegates. Literature searches PubMed. Features searches RCSB PDB for templates released before the target and seals the reference. Experiment runs every predictor. Evaluation re-scores every result itself, rejects numbers that don't hold up, and sends work back ("rerun with the MSA"). In our own benchmark data it caught a stored prediction file that does not match its recorded score.

Every agent-to-agent message streams live to the web app, so users see how the answer was reached. Answers come in English, Urdu or Roman Urdu. Gemini on Vertex AI, Cloud Run, Cloud SQL.

## Links

- GitHub: https://github.com/Hamadullah09/rna_agentic-
- Live app: https://rna-agent-565880382592.us-central1.run.app
- Demo video: [link]

## How we used the Google Cloud credits

- **Gemini on Vertex AI**: the Coordinator agent writes every final answer and follow-up from the other agents' findings, and the Literature agent condenses PubMed abstracts into per-model notes. Called with the Cloud Run service account; no API keys in the app.
- **Cloud Run**: hosts the web app, the REST API and the Server-Sent Events stream of agent messages in one container that scales to zero.
- **Cloud Build and Artifact Registry**: build the container from the GitHub source on each deploy, including compiling the US-align scoring tool.
- **Cloud SQL for PostgreSQL**: stores conversations and the complete agent message log of every run, so any past run can be reopened and replayed.
- **Secret Manager**: holds the database credentials for Cloud Run.

Screenshots to attach: billing credit applied, Cloud Run service, Vertex AI API metrics, Cloud SQL instance, Cloud Build history (see deploy/README.md).

## Demo video script (about 2.5 minutes)

1. **The problem (20 s).** "Picking an RNA structure predictor means reading papers, checking templates, running GPU models and scoring them fairly. It takes days, and mistakes slip through."
2. **Start a run (40 s).** Click *Run the agents on 9CFN*. Point at the Agent activity panel: the Coordinator sends tasks to Literature and Features in parallel. Features seals the reference structure. Literature hands its candidates to Experiment.
3. **Agents check each other (40 s).** Evaluation scores the sequence-only results, sees the best TM-score is under 0.45 and sends a feedback message (amber) asking Experiment to rerun with the MSA. Open "What was passed" on that message to show the data.
4. **Results (25 s).** The answer, the model comparison table with the 0.45 threshold, and the 3D viewer overlaying the prediction on the solved structure.
5. **The catch (25 s).** Run *Benchmark 8HZL*. Evaluation rejects the RhoFold+ result: the file is identical to the solved structure while the run reported 16 Å. "Nobody had noticed this in our own data. The agent caught it."
6. **Inclusion and close (20 s).** Ask a follow-up in Roman Urdu and show the answer in Roman Urdu. Mention Gemini on Vertex AI, Cloud Run and Cloud SQL, and that every run is saved and can be replayed.

## Talking points for live judging

- **Why agents?** The steps need different tools and must not see each other's data too early. Splitting them makes the leakage barrier (sealed reference) and the cross-checking explicit and auditable.
- **Real work:** PubMed and RCSB searches and all scoring run live. GPU predictions for the benchmark targets were produced on Kaggle and are replayed; the app says so.
- **Honest output:** none of the four predictors reaches the same-fold threshold on these template-sparse targets. That is the finding, and the app reports it instead of hiding it.
- **Next:** attach a GPU backend (Cloud Run GPUs) so new sequences get live predictions, and grow the benchmark beyond two targets.
