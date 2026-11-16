param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
docker compose --env-file "$root/.env" -f "$root/infrastructure/compose.yaml" exec -T postgres pg_dump -U followup -Fc -f /var/lib/postgresql/data/backup-$stamp.dump followup
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
Copy-Item -LiteralPath "$root/data/postgres/backup-$stamp.dump" -Destination "$Destination/followup-$stamp.dump"
Remove-Item -LiteralPath "$root/data/postgres/backup-$stamp.dump"
Compress-Archive -Path "$root/data/audio" -DestinationPath "$Destination/audio-$stamp.zip"
git -C "$root" rev-parse HEAD | Set-Content -LiteralPath "$Destination/code-version-$stamp.txt"
Get-FileHash "$Destination/followup-$stamp.dump", "$Destination/audio-$stamp.zip", "$Destination/code-version-$stamp.txt" -Algorithm SHA256 | Export-Csv "$Destination/checksums-$stamp.csv" -NoTypeInformation

