FROM python:3.12-slim
WORKDIR /app
COPY helpkit/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY helpkit/helpkit ./helpkit
COPY helpkit/kb ./kb
COPY helpkit/static ./static
ENV HELPKIT_MISS_LOG=/data/misses.jsonl
VOLUME /data
EXPOSE 8200
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8200/health')" || exit 1
CMD ["uvicorn", "helpkit.app:app", "--host", "0.0.0.0", "--port", "8200"]
