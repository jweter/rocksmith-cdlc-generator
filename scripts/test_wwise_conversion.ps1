param(
    [Parameter(Mandatory=$true)][string]$UpstreamCheckout,
    [Parameter(Mandatory=$true)][string]$WwiseConsole
)
$ErrorActionPreference = "Stop"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = "false"
$Pin = "4cf3325174e13f1dc5ce997e7663b2851c6afcce"
$Upstream = (Resolve-Path $UpstreamCheckout).Path
$Wwise = (Resolve-Path $WwiseConsole).Path
if ((Split-Path $Wwise -Leaf) -ne "WwiseConsole.exe") { throw "Supply WwiseConsole.exe" }
$Version = (Get-Item $Wwise).VersionInfo
if ($Version.ProductMajorPart -notin @(2019,2021,2022,2023)) { throw "Unsupported Wwise version" }
$Actual = git -C $Upstream rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $Actual -ne $Pin) { throw "Packager dependency checkout is not at the documented pin" }
$Changed = git -C $Upstream status --porcelain --untracked-files=no
if ($LASTEXITCODE -ne 0 -or $Changed) { throw "Tracked upstream files must be clean" }
$Dotnet = if ($env:ROCKSMITH_DOTNET) { (Resolve-Path $env:ROCKSMITH_DOTNET).Path } else { (Get-Command dotnet -ErrorAction Stop).Source }
$Scratch = Join-Path $Upstream ("samples/AdaptiveWwiseSmoke-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $Scratch | Out-Null
Push-Location $Scratch
try {
@"
<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework></PropertyGroup>
<ItemGroup><Compile Include="Program.fs"/><ProjectReference Include="../../src/Rocksmith2014.Audio/Rocksmith2014.Audio.fsproj"/></ItemGroup>
</Project>
"@ | Set-Content -Encoding UTF8 Smoke.fsproj
@"
open System.IO
open Rocksmith2014.Audio
[<EntryPoint>]
let main argv =
    Wwise.convertToWem (Some argv[0]) argv[1] |> Async.RunSynchronously |> ignore
    let copy = Path.Combine(Path.GetDirectoryName(argv[1]), "decoded.wem")
    File.Copy(Path.ChangeExtension(argv[1], "wem"), copy)
    Conversion.wemToWav copy
    0
"@ | Set-Content -Encoding UTF8 Program.fs
@"
import wave,math,struct
with wave.open("synthetic.wav","wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
    w.writeframes(b"".join(struct.pack("<hh",v,v) for i in range(44100*3) for v in [round(5000*math.sin(2*math.pi*220*i/44100)*min(1,i/440,(132300-i)/440))]))
"@ | python -
if ($LASTEXITCODE -ne 0) { throw "Synthetic WAV generation failed" }
& $Dotnet run --project Smoke.fsproj -c Release --runtime win-x64 -- $Wwise (Join-Path $Scratch "synthetic.wav")
if ($LASTEXITCODE -ne 0) { throw "Wwise conversion or readback failed" }
@"
import array,hashlib,json,math,struct,wave
from pathlib import Path
b=Path("synthetic.wem").read_bytes()
assert b[:4]==b"RIFF" and b[8:12]==b"WAVE" and len(b)>1000
assert struct.unpack_from("<I",b,4)[0]+8==len(b)
with wave.open("decoded.wav","rb") as w:
    print("decoded geometry",w.getnchannels(),w.getframerate(),w.getsampwidth(),flush=True)
    assert w.getnchannels()==2 and w.getframerate() in (22050,32000,44100,48000) and w.getsampwidth()==2
    seconds=w.getnframes()/w.getframerate()
    assert abs(seconds-3.0)<0.1
    samples=array.array("h"); samples.frombytes(w.readframes(w.getnframes()))
    rms=math.sqrt(sum(s*s for s in samples)/len(samples))
    assert 500<rms<10000
    left=samples[::2]
    crossings=sum(a<=0<b for a,b in zip(left,left[1:]))
    assert abs(crossings/seconds-220)<5
print(json.dumps(dict(status="PASS",wem_bytes=len(b),wem_sha256=hashlib.sha256(b).hexdigest(),decoded_seconds=seconds,decoded_rms=round(rms,2),frequency_hz=round(crossings/seconds,2))))
"@ | python -
if ($LASTEXITCODE -ne 0) { throw "Decoded synthetic audio validation failed" }
Write-Output "Wwise version: $($Version.ProductVersion)"
} finally {
    Pop-Location
    # Remove only the private directory created by this invocation.
    Remove-Item -LiteralPath $Scratch -Recurse -Force
}
