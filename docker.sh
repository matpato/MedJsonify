#!/bin/bash
# Rebuild MedJsonify's Airflow from scratch and start it.
#   ./docker.sh          clean start: removes containers AND volumes (Airflow DB, Neo4j data)
#   ./docker.sh --keep   keeps the volumes (Airflow history, Neo4j data)
set -e
if [ "$1" = "--keep" ]; then
  docker compose down
else
  docker compose down -v
fi
BUILDKIT_PROGRESS=plain docker compose build --no-cache
docker compose run --rm --no-deps --entrypoint python airflow \
  -c "import sys, jsonifyer; print('Python', sys.version.split()[0], '| jsonifyer', jsonifyer.__version__, jsonifyer.__file__)"
docker compose up