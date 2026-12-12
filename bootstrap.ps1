$root = $PSScriptRoot
python (Join-Path $root "scripts/release_sources.py") bootstrap @args
exit $LASTEXITCODE
