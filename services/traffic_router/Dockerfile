FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MODEL_DIR=/app/models

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip

COPY pyproject.toml README.md ./
COPY services ./services

RUN pip install --no-cache-dir . && \
    python -m services.traffic_router.train_model

EXPOSE 8001

CMD ["uvicorn", "services.traffic_router.api:app", "--host", "0.0.0.0", "--port", "8001"]
