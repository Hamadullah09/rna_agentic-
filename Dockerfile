# RNA-Agent: one container serves the web app, the API and the agent event stream.
# Built and deployed on Google Cloud Run (see deploy/cloudrun.sh).

FROM python:3.12-slim AS usalign
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
COPY tools/usalign/USalign.cpp /src/USalign.cpp
RUN g++ -O3 -ffast-math -o /src/USalign /src/USalign.cpp -lm

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production \
    PORT=8080
WORKDIR /app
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
