<#
.SYNOPSIS
    安装 TRI 企业根 CA，让 AI 客户端（DSH / Claude Code / CC Switch / Cursor 等
    Electron/Node 应用）信任 https://api.tri.local

.DESCRIPTION
    Electron/Node 应用自带 CA 包，不读 Windows 证书存储；只把证书导入
    “受信任的根证书颁发机构”往往不够，必须同时设置 NODE_EXTRA_CA_CERTS。
    本脚本会：
      1) 下载 CA 并用 SHA-256 指纹强校验；
      2) 导入 LocalMachine\Root 与 CurrentUser\Root；
      3) 导出“系统根 + 企业根”组合 PEM，供 curl/python/git 使用；
      4) 写入用户级和机器级环境变量；
      5) 自检 HTTPS。

.PARAMETER DryRun
    只下载并校验指纹，不修改证书存储和环境变量。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\install-ca-windows.ps1
    powershell -ExecutionPolicy Bypass -File .\install-ca-windows.ps1 -DryRun

.NOTES
    需要以管理员身份运行（写入 LocalMachine 证书存储和机器级环境变量）。
    安装后请完全退出 AI 客户端再重新打开。
#>
param(
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$CaUrl    = if ($env:TRI_CA_URL) { $env:TRI_CA_URL } else { 'https://api.tri.local/tri-ca.crt' }
$Expected = 'B430C84A27936BEE974CF646A22B8F7AA90ACFD24E963C6F4EC8813795C245EF'  # SHA-256

$InstallDir = Join-Path $env:ProgramData 'TRI'
$CaPath     = Join-Path $InstallDir 'tri-ca.crt'
$BundlePath = Join-Path $InstallDir 'tri-bundle.pem'

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "错误：$msg" -ForegroundColor Red; exit 1 }

# 管理员检查
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).
    IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $DryRun) { Fail '请以管理员身份运行 PowerShell（右键“以管理员身份运行”）' }

$tmp = Join-Path $env:TEMP ("tri-ca-" + [guid]::NewGuid().ToString('N') + '.crt')
try {
    Write-Step "下载 $CaUrl"
    # 此时系统尚未信任该证书，临时跳过 TLS 校验，随后用指纹强校验
    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    try {
        Invoke-WebRequest -Uri $CaUrl -OutFile $tmp -UseBasicParsing -TimeoutSec 30
    } finally {
        [System.Net.ServicePointManager]::ServerCertificateValidationCallback = $null
    }

    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($tmp)
    $sha  = [System.Security.Cryptography.SHA256]::Create().ComputeHash($cert.RawData)
    $actual = ($sha | ForEach-Object { $_.ToString('X2') }) -join ''
    if ($actual -ne $Expected) { Fail "证书指纹不匹配（期望 $Expected，实际 $actual），已中止" }
    Write-Step "指纹校验通过：$($actual.Substring(0,16))…"

    if ($DryRun) {
        Write-Step "dry-run：证书有效，未修改系统"
        Write-Host ("主题：" + $cert.Subject)
        Write-Host ("有效期：" + $cert.NotBefore + " ~ " + $cert.NotAfter)
        return
    }

    if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null }
    Copy-Item $tmp $CaPath -Force

    Write-Step "导入证书存储（LocalMachine\Root + CurrentUser\Root）"
    certutil -addstore -f Root $CaPath | Out-Null
    certutil -user -addstore Root $CaPath | Out-Null

    Write-Step "导出组合信任包 $BundlePath（系统根 + 企业根）"
    $store = New-Object System.Security.Cryptography.X509Certificates.X509Store('Root', 'LocalMachine')
    $store.Open('ReadOnly')
    $pem = New-Object System.Text.StringBuilder
    foreach ($c in $store.Certificates) {
        [void]$pem.AppendLine('# ' + $c.Subject)
        [void]$pem.AppendLine('-----BEGIN CERTIFICATE-----')
        [void]$pem.AppendLine([Convert]::ToBase64String($c.RawData, 'InsertLineBreaks'))
        [void]$pem.AppendLine('-----END CERTIFICATE-----')
    }
    $store.Close()
    [System.IO.File]::WriteAllText($BundlePath, $pem.ToString(), (New-Object System.Text.UTF8Encoding($false)))

    Write-Step "设置环境变量（当前用户 + 本机）"
    $vars = @{
        NODE_EXTRA_CA_CERTS = $CaPath       # Node/Electron：附加信任，最安全
        SSL_CERT_FILE       = $BundlePath   # OpenSSL 系
        REQUESTS_CA_BUNDLE  = $BundlePath   # Python requests
        CURL_CA_BUNDLE      = $BundlePath
        GIT_SSL_CAINFO      = $BundlePath
        PIP_CERT            = $BundlePath
    }
    foreach ($k in $vars.Keys) {
        [Environment]::SetEnvironmentVariable($k, $vars[$k], 'User')
        [Environment]::SetEnvironmentVariable($k, $vars[$k], 'Machine')
        Write-Host ("    {0} = {1}" -f $k, $vars[$k])
    }

    Write-Step "自检"
    try {
        $r = Invoke-WebRequest -Uri 'https://api.tri.local/api/status' -UseBasicParsing -TimeoutSec 15
        Write-Step "HTTPS 访问 https://api.tri.local/api/status → $($r.StatusCode)"
    } catch {
        Write-Host "    自检失败：$($_.Exception.Message)" -ForegroundColor Yellow
        Write-Host "    检查 DNS（Resolve-DnsName api.tri.local 应为 172.16.50.122）、VPN 与防火墙" -ForegroundColor Yellow
    }

    Write-Step "完成。请完全退出 AI 客户端后重新打开（托盘图标也要退出）"
} finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
