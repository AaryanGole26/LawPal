# Build from the repository root: docker build -f Server/Dockerfile .
FROM python:3.13-slim

WORKDIR /app
COPY Server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY Server/ .

# Ship the search index in the image, so a new container answers straight away.
ENV INDEX_DIR=/app/.index
RUN python retrieval.py build

RUN useradd --create-home lawpal && chown -R lawpal /app
USER lawpal

ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 16 --timeout 120 app:app"]
