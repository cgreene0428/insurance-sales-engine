FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config ./config
COPY src ./src
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
ENV PYTHONPATH=/app/src QR_MODE=dry_run QR_DATABASE_PATH=/data/quote_recovery.sqlite3
RUN useradd -r -u 10001 qr && mkdir /data && chown qr /data
# Starts as root only to hand the mounted disk to user qr, then runs as qr.
ENTRYPOINT ["docker-entrypoint.sh"]
# One process: webhook (port $PORT, default 8080) + job worker + scheduled sweeps.
CMD ["python", "-m", "quote_recovery.serve"]
