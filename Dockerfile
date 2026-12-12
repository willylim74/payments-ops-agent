# One image for the API and the chat page. Keys come from .env at run time, never baked in.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY pyproject.toml ./
COPY src ./src
RUN pip install -e ".[ui]"
COPY . .
EXPOSE 8000 8501
# Fingerprint of the code this image was built from; run.sh compares it to skip rebuilds.
ARG SRC_HASH=unknown
LABEL ops-copilot.src-hash=$SRC_HASH
# Create the seeded demo database on first start, then serve the API.
CMD ["sh", "-c", "test -f data/ops.db || python -m ops_copilot.generate_data; exec uvicorn ops_copilot.api:app --host 0.0.0.0 --port 8000"]
