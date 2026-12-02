# Rebuild a single measured figure in installed desktop PowerPoint.
[CmdletBinding(DefaultParameterSetName = 'Build')]
param(
    [Parameter(Mandatory = $true)]
    [string]$PlanPath,
    [Parameter(Mandatory = $true, ParameterSetName = 'Build')]
    [string]$OutDir,
    [Parameter(Mandatory = $true, ParameterSetName = 'Validate')]
    [switch]$ValidateOnly
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

function Get-Option($Value, $Default) {
    if ($null -eq $Value) { return $Default }
    return $Value
}

function Get-LocalPath([string]$Path, [string]$Base) {
    if ([IO.Path]::IsPathRooted($Path)) { return [IO.Path]::GetFullPath($Path) }
    return [IO.Path]::GetFullPath((Join-Path $Base $Path))
}

function Assert-Text($Value, [string]$Label) {
    if ($Value -isnot [string] -or [string]::IsNullOrWhiteSpace($Value)) {
        throw "$Label must be nonempty text."
    }
}

function Get-Number($Value, [string]$Label, [double]$Min, [double]$Max) {
    # Windows PowerShell 5.1 may decode a fractional JSON number as Decimal.
    $numeric = $Value -is [int] -or $Value -is [long] -or $Value -is [double] -or $Value -is [decimal]
    if (-not $numeric -or [double]::IsNaN($Value) -or $Value -lt $Min -or $Value -gt $Max) {
        throw "$Label must be a number between $Min and $Max."
    }
    return [double]$Value
}

function Get-Box($Value, [string]$Label, [double]$Width, [double]$Height, [switch]$Pixels) {
    $sizeMinimum = if ($Pixels) { 1 } else { 0.001 }
    $x = Get-Number $Value.x "$Label.x" 0 $Width
    $y = Get-Number $Value.y "$Label.y" 0 $Height
    $w = Get-Number $Value.width "$Label.width" $sizeMinimum $Width
    $h = Get-Number $Value.height "$Label.height" $sizeMinimum $Height
    if ($x + $w -gt $Width -or $y + $h -gt $Height) { throw "$Label exceeds its canvas." }
    if (-not $Pixels) { return }
    foreach ($number in @($x, $y, $w, $h)) {
        if ($number -ne [math]::Truncate($number)) { throw "$Label requires integer pixels." }
    }
    return [Drawing.Rectangle]::new($x, $y, $w, $h)
}

function Get-Rgb([string]$Color, [string]$Label) {
    if ($Color -notmatch '^#[0-9a-fA-F]{6}$') { throw "$Label must be #RRGGBB." }
    $rgb = [Drawing.ColorTranslator]::FromHtml($Color)
    return [int]$rgb.R + 256 * [int]$rgb.G + 65536 * [int]$rgb.B
}

function Get-Style($Entry, [string]$Kind) {
    if ($null -ne $Entry.style -and $Entry.style -isnot [pscustomobject]) {
        throw "$($Entry.id).style must be an object."
    }
    $style = $Entry.style
    $fill = Get-Option $style.fill 'none'
    $stroke = Get-Option $style.stroke '#333333'
    if ($Kind -eq 'text' -and $null -eq $style.stroke) { $stroke = 'none' }
    $lineStyle = Get-Option $style.line_style 'solid'
    $align = Get-Option $style.align 'center'
    $font = Get-Option $style.font_family 'Arial'
    $eastAsianFont = Get-Option $style.font_family_east_asia $font
    $bold = Get-Option $style.font_bold $false
    if ($lineStyle -cnotin @('solid', 'dash') -or $align -cnotin @('left', 'center', 'right') -or
        $bold -isnot [bool]) { throw "$($Entry.id) has an unsupported line, alignment or font-weight option." }
    Assert-Text $font "$($Entry.id).font_family"
    Assert-Text $eastAsianFont "$($Entry.id).font_family_east_asia"
    return @{
        fill = if ($fill -ceq 'none') { $null } else { Get-Rgb $fill "$($Entry.id).fill" }
        stroke = if ($stroke -ceq 'none') { $null } else { Get-Rgb $stroke "$($Entry.id).stroke" }
        strokeWidth = Get-Number (Get-Option $style.stroke_width_pt 1) "$($Entry.id).stroke_width_pt" 0.01 100
        dash = @{solid = 1; dash = 4}[$lineStyle]  # msoLineSolid / msoLineDash
        align = @{left = 1; center = 2; right = 3}[$align]  # ppAlign
        font = $font
        eastAsianFont = $eastAsianFont
        fontSize = Get-Number (Get-Option $style.font_size_pt 12) "$($Entry.id).font_size_pt" 1 400
        textRgb = Get-Rgb (Get-Option $style.text_color '#222222') "$($Entry.id).text_color"
        bold = if ($bold) { -1 } else { 0 }  # MsoTriState
    }
}

function Assert-Evidence($Entry, [bool]$Required) {
    if ($null -ne $Entry.source) { Assert-Text $Entry.source "$($Entry.id).source" }
    if (-not $Required -and $null -eq $Entry.source -and $null -eq $Entry.status) { return }
    if ($Entry.status -cnotin @('concept', 'observed', 'inferred', 'hypothesis', 'disputed', 'uncertain')) {
        throw "$($Entry.id) needs an explicit, supported evidence status."
    }
    if ($Required -or $Entry.status -cne 'concept') { Assert-Text $Entry.source "$($Entry.id).source" }
}

function Get-InputImage([string]$Path, [hashtable]$Images) {
    if (-not $Images.ContainsKey($Path)) {
        $bitmap = [Drawing.Bitmap]::new($Path)
        try {
            $formats = @([Drawing.Imaging.ImageFormat]::Png.Guid, [Drawing.Imaging.ImageFormat]::Jpeg.Guid,
                [Drawing.Imaging.ImageFormat]::Bmp.Guid)
            if ($bitmap.RawFormat.Guid -notin $formats) { throw "Use a PNG, JPEG or BMP image: $Path" }
            $Images[$Path] = @{
                bitmap = $bitmap
                sha256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
            }
        }
        catch {
            $bitmap.Dispose()
            throw
        }
    }
    return $Images[$Path]
}

function Get-PixelHash([Drawing.Bitmap]$Bitmap, [Drawing.Rectangle]$Box) {
    # Decode each row to the same BGRA layout so file metadata and PNG re-encoding do not affect the comparison.
    $format = [Drawing.Imaging.PixelFormat]::Format32bppArgb
    $data = $Bitmap.LockBits($Box, [Drawing.Imaging.ImageLockMode]::ReadOnly, $format)
    try {
        $rowBytes = $Box.Width * 4
        $pixels = New-Object byte[] ($rowBytes * $Box.Height)
        for ($row = 0; $row -lt $Box.Height; $row++) {
            $address = [IntPtr]::Add($data.Scan0, ($row * $data.Stride))
            [Runtime.InteropServices.Marshal]::Copy($address, $pixels, ($row * $rowBytes), $rowBytes)
        }
        $sha = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($sha.ComputeHash($pixels)).Replace('-', '') }
        finally { $sha.Dispose() }
    }
    finally { $Bitmap.UnlockBits($data) }
}

function Set-NativeStyle($Shape, [hashtable]$Style, [string]$Kind, [string]$Text) {
    if ($Kind -ne 'connector') {
        if ($null -eq $Style.fill -or $Kind -eq 'polyline') { $Shape.Fill.Visible = 0 }
        else {
            $Shape.Fill.Solid()
            $Shape.Fill.ForeColor.RGB = $Style.fill
            $Shape.Fill.Transparency = 0
        }
    }
    if ($null -eq $Style.stroke) { $Shape.Line.Visible = 0 }
    else {
        $Shape.Line.Visible = -1
        $Shape.Line.ForeColor.RGB = $Style.stroke
        $Shape.Line.Transparency = 0
        $Shape.Line.Weight = [single]$Style.strokeWidth
        $Shape.Line.DashStyle = $Style.dash
    }
    if ($Text -ne '') {
        $frame = $Shape.TextFrame
        $frame.AutoSize = 0  # ppAutoSizeNone
        $frame.WordWrap = -1
        $frame.MarginLeft = 0
        $frame.MarginRight = 0
        $frame.MarginTop = 0
        $frame.MarginBottom = 0
        $frame.VerticalAnchor = 3  # msoAnchorMiddle
        $range = $frame.TextRange
        $range.Text = $Text -replace '\r\n|\n', ([string][char]13)
        $range.Font.Name = $Style.font
        $range.Font.NameFarEast = $Style.eastAsianFont
        $range.Font.Size = [single]$Style.fontSize
        $range.Font.Bold = $Style.bold
        $range.Font.Color.RGB = $Style.textRgb
        $range.ParagraphFormat.Alignment = $Style.align
    }
}

function Get-ConnectionSite($Shape, [string]$Side) {
    # For rectangle/round rectangle/picture: four sites. Ellipse adds one between each pair of sides.
    $count = [int]$Shape.ConnectionSiteCount
    if ($count -notin @(4, 8)) { throw "Unsupported native connection sites: $($Shape.Name) ($count)." }
    $offset = @{top = 0; left = 1; bottom = 2; right = 3}[$Side]
    return [int](1 + $offset * $count / 4)
}

function Confirm-EmbeddedPixels([string]$File, [hashtable]$Rasters) {
    if ($Rasters.Count -eq 0) { return }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead($File)
    try {
        $readXml = {
            param([string]$Name)
            $entry = $zip.GetEntry($Name)
            $reader = [IO.StreamReader]::new($entry.Open())
            try { return [xml]$reader.ReadToEnd() }
            finally { $reader.Dispose() }
        }
        $slide = & $readXml 'ppt/slides/slide1.xml'
        $rels = & $readXml 'ppt/slides/_rels/slide1.xml.rels'
        $ns = [Xml.XmlNamespaceManager]::new($slide.NameTable)
        $ns.AddNamespace('p', 'http://schemas.openxmlformats.org/presentationml/2006/main')
        $ns.AddNamespace('a', 'http://schemas.openxmlformats.org/drawingml/2006/main')
        $ns.AddNamespace('r', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships')
        $pictures = $slide.SelectNodes('/p:sld/p:cSld/p:spTree/p:pic', $ns)
        if ($pictures.Count -ne $Rasters.Count) { throw 'Embedded picture count changed on save.' }
        foreach ($picture in $pictures) {
            $id = $picture.SelectSingleNode('./p:nvPicPr/p:cNvPr/@name', $ns).Value
            $expected = $Rasters[$id]
            if ($null -eq $expected) { throw "Unexpected embedded picture: $id" }
            $relId = $picture.SelectSingleNode('./p:blipFill/a:blip/@r:embed', $ns).Value
            $target = $rels.Relationships.Relationship | Where-Object { $_.Id -ceq $relId }
            if ($null -eq $target -or $target.TargetMode -eq 'External') { throw "Picture is not embedded: $id" }
            $part = [Uri]::new([Uri]'https://package.invalid/ppt/slides/slide1.xml', $target.Target)
            $stream = $zip.GetEntry($part.AbsolutePath.TrimStart('/')).Open()
            $memory = [IO.MemoryStream]::new()
            try {
                $stream.CopyTo($memory)
                $memory.Position = 0
                $bitmap = [Drawing.Bitmap]::new($memory)
                try {
                    if ($bitmap.Width -ne $expected.crop.Width -or $bitmap.Height -ne $expected.crop.Height) {
                        throw "Embedded picture dimensions changed on save: $id"
                    }
                    $box = [Drawing.Rectangle]::new(0, 0, $bitmap.Width, $bitmap.Height)
                    if ((Get-PixelHash $bitmap $box) -ne $expected.pixel_sha256) {
                        throw "Embedded picture pixels changed on save: $id"
                    }
                }
                finally { $bitmap.Dispose() }
            }
            finally {
                $memory.Dispose()
                $stream.Dispose()
            }
        }
    }
    finally { $zip.Dispose() }
}

$cwd = (Get-Location).Path
$planFile = Get-LocalPath $PlanPath $cwd
$base = Split-Path -LiteralPath $planFile
$planBytes = [IO.File]::ReadAllBytes($planFile)
$plan = [Text.UTF8Encoding]::new($false, $true).GetString($planBytes).TrimStart([char]0xFEFF) | ConvertFrom-Json
$null = Get-Number $plan.schema_version 'schema_version' 1 1
Assert-Text $plan.reference 'reference'
if ($plan.objects -isnot [array] -or $plan.objects.Count -eq 0) { throw 'Specify a nonempty objects array.' }
if ($null -ne $plan.connectors -and $plan.connectors -isnot [array]) { throw 'connectors must be an array.' }

$images = @{}
$objects = @{}
$edges = @{}
$styles = @{}
$rasters = @{}
$autoShapes = @{rect = 1; rounded_rect = 5; ellipse = 9}  # MsoAutoShapeType
$refPath = Get-LocalPath $plan.reference $base
$stage = $null
$presentation = $null
try {
    $reference = Get-InputImage $refPath $images
    $w = $reference.bitmap.Width
    $h = $reference.bitmap.Height
    $null = Get-Number $plan.canvas.width_px 'canvas.width_px' $w $w
    $null = Get-Number $plan.canvas.height_px 'canvas.height_px' $h $h
    $slideWidth = Get-Number (Get-Option $plan.canvas.slide_width_pt 720) 'canvas.slide_width_pt' 72 4032
    $factor = $slideWidth / $w
    $slideHeight = Get-Number ($h * $factor) 'derived slide height in points' 72 4032
    $bg = Get-Rgb (Get-Option $plan.canvas.background_color '#FFFFFF') 'canvas.background_color'

    foreach ($entry in $plan.objects) {
        $id = $entry.id
        if ($id -isnot [string] -or $id -cnotmatch '^[A-Za-z][A-Za-z0-9_-]{0,63}$' -or $objects.ContainsKey($id)) {
            throw "Object ID must be safe and unique: $id"
        }
        $kind = $entry.type
        if ($kind -cnotin @('rect', 'rounded_rect', 'ellipse', 'text', 'raster', 'polyline', 'polygon')) {
            throw "Unsupported object type: $id"
        }
        $objects[$id] = $entry
        Assert-Evidence $entry ($kind -eq 'raster')
        if ($kind -eq 'text') { Assert-Text $entry.text "$id.text" }
        if ($null -ne $entry.text -and ($entry.text -isnot [string] -or $kind -in @('raster', 'polygon', 'polyline'))) {
            throw "$id does not accept this text. Use a separate text object for a picture or freeform label."
        }
        if ($kind -in @('polyline', 'polygon')) {
            $minimum = if ($kind -eq 'polygon') { 3 } else { 2 }
            if ($entry.points -isnot [array] -or $entry.points.Count -lt $minimum) {
                throw "$id needs at least $minimum coordinate pairs."
            }
            foreach ($point in $entry.points) {
                if ($point -isnot [array] -or $point.Count -ne 2) { throw "$id needs [x, y] points." }
                $null = Get-Number $point[0] "$id point x" 0 $w
                $null = Get-Number $point[1] "$id point y" 0 $h
            }
        }
        else { $null = Get-Box $entry $id $w $h }
        if ($kind -ne 'raster') {
            $styles[$id] = Get-Style $entry $kind
            continue
        }
        $imagePath = $refPath
        if ($null -ne $entry.image) {
            Assert-Text $entry.image "$id.image"
            $imagePath = Get-LocalPath $entry.image $base
        }
        $inputImage = Get-InputImage $imagePath $images
        $crop = Get-Box $entry.crop_px "$id.crop_px" $inputImage.bitmap.Width $inputImage.bitmap.Height -Pixels
        if ($inputImage.sha256 -eq $reference.sha256 -and $crop.Width -eq $w -and $crop.Height -eq $h) {
            throw "$id would embed the entire reference image."
        }
        if ([math]::Abs(($entry.width / $entry.height) / ($crop.Width / $crop.Height) - 1) -gt 0.000001) {
            throw "$id raster placement must preserve the crop aspect ratio."
        }
        if ($null -ne $entry.scale_bar_px) {
            $bar = Get-Box $entry.scale_bar_px "$id.scale_bar_px" $inputImage.bitmap.Width $inputImage.bitmap.Height -Pixels
            if (-not $crop.Contains($bar)) { throw "$id crop does not fully contain the original scale bar and label." }
        }
        $rasters[$id] = @{path = $imagePath; image = $inputImage; crop = $crop}
    }
    if ($objects.Count -eq $rasters.Count) { throw 'A single-figure rebuild needs native objects.' }

    foreach ($edge in $plan.connectors) {
        $id = $edge.id
        if ($id -isnot [string] -or $id -cnotmatch '^[A-Za-z][A-Za-z0-9_-]{0,63}$' -or
            $objects.ContainsKey($id) -or $edges.ContainsKey($id)) { throw "Connector ID must be safe and unique: $id" }
        Assert-Evidence $edge $true
        Assert-Text $edge.meaning "$id.meaning"
        foreach ($end in @($edge.from, $edge.to)) {
            if ($end.id -isnot [string] -or -not $objects.ContainsKey($end.id) -or
                $objects[$end.id].id -cne $end.id -or
                $objects[$end.id].type -cnotin @('rect','rounded_rect','ellipse','raster') -or
                $end.side -cnotin @('top', 'left', 'bottom', 'right')) {
                throw "$id needs two valid side anchors on shapes or picture panels."
            }
        }
        if ($edge.from.id -eq $edge.to.id -or (Get-Option $edge.arrow 'end') -cnotin @('none', 'end')) {
            throw "$id needs distinct targets and an end or none arrow."
        }
        $edges[$id] = $edge
        $styles[$id] = Get-Style $edge 'connector'
        if ($null -eq $styles[$id].stroke) { throw "$id needs a visible stroke." }
    }

    if ($ValidateOnly) {
        [pscustomobject]@{status = 'plan_validated'; objects = $objects.Count; connectors = $edges.Count; crops = $rasters.Count}
        return
    }

    $out = Get-LocalPath $OutDir $cwd
    $parent = Split-Path -LiteralPath $out
    if (Test-Path -LiteralPath $out) { throw "Use a new output directory: $out" }
    if (-not [IO.Directory]::Exists($parent)) { throw "Output parent directory does not exist: $parent" }
    $stageName = '.' + [IO.Path]::GetFileName($out) + '.staging-' + [guid]::NewGuid().ToString('N')
    $stage = Join-Path $parent $stageName
    $null = [IO.Directory]::CreateDirectory($stage)
    if ($rasters.Count -gt 0) { $null = [IO.Directory]::CreateDirectory((Join-Path $stage 'assets')) }
    $assetRecords = @()
    foreach ($entry in $plan.objects) {
        if ($entry.type -cne 'raster') { continue }
        $id = $entry.id
        $raster = $rasters[$id]
        $original = $raster.image.bitmap
        $raster.pixel_sha256 = Get-PixelHash $original $raster.crop
        $raster.asset = Join-Path $stage "assets\$id.png"
        $cropImage = $original.Clone($raster.crop, $original.PixelFormat)
        try { $cropImage.Save($raster.asset, [Drawing.Imaging.ImageFormat]::Png) }
        finally { $cropImage.Dispose() }
        $assetRecords += @{
            id = $id
            asset = "assets/$id.png"
            asset_sha256 = (Get-FileHash -LiteralPath $raster.asset -Algorithm SHA256).Hash
            pixel_sha256 = $raster.pixel_sha256
            image_path = $raster.path
            image_sha256 = $raster.image.sha256
            crop_px = $entry.crop_px
            scale_bar_px = $entry.scale_bar_px
            source = $entry.source
            status = $entry.status
        }
    }

    $powerpoint = New-Object -ComObject PowerPoint.Application
    $version = $powerpoint.Version
    $presentation = $powerpoint.Presentations.Add(0)  # msoFalse: no visible presentation window
    $presentation.PageSetup.SlideWidth = [single]$slideWidth
    $presentation.PageSetup.SlideHeight = [single]$slideHeight
    $slide = $presentation.Slides.Add(1, 12)  # ppLayoutBlank
    $slide.FollowMasterBackground = 0
    $slide.Background.Fill.Solid()
    $slide.Background.Fill.ForeColor.RGB = $bg
    $shapes = @{}
    foreach ($entry in $plan.objects) {
        $id = $entry.id
        $kind = $entry.type
        $x, $y, $width, $height = @($entry.x, $entry.y, $entry.width, $entry.height) | ForEach-Object { [single]($_ * $factor) }
        if ($kind -eq 'raster') {
            $shape = $slide.Shapes.AddPicture($rasters[$id].asset, 0, -1, $x, $y, $width, $height)
            $shape.LockAspectRatio = -1
        }
        else {
            if ($kind -eq 'text') { $shape = $slide.Shapes.AddTextbox(1, $x, $y, $width, $height) }
            elseif ($kind -in @('polyline', 'polygon')) {
                $points = $entry.points
                $first = $points[0]
                $form = $slide.Shapes.BuildFreeform(1, [single]($first[0] * $factor), [single]($first[1] * $factor))
                for ($index = 1; $index -lt $points.Count; $index++) {
                    $point = $points[$index]
                    $form.AddNodes(0, 0, [single]($point[0] * $factor), [single]($point[1] * $factor))
                }
                $last = $points[-1]
                if ($kind -eq 'polygon' -and ($first[0] -ne $last[0] -or $first[1] -ne $last[1])) {
                    $form.AddNodes(0, 0, [single]($first[0] * $factor), [single]($first[1] * $factor))
                }
                $shape = $form.ConvertToShape()
            }
            else { $shape = $slide.Shapes.AddShape($autoShapes[$kind], $x, $y, $width, $height) }
            Set-NativeStyle $shape $styles[$id] $kind $entry.text
        }
        $shape.Name = $id
        if ($entry.source) { $shape.AlternativeText = "$($entry.status) | $($entry.source)" }
        $shapes[$id] = $shape
    }
    foreach ($edge in $plan.connectors) {
        $from = $shapes[$edge.from.id]
        $to = $shapes[$edge.to.id]
        $fromSite = Get-ConnectionSite $from $edge.from.side
        $toSite = Get-ConnectionSite $to $edge.to.side
        $shape = $slide.Shapes.AddConnector(1, 0, 0, 1, 1)  # msoConnectorStraight
        $shape.Name = $edge.id
        $shape.AlternativeText = "$($edge.meaning) | $($edge.status) | $($edge.source)"
        $connection = $shape.ConnectorFormat
        $connection.BeginConnect($from, $fromSite)
        $connection.EndConnect($to, $toSite)
        Set-NativeStyle $shape $styles[$edge.id] 'connector' ''
        $shape.Line.BeginArrowheadStyle = 1  # msoArrowheadNone
        $shape.Line.EndArrowheadStyle = if ($edge.arrow -ceq 'none') { 1 } else { 2 }  # msoArrowheadTriangle
    }

    $pptx = Join-Path $stage 'figure.pptx'
    $presentation.SaveAs($pptx, 24, 0)  # ppSaveAsOpenXMLPresentation, no embedded fonts
    $presentation.Close()
    $presentation = $null
    Confirm-EmbeddedPixels $pptx $rasters

    $presentation = $powerpoint.Presentations.Open($pptx, -1, 0, 0)  # ReadOnly
    $slide = $presentation.Slides.Item(1)
    if ($presentation.Slides.Count -ne 1 -or $slide.Shapes.Count -ne ($objects.Count + $edges.Count)) {
        throw 'Unexpected slide or shape count on reopen.'
    }
    foreach ($edge in $plan.connectors) {
        $connection = $slide.Shapes.Item($edge.id).ConnectorFormat
        if ($connection.BeginConnected -ne -1 -or $connection.EndConnected -ne -1 -or
            $connection.BeginConnectedShape.Name -cne $edge.from.id -or
            $connection.EndConnectedShape.Name -cne $edge.to.id -or
            $connection.BeginConnectionSite -ne (Get-ConnectionSite $connection.BeginConnectedShape $edge.from.side) -or
            $connection.EndConnectionSite -ne (Get-ConnectionSite $connection.EndConnectedShape $edge.to.side)) {
            throw "Connector attachment changed on save: $($edge.id)"
        }
    }
    $previewWidth = [int][math]::Min($w, 1600)
    $previewHeight = [int][math]::Max(1, [math]::Round($h * $previewWidth / $w))
    $preview = Join-Path $stage 'preview.png'
    $slide.Export($preview, 'PNG', $previewWidth, $previewHeight)
    if (-not [IO.File]::Exists($preview)) { throw 'PowerPoint did not export the preview.' }
    $presentation.Close()
    $presentation = $null

    $hash = [Security.Cryptography.SHA256]::Create()
    try { $planHash = [BitConverter]::ToString($hash.ComputeHash($planBytes)).Replace('-', '') }
    finally { $hash.Dispose() }
    $manifest = [ordered]@{
        schema_version = 1
        tool = 'Microsoft PowerPoint COM'
        version = $version
        plan_path = $planFile
        plan_sha256 = $planHash
        reference_path = $refPath
        reference_sha256 = $reference.sha256
        canvas = @{width_px = $w; height_px = $h; slide_width_pt = $slideWidth; slide_height_pt = $slideHeight}
        objects = @($plan.objects | Select-Object id, type, source, status)
        connectors = @($plan.connectors | Select-Object id, from, to, meaning, source, status)
        raster_assets = $assetRecords
        pptx_sha256 = (Get-FileHash -LiteralPath $pptx -Algorithm SHA256).Hash
        preview_sha256 = (Get-FileHash -LiteralPath $preview -Algorithm SHA256).Hash
        checks = @('native_reopen', 'counts', 'connector_attachments', 'embedded_crop_pixels')
    }
    $json = ConvertTo-Json $manifest -Depth 12
    [IO.File]::WriteAllText((Join-Path $stage 'manifest.json'), $json + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    [IO.Directory]::Move($stage, $out)
    $stage = $null
    [pscustomobject]@{status = 'built'; directory = $out}
}
catch {
    if ($stage) { Write-Warning "Incomplete attempt kept at $stage" }
    throw
}
finally {
    if ($null -ne $presentation) {
        $presentation.Saved = -1
        $presentation.Close()
    }
    # Close only the presentation this invocation created or reopened.
    foreach ($image in $images.Values) { $image.bitmap.Dispose() }
}
