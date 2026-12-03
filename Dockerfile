# RNA-Agent: one container serves the web app, the API and the agent event stream.
# Built and deployed on Google Cloud Run (see deploy/cloudrun.sh).

# US-align (RNA TM-score). Built from the official source; the binary shipped in
# the repo is the fallback if GitHub is unreachable during the build.
FROM python:3.12-slim AS usalign
RUN apt-get update && apt-get install -y --no-install-recommends g++ git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY tools/usalign/USalign /src/USalign.prebuilt
RUN (git clone --depth 1 https://github.com/pylelab/USalign.git /src/upstream \
     && g++ -static -O3 -ffast-math -o /src/USalign /src/upstream/USalign.cpp -lm) \
    || cp /src/USalign.prebuilt /src/USalign

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production \
    PORT=8080
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 \
 && rm -rf /var/lib/apt/lists/*
COPY requirements-web.txt .
RUN pip install -r requirements-web.txt
COPY . .
COPY --from=usalign /src/USalign /app/tools/usalign/USalign
RUN chmod +x /app/tools/usalign/USalign \
 && mkdir -p data/experiments data/evaluations data/benchmarks data/datasets data/features data/remote_jobs \
 && useradd --create-home --uid 10001 app && chown -R app:app /app
USER app
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.api:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
