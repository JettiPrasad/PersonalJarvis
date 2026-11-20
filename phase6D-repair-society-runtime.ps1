$ErrorActionPreference = "Stop"
$Repo = "C:\Users\LOCAL_TEST\PersonalJarvis"
Set-Location $Repo

$target = Join-Path $Repo "jarvis\society\runtime.py"

# 1. Restore the latest backup created by the failed patch attempt.
$backup = Get-ChildItem (Join-Path $Repo "jarvis\society\runtime.py.bak-phase6D-*") |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if (-not $backup) {
    throw "No phase6D runtime backup found. Refusing to guess."
}

Copy-Item $backup.FullName $target -Force
Write-Host "RESTORED: $($backup.FullName)"

# 2. Apply the guard with correct indentation inside _review_agent.
$python = @'
from pathlib import Path
import ast
import sys

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

if "JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW" in text:
    raise SystemExit("ALREADY_PATCHED")

needle = "    async def _review_agent(self, owner: str) -> None:\n        import random\n"
replacement = (
    "    async def _review_agent(self, owner: str) -> None:\n"
    "        import random\n"
    "\n"
    "        # Phase 6D live-test isolation: do not spend model quota on Society review.\n"
    "        # This is opt-in and only active when the dedicated test flag is set.\n"
    "        if __import__(\"os\").environ.get(\"JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW\", \"\").strip() == \"1\":\n"
    "            return\n"
)

if needle not in text:
    raise SystemExit("EXPECTED _review_agent START NOT FOUND; refusing to guess.")

new_text = text.replace(needle, replacement, 1)

# Parse before writing.
ast.parse(new_text, filename=str(path))
path.write_text(new_text, encoding="utf-8", newline="")

print("PATCHED:", path)
'@

$tmp = Join-Path $env:TEMP "phase6d_repair_society.py"
$python | Set-Content -Path $tmp -Encoding UTF8

& "$Repo\.venv\Scripts\python.exe" $tmp $target
& "$Repo\.venv\Scripts\python.exe" -m py_compile $target

Write-Host ""
Write-Host "PATCH VERIFICATION" -ForegroundColor Cyan
Select-String -Path $target -Pattern "JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW" -Context 3,2

Write-Host ""
Write-Host "GIT DIFF" -ForegroundColor Cyan
git diff -- $target

Write-Host ""
Write-Host "STATUS" -ForegroundColor Cyan
git status --short -- $target
