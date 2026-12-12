param(
    [Parameter(Mandatory=$true)][string]$Executable,
    [Parameter(Mandatory=$true)][string]$FactoryProject,
    [ValidateRange(1,300)][int]$TimeoutSeconds = 60
)
$ErrorActionPreference = "Stop"
$Exe = (Resolve-Path $Executable).Path
$Source = (Resolve-Path $FactoryProject).Path
if ((Split-Path $Exe -Leaf) -notin @("FL64.exe","FL.exe")) { throw "Supply an FL Studio executable" }
$Install = Split-Path $Exe
$Data = [IO.Path]::GetFullPath((Join-Path $Install "Data")) + [IO.Path]::DirectorySeparatorChar
if (-not $Source.StartsWith($Data,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetExtension($Source) -ne ".flp") {
    throw "This smoke test accepts only a trusted factory FLP under the supplied installation Data folder."
}
if (Get-Process FL64,FL -ErrorAction SilentlyContinue) { throw "FL Studio is already running; not interrupting the owner session." }
$Before = (Get-FileHash $Source -Algorithm SHA256).Hash
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ("adaptive-fl-smoke-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $Scratch | Out-Null
try {
    $Copy = Join-Path $Scratch "candidate.flp"
    Copy-Item -LiteralPath $Source -Destination $Copy
    $Output = Join-Path $Scratch "output"
    New-Item -ItemType Directory $Output | Out-Null
    $Process = Start-Process -FilePath $Exe -WorkingDirectory $Install -ArgumentList @("/R","/Ewav",('/O"'+$Output+'"'),('"'+$Copy+'"')) -PassThru
    if (-not $Process.WaitForExit($TimeoutSeconds*1000)) {
        # Terminate only our own launched render, never existing owner sessions.
        Stop-Process -Id $Process.Id -ErrorAction SilentlyContinue
        $Process.WaitForExit()
        throw "FL Studio render timed out"
    }
    if ($Process.ExitCode -ne 0) { throw "FL Studio render failed: $($Process.ExitCode)" }
    $Wavs = @(Get-ChildItem $Output -File -Filter *.wav)
    if ($Wavs.Count -ne 1) { throw "Expected one rendered WAV" }
    @"
import array,json,math,sys,wave
from pathlib import Path
p=Path(sys.argv[1])
with wave.open(str(p),"rb") as w:
    assert w.getsampwidth()==2 and w.getnchannels() in (1,2) and w.getnframes()>0
    n=w.getnframes(); rate=w.getframerate(); total=0; energy=0; peak=0
    while chunk:=w.readframes(8192):
        samples=array.array("h"); samples.frombytes(chunk)
        total+=len(samples); energy+=sum(s*s for s in samples)
        peak=max(peak,max(map(abs,samples)))
    assert total==n*w.getnchannels()
print(json.dumps(dict(status="PASS",sample_rate=rate,seconds=n/rate,peak=peak,
                      rms=math.sqrt(energy/total),non_silent=peak>0)))
"@ | python - $Wavs[0].FullName
    if ($LASTEXITCODE -ne 0) { throw "WAV verification failed" }
    if ((Get-FileHash $Source -Algorithm SHA256).Hash -ne $Before) { throw "Factory source changed" }
} finally {
    Remove-Item -LiteralPath $Scratch -Recurse -Force
}
