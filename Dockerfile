FROM python:3.12.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 NICEGUI_RELOAD=0
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt

COPY main.py .
COPY src/ src/
COPY assets/ assets/
COPY docs/ docs/
COPY in/ in/
COPY replay/ replay/
RUN mkdir -p out

ENV DEMO_REPLAY_DIR=/app/replay
EXPOSE 8080
CMD ["python", "main.py"]
