FROM python:3.11-slim

WORKDIR /app

# Install core first — api depends on it as a local package
COPY packages/core/ /app/core/
RUN pip install --no-cache-dir /app/core

# Install api
COPY packages/api/ /app/api/
RUN pip install --no-cache-dir /app/api

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "hsl_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
