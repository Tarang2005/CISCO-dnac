FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false HOME=/home/intellinet
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 intellinet \
    && install -d -o intellinet -g intellinet /data /data/eval_results
COPY intellinet/ ./intellinet/
COPY dashboard.py ./
COPY .streamlit/config.toml ./.streamlit/config.toml
USER 10001:10001
ENV DB_PATH=/data/intellinet.db EVAL_DIR=/data/eval_results TARGET_MODE=sim LLM_PROVIDER=rules
HEALTHCHECK --interval=15s --timeout=8s --start-period=30s --retries=3 CMD ["python", "-m", "intellinet.ops", "health", "engine"]
CMD ["python", "-m", "intellinet.engine"]
