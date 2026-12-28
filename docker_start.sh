#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

mkdir -p data logs outputs

IMAGE_NAME="${MQ_IMAGE:-medical-qualityv1:env}"
ACTION="${1:-up}"

case "$ACTION" in
  build)
    docker compose build
    ;;
  up)
    docker compose up -d
    docker compose ps
    ;;
  down)
    docker compose down
    ;;
  restart)
    docker compose down
    docker compose up -d
    docker compose ps
    ;;
  logs)
    docker compose logs -f --tail=100
    ;;
  status)
    docker compose ps
    ;;
  save)
    OUT="${2:-medical-qualityv1-env.tar}"
    docker save -o "$OUT" "$IMAGE_NAME"
    ls -lh "$OUT"
    ;;
  *)
    echo "Usage: $0 {build|up|down|restart|logs|status|save [output.tar]}"
    exit 1
    ;;
esac
