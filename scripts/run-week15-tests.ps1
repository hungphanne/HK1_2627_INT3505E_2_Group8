[CmdletBinding()]
param(
    [ValidateSet('all', 'demo', 'unit', 'core', 'moderation', 'foundation', 'relay', 'consumer', 'reliability', 'persistence')]
    [string]$Suite = 'demo',
    [ValidateRange(1024, 65533)][int]$Port = 18100,
    [string]$ReportRoot = (Join-Path $env:LOCALAPPDATA 'HotelGenie/week15-reports')
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install tests/week15-requirements.txt first.' }
$runId = [guid]::NewGuid().ToString('N').Substring(0, 10)
$reportDirectory = Join-Path $ReportRoot $runId
New-Item -ItemType Directory -Path $reportDirectory -Force | Out-Null
$environmentNames = @(
    'COMPOSE_FILE', 'COMPOSE_PROFILES', 'GATEWAY_PORT', 'AI_PROVIDER', 'PLACES_PROVIDER', 'DEMO_SEED',
    'HOTELGENIE_TEST_PROJECT', 'HOTELGENIE_TEST_ENV', 'HOTELGENIE_TEST_GATEWAY',
    'HOTELGENIE_TEST_PG_PORT', 'HOTELGENIE_TEST_REDIS_PORT', 'HOTELGENIE_TEST_REDIS_URL',
    'REDIS_CONNECT_TIMEOUT_SECONDS', 'REDIS_SOCKET_TIMEOUT_SECONDS', 'STREAM_CONSUMER_BLOCK_MS',
    'STREAM_MAX_ATTEMPTS', 'STREAM_RECLAIM_IDLE_MS', 'STREAM_RETRY_DELAYS_SECONDS',
    'STREAM_RECLAIM_INTERVAL_SECONDS', 'STREAM_HANDLER_TIMEOUT_MS', 'COVERAGE_FILE'
)
$savedEnvironment = @{}
foreach ($name in $environmentNames) { $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }

function Invoke-Checked([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed with exit code $LASTEXITCODE" }
}

function Invoke-Pytest([string]$Name, [string[]]$Files, [string[]]$Extra = @()) {
    $report = Join-Path $reportDirectory "$Name.xml"
    Invoke-Checked $python (@('-B', '-m', 'pytest', '-q', '-ra', '-p', 'no:cacheprovider', "--junitxml=$report") + $Extra + $Files)
    [xml]$results = Get-Content -LiteralPath $report -Raw
    if ($results.SelectNodes('//testcase[skipped]').Count -gt 0) { throw "$Name contains skipped tests; inspect $report" }
}

function Invoke-StackSuite([string]$Name) {
    $projectKind = $Name
    if ($Name -eq 'moderation') { $projectKind = 'mod' }
    if ($Name -eq 'persistence') { $projectKind = 'relay-persistence' }
    $project = "hotelgenie-phase2-$projectKind-$runId"
    $testEnv = Join-Path $reportDirectory "$project.env"
    $env:HOTELGENIE_TEST_PROJECT = $project
    $env:HOTELGENIE_TEST_ENV = $testEnv
    $env:HOTELGENIE_TEST_GATEWAY = "http://127.0.0.1:$Port"
    $env:GATEWAY_PORT = "$Port"
    $env:HOTELGENIE_TEST_PG_PORT = "$($Port + 1)"
    $env:HOTELGENIE_TEST_REDIS_PORT = "$($Port + 2)"
    $env:HOTELGENIE_TEST_REDIS_URL = "redis://127.0.0.1:$($Port + 2)/0"
    $env:COMPOSE_FILE = 'compose.yaml;tests/compose.outbox-relay.yaml'
    $compose = @('compose', '--env-file', $testEnv, '-p', $project)
    $profiles = @()
    if ($Name -eq 'moderation') { $profiles = @('--profile', 'moderation') }
    if ($Name -eq 'reliability') {
        $env:REDIS_CONNECT_TIMEOUT_SECONDS = '0.2'
        $env:REDIS_SOCKET_TIMEOUT_SECONDS = '0.2'
        $env:STREAM_CONSUMER_BLOCK_MS = '60'
        $env:STREAM_MAX_ATTEMPTS = '3'
        $env:STREAM_RECLAIM_IDLE_MS = '750'
        $env:STREAM_RETRY_DELAYS_SECONDS = '0.4,0.6'
        $env:STREAM_RECLAIM_INTERVAL_SECONDS = '0.05'
        $env:STREAM_HANDLER_TIMEOUT_MS = '200'
    }
    try {
        Invoke-Checked $python @('-B', 'scripts/init_local_env.py', '--output', $testEnv, '--gateway-port', "$Port")
        $startup = @('up', '--build', '-d', '--wait', '--wait-timeout', '150')
        if ($Name -eq 'foundation') { $startup += 'redis' }
        Invoke-Checked 'docker' ($compose + $profiles + $startup)
        switch ($Name) {
            'relay' { Invoke-Checked 'docker' ($compose + @('--profile', 'relay', 'build', 'booking-relay')) }
            'consumer' { Invoke-Checked 'docker' ($compose + @('--profile', 'relay', '--profile', 'consumer', 'build', 'booking-relay', 'booking-consumer')) }
            'reliability' { Invoke-Checked 'docker' ($compose + @('--profile', 'consumer', 'build', 'booking-consumer')) }
        }
        $files = @{
            core = @('tests/test_core_api.py', 'tests/test_review_api.py', 'tests/test_search_nearby_api.py')
            moderation = @('tests/test_ai_moderation.py', 'tests/test_review_moderation_integration.py')
            foundation = @('tests/test_redis_streams.py')
            relay = @('tests/test_outbox_relay.py')
            consumer = @('tests/test_booking_consumer.py')
            reliability = @('tests/test_stream_reliability.py')
            persistence = @('tests/test_redis_persistence.py')
        }
        Invoke-Pytest $Name $files[$Name]
        if ($Name -eq 'core') {
            Invoke-Checked 'npm.cmd' @('--prefix', 'tests/postman', 'run', 'check')
            foreach ($iteration in 1, 2) {
                $newmanReport = Join-Path $reportDirectory "newman-$iteration.json"
                Invoke-Checked 'npm.cmd' @('--prefix', 'tests/postman', 'test', '--', '--base-url', $env:HOTELGENIE_TEST_GATEWAY, '--report', $newmanReport)
            }
        }
    } finally {
        if (Test-Path -LiteralPath $testEnv) {
            & docker @compose --profile relay --profile consumer --profile moderation ps -a |
                Set-Content -Encoding utf8 (Join-Path $reportDirectory "$Name-compose.txt")
            # Never delete volumes; retain ENV privately so retained data remains usable.
            & docker @compose --profile relay --profile consumer --profile moderation down
            if ($LASTEXITCODE -ne 0) { throw "Cleanup failed for $project; ENV retained at $testEnv" }
        }
        foreach ($name in $environmentNames | Where-Object { $_ -like 'STREAM_*' -or $_ -like 'REDIS_*' }) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
    }
}

Push-Location $root
try {
    foreach ($name in $environmentNames) { [Environment]::SetEnvironmentVariable($name, $null, 'Process') }
    $env:AI_PROVIDER = 'fake'
    $env:PLACES_PROVIDER = 'seed'
    $env:DEMO_SEED = '1'
    $env:COVERAGE_FILE = Join-Path $reportDirectory '.coverage'
    git rev-parse HEAD | Set-Content -Encoding utf8 (Join-Path $reportDirectory 'baseline-sha.txt')
    switch ($Suite) {
        'all' { $selected = @('unit', 'core', 'moderation', 'foundation', 'relay', 'consumer', 'reliability', 'persistence') }
        'demo' { $selected = @('unit') }
        default { $selected = @($Suite) }
    }
    if ($selected -contains 'unit' -or $selected -contains 'core') {
        Invoke-Checked 'npm.cmd' @('--prefix', 'tests/postman', 'ci')
    }
    foreach ($selectedSuite in $selected) {
        if ($selectedSuite -eq 'unit') {
            Invoke-Checked $python @('-B', 'docs/contracts/validate_contracts.py')
            Invoke-Checked 'node' @('--test', 'tests/postman/generate-collection.test.cjs')
            Invoke-Pytest 'unit' @('tests/test_review_service.py', 'tests/test_ai_search.py', 'tests/test_ai_nearby.py', 'tests/test_ai_moderation.py', 'tests/test_ai_recommendations.py') @(
                '--cov=services/review-service/app', '--cov=services/ai-service/app', '--cov-branch',
                "--cov-report=json:$(Join-Path $reportDirectory 'coverage.json')", '--cov-report=term'
            )
        } else { Invoke-StackSuite $selectedSuite }
    }
    Write-Output "PASS. Reports: $reportDirectory (ENV files contain secrets; do not publish them)."
} finally {
    foreach ($name in $environmentNames) { [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process') }
    Pop-Location
}
