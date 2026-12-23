FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip

COPY pyproject.toml README.md ./
COPY services ./services

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "services.offer_analyzer.src.api:app", "--host", "0.0.0.0", "--port", "8000"]
