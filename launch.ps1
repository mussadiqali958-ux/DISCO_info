$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $appFolder = Split-Path -Parent $MyInvocation.MyCommand.Path
    $stateFolder = Join-Path $env:LOCALAPPDATA 'DISCO Pilot'
    $runtimeFile = Join-Path $stateFolder 'runtime.txt'
    $candidates = @()
    if (Test-Path $runtimeFile) { $candidates += (Get-Content $runtimeFile -Raw).Trim() }
    $candidates += @(Get-ChildItem 'C:\Python27\ArcGIS10.*\python.exe' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    function Test-ArcGISPython([string]$executable) {
        $probe = New-Object System.Diagnostics.Process
        $probe.StartInfo.FileName = $executable
        $probe.StartInfo.Arguments = '-c "import arcpy, Tkinter"'
        $probe.StartInfo.UseShellExecute = $false
        $probe.StartInfo.CreateNoWindow = $true
        $probe.StartInfo.RedirectStandardOutput = $true
        $probe.StartInfo.RedirectStandardError = $true
        try {
            [void]$probe.Start()
            [void]$probe.StandardOutput.ReadToEnd()
            [void]$probe.StandardError.ReadToEnd()
            $probe.WaitForExit()
            return $probe.ExitCode -eq 0
        } catch { return $false }
        finally { $probe.Dispose() }
    }
    $pythonPath = $null
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            if (Test-ArcGISPython $candidate) { $pythonPath = $candidate; break }
        }
    }
    if (-not $pythonPath) {
        [System.Windows.Forms.MessageBox]::Show('Select the Python executable installed with ArcGIS Desktop 10.8, usually C:\Python27\ArcGIS10.8\python.exe. ArcMap can remain closed.', 'Choose ArcGIS Python') | Out-Null
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'Choose ArcGIS Desktop python.exe'
        $dialog.Filter = 'Python executable (python.exe)|python.exe'
        if ($dialog.ShowDialog() -ne 'OK') { exit 0 }
        $pythonPath = $dialog.FileName
        if (-not (Test-ArcGISPython $pythonPath)) { throw 'ArcGIS Python or a usable Desktop licence could not be loaded. Check ArcGIS Administrator and select the Python installed with ArcGIS Desktop.' }
    }
    New-Item -ItemType Directory -Path $stateFolder -Force | Out-Null
    [System.IO.File]::WriteAllText($runtimeFile, $pythonPath)
    $guiPython = Join-Path (Split-Path -Parent $pythonPath) 'pythonw.exe'
    if (-not (Test-Path $guiPython)) { $guiPython = $pythonPath }
    Start-Process -FilePath $guiPython -ArgumentList ('"' + (Join-Path $appFolder 'app.py') + '"') -WorkingDirectory $appFolder
} catch {
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'DISCO could not start') | Out-Null
    exit 1
}
