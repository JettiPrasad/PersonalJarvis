Set-Location C:\Users\LOCAL_TEST\PersonalJarvis
$env:JARVIS_VIKI_ENABLED = "1"
$env:JARVIS_VIKI_MODE = "observe"
$env:JARVIS_VIKI_DATA_CLASS = "private"
$env:JARVIS_VIKI_IDENTITY = "viki-agent"
$env:JARVIS_VIKI_WORKSPACE = "$env:USERPROFILE"
$env:JARVIS__BRAIN__PRIMARY = "ollama"
$env:JARVIS__STT__PROVIDER = "faster-whisper"
$env:JARVIS__STT__MODEL = "small.en"
$env:JARVIS__TTS__PROVIDER = "piper-local"
$env:JARVIS_VIKI_GIT_REPO = (Get-Location).Path
$env:JARVIS__STT__LANGUAGE = "en"
$warmModel = "qwen3:4b-instruct"
Start-Job -ScriptBlock {
  param($m)
  try {
    Invoke-RestMethod -Uri http://localhost:11434/api/generate -Method Post -ContentType "application/json" `
      -Body (@{ model = $m; keep_alive = "30m" } | ConvertTo-Json) -TimeoutSec 120 | Out-Null
  } catch { }
} -ArgumentList $warmModel | Out-Null
.\.venv\Scripts\python.exe -m jarvis.ui.desktop_app
