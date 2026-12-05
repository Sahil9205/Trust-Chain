# TrustChain AI backend. Seeds the demo database on first start when the volume is empty.
# Build from the repository root:
#   docker build -f backend/Dockerfile -t trustchain-api .
# Run:
#   docker run --rm -p 8000:8000 \
#     -e APP_ENV=prod -e LLM_PROVIDER=mock \
#     -e CORS_ORIGINS=https://your-frontend.example \
#     -v trustchain-data:/app/data \
#     trustchain-api

FROM python:3.13-slim

WORKDIR /app

# Keep the layout the Settings class expects: REPO_ROOT is two levels above app/config.py.
COPY policy_packs /app/policy_packs
COPY results /app/results
COPY backend/pyproject.toml backend/requirements.lock /app/backend/
COPY backend/app /app/backend/app

WORKDIR /app/backend
RUN pip install --no-cache-dir -e .

ENV APP_ENV=prod \
    LLM_PROVIDER=mock \
    DB_PATH=/app/data/trustchain.db \
    DATA_DIR=/app/data \
    RESULTS_DIR=/app/results \
    POLICY_PACK_PATH=/app/policy_packs/loan_v1.yaml \
    CORS_ORIGINS=http://localhost:3000

COPY backend/docker-entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
