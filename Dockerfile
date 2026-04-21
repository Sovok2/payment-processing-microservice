FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

WORKDIR /app

# Install deps in a separate layer for caching — src/ not needed at this stage
COPY pyproject.toml alembic.ini ./
RUN mkdir -p src && touch src/__init__.py && \
    pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir . && \
    rm -rf src/

COPY . .

RUN chmod +x entrypoint.sh entrypoint-consumer.sh
