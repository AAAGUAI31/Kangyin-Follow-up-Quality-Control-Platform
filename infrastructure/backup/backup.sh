#!/usr/bin/env bash
# Daily Linux-host backup. BACKUP_ROOT must be an independent encrypted volume.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
: "${BACKUP_ROOT:?Set BACKUP_ROOT to an absolute path on an independent encrypted backup volume}"
case "$BACKUP_ROOT" in /*) ;; *) echo "BACKUP_ROOT must be absolute" >&2; exit 1 ;; esac
audio_source="${AUDIO_SOURCE:-$repo_root/data/audio}"
test -d "$audio_source"
command -v rsync >/dev/null
command -v sha256sum >/dev/null
mkdir -p -- "$BACKUP_ROOT"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
partial="$(mktemp -d "$BACKUP_ROOT/.partial.XXXXXXXX")"
trap 'rm -rf -- "$partial"' EXIT
mkdir -p -- "$partial/audio"

docker compose --env-file "$repo_root/.env" -f "$repo_root/infrastructure/compose.yaml" exec -T postgres \
  pg_dump -U followup -Fc followup > "$partial/followup.dump"
git -C "$repo_root" rev-parse HEAD > "$partial/code_version.txt"

previous="$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -name '20*T*Z' | sort | tail -n 1)"
if [ -n "$previous" ] && [ -d "$previous/audio" ]; then
  rsync -a --link-dest="$previous/audio" "$audio_source/" "$partial/audio/"
else
  rsync -a "$audio_source/" "$partial/audio/"
fi

(
  cd "$partial"
  sha256sum followup.dump code_version.txt > checksums.sha256
  find audio -type f -print0 | sort -z | xargs -0 -r sha256sum >> checksums.sha256
  sha256sum -c checksums.sha256 >/dev/null
)
mv -- "$partial" "$BACKUP_ROOT/$stamp"
trap - EXIT
echo "Backup complete: $BACKUP_ROOT/$stamp"

