param(
  [string]$ProductRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")),
  [string]$ApiBaseUrl = "http://127.0.0.1:8081",
  [string]$KnowledgeBaseId = "",
  [string]$SamplePdf = "",
  [string]$Question = "What clinical recommendation or treatment is discussed in this document?",
  [int]$MaxIndexPolls = 36,
  [int]$PollSeconds = 10,
  [switch]$KeepServices
)

$ErrorActionPreference = "Stop"

function Invoke-Json {
  param(
    [Parameter(Mandatory = $true)][string]$Uri,
    [string]$Method = "GET",
    [object]$Body = $null,
    [int]$TimeoutSec = 60
  )

  $params = @{
    UseBasicParsing = $true
    Uri = $Uri
    Method = $Method
    TimeoutSec = $TimeoutSec
  }
  if ($null -ne $Body) {
    $params.ContentType = "application/json"
    $params.Body = ($Body | ConvertTo-Json -Depth 10)
  }

  $response = Invoke-WebRequest @params
  if ([string]::IsNullOrWhiteSpace($response.Content)) {
    return $null
  }
  return $response.Content | ConvertFrom-Json
}

function Invoke-MultipartFile {
  param(
    [Parameter(Mandatory = $true)][string]$Uri,
    [Parameter(Mandatory = $true)][string]$FilePath,
    [int]$TimeoutSec = 120
  )

  Add-Type -AssemblyName System.Net.Http
  $client = [System.Net.Http.HttpClient]::new()
  $client.Timeout = [TimeSpan]::FromSeconds($TimeoutSec)
  $content = [System.Net.Http.MultipartFormDataContent]::new()
  $stream = [System.IO.File]::OpenRead($FilePath)
  try {
    $fileContent = [System.Net.Http.StreamContent]::new($stream)
    $fileContent.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse("application/pdf")
    $content.Add($fileContent, "file", [System.IO.Path]::GetFileName($FilePath))
    $response = $client.PostAsync($Uri, $content).GetAwaiter().GetResult()
    $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    if (-not $response.IsSuccessStatusCode) {
      throw "HTTP $([int]$response.StatusCode): $body"
    }
    if ([string]::IsNullOrWhiteSpace($body)) {
      return $null
    }
    return $body | ConvertFrom-Json
  } finally {
    $stream.Dispose()
    $content.Dispose()
    $client.Dispose()
  }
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
    [int]$TimeoutSeconds = 90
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

function Update-ParseTaskSummary {
  param(
    [Parameter(Mandatory = $true)]$Summary,
    [Parameter(Mandatory = $true)][string]$ApiBaseUrl,
    [Parameter(Mandatory = $true)][string]$KnowledgeBaseId
  )

  if ([string]::IsNullOrWhiteSpace([string]$Summary.documentId)) {
    return
  }

  try {
    $tasks = Invoke-Json `
      -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/tasks" `
      -TimeoutSec 30
    $parseTask = @($tasks | Where-Object {
        $_.document_id -eq $Summary.documentId -and $_.stage -eq "parse"
      } | Sort-Object updated_at -Descending | Select-Object -First 1)
    if ($null -eq $parseTask) {
      return
    }
    $Summary.parseTaskStatus = $parseTask.status
    $Summary.parseTaskElapsedSeconds = $parseTask.elapsed_seconds
    if ($null -ne $parseTask.error) {
      $Summary.parseTaskError = $parseTask.error
    } elseif ($null -ne $parseTask.error_message) {
      $Summary.parseTaskError = $parseTask.error_message
    }
  } catch {
    return
  }
}

function Select-SamplePdf {
  param([Parameter(Mandatory = $true)][string]$WorkspaceRoot)

  # Preferred acceptance directory is built from code points to avoid shell encoding issues.
  $preferredSampleName = -join ([char[]](0x8054, 0x5408, 0x6cbb, 0x7597, 0x002d, 0x5171, 0x8bc6, 0x63a8, 0x8350, 0x002b, 0x53c2, 0x8003, 0x6587, 0x732e))
  $preferredSampleDir = Join-Path $WorkspaceRoot $preferredSampleName
  if (Test-Path -LiteralPath $preferredSampleDir) {
    $preferredPdf = Get-ChildItem -LiteralPath $preferredSampleDir -Filter "*.pdf" -File -ErrorAction SilentlyContinue |
      Sort-Object Length |
      Select-Object -First 1
    if ($null -ne $preferredPdf) {
      return $preferredPdf.FullName
    }
  }

  $sampleDir = Get-ChildItem -LiteralPath $WorkspaceRoot -Directory |
    Where-Object {
      @(Get-ChildItem -LiteralPath $_.FullName -Filter "*.pdf" -File -ErrorAction SilentlyContinue).Count -gt 0
    } |
    Sort-Object Name |
    Select-Object -First 1
  if ($null -eq $sampleDir) {
    throw "No sample PDF directory found under $WorkspaceRoot"
  }
  if (-not (Test-Path -LiteralPath $sampleDir.FullName)) {
    throw "Sample PDF directory not found: $($sampleDir.FullName)"
  }
  $pdf = Get-ChildItem -LiteralPath $sampleDir.FullName -Filter "*.pdf" -File |
    Sort-Object Length |
    Select-Object -First 1
  if ($null -eq $pdf) {
    throw "No PDF files found in $($sampleDir.FullName)"
  }
  return $pdf.FullName
}

function Start-ApiJob {
  param(
    [Parameter(Mandatory = $true)][string]$ProductRoot,
    [Parameter(Mandatory = $true)][string]$RuntimeDir,
    [Parameter(Mandatory = $true)][string]$WorkspaceRoot
  )

  return Start-Job -ScriptBlock {
    param($ProductRoot, $RuntimeDir, $WorkspaceRoot)

    $offlineAssetsRoot = "D:\RAG_OFFLINE_ASSETS"
    $modelScopeCache = Join-Path $offlineAssetsRoot ".cache\modelscope"

    Set-Location $ProductRoot
    $env:RAG_FUSION_DB_PATH = Join-Path $RuntimeDir "rag_fusion.sqlite3"
    $env:LIGHTRAG_WORKSPACE_RUNTIME_ROOT = Join-Path $RuntimeDir "lightrag-workspaces"
    $env:RAG_ANYTHING_ROOT = Join-Path $WorkspaceRoot "upstream\RAG-Anything"
    $env:LIGHTRAG_SERVER_ROOT = Join-Path $WorkspaceRoot "upstream\LightRAG"
    $env:LIGHTRAG_SERVER_EXECUTABLE = Join-Path $env:LIGHTRAG_SERVER_ROOT ".venv\Scripts\lightrag-server.exe"
    $env:RAG_FUSION_OFFLINE_ASSETS_ROOT = $offlineAssetsRoot
    $env:MINERU_MODEL_DIR = Join-Path $offlineAssetsRoot "models\mineru\MinerU2.5-Pro-2605-1.2B"
    $env:MODELSCOPE_CACHE = $modelScopeCache
    $env:MINERU_PIPELINE_MODEL_DIR = Join-Path $modelScopeCache "models\OpenDataLab\PDF-Extract-Kit-1___0"
    $env:HF_HOME = Join-Path $offlineAssetsRoot ".cache\huggingface"
    $env:MINERU_MODEL_SOURCE = "local"
    $env:MINERU_TOOLS_CONFIG_JSON = Join-Path $ProductRoot "runtime\mineru\mineru.json"
    $env:MINERU_BACKEND = "pipeline"
    $env:RAG_ANYTHING_PARSE_TIMEOUT_SECONDS = "1800"
    $env:FTLANG_SMALL_MODEL = Join-Path $offlineAssetsRoot "models\fast_langdetect\lid.176.ftz"
    $env:TIKTOKEN_CACHE_DIR = Join-Path $ProductRoot "runtime\tiktoken_cache"
    & ".\.venv\Scripts\python.exe" -m uvicorn rag_fusion_api.main:app --app-dir apps/api --host 127.0.0.1 --port 8081
  } -ArgumentList $ProductRoot, $RuntimeDir, $WorkspaceRoot
}

$ProductRoot = (Resolve-Path $ProductRoot).Path
$WorkspaceRoot = (Resolve-Path (Join-Path $ProductRoot "..")).Path
$RunId = Get-Date -Format "yyyyMMdd_HHmmss"
$RuntimeDir = Join-Path $ProductRoot "runtime\single_document_e2e_$RunId"
if ([string]::IsNullOrWhiteSpace($KnowledgeBaseId)) {
  $KnowledgeBaseId = "single-doc-e2e-$RunId"
}
if ([string]::IsNullOrWhiteSpace($SamplePdf)) {
  $SamplePdf = Select-SamplePdf -WorkspaceRoot $WorkspaceRoot
}
$SamplePdf = (Resolve-Path $SamplePdf).Path

$requiredPaths = @(
  (Join-Path $ProductRoot ".venv\Scripts\python.exe"),
  (Join-Path $WorkspaceRoot "upstream\LightRAG\.venv\Scripts\lightrag-server.exe"),
  (Join-Path $WorkspaceRoot "upstream\RAG-Anything"),
  (Join-Path $ProductRoot "runtime\tiktoken_cache\fb374d419588a4632f3f557e76b4b70aebbca790"),
  "D:\RAG_OFFLINE_ASSETS\.cache\modelscope\models\OpenDataLab\PDF-Extract-Kit-1___0",
  "D:\RAG_OFFLINE_ASSETS\models\fast_langdetect\lid.176.ftz"
)
foreach ($path in $requiredPaths) {
  if (-not (Test-Path -LiteralPath $path)) {
    throw "Required path not found: $path"
  }
}

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
$startedJobs = @()
$summary = [ordered]@{
  passed = $false
  runId = $RunId
  runtime = $RuntimeDir
  knowledgeBaseId = $KnowledgeBaseId
  samplePdf = $SamplePdf
  documentId = $null
  duplicate = $false
  profileFileType = $null
  recommendation = $null
  recommendationParser = $null
  recommendationParseMethod = $null
  recommendationIndexingMode = $null
  uploadTaskStatus = $null
  uploadTaskElapsedSeconds = $null
  uploadTaskError = $null
  parseTaskStatus = $null
  parseTaskElapsedSeconds = $null
  parseTaskError = $null
  sourceBlockCount = 0
  sourceBlockTypeCounts = @{}
  tableBlockCount = 0
  traceableChunkCount = 0
  tableAssetCount = 0
  imageAssetCount = 0
  indexTaskId = $null
  indexTaskStatus = $null
  indexTaskElapsedSeconds = $null
  indexTaskError = $null
  indexFinalStatus = $null
  indexPolls = @()
  queryCitationCount = 0
  citationSourceTraceable = $false
  citationSourceBlockCount = 0
  citationSourceAssetCount = 0
  citationSourceTableAssetCount = 0
  citationSourcePageIdx = $null
  error = $null
}

try {
  if (-not (Test-HttpOk "$ApiBaseUrl/health")) {
    $apiJob = Start-ApiJob -ProductRoot $ProductRoot -RuntimeDir $RuntimeDir -WorkspaceRoot $WorkspaceRoot
    $startedJobs += $apiJob
    Wait-HttpOk "$ApiBaseUrl/health" -TimeoutSeconds 120
  }

  Invoke-Json -Uri "$ApiBaseUrl/v1/knowledge-bases" -Method "POST" -Body @{
    id = $KnowledgeBaseId
    name = $KnowledgeBaseId
    description = "single document ingestion e2e"
  } | Out-Null

  $upload = Invoke-MultipartFile `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/ingestion/uploads" `
    -FilePath $SamplePdf `
    -TimeoutSec 180
  $summary.documentId = $upload.document_id
  $summary.duplicate = [bool]$upload.duplicate
  $summary.profileFileType = $upload.profile.file_type
  $summary.recommendation = $upload.recommendation
  $summary.recommendationParser = $upload.recommendation.parser
  $summary.recommendationParseMethod = $upload.recommendation.parse_method
  $summary.recommendationIndexingMode = $upload.recommendation.indexing_mode
  $summary.uploadTaskStatus = $upload.task.status
  $summary.uploadTaskElapsedSeconds = $upload.task.elapsed_seconds
  $summary.uploadTaskError = $upload.task.error

  if ($upload.duplicate) {
    throw "Upload returned duplicate for fresh e2e knowledge base"
  }
  if ([string]::IsNullOrWhiteSpace($summary.documentId)) {
    throw "Upload did not return document_id"
  }
  if ($summary.profileFileType -ne "pdf") {
    throw "Upload profile did not identify the sample as pdf"
  }
  if (
    [string]::IsNullOrWhiteSpace($summary.recommendationParser) -or
    [string]::IsNullOrWhiteSpace($summary.recommendationParseMethod) -or
    [string]::IsNullOrWhiteSpace($summary.recommendationIndexingMode)
  ) {
    throw "Upload recommendation is missing required fields"
  }
  $recommendationFields = @($upload.recommendation.PSObject.Properties.Name)
  if ($recommendationFields -contains "fallback" -or $recommendationFields -contains "alternatives") {
    throw "Upload recommendation must be unique and must not expose fallback alternatives"
  }

  $preview = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/documents/$($summary.documentId)/parse-preview" `
    -Method "POST" `
    -TimeoutSec 1800
  $summary.parseTaskStatus = $preview.task.status
  $summary.parseTaskElapsedSeconds = $preview.task.elapsed_seconds
  $summary.parseTaskError = $preview.task.error
  $summary.sourceBlockCount = @($preview.source_blocks).Count
  $summary.traceableChunkCount = @($preview.traceable_chunks).Count
  $summary.tableAssetCount = @($preview.assets | Where-Object { $_.asset_type -eq "table" }).Count
  $summary.imageAssetCount = @($preview.assets | Where-Object { $_.asset_type -eq "image" }).Count
  if ($preview.status -ne "preview_ready") {
    throw "Parse preview did not succeed: $($preview.task.error)"
  }
  if ($null -eq $preview.task.elapsed_seconds) {
    throw "Parse preview task did not include elapsed_seconds"
  }
  if ($summary.sourceBlockCount -lt 1 -or $summary.traceableChunkCount -lt 1) {
    throw "Parse preview did not produce source blocks and traceable chunks"
  }

  $sourceBlocks = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/documents/$($summary.documentId)/source-blocks" `
    -TimeoutSec 60
  $summary.sourceBlockCount = @($sourceBlocks).Count
  if ($summary.sourceBlockCount -lt 1) {
    throw "Source blocks endpoint returned no blocks"
  }
  $sourceBlockTypeCounts = @{}
  foreach ($block in @($sourceBlocks)) {
    $blockType = [string]$block.block_type
    if ([string]::IsNullOrWhiteSpace($blockType)) {
      $blockType = "unknown"
    }
    if (-not $sourceBlockTypeCounts.ContainsKey($blockType)) {
      $sourceBlockTypeCounts[$blockType] = 0
    }
    $sourceBlockTypeCounts[$blockType] += 1
  }
  $summary.sourceBlockTypeCounts = $sourceBlockTypeCounts
  $summary.tableBlockCount = @($sourceBlocks | Where-Object { $_.block_type -eq "table" }).Count
  if ($summary.tableBlockCount -gt 0 -and $summary.tableAssetCount -lt 1) {
    throw "Table source blocks were found but no table assets were preserved"
  }

  $chunks = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/documents/$($summary.documentId)/chunks" `
    -TimeoutSec 60
  $missingSourceChunks = @($chunks | Where-Object { $null -eq $_.source_block_ids -or @($_.source_block_ids).Count -lt 1 })
  if ($missingSourceChunks.Count -gt 0) {
    throw "Some traceable chunks are missing source_block_ids"
  }

  $confirm = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/documents/$($summary.documentId)/confirm-index" `
    -Method "POST" `
    -Body @{ replace_existing = $false } `
    -TimeoutSec 180
  $summary.indexTaskId = $confirm.task.task_id
  $summary.indexTaskStatus = $confirm.task.status
  $summary.indexTaskElapsedSeconds = $confirm.task.elapsed_seconds
  $summary.indexTaskError = $confirm.task.error
  if ([string]::IsNullOrWhiteSpace($summary.indexTaskId)) {
    throw "Confirm index did not return task id"
  }
  if ($null -eq $confirm.task.elapsed_seconds) {
    throw "Confirm index task did not include elapsed_seconds"
  }

  $polls = @()
  for ($i = 0; $i -lt $MaxIndexPolls; $i++) {
    Start-Sleep -Seconds $PollSeconds
    $task = Invoke-Json `
      -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/tasks/$($summary.indexTaskId)" `
      -TimeoutSec 30
    $polls += [pscustomobject]@{
      poll = $i
      status = $task.status
      total = $task.total_count
      elapsed_seconds = $task.elapsed_seconds
      error = $task.error
    }
    if ($task.status -match "PROCESSED|processed|completed|COMPLETED|failed|FAILED") {
      break
    }
  }
  $summary.indexPolls = $polls
  $summary.indexFinalStatus = $polls[-1].status
  if ($summary.indexFinalStatus -notmatch "PROCESSED|processed|completed|COMPLETED") {
    throw "Indexing did not complete. Final status: $($summary.indexFinalStatus)"
  }

  $query = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/query" `
    -Method "POST" `
    -Body @{
      question = $Question
      mode = "hybrid"
      top_k = 5
    } `
    -TimeoutSec 180
  $summary.queryCitationCount = @($query.citations).Count
  if ($summary.queryCitationCount -lt 1) {
    throw "Query returned no citations"
  }
  $citation = @($query.citations)[0]
  $citationId = $citation.citation_id
  if ([string]::IsNullOrWhiteSpace($citationId)) {
    $citationId = $citation.id
  }
  if ([string]::IsNullOrWhiteSpace($citationId)) {
    throw "Query citation did not include citation_id"
  }

  $source = Invoke-Json `
    -Uri "$ApiBaseUrl/v1/knowledge-bases/$KnowledgeBaseId/citations/$citationId/source" `
    -TimeoutSec 60
  $summary.citationSourceBlockCount = @($source.source_blocks).Count
  $summary.citationSourceAssetCount = @($source.assets).Count
  $summary.citationSourceTableAssetCount = @($source.assets | Where-Object { $_.asset_type -eq "table" }).Count
  $summary.citationSourcePageIdx = $source.preview.page_idx
  $summary.citationSourceTraceable = (
    $source.document_id -eq $summary.documentId -and
    $null -ne $source.chunk -and
    @($source.source_blocks).Count -gt 0
  )
  if (-not $summary.citationSourceTraceable) {
    throw "Citation source did not trace back to product chunk/source blocks"
  }
  if ($null -eq $source.preview.page_idx) {
    throw "Citation source did not return a preview page"
  }

  $summary.passed = $true
} catch {
  Update-ParseTaskSummary -Summary $summary -ApiBaseUrl $ApiBaseUrl -KnowledgeBaseId $KnowledgeBaseId
  $summary.error = $_.Exception.Message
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
