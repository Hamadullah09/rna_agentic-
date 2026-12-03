# Deploying RNA-Agent on Google Cloud

## 1. Deploy (about 15 minutes, most of it waiting)

1. Open [Cloud Shell](https://shell.cloud.google.com) with the project that has the event credit selected.
2. Run:

   ```bash
   git clone https://github.com/Hamadullah09/rna_agentic-.git rna-agent && cd rna-agent
   PROJECT_ID=gdp-event-jvjld4 bash deploy/cloudrun.sh
   ```

3. When it prints `Deployed: https://rna-agent-….run.app`, open the link and click **Run the agents on 9CFN**.
   The sidebar should show a Gemini model with "Vertex AI", and "PostgreSQL".

If Cloud SQL creation fails or takes too long, deploy without it (conversations then reset when the container restarts):

```bash
USE_CLOUD_SQL=0 PROJECT_ID=gdp-event-jvjld4 bash deploy/cloudrun.sh
```

To redeploy after a code change, run the same command again. It reuses the database and secret.

## 2. Proof of credit use (for the submission form)

Take these screenshots in the Cloud Console while the credit is active:

1. **Billing → Overview** showing the event credit / promotional credit applied to the project.
2. **Cloud Run → rna-agent** service page with the URL.
3. **Vertex AI → Dashboard** or **APIs & Services → Vertex AI API → Metrics**, showing Gemini requests.
4. **Cloud SQL → rna-agent-db** instance overview.
5. **Cloud Build → History** showing the successful build.

Suggested text for "how the credits were used" is in [SUBMISSION.md](../SUBMISSION.md).

## 3. Keep the app online after the event credit ends

The event credit's temporary billing account closes when the credit ends. Cloud Run, Cloud SQL and Vertex AI stop when a project has no billing, so the link would go dark before judging. Before the credit ends, do one of these:

- **Link the project to another billing account** (Billing → Account management → Change billing). A new Google Cloud account's free trial credit works. Cloud Run's free tier covers demo traffic; Cloud SQL `db-f1-micro` costs about USD 0.25 a day.
- **Claim the next day's event credit** from the Discord link, then link this same project to the new billing account, or deploy to the new project with the same command.

On judging day, keep one instance warm so the first request is instant:

```bash
MIN_INSTANCES=1 PROJECT_ID=gdp-event-jvjld4 bash deploy/cloudrun.sh
```

## Troubleshooting

| What you see | Fix |
|---|---|
| The link shows **403 Forbidden** | An organization policy blocked public access. Run `gcloud run services update rna-agent --region us-central1 --no-invoker-iam-check` |
| "Cloud SQL is not ready yet" | The database is still being created. Rerun the same command in a few minutes |
| The build fails | `gcloud builds list --limit 3` then `gcloud builds log <BUILD_ID>`; send the last 30 lines |
| The app opens but answers are "Offline summaries" | Vertex AI is not reachable. Use the Gemini API key fallback below |
| Anything else | `gcloud run services logs read rna-agent --region us-central1 --limit 50` |

## Fallback: Gemini API key instead of Vertex AI

If Vertex AI is not available in the project, create a key at https://aistudio.google.com/apikey and run:

```bash
gcloud run services update rna-agent --region us-central1 \
  --update-env-vars GOOGLE_GENAI_USE_VERTEXAI=false,GEMINI_API_KEY=YOUR_KEY
```
