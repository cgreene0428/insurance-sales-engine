FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config ./config
COPY src ./src
ENV PYTHONPATH=/app/src QR_MODE=dry_run
RUN useradd -r -u 10001 qr && mkdir /data && chown qr /data
USER qr
# web:    uvicorn quote_recovery.app:get_app --factory --host 0.0.0.0 --port 8080
# worker: python -m quote_recovery.worker
CMD ["uvicorn", "quote_recovery.app:get_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
