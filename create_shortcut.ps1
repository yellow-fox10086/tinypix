$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('Desktop')
$ico  = 'D:\dsh\imgpress\tinypix.ico'
$pyw  = 'C:\Users\48609\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe'
$script = 'D:\dsh\imgpress\tinypix.py'

if (-not (Test-Path $ico))   { throw "缺少图标文件: $ico" }
if (-not (Test-Path $pyw))   { throw "缺少 pythonw: $pyw" }
if (-not (Test-Path $script)){ throw "缺少脚本: $script" }

$path = Join-Path $desktop 'tinypix 图片压缩.lnk'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($path)
$lnk.TargetPath        = $pyw
$lnk.Arguments         = '"' + $script + '" --gui'
$lnk.WorkingDirectory  = 'D:\dsh\imgpress'
$lnk.IconLocation      = $ico + ',0'
$lnk.Description       = 'tinypix 图片批量压缩'
$lnk.WindowStyle       = 1
$lnk.Save()

# 回读校验
$chk = $ws.CreateShortcut($path)
[pscustomobject]@{
  快捷方式 = $path
  目标     = $chk.TargetPath
  参数     = $chk.Arguments
  工作目录 = $chk.WorkingDirectory
  图标     = $chk.IconLocation
  存在     = (Test-Path $path)
  大小     = (Get-Item $path).Length
} | Format-List
