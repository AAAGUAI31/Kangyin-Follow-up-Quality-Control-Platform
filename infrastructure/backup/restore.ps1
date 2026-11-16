param(
  [Parameter(Mandatory=$true)][string]$Dump,
  [Parameter(Mandatory=$true)][string]$AudioZip,
  [Parameter(Mandatory=$true)][string]$Checksums
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$dumpFile = (Resolve-Path -LiteralPath $Dump).Path
$audioFile = (Resolve-Path -LiteralPath $AudioZip).Path
$checksumFile = (Resolve-Path -LiteralPath $Checksums).Path
$expected = Import-Csv -LiteralPath $checksumFile
foreach ($file in @($dumpFile, $audioFile)) {
  $name = Split-Path -Path $file -Leaf
  $entry = $expected | Where-Object { (Split-Path -Path $_.Path -Leaf) -eq $name } | Select-Object -First 1
  if (-not $entry) { throw "No checksum for $name" }
  $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
  if ($actual -ne $entry.Hash) { throw "Checksum mismatch for $name" }
}
if (!(Test-Path -LiteralPath "$root/data/audio")) { New-Item -ItemType Directory -Path "$root/data/audio" -Force | Out-Null }
if ((Get-ChildItem -LiteralPath "$root/data/audio" -Force | Select-Object -First 1)) { throw 'Restore only into an empty audio directory' }
docker compose --env-file "$root/.env" -f "$root/infrastructure/compose.yaml" cp "$dumpFile" postgres:/tmp/followup-restore.dump
if ($LASTEXITCODE -ne 0) { throw 'Copy database dump failed' }
docker compose --env-file "$root/.env" -f "$root/infrastructure/compose.yaml" exec -T postgres pg_restore -U followup -d followup --clean --if-exists --no-owner --no-acl /tmp/followup-restore.dump
if ($LASTEXITCODE -ne 0) { throw 'Database restore failed' }
Expand-Archive -LiteralPath $audioFile -DestinationPath "$root/data" -Force
docker compose --env-file "$root/.env" -f "$root/infrastructure/compose.yaml" exec -T api python /scripts/verify_storage.py
if ($LASTEXITCODE -ne 0) { throw 'Restored audio verification failed' }
