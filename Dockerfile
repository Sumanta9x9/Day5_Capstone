# Multi-stage build: UI (Vite + Fluent UI v9) -> API (FastAPI + LangGraph). Target: Azure Container Apps / App Service.
# NOTE: written for the capstone's Azure story but NOT built on the dev VM (no Docker available there).
FROM node:22-slim AS ui
WORKDIR /ui
COPY ui/package*.json ./
RUN npm ci
COPY ui/ ./
RUN npm run build

FROM python:3.12-slim AS app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/models
WORKDIR /app
COPY pyproject.toml ./
COPY src/ src/
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu torch \
 && pip install -e . langgraph langchain langchain-openai sentence-transformers hnswlib tiktoken mcp networkx \
      pydantic-settings fastapi uvicorn httpx opentelemetry-sdk
COPY data/ data/
COPY --from=ui /ui/dist ui/dist
# Pre-bake the embedding model so cold start does not hit the network.
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-base-en-v1.5')"
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/health')"
CMD ["uvicorn", "healthrag.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
