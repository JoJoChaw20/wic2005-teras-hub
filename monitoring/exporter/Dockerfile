FROM python:3.12-trixie

RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY exporter.py .

USER 65534:65534

CMD ["python", "exporter.py", "--config", "/config/targets.yml", "--bind", "0.0.0.0"]
