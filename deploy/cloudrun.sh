#!/usr/bin/env bash
# Deploy RNA-Agent to Google Cloud Run, with Gemini on Vertex AI and Cloud SQL (PostgreSQL).
#
# Run in Cloud Shell from the repository root:
#   bash deploy/cloudrun.sh
#
# Optional overrides: PROJECT_ID, REGION, SERVICE, USE_CLOUD_SQL=0 (ephemeral SQLite instead),
# MIN_INSTANCES=1 (no cold starts, e.g. on judging day), GEMINI_MODEL (comma-separated fallbacks).
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-rna-agent}"
DB_INSTANCE="${DB_INSTANCE:-rna-agent-db}"
DB_NAME="${DB_NAME:-rna_agent}"
DB_USER="${DB_USER:-rna_agent}"
DB_SECRET="${DB_SECRET:-rna-agent-database-url}"
USE_CLOUD_SQL="${USE_CLOUD_SQL:-1}"
MIN_INSTANCES="${MIN_INSTANCES:-0}"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-3-flash-preview,gemini-flash-latest,gemini-2.5-flash}"

if [ -z "$PROJECT_ID" ]; then
  echo "No project selected. Run: PROJECT_ID=your-project-id bash deploy/cloudrun.sh" >&2
  exit 1
fi
gcloud config set project "$PROJECT_ID" >/dev/null
echo "==> Project $PROJECT_ID · region $REGION · service $SERVICE"

echo "==> Enabling Google Cloud APIs"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  aiplatform.googleapis.com secretmanager.googleapis.com sqladmin.googleapis.com \n  sql-component.googleapis.com

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
echo "==> Granting roles to $RUNTIME_SA"
for role in roles/aiplatform.user roles/cloudsql.client roles/secretmanager.secretAccessor \
            roles/cloudbuild.builds.builder roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${RUNTIME_SA}" --role="$role" --condition=None --quiet >/dev/null
done

DB_FLAGS=()
if [ "$USE_CLOUD_SQL" = "1" ]; then
  if ! gcloud sql instances describe "$DB_INSTANCE" >/dev/null 2>&1; then
    echo "==> Creating Cloud SQL for PostgreSQL instance (about 5-10 minutes)"
    # gcloud can stop waiting before the instance is ready; the loop below finishes the wait.
    gcloud sql instances create "$DB_INSTANCE" --database-version=POSTGRES_16 --edition=ENTERPRISE \
      --tier=db-f1-micro --region="$REGION" --storage-size=10GB --quiet || true
  fi
  STATE=""
  for _ in $(seq 1 60); do
    STATE="$(gcloud sql instances describe "$DB_INSTANCE" --format='value(state)' 2>/dev/null || true)"
    [ "$STATE" = "RUNNABLE" ] && break
    echo "    Cloud SQL state: ${STATE:-creating}. Waiting..."
    sleep 20
  done
  if [ "$STATE" != "RUNNABLE" ]; then
    echo "Cloud SQL is not ready yet. Rerun this script in a few minutes," >&2
    echo "or deploy without it: USE_CLOUD_SQL=0 PROJECT_ID=$PROJECT_ID bash deploy/cloudrun.sh" >&2
    exit 1
  fi
  gcloud sql databases describe "$DB_NAME" --instance="$DB_INSTANCE" >/dev/null 2>&1 \
    || gcloud sql databases create "$DB_NAME" --instance="$DB_INSTANCE"
  CONNECTION="$(gcloud sql instances describe "$DB_INSTANCE" --format='value(connectionName)')"
  if ! gcloud secrets describe "$DB_SECRET" >/dev/null 2>&1; then
    echo "==> Creating database user and storing its URL in Secret Manager"
    DB_PASS="$(openssl rand -hex 20)"
    gcloud sql users create "$DB_USER" --instance="$DB_INSTANCE" --password="$DB_PASS" >/dev/null 2>&1 \
      || gcloud sql users set-password "$DB_USER" --instance="$DB_INSTANCE" --password="$DB_PASS" >/dev/null
    printf 'postgresql+psycopg://%s:%s@/%s?host=/cloudsql/%s' "$DB_USER" "$DB_PASS" "$DB_NAME" "$CONNECTION" \
      | gcloud secrets create "$DB_SECRET" --data-file=- >/dev/null
  fi
  DB_FLAGS=(--add-cloudsql-instances "$CONNECTION" --set-secrets "DATABASE_URL=${DB_SECRET}:latest")
fi

echo "==> Building with Cloud Build and deploying to Cloud Run"
gcloud run deploy "$SERVICE" \
  --source . \
  --quiet \
  --region "$REGION" \
  --allow-unauthenticated \
  --memory 1Gi --cpu 1 --timeout 300 --concurrency 40 \
  --min-instances "$MIN_INSTANCES" --max-instances 4 \
  --set-env-vars "^@^GOOGLE_GENAI_USE_VERTEXAI=true@GOOGLE_CLOUD_PROJECT=${PROJECT_ID}@GOOGLE_CLOUD_LOCATION=global@GEMINI_MODEL=${GEMINI_MODEL}@LOG_LEVEL=INFO@APP_ENV=production" \
  ${DB_FLAGS[@]+"${DB_FLAGS[@]}"}

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
echo
echo "==> Deployed: $URL"
echo "==> Checking the live status endpoint"
CODE="$(curl -s -o /dev/null -w '%{http_code}' "$URL/api/status" || true)"
if [ "$CODE" = "200" ]; then
  curl -fsS "$URL/api/status" | head -c 600 || true
  echo
elif [ "$CODE" = "403" ]; then
  echo "The service is not public (an organization policy may block allUsers). Make it public with:" >&2
  echo "  gcloud run services update $SERVICE --region $REGION --no-invoker-iam-check" >&2
else
  echo "Status check returned HTTP $CODE. Logs:" >&2
  echo "  gcloud run services logs read $SERVICE --region $REGION --limit 50" >&2
fi
echo "Open $URL and run a starter prompt. The sidebar should show the Gemini model and PostgreSQL."
