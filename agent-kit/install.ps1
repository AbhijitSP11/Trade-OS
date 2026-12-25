# Install the shared agent team for every project on this PC.
# Usage (PowerShell, from the repo root):
#   .\agent-kit\install.ps1                  # install or update
#   .\agent-kit\install.ps1 --dry-run        # show what would change
#   .\agent-kit\install.ps1 --uninstall
#   .\agent-kit\install.ps1 --project D:\GymOS --project D:\CafeOrderOS
# If scripts are blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
$ErrorActionPreference = "Stop"
$installer = Join-Path $PSScriptRoot "install.py"
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $installer @args
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python $installer @args
} else {
    Write-Error "Python 3 not found. Install it with: winget install Python.Python.3.12"
}
exit $LASTEXITCODE
