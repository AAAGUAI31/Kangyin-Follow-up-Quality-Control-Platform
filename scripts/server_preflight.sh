#!/usr/bin/env bash
# Read-only checks to run on the intended 4090 Linux host before deployment.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${CUDA_PROBE_IMAGE:?Set CUDA_PROBE_IMAGE to an approved image tag compatible with the host driver}"
test -f "$repo_root/.env"
command -v nvidia-smi >/dev/null
command -v docker >/dev/null
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
docker version --format 'Docker server {{.Server.Version}}'
docker compose version
docker compose --env-file "$repo_root/.env" -f "$repo_root/infrastructure/compose.yaml" \
  -f "$repo_root/infrastructure/compose.gpu.yaml" \
  -f "$repo_root/infrastructure/compose.prod.yaml" config --quiet
docker run --rm --gpus all "$CUDA_PROBE_IMAGE" nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
echo "Preflight checks passed; verify persistent data, backup device, and domain separately."

