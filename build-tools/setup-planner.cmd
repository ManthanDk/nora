@echo off
rem Sets up Ember's local "thinking" model (runs on this PC through Ollama, free and open source).
rem It downloads about 3 GB once. Nothing is sent anywhere except the download itself.
where ollama >nul 2>nul
if errorlevel 1 (
  echo Ollama is not installed. Install it free from https://ollama.com/download then run this again.
  pause
  exit /b 1
)
ollama pull qwen3-vl:4b-instruct
ollama create glide-qwen -f "%~dp0Modelfile.glide"
echo.
echo Done. You can start Ember now.
pause
