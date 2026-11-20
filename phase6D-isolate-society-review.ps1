param(
    [string]$Repo = "C:\Users\LOCAL_TEST\PersonalJarvis"
)

$ErrorActionPreference = "Stop"
Set-Location $Repo

$target = Join-Path $Repo "jarvis\society\runtime.py"
if (-not (Test-Path $target)) {
    throw "Missing target: $target"
}

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backup = "$target.bak-phase6D-$stamp"
Copy-Item $target $backup -Force

@'
from pathlib import Path
import ast
import sys

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
tree = ast.parse(text, filename=str(path))

func = None
for node in ast.walk(tree):
    if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == "_review_agent":
        func = node
        break

if func is None:
    raise SystemExit("TARGET FUNCTION NOT FOUND: _review_agent")

guard = (
    '    # Phase 6D live-test isolation: do not spend model quota on Society review.\\n'
    '    # This is opt-in and only active when the dedicated test flag is set.\\n'
    '    if __import__("os").environ.get("JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW", "").strip() == "1":\\n'
    '        return False\\n'
)

if "JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW" in text:
    print("ALREADY_PATCHED")
    raise SystemExit(0)

if not func.body:
    raise SystemExit("_review_agent has empty body")

first = func.body[0]

# Preserve a real function docstring, if present.
insert_after = first
if (
    isinstance(first, ast.Expr)
    and isinstance(first.value, ast.Constant)
    and isinstance(first.value.value, str)
):
    if len(func.body) < 2:
        raise SystemExit("_review_agent contains only a docstring; unexpected shape")
    insert_after = func.body[0]

lines = text.splitlines(keepends=True)
idx = insert_after.end_lineno  # 1-based inclusive
newline = "\r\n" if "\r\n" in text else "\n"

payload = guard.replace("\\n", newline)
lines[idx:idx] = [payload]
new_text = "".join(lines)

ast.parse(new_text, filename=str(path))
path.write_text(new_text, encoding="utf-8", newline="")
print(f"PATCHED: {path}")
print(f"BACKUP:  {path.with_name(path.name + '.bak-phase6D-' + stamp)}")
'@ | Set-Content -Path "$env:TEMP\phase6d_patch_society.py" -Encoding UTF8

.\.venv\Scripts\python.exe "$env:TEMP\phase6d_patch_society.py" $target

.\.venv\Scripts\python.exe -m py_compile $target

Write-Host ""
Write-Host "Patch verification:" -ForegroundColor Cyan
Select-String -Path $target -Pattern "JARVIS_VIKI_TEST_ISOLATE_SOCIETY_REVIEW" -Context 2,2

Write-Host ""
Write-Host "Git diff:" -ForegroundColor Cyan
git diff -- $target
