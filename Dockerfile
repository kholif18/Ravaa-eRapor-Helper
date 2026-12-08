FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Jakarta \
    PORT=8777 \
    HOST=0.0.0.0 \
    LOG_FILE=/app/logs/app.log

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config.py db.py ops.py main.py ./
COPY static ./static
RUN mkdir -p /app/logs

EXPOSE 8777

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8777/api/version', timeout=4).status==200 else 1)"

CMD ["python", "main.py"]
