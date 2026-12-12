open System
open System.IO
open System.Text.Json
open Rocksmith2014.Common
open Rocksmith2014.Conversion
open Rocksmith2014.PSARC
open Rocksmith2014.XML

[<Literal>]
let UpstreamCommit = "b87c9a3afd31c40ade9685a9244e718e7581c0cb"

let private containsIgnoreCase (needle: string) (value: string) =
    value.Contains(needle, StringComparison.OrdinalIgnoreCase)

let private isInstrumentalSng (label: string) (path: string) =
    let name = Path.GetFileNameWithoutExtension(path)
    path.EndsWith(".sng", StringComparison.OrdinalIgnoreCase)
    && containsIgnoreCase $"_{label}" name
    && not (containsIgnoreCase "vocals" name)

let private isBassSng (path: string) = isInstrumentalSng "bass" path

let private inspectPackage (psarcPath: string) =
    use psarc = PSARC.OpenFile(psarcPath)
    let entries = psarc.Manifest |> List.sort
    let leadSng = entries |> List.filter (isInstrumentalSng "lead")
    let rhythmSng = entries |> List.filter (isInstrumentalSng "rhythm")
    let bassSng = entries |> List.filter isBassSng
    let manifests = entries |> List.filter (fun p -> p.EndsWith(".json", StringComparison.OrdinalIgnoreCase) && containsIgnoreCase "manifest" p)
    let audioWem = entries |> List.filter (fun p -> p.EndsWith(".wem", StringComparison.OrdinalIgnoreCase))
    let soundBanks = entries |> List.filter (fun p -> p.EndsWith(".bnk", StringComparison.OrdinalIgnoreCase))
    let xblocks = entries |> List.filter (fun p -> p.EndsWith(".xblock", StringComparison.OrdinalIgnoreCase))
    let albumArt = entries |> List.filter (fun p -> p.EndsWith(".dds", StringComparison.OrdinalIgnoreCase) && containsIgnoreCase "album" p)
    let payload =
        {| upstreamCommit = UpstreamCommit
           entryCount = entries.Length
           entries = entries
           leadSng = leadSng
           rhythmSng = rhythmSng
           bassSng = bassSng
           manifests = manifests
           audioWem = audioWem
           soundBanks = soundBanks
           xblocks = xblocks
           albumArt = albumArt |}
    Console.Out.Write(JsonSerializer.Serialize(payload))

let private extractRawPackage (psarcPath: string) (extractionDirectory: string) =
    Directory.CreateDirectory extractionDirectory |> ignore
    use psarc = PSARC.OpenFile(psarcPath)
    let entries = psarc.Manifest |> List.sort
    psarc.ExtractFiles(extractionDirectory).GetAwaiter().GetResult()
    let jsonFiles =
        Directory.GetFiles(extractionDirectory, "*.json", SearchOption.AllDirectories)
        |> Array.sort
    let sngFiles =
        Directory.GetFiles(extractionDirectory, "*.sng", SearchOption.AllDirectories)
        |> Array.sort
    let payload =
        {| upstreamCommit = UpstreamCommit
           extractedDirectory = extractionDirectory
           entryCount = entries.Length
           jsonFiles = jsonFiles
           sngFiles = sngFiles |}
    Console.Out.Write(JsonSerializer.Serialize(payload))

let private importPackage (psarcPath: string) (extractionDirectory: string) =
    Directory.CreateDirectory extractionDirectory |> ignore
    let platform = Platform.fromPackageFileName psarcPath
    use psarc = PSARC.OpenFile(psarcPath)

    let xblocks =
        psarc.Manifest
        |> List.filter (fun path -> path.EndsWith(".xblock", StringComparison.OrdinalIgnoreCase))

    if xblocks.Length <> 1 then
        failwith $"Expected exactly one xblock in selected PSARC, found {xblocks.Length}. Song packs are not supported."

    psarc.ExtractFiles(extractionDirectory).GetAwaiter().GetResult()

    let bassSngPaths =
        Directory.GetFiles(extractionDirectory, "*.sng", SearchOption.AllDirectories)
        |> Array.filter isBassSng

    if bassSngPaths.Length = 0 then
        failwith "Selected PSARC contains no Bass SNG arrangement."

    let bassXmlPaths =
        bassSngPaths
        |> Array.mapi (fun index sngPath ->
            let targetPath = Path.Combine(extractionDirectory, $"arr_bass_{index}_RS2.xml")
            ConvertInstrumental.sngFileToXml sngPath targetPath platform
            |> Async.RunSynchronously

            let xml = InstrumentalArrangement.Load(targetPath)
            xml.MetaData.Arrangement <- "Bass"
            xml.Save(targetPath)
            targetPath)

    let payload =
        {| upstreamCommit = UpstreamCommit
           extractedDirectory = extractionDirectory
           bassXmlPaths = bassXmlPaths |}

    Console.Out.Write(JsonSerializer.Serialize(payload))

// Separate adaptive intake command; preserve the legacy Bass import contract.
let private importCharts (psarcPath: string) (extractionDirectory: string) =
    Directory.CreateDirectory extractionDirectory |> ignore
    let platform = Platform.fromPackageFileName psarcPath
    use psarc = PSARC.OpenFile(psarcPath)
    let entries = psarc.Manifest
    let xblocks = entries |> List.filter (fun path -> path.EndsWith(".xblock", StringComparison.OrdinalIgnoreCase))
    if xblocks.Length <> 1 then
        failwith "Adaptive chart intake supports one song per package."
    // Refuse archive paths that could escape the fresh private directory.
    for path in entries do
        let normalized = path.Replace('\\', '/')
        if Path.IsPathRooted(normalized) || normalized.Contains(":") ||
           (normalized.Split('/') |> Array.exists (fun part -> part = "..")) then
            failwith "Unsafe archive entry path."
    psarc.ExtractFiles(extractionDirectory).GetAwaiter().GetResult()
    let paths = Directory.GetFiles(extractionDirectory, "*.sng", SearchOption.AllDirectories)
    let chartXmlPaths =
        [| "lead", "Lead"; "rhythm", "Rhythm"; "bass", "Bass" |]
        |> Array.collect (fun (role, label) ->
            let matches = paths |> Array.filter (isInstrumentalSng role)
            if matches.Length > 1 then
                failwith $"Ambiguous {label} arrangement; select a single chart first."
            matches |> Array.map (fun sngPath ->
                let targetPath = Path.Combine(extractionDirectory, $"arr_{role}_RS2.xml")
                ConvertInstrumental.sngFileToXml sngPath targetPath platform |> Async.RunSynchronously
                let xml = InstrumentalArrangement.Load(targetPath)
                xml.MetaData.Arrangement <- label
                xml.Save(targetPath)
                targetPath))
    if chartXmlPaths.Length = 0 then
        failwith "No supported instrumental charts."
    Console.Out.Write(JsonSerializer.Serialize(
        {| upstreamCommit = UpstreamCommit; chartXmlPaths = chartXmlPaths |}))

[<EntryPoint>]
let main argv =
    try
        if argv.Length = 2 && argv[0].Equals("inspect", StringComparison.OrdinalIgnoreCase) then
            inspectPackage (Path.GetFullPath argv[1])
            0
        elif argv.Length = 3 && argv[0].Equals("extract", StringComparison.OrdinalIgnoreCase) then
            extractRawPackage (Path.GetFullPath argv[1]) (Path.GetFullPath argv[2])
            0
        elif argv.Length = 3 && argv[0].Equals("charts", StringComparison.OrdinalIgnoreCase) then
            importCharts (Path.GetFullPath argv[1]) (Path.GetFullPath argv[2])
            0
        elif argv.Length = 2 then
            importPackage (Path.GetFullPath argv[0]) (Path.GetFullPath argv[1])
            0
        else
            eprintfn "Usage: RocksmithPsarcBridge <package.psarc> <extraction-directory> | RocksmithPsarcBridge inspect <package.psarc> | RocksmithPsarcBridge extract <package.psarc> <extraction-directory> | RocksmithPsarcBridge charts <package.psarc> <extraction-directory>"
            2
    with ex ->
        eprintfn "%s" ex.Message
        1
