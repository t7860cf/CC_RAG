$ErrorActionPreference = "Stop"

$ProductRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$WorkspaceRoot = Resolve-Path (Join-Path $ProductRoot "..")
$RuntimeRoot = Join-Path $ProductRoot "runtime"
$TiktokenCacheDir = Join-Path $RuntimeRoot "tiktoken_cache"
$LightRagRuntimeDir = Join-Path $RuntimeRoot "lightrag"
$ProductDbPath = Join-Path $RuntimeRoot "rag_fusion.sqlite3"
$ModelUsageLogPath = Join-Path $RuntimeRoot "model_usage.jsonl"
$LogDir = Join-Path $LightRagRuntimeDir "logs"
$LightRagRoot = Resolve-Path (Join-Path $WorkspaceRoot "upstream\LightRAG")
$LightRagEnvPath = Join-Path $LightRagRoot ".env"
$OfflineAssetsRoot = "D:\RAG_OFFLINE_ASSETS"
$MineruModelDir = Join-Path $OfflineAssetsRoot "models\mineru\MinerU2.5-Pro-2605-1.2B"
$DoclingArtifactsPath = Join-Path $OfflineAssetsRoot "models\docling\docling-models"
$PaddleOcrModelDir = Join-Path $OfflineAssetsRoot "models\paddleocr"
$LibreOfficeInstallerPath = Join-Path $OfflineAssetsRoot "installers\LibreOffice\LibreOffice_26.2.4_Win_x86-64.msi"
$ModelScopeCacheDir = Join-Path $OfflineAssetsRoot ".cache\modelscope"
$MineruPipelineModelDir = Join-Path $ModelScopeCacheDir "models\OpenDataLab\PDF-Extract-Kit-1___0"
$HfHome = Join-Path $OfflineAssetsRoot ".cache\huggingface"
$MineruToolsConfigJson = Join-Path $RuntimeRoot "mineru\mineru.json"
$FastLangDetectModelPath = Join-Path $OfflineAssetsRoot "models\fast_langdetect\lid.176.ftz"

$requiredPaths = @(
  (Join-Path $ProductRoot ".venv\Scripts\python.exe"),
  (Join-Path $LightRagRoot ".venv\Scripts\lightrag-server.exe"),
  (Join-Path $TiktokenCacheDir "fb374d419588a4632f3f557e76b4b70aebbca790"),
  $MineruPipelineModelDir,
  $FastLangDetectModelPath
)

foreach ($path in $requiredPaths) {
  if (-not (Test-Path -LiteralPath $path)) {
    throw "Required path not found: $path"
  }
}

New-Item -ItemType Directory -Force -Path `
  $LogDir, `
  (Join-Path $LightRagRuntimeDir "storage"), `
  (Join-Path $LightRagRuntimeDir "inputs") | Out-Null

$ApiLog = Join-Path $LogDir "rag-fusion-api.log"
$WebLog = Join-Path $LogDir "rag-fusion-web.log"

$LightRagCommand = @"
`$LightRagEnvPath = '$LightRagEnvPath'
if (Test-Path -LiteralPath `$LightRagEnvPath) {
  Get-Content -LiteralPath `$LightRagEnvPath | ForEach-Object {
    if (`$_ -match '^\s*(LLM_|EMBEDDING_|RERANK_|VLM_|ENABLE_)[A-Za-z0-9_]*=') {
      `$name, `$value = `$_ -split '=', 2
      [Environment]::SetEnvironmentVariable(`$name.Trim(), `$value.Trim(), 'Process')
    }
  }
}
`$env:RERANK_BINDING = 'aliyun'
`$env:RERANK_MODEL = 'qwen3-rerank'
`$env:RERANK_BINDING_HOST = 'https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank'
if (-not `$env:RERANK_BINDING_API_KEY -and `$env:EMBEDDING_BINDING_API_KEY) {
  `$env:RERANK_BINDING_API_KEY = `$env:EMBEDDING_BINDING_API_KEY
}
`$env:VLM_PROCESS_ENABLE = 'true'
`$env:PYTHONIOENCODING = 'utf-8'
`$env:TIKTOKEN_CACHE_DIR = '$TiktokenCacheDir'
`$env:LOG_DIR = '$(Join-Path $LightRagRuntimeDir "logs")'
`$env:WORKING_DIR = '$(Join-Path $LightRagRuntimeDir "storage")'
`$env:INPUT_DIR = '$(Join-Path $LightRagRuntimeDir "inputs")'
`$env:EMBEDDING_TIMEOUT = '180'
`$env:EMBEDDING_BATCH_NUM = '4'
`$env:EMBEDDING_FUNC_MAX_ASYNC = '2'
`$env:ENABLE_LLM_CACHE = 'false'
`$env:ENABLE_LLM_CACHE_FOR_EXTRACT = 'true'
`$env:RAG_FUSION_MODEL_USAGE_LOG = '$ModelUsageLogPath'
`$env:RAG_FUSION_WORKSPACE = ''
Set-Location '$LightRagRoot'
& '.\.venv\Scripts\lightrag-server.exe' --host 127.0.0.1 --port 9621
"@

$ApiCommand = @"
Set-Location '$ProductRoot'
`$LightRagEnvPath = '$LightRagEnvPath'
if (Test-Path -LiteralPath `$LightRagEnvPath) {
  Get-Content -LiteralPath `$LightRagEnvPath | ForEach-Object {
    if (`$_ -match '^\s*(LLM_|EMBEDDING_|RERANK_|VLM_|ENABLE_)[A-Za-z0-9_]*=') {
      `$name, `$value = `$_ -split '=', 2
      [Environment]::SetEnvironmentVariable(`$name.Trim(), `$value.Trim(), 'Process')
    }
  }
}
`$env:RERANK_BINDING = 'aliyun'
`$env:RERANK_MODEL = 'qwen3-rerank'
`$env:RERANK_BINDING_HOST = 'https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank'
if (-not `$env:RERANK_BINDING_API_KEY -and `$env:EMBEDDING_BINDING_API_KEY) {
  `$env:RERANK_BINDING_API_KEY = `$env:EMBEDDING_BINDING_API_KEY
}
`$env:RAG_FUSION_RERANK_BINDING = 'aliyun'
`$env:RAG_FUSION_RERANK_MODEL = 'qwen3-rerank'
`$env:RAG_FUSION_RERANK_BINDING_HOST = 'https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank'
if (-not `$env:RAG_FUSION_RERANK_API_KEY -and `$env:RERANK_BINDING_API_KEY) {
  `$env:RAG_FUSION_RERANK_API_KEY = `$env:RERANK_BINDING_API_KEY
}
`$env:VLM_PROCESS_ENABLE = 'true'
`$env:RAG_FUSION_VLM_PROCESS_ENABLE = 'true'
`$env:RAG_FUSION_DB_PATH = '$ProductDbPath'
`$env:RAG_FUSION_MODEL_USAGE_LOG = '$ModelUsageLogPath'
`$env:RAG_FUSION_OFFLINE_ASSETS_ROOT = '$OfflineAssetsRoot'
`$env:MINERU_MODEL_DIR = '$MineruModelDir'
`$env:DOCLING_ARTIFACTS_PATH = '$DoclingArtifactsPath'
`$env:PADDLEOCR_MODEL_DIR = '$PaddleOcrModelDir'
`$env:LIBREOFFICE_INSTALLER_PATH = '$LibreOfficeInstallerPath'
`$env:MODELSCOPE_CACHE = '$ModelScopeCacheDir'
`$env:MINERU_PIPELINE_MODEL_DIR = '$MineruPipelineModelDir'
`$env:HF_HOME = '$HfHome'
`$env:MINERU_MODEL_SOURCE = 'local'
`$env:MINERU_TOOLS_CONFIG_JSON = '$MineruToolsConfigJson'
`$env:MINERU_BACKEND = 'pipeline'
`$env:RAG_ANYTHING_PARSE_TIMEOUT_SECONDS = '1800'
`$env:FTLANG_SMALL_MODEL = '$FastLangDetectModelPath'
& '.\.venv\Scripts\python.exe' -m uvicorn rag_fusion_api.main:app --app-dir apps/api --host 127.0.0.1 --port 8081 *> '$ApiLog'
"@

$WebCommand = @"
Set-Location '$(Join-Path $ProductRoot "apps\web")'
npm run dev *> '$WebLog'
"@

Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $LightRagCommand -WindowStyle Hidden
Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $ApiCommand -WindowStyle Hidden
Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $WebCommand -WindowStyle Hidden

Write-Host "LightRAG: http://127.0.0.1:9621"
Write-Host "RAG Fusion API: http://127.0.0.1:8081"
Write-Host "RAG Fusion Web: http://127.0.0.1:5173"
Write-Host "Runtime: $LightRagRuntimeDir"
