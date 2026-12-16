#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
if [ -e .env ]; then
  echo 'Existing .env preserved'
  exit 0
fi

python3 - <<'PY'
from pathlib import Path
import secrets

password = secrets.token_hex(24)
secret_key = secrets.token_urlsafe(48)
lines = [
    'APP_ENV=production',
    f'POSTGRES_PASSWORD={password}',
    f'DATABASE_URL=postgresql+psycopg://followup:{password}@postgres:5432/followup',
    f'SECRET_KEY={secret_key}',
    'AUDIO_ROOT=/data/audio',
    'UPLOAD_TMP_ROOT=/data/uploads_tmp',
    'ASR_BACKEND=server',
    'ASR_DEVICE=cpu',
    'ASR_MODEL=sensevoice',
    'ASR_SERVER_URL=http://host.docker.internal:10095/v1/audio/transcriptions',
    'MAX_AUDIO_MB=100',
    'HTTP_BIND=127.0.0.1',
    'HTTP_PORT=8082',
    'PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple',
]
path = Path('.env')
path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
path.chmod(0o600)
print('Created server-specific .env; credentials not displayed')
PY
