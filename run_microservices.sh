#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH="${PYTHONPATH:-.:backend}"

.venv/bin/uvicorn services.ingestion_service.main:app --port 8001 &
.venv/bin/uvicorn services.rag_service.main:app --port 8002 &
.venv/bin/uvicorn services.knowledge_service.main:app --port 8003 &
.venv/bin/uvicorn services.pedagogy_service.main:app --port 8004 &
.venv/bin/uvicorn services.planning_service.main:app --port 8005 &
.venv/bin/uvicorn services.gateway_service.main:app --port 8000 &

echo "All 6 microservices started (Gateway on http://127.0.0.1:8000). Press Ctrl+C to stop."
wait
