FROM python:3.12-slim
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py agent-card.json llms.txt glama.json ./
COPY assets ./assets
COPY data/serving.json ./data/serving.json
COPY scripts/install_scoring.sh /usr/local/bin/install_scoring.sh
RUN chmod +x /usr/local/bin/install_scoring.sh
# TRACECHECK_LOG_FILE must stay set here so the hosted image keeps writing
# to /data/calls.jsonl even if the Python default is a generic local path.
ENV TRACECHECK_TRANSPORT=http \
    HOST=0.0.0.0 \
    PORT=8000 \
    TRACECHECK_LOG_FILE=/data/calls.jsonl \
    PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health')" || exit 1
ENTRYPOINT ["/usr/local/bin/install_scoring.sh"]
CMD ["python", "server.py"]
