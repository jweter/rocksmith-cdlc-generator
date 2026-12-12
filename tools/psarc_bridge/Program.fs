open System
open System.IO
open System.Text.Json
open Rocksmith2014.Common
open Rocksmith2014.Common.Manifest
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

// PC Wwise banks store a chunked DIDX media table: one 12-byte row
// (media ID, offset, length) for the standard single-media song bank.
// Read just this bounded table; do not bring image-processing libraries
// into the inspection bridge or infer media from filenames/size alone.
let private singleMediaId (stream: Stream) =
    use reader = new BinaryReader(stream, System.Text.Encoding.ASCII, true)
    let mutable found = None
    while stream.Position < stream.Length do
        if stream.Length - stream.Position < 8L then failwith "Truncated bank chunk."
        let tag = System.Text.Encoding.ASCII.GetString(reader.ReadBytes(4))
        let size = int64 (reader.ReadUInt32())
        if size > stream.Length - stream.Position then failwith "Truncated bank payload."
        let finish = stream.Position + size
        if tag = "DIDX" then
            if size <> 12L || Option.isSome found then failwith "Expected one bank media ID."
            found <- Some(reader.ReadUInt32())
        stream.Position <- finish
    match found with
    | Some id -> id
    | None -> failwith "Missing DIDX media table."

let private extractBacking (psarcPath: string) (target: string) (role: string) =
    if not (psarcPath.EndsWith("_p.psarc", StringComparison.OrdinalIgnoreCase)) then
        failwith "Native backing supports PC packages only."
    if Directory.Exists(target) && Directory.GetFileSystemEntries(target).Length <> 0 then
        failwith "Backing extraction requires an empty private directory."
    Directory.CreateDirectory(target) |> ignore
    let platform = Platform.fromPackageFileName psarcPath
    use psarc = PSARC.OpenFile(psarcPath)
    let entries = psarc.Manifest
    let unique description candidates =
        match candidates with
        | [value] -> value
        | _ -> failwith $"Expected exactly one {description}."
    let named (filename: string) =
        entries |> List.filter (fun entry ->
            Path.GetFileName(entry).Equals(filename, StringComparison.OrdinalIgnoreCase))
    let xblock = entries |> List.filter (fun e -> e.EndsWith(".xblock", StringComparison.OrdinalIgnoreCase))
                         |> unique "song xblock"
    let key = Path.GetFileNameWithoutExtension(xblock)
    let chart = entries |> List.filter (isInstrumentalSng role) |> unique "selected role SNG"
    let manifestPath = named (Path.GetFileNameWithoutExtension(chart) + ".json") |> unique "role manifest"
    use stream = psarc.GetEntryStream(manifestPath).GetAwaiter().GetResult()
    let manifest = (Manifest.fromJsonStream stream).AsTask().GetAwaiter().GetResult()
    if manifest.Entries.Count <> 1 then failwith "Ambiguous arrangement manifest."
    let attrs = Manifest.getSingletonAttributes manifest
    let mainBank = $"song_{key}.bnk"
    if not (String.Equals(attrs.SongBank, mainBank, StringComparison.OrdinalIgnoreCase)) then
        failwith "Custom arrangement audio is not supported by this backing lane."
    let extractMedia bankName outputName =
        let bank = named bankName |> unique "sound bank"
        use bnk = psarc.GetEntryStream(bank).GetAwaiter().GetResult()
        let mediaId = singleMediaId bnk
        let media = named (string mediaId + ".wem") |> unique "bank media"
        let path = Path.Combine(target, outputName)
        psarc.InflateFile(media, path).GetAwaiter().GetResult()
        path
    let main = extractMedia mainBank "original.wem"
    let preview = extractMedia $"song_{key}_preview.bnk" "preview.wem"
    let coverEntry = named $"album_{key}_256.dds" |> unique "256px album art"
    let cover = Path.Combine(target, "cover.dds")
    psarc.InflateFile(coverEntry, cover).GetAwaiter().GetResult()
    let chartXml = Path.Combine(target, "source.xml")
    use sngStream = psarc.GetEntryStream(chart).GetAwaiter().GetResult()
    let sng = Rocksmith2014.SNG.SNG.fromStream sngStream platform |> Async.RunSynchronously
    let xml = ConvertInstrumental.sngToXml (Some attrs) sng
    xml.MetaData.Arrangement <- if role = "bass" then "Bass" elif role = "lead" then "Lead" else "Rhythm"
    xml.Save(chartXml)
    Console.Out.Write(JsonSerializer.Serialize(
        {| upstreamCommit = UpstreamCommit; main = main; preview = preview; cover = cover; chartXml = chartXml
           artist = attrs.ArtistName; title = attrs.SongName; album = attrs.AlbumName
           year = attrs.SongYear; songLength = attrs.SongLength; centOffset = attrs.CentOffset |}))

[<EntryPoint>]
let main argv =
    try
        if argv.Length = 2 && argv[0].Equals("inspect", StringComparison.OrdinalIgnoreCase) then
            inspectPackage (Path.GetFullPath argv[1])
            0
        elif argv.Length = 3 && argv[0].Equals("extract", StringComparison.OrdinalIgnoreCase) then
            extractRawPackage (Path.GetFullPath argv[1]) (Path.GetFullPath argv[2])
            0
        elif argv.Length = 4 && argv[0].Equals("backing", StringComparison.OrdinalIgnoreCase) then
            if not (List.contains argv[3] ["lead"; "rhythm"; "bass"]) then failwith "Unsupported role."
            extractBacking (Path.GetFullPath argv[1]) (Path.GetFullPath argv[2]) argv[3]
            0
        elif argv.Length = 3 && argv[0].Equals("charts", StringComparison.OrdinalIgnoreCase) then
            importCharts (Path.GetFullPath argv[1]) (Path.GetFullPath argv[2])
            0
        elif argv.Length = 2 then
            importPackage (Path.GetFullPath argv[0]) (Path.GetFullPath argv[1])
            0
        else
            eprintfn "Usage: RocksmithPsarcBridge <package.psarc> <extraction-directory> | RocksmithPsarcBridge inspect <package.psarc> | RocksmithPsarcBridge extract <package.psarc> <extraction-directory> | RocksmithPsarcBridge charts <package.psarc> <extraction-directory> | RocksmithPsarcBridge backing <package.psarc> <extraction-directory> <role>"
            2
    with ex ->
        eprintfn "%s" ex.Message
        1
