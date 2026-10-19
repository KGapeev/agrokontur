#!/bin/sh
cd "$(dirname "$0")"
export PYTHONPATH=src
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi
exec .venv/bin/python -m streamlit run src/agrokontur/ui/app.py \
  --server.address 0.0.0.0 \
  --server.port "${AGRO_PORT:-8741}" \
  --server.headless true
