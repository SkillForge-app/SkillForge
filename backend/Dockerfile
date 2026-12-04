FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN python -m pip install --no-cache-dir uv==0.13.12

COPY backend/pyproject.toml backend/uv.lock /app/backend/

WORKDIR /app/backend

RUN uv sync --locked --no-dev --no-install-project

COPY backend/ /app/backend/

RUN uv sync --locked --no-dev

ENV PATH="/app/backend/.venv/bin:$PATH"

WORKDIR /app

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
