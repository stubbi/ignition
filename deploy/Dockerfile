# One image for the desk and the verifier. Python 3.10 matches the HF benchmark image.
FROM python:3.10-slim
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake libnetcdf-dev \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 ignition
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY arena arena
COPY harness harness
COPY web web
COPY join.txt program.md ./
COPY docs docs
USER ignition
ENV ARENA_DB=/data/ignition.db PYTHONUNBUFFERED=1
EXPOSE 8787
CMD ["uvicorn", "arena.server:app", "--host", "0.0.0.0", "--port", "8787"]
