# 在桌面创建 tinypix 快捷方式（带自定义图标）
# 用法：右键“使用 PowerShell 运行”，或   powershell -ExecutionPolicy Bypass -File create_shortcut.ps1
# 可选：创建前设置环境变量 TINYPIX_PYTHON 指向你要用的 pythonw.exe

$ErrorActionPreference = 'Stop'
$root   = $PSScriptRoot
$script = Join-Path $root 'tinypix.py'
$ico    = Join-Path $root 'tinypix.ico'

# 找 pythonw：环境变量 > 本机内置 > PATH
$pyw = $env:TINYPIX_PYTHON
if (-not $pyw) {
    $bundled = 'C:\Users\48609\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe'
    if (Test-Path $bundled) { $pyw = $bundled } else { $pyw = 'pythonw.exe' }
}

if (-not (Test-Path $script)) { throw "缺少脚本: $script" }
if (-not (Test-Path $ico))    { throw "缺少图标: $ico（先跑 python make_icon.py）" }

$desktop = [Environment]::GetFolderPath('Desktop')
$path = Join-Path $desktop 'tinypix 图片压缩.lnk'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($path)
$lnk.TargetPath       = $pyw
$lnk.Arguments        = '"' + $script + '" --gui'
$lnk.WorkingDirectory = $root
$lnk.IconLocation     = $ico + ',0'
$lnk.Description      = 'tinypix 图片批量压缩'
$lnk.WindowStyle      = 1
$lnk.Save()

$chk = $ws.CreateShortcut($path)
[pscustomobject]@{
    快捷方式 = $path
    目标     = $chk.TargetPath
    参数     = $chk.Arguments
    图标     = $chk.IconLocation
} | Format-List
