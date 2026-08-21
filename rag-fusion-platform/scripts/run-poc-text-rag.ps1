param(
  [string]$ProductRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")),
  [string]$LightRagRoot = "",
  [string]$ApiBaseUrl = "http://127.0.0.1:8081",
  [string]$LightRagBaseUrl = "http://127.0.0.1:9621",
  [int]$MaxPolls = 24,
  [int]$PollSeconds = 10,
  [switch]$KeepServices
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($LightRagRoot)) {
  $WorkspaceRoot = Resolve-Path (Join-Path $ProductRoot "..")
  $LightRagRoot = Join-Path $WorkspaceRoot "upstream\LightRAG"
}

function Invoke-Json {
  param(
    [Parameter(Mandatory = $true)][string]$Uri,
    [string]$Method = "GET",
    [object]$Body = $null,
    [int]$TimeoutSec = 30
  )

  $params = @{
    UseBasicParsing = $true
    Uri = $Uri
    Method = $Method
    TimeoutSec = $TimeoutSec
  }

  if ($null -ne $Body) {
    $params.ContentType = "application/json"
    $params.Body = ($Body | ConvertTo-Json -Depth 8)
  }

  $response = Invoke-WebRequest @params
  if ([string]::IsNullOrWhiteSpace($response.Content)) {
    return $null
  }

  return $response.Content | ConvertFrom-Json
}

function Test-HttpOk {
  param([Parameter(Mandatory = $true)][string]$Uri)

  try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $Uri -TimeoutSec 5
    return ($response.StatusCode -ge 200 -and $response.StatusCode -lt 300)
  } catch {
    return $false
  }
}

function Wait-HttpOk {
  param(
    [Parameter(Mandatory = $true)][string]$Uri,
    [int]$TimeoutSeconds = 60
  )

  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-HttpOk $Uri) {
      return
    }
    Start-Sleep -Seconds 2
  }

  throw "Timed out waiting for $Uri"
}

function Start-LightRagJob {
  param(
    [Parameter(Mandatory = $true)][string]$CacheDir,
    [Parameter(Mandatory = $true)][string]$RuntimeDir
  )

  return Start-Job -ScriptBlock {
    param($LightRagRoot, $CacheDir, $RuntimeDir)

    $env:PYTHONIOENCODING = "utf-8"
    $env:TIKTOKEN_CACHE_DIR = $CacheDir
    $env:LOG_DIR = Join-Path $RuntimeDir "logs"
    $env:WORKING_DIR = Join-Path $RuntimeDir "storage"
    $env:INPUT_DIR = Join-Path $RuntimeDir "inputs"
    $env:EMBEDDING_TIMEOUT = "180"
    $env:EMBEDDING_BATCH_NUM = "4"
    $env:EMBEDDING_FUNC_MAX_ASYNC = "2"

    Set-Location $LightRagRoot
    & ".\.venv\Scripts\lightrag-server.exe" --host 127.0.0.1 --port 9621
  } -ArgumentList $LightRagRoot, $CacheDir, $RuntimeDir
}

function Start-ApiJob {
  param([Parameter(Mandatory = $true)][string]$RuntimeDir)

  return Start-Job -ScriptBlock {
    param($ProductRoot, $RuntimeDir)

    Set-Location $ProductRoot
    $env:RAG_FUSION_DB_PATH = Join-Path $RuntimeDir "rag_fusion.sqlite3"
    & ".\.venv\Scripts\python.exe" -m uvicorn rag_fusion_api.main:app --app-dir apps/api --host 127.0.0.1 --port 8081
  } -ArgumentList $ProductRoot, $RuntimeDir
}

$ProductRoot = (Resolve-Path $ProductRoot).Path
$LightRagRoot = (Resolve-Path $LightRagRoot).Path
$RuntimeRoot = Join-Path $ProductRoot "runtime"
$CacheDir = Join-Path $RuntimeRoot "tiktoken_cache"
$RunId = Get-Date -Format "yyyyMMdd_HHmmss"
$LightRagRuntimeDir = Join-Path $RuntimeRoot "poc_text_rag_$RunId"
$LightRagLog = Join-Path $LightRagRuntimeDir "logs\lightrag.log"

$requiredPaths = @(
  (Join-Path $ProductRoot ".venv\Scripts\python.exe"),
  (Join-Path $LightRagRoot ".venv\Scripts\lightrag-server.exe"),
  (Join-Path $CacheDir "fb374d419588a4632f3f557e76b4b70aebbca790")
)

foreach ($path in $requiredPaths) {
  if (-not (Test-Path -LiteralPath $path)) {
    throw "Required path not found: $path"
  }
}

New-Item -ItemType Directory -Force -Path `
  (Join-Path $LightRagRuntimeDir "logs"), `
  (Join-Path $LightRagRuntimeDir "storage"), `
  (Join-Path $LightRagRuntimeDir "inputs") | Out-Null

$startedJobs = @()
$summary = [ordered]@{
  passed = $false
  runId = $RunId
  runtime = $LightRagRuntimeDir
  productDb = Join-Path $LightRagRuntimeDir "rag_fusion.sqlite3"
  document = $null
  taskId = $null
  finalStatus = $null
  citationCount = 0
  error = $null
}

try {
  if (-not (Test-HttpOk "$LightRagBaseUrl/health")) {
    $lightJob = Start-LightRagJob -CacheDir $CacheDir -RuntimeDir $LightRagRuntimeDir
    $startedJobs += $lightJob
    Wait-HttpOk "$LightRagBaseUrl/health" -TimeoutSeconds 90
  }

  if (-not (Test-HttpOk "$ApiBaseUrl/health")) {
    $apiJob = Start-ApiJob -RuntimeDir $LightRagRuntimeDir
    $startedJobs += $apiJob
    Wait-HttpOk "$ApiBaseUrl/health" -TimeoutSeconds 60
  }

  $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $source = "poc/rag-fusion-poc-script-$stamp.txt"
  $summary.document = $source

  $insert = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/poc-kb/documents/texts" `
    -Method "POST" `
    -Body @{
      texts = @("RAG Fusion scripted POC test at $stamp. This verifies product API to LightRAG indexing and retrieval with configured LLM and embedding services.")
      file_sources = @($source)
    } `
    -TimeoutSec 30

  $summary.taskId = $insert.task_id
  if ([string]::IsNullOrWhiteSpace($summary.taskId)) {
    throw "Insert response did not include task_id"
  }

  $polls = @()
  for ($i = 0; $i -lt $MaxPolls; $i++) {
    Start-Sleep -Seconds $PollSeconds

    $pipeline = Invoke-Json -Uri "$ApiBaseUrl/v1/pipeline-status" -TimeoutSec 15
    $task = Invoke-Json -Uri "$ApiBaseUrl/v1/tasks/$($summary.taskId)" -TimeoutSec 15

    $poll = [pscustomobject]@{
      poll = $i
      busy = $pipeline.busy
      latest = $pipeline.latest_message
      taskStatus = $task.status
      total = $task.total_count
    }
    $polls += $poll

    if ((-not $pipeline.busy) -and ($task.status -match "PROCESSED|processed|completed|COMPLETED|failed|FAILED")) {
      break
    }
  }

  $summary.polls = $polls
  $summary.finalStatus = $polls[-1].taskStatus

  if ($summary.finalStatus -notmatch "PROCESSED|processed|completed|COMPLETED") {
    throw "Document processing did not complete. Final status: $($summary.finalStatus)"
  }

  $query = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/poc-kb/query" `
    -Method "POST" `
    -Body @{
      question = "What does the RAG Fusion scripted POC test verify?"
      mode = "hybrid"
      top_k = 5
    } `
    -TimeoutSec 90

  $summary.citationCount = @($query.citations).Count
  $summary.queryAnswerLength = [string]($query.answer).Length
  $summary.queryStatus = $query.raw.data.status

  if ($summary.citationCount -lt 1) {
    throw "Query returned no citations"
  }

  if ($summary.queryAnswerLength -lt 1) {
    throw "Query returned an empty answer"
  }

  $summary.passed = $true
} catch {
  $summary.error = $_.Exception.Message
  if (Test-Path -LiteralPath $LightRagLog) {
    $summary.lightRagLogTail = (Get-Content -LiteralPath $LightRagLog -Tail 40) -join "`n"
  }
} finally {
  if (-not $KeepServices) {
    foreach ($job in $startedJobs) {
      Stop-Job $job -ErrorAction SilentlyContinue
      Remove-Job $job -ErrorAction SilentlyContinue
    }
  }
}

$summary | ConvertTo-Json -Depth 10

if (-not $summary.passed) {
  exit 1
}
