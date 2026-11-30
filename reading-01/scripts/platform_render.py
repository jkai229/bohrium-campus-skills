"""Use a configured PDF renderer or hash-bound, full displayed MediaBox page images.

Page numbers start at 1. Widths and heights are PDF points after page rotation.
The raster must include the whole MediaBox in the same reading orientation as
the block coordinates. A CropBox raster or an extra rotation is not aligned.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PNM_TOKEN = re.compile(rb"(?:\s+|\#[^\r\n]*(?:\r\n|\r|\n))*([^\s#]+)")
MAX_RASTER_BYTES = 256 * 1024 * 1024


def add_render_args(parser):
    parser.add_argument("--render-tool", help="configured pdftoppm-compatible executable (or READING01_PDF_RENDER_TOOL)")
    parser.add_argument("--render-manifest", type=Path,
                        help="source-bound JSON of displayed MediaBox PNG/PGM pages (or READING01_RENDER_MANIFEST)")


def guard_output(output, *inputs, render_manifest=None):
    """Reserve source files, effective manifests and any existing page rasters they reference."""
    destination = Path(output).resolve()
    manifest = render_manifest or os.environ.get("READING01_RENDER_MANIFEST")
    if any(value and destination == Path(value).resolve() for value in (*inputs, manifest)):
        raise ValueError("choose an output path distinct from the PDF, layout and manifest inputs")
    if not manifest or not destination.exists():
        return
    manifest = Path(manifest)
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return  # Rendering reports unavailable inputs only when they are needed.
    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list):
        return
    for page in doc["pages"]:
        if not isinstance(page, dict):
            continue
        for key in ("png", "pgm"):
            if isinstance(page.get(key), str) and destination == (manifest.parent / page[key]).resolve():
                raise ValueError("output would overwrite a page raster listed in the render manifest")


def source_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def check_geometry(pixels, page_width, page_height):
    w, h = pixels
    if not (math.isfinite(page_width) and math.isfinite(page_height) and
            min(w, h, page_width, page_height) > 0):
        raise ValueError("invalid page dimensions")
    # Native rasters round each pixel size. Some PDF layout tools additionally
    # report the MediaBox dimensions as whole points, even with decimal text boxes.
    tolerance = page_width + page_height
    if float(page_width).is_integer() and float(page_height).is_integer():
        tolerance += w + h
    if abs(w * page_height - h * page_width) > tolerance:
        raise ValueError("raster aspect ratio differs from displayed MediaBox; check page, CropBox and rotation")


def pnm_header(data, magic):
    fields, offset = [], 0
    for _ in range(4):
        match = PNM_TOKEN.match(data, offset)
        if not match:
            raise ValueError("invalid PNM header")
        fields.append(match[1])
        offset = match.end()
    if fields[0] != magic or fields[3] != b"255" or data[offset:offset + 1] not in (b" ", b"\t", b"\r", b"\n"):
        raise ValueError("expected an 8-bit binary PGM (P5) or RGB PPM (P6) raster")
    offset += 2 if data[offset:offset + 2] == b"\r\n" else 1
    return int(fields[1]), int(fields[2]), offset


def read_pnm(data, magic):
    w, h, offset = pnm_header(data, magic)
    channels = 1 if magic == b"P5" else 3
    size = w * h * channels
    if min(w, h) <= 0 or size > MAX_RASTER_BYTES or len(data) - offset != size:
        raise ValueError("PNM dimensions do not match pixel data or exceed the raster limit")
    return Raster(w, h, 0 if channels == 1 else 2, memoryview(data)[offset:])


def png_chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(body, zlib.crc32(kind)))


def png_header(data):
    if (len(data) < 33 or not data.startswith(PNG_SIGNATURE) or
            data[8:16] != b"\0\0\0\rIHDR" or zlib.crc32(data[12:29]) != int.from_bytes(data[29:33], "big")):
        raise ValueError("invalid PNG header")
    return struct.unpack(">IIBBBBB", data[16:29])


def unfilter_row(row, prior, step, kind):
    if kind == 0:
        return
    if kind == 1:
        for x in range(step, len(row)):
            row[x] = (row[x] + row[x - step]) & 255
    elif kind == 2:
        for x in range(len(row)):
            row[x] = (row[x] + prior[x]) & 255
    elif kind in (3, 4):
        for x in range(len(row)):
            left = row[x - step] if x >= step else 0
            up = prior[x]
            if kind == 3:
                prediction = (left + up) // 2
            else:
                upper_left = prior[x - step] if x >= step else 0
                p = left + up - upper_left
                a, b, c = abs(p - left), abs(p - up), abs(p - upper_left)
                prediction = left if a <= b and a <= c else up if b <= c else upper_left
            row[x] = (row[x] + prediction) & 255
    else:
        raise ValueError("invalid PNG row filter")


def png_chunks(data):
    """Check complete chunk boundaries and CRCs, including for browser-only PNG formats."""
    offset = 33  # IHDR was validated by png_header.
    has_data = False
    while offset + 12 <= len(data):
        size, kind = struct.unpack(">I4s", data[offset:offset + 8])
        end = offset + 8 + size
        if end + 4 > len(data) or zlib.crc32(memoryview(data)[offset + 4:end]) != int.from_bytes(data[end:end + 4], "big"):
            raise ValueError("invalid PNG chunk or checksum")
        if kind == b"IDAT" and size:
            has_data = True
        if kind == b"IEND":
            if size or end + 4 != len(data) or not has_data:
                raise ValueError("invalid PNG end or missing pixel data")
            return
        yield kind, memoryview(data)[offset + 8:end]
        offset = end + 4
    raise ValueError("PNG is missing IEND")


def decode_png(data):
    w, h, depth, color, compression, filter_method, interlace = png_header(data)
    if depth != 8 or color not in CHANNELS or compression or filter_method or interlace:
        raise ValueError("pixel extraction requires noninterlaced 8-bit PNG or a PGM/renderer")
    channels = CHANNELS[color]
    stride = w * channels
    expected = (1 + stride) * h
    if min(w, h) <= 0 or expected > MAX_RASTER_BYTES:
        raise ValueError("PNG dimensions exceed the raster limit")
    compressed, metadata = bytearray(), []
    for kind, chunk in png_chunks(data):
        if kind == b"IDAT":
            compressed.extend(chunk)
        elif kind in (b"PLTE", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"pHYs"):
            metadata.append((kind, bytes(chunk)))
    decoder = zlib.decompressobj()
    try:
        scanlines = decoder.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError("invalid PNG compressed data") from exc
    if len(scanlines) != expected or not decoder.eof:
        raise ValueError("PNG pixel data does not match dimensions")
    pixels = bytearray(w * h * channels)
    prior = bytes(stride)
    for y in range(h):
        start = y * (stride + 1)
        row = bytearray(scanlines[start + 1:start + 1 + stride])
        unfilter_row(row, prior, channels, scanlines[start])
        pixels[y * stride:(y + 1) * stride] = row
        prior = row
    return Raster(w, h, color, memoryview(pixels), metadata)


class Raster:
    def __init__(self, width, height, color, pixels, metadata=()):
        self.width, self.height = width, height
        self.color, self.channels, self.pixels, self.metadata = color, CHANNELS[color], pixels, metadata

    def png(self, x0, y0, x1, y1):
        stride = self.width * self.channels
        compressor = zlib.compressobj()
        parts = []
        for y in range(y0, y1):
            left = y * stride + x0 * self.channels
            right = y * stride + x1 * self.channels
            parts.append(compressor.compress(b"\0" + self.pixels[left:right].tobytes()))
        parts.append(compressor.flush())
        header = struct.pack(">IIBBBBB", x1 - x0, y1 - y0, 8, self.color, 0, 0, 0)
        chunks = [PNG_SIGNATURE, png_chunk(b"IHDR", header)]
        chunks.extend(png_chunk(kind, body) for kind, body in self.metadata)
        chunks.extend((png_chunk(b"IDAT", b"".join(parts)), png_chunk(b"IEND", b"")))
        return b"".join(chunks)

    def crop(self, bbox, page_width, page_height):
        sx, sy = self.width / page_width, self.height / page_height
        l, t, r, b = bbox
        x0, y0 = max(0, math.floor((l - 2) * sx)), max(0, math.floor((t - 2) * sy))
        x1, y1 = min(self.width, math.ceil((r + 2) * sx)), min(self.height, math.ceil((b + 2) * sy))
        if x0 >= x1 or y0 >= y1:
            raise ValueError("equation bbox is empty or outside the page")
        actual = [round(x0 / sx, 4), round(y0 / sy, 4), round(x1 / sx, 4), round(y1 / sy, 4)]
        return self.png(x0, y0, x1, y1), actual, round(72 * (sx + sy) / 2, 2)

    def gray_rows(self):
        """Dark opaque ink against white; transparent marks must not become table rules."""
        meta = dict(self.metadata)
        palette = meta.get(b"PLTE", b"")
        alpha = meta.get(b"tRNS", b"")
        if self.color == 3:
            if len(palette) % 3 or not 3 <= len(palette) <= 768:
                raise ValueError("indexed PNG has an invalid palette")
            lookup = bytearray([255] * 256)
            for i in range(len(palette) // 3):
                opacity = alpha[i] if i < len(alpha) else 255
                value = max(palette[3 * i:3 * i + 3])
                lookup[i] = 255 - (255 - value) * opacity // 255
        stride = self.width * self.channels
        for y in range(self.height):
            row = self.pixels[y * stride:(y + 1) * stride].tobytes()
            if self.color == 0:
                yield row.replace(alpha[-1:], b"\xff") if len(alpha) == 2 else row
            elif self.color == 3:
                yield row.translate(lookup)
            else:
                pixels = zip(*(row[c::self.channels] for c in range(self.channels)))
                if self.color == 2:
                    transparent = struct.unpack(">3H", alpha) if len(alpha) == 6 else None
                    yield bytes(255 if p == transparent else max(p) for p in pixels)
                elif self.color == 4:
                    yield bytes(255 - (255 - g) * a // 255 for g, a in pixels)
                else:
                    yield bytes(255 - (255 - max(r, g, b)) * a // 255 for r, g, b, a in pixels)


def horizontal_segments(raster, page_width, page_height):
    check_geometry((raster.width, raster.height), page_width, page_height)
    sx, sy = page_width / raster.width, page_height / raster.height
    minimum = max(2, math.ceil(max(28, .055 * page_width) / sx))
    runs = re.compile(rb"[\x00-\xc0]{" + str(minimum).encode("ascii") + rb",}")
    pending, segments = [], []

    def finish(band):
        x0, x1, first, last = band
        if (last + 1 - first) * sy <= max(3, sy):
            segments.append((round(x0 * sx, 3), round(x1 * sx, 3), round((first + last + 1) * sy / 2, 3)))

    for y, row in enumerate(raster.gray_rows()):
        live = []
        for hit in runs.finditer(row):
            left, right = hit.span()
            prior = next((band for band in pending if max(abs(left - band[0]), abs(right - band[1])) * sx <= 2), None)
            if prior is None:
                live.append([left, right, y, y])
            else:
                pending.remove(prior)
                prior[3] = y
                live.append(prior)
        for band in pending:
            finish(band)
        pending = live
    for band in pending:
        finish(band)
    return sorted(segments, key=lambda span: (span[2], span[0]))


def read_horizontal_rules(pgm_file, page_width, page_height):
    """Return long, thin horizontal dark runs as (x0, x1, top) in displayed page points."""
    return horizontal_segments(read_pnm(Path(pgm_file).read_bytes(), b"P5"), page_width, page_height)


class PageRenderer:
    def __init__(self, pdf_path=None, *, source_sha256=None, render_tool=None, render_manifest=None):
        self.pdf_path = Path(pdf_path) if pdf_path is not None else None
        self.tool = render_tool or os.environ.get("READING01_PDF_RENDER_TOOL")
        manifest = render_manifest or os.environ.get("READING01_RENDER_MANIFEST")
        self.pages = {}
        if self.pdf_path is not None and (source_sha256 or manifest):
            digest = source_hash(self.pdf_path)
            if source_sha256 and digest != source_sha256:
                raise ValueError("original PDF does not match block JSON source_sha256")
            source_sha256 = digest
        if manifest:
            path = Path(manifest)
            doc = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not re.fullmatch(r"[0-9a-f]{64}", source_sha256 or "") or doc.get("source_sha256") != source_sha256:
                raise ValueError("render manifest must identify the same original PDF SHA-256")
            if not isinstance(doc.get("pages"), list):
                raise ValueError("render manifest requires a pages list")
            for page in doc["pages"]:
                number = page.get("page") if isinstance(page, dict) else None
                if type(number) is not int or number < 1 or number in self.pages or not (page.get("png") or page.get("pgm")):
                    raise ValueError("expected unique positive physical page numbers with a png or pgm")
                files = {key: path.parent / page[key] for key in ("png", "pgm") if page.get(key)}
                self.pages[number] = (float(page["width"]), float(page["height"]), files)

    def displayed_size_hint(self, number, width, height):
        """Confirm original/swapped page dimensions for a bbox export with displayed word coordinates.

        Return None when orientation is unknown. A conflicting source or raster
        raises an error. Never estimate new PDF point values from raster pixels.
        """
        if not (math.isfinite(width) and math.isfinite(height) and min(width, height) > 0):
            raise ValueError(f"page {number}: invalid PDF page dimensions")
        candidates = [(width, height)]
        if width != height:
            candidates.append((height, width))
        if number in self.pages:
            mw, mh, files = self.pages[number]
            matches = [(w, h) for w, h in candidates if abs(w - mw) <= .05 and abs(h - mh) <= .05]
            if matches:
                for form, path in files.items():
                    with path.open("rb") as stream:
                        if form == "png":
                            pixels = png_header(stream.read(33))[:2]
                        else:
                            pixels = pnm_header(stream.read(65536), b"P5")[:2]
                    check_geometry(pixels, mw, mh)
        elif self.tool and self.pdf_path is not None:
            # At 36 dpi each raster pixel spans two PDF points; allow one pixel
            # of final rounding. Near-square pages may fit both orientations.
            raster = read_pnm(self._run(number, 36, "pgm"), b"P5")
            matches = [(w, h) for w, h in candidates
                       if abs(w / 2 - raster.width) <= 1 and abs(h / 2 - raster.height) <= 1]
        else:
            return None
        if not matches:
            raise ValueError(f"page {number}: render dimensions conflict with both orientations of the PDF MediaBox")
        return matches[0] if len(matches) == 1 else None

    def _files(self, number, width, height):
        if number not in self.pages:
            return {}
        w, h, files = self.pages[number]
        # pdftohtml -xml emits integer page sizes even with -noroundcoord.
        whole_points = float(width).is_integer() and float(height).is_integer()
        tolerance = .9999 if whole_points else .05
        if not (math.isfinite(w) and math.isfinite(h) and w > 0 and h > 0 and
                abs(w - width) <= tolerance and abs(h - height) <= tolerance):
            raise ValueError(f"page {number}: manifest MediaBox dimensions differ from parsed coordinates")
        return files

    def _run(self, number, dpi, mode):
        if not self.tool or self.pdf_path is None:
            raise ValueError(f"page {number}: provide a source-bound full-page raster or a configured renderer and original PDF")
        case_work = Path("/app/work")
        with tempfile.TemporaryDirectory(dir=case_work if case_work.is_dir() else None) as tmp:
            out = Path(tmp) / "page"
            options = {"png": ["-png"], "pgm": ["-gray"], "ppm": []}[mode]
            cmd = [str(self.tool), "-f", str(number), "-l", str(number), "-singlefile", "-r", str(dpi),
                   *options, str(self.pdf_path.resolve()), str(out)]
            with tempfile.TemporaryFile() as errors:
                try:
                    process = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=errors, timeout=60)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(f"page {number}: PDF renderer timed out after 60 seconds") from exc
                if process.returncode:
                    errors.seek(0)
                    detail = errors.read(600).decode("utf-8", "replace").strip()
                    raise RuntimeError(f"page {number}: PDF renderer exited {process.returncode}: {detail}")
            return out.with_suffix("." + mode).read_bytes()

    def page_png(self, number, width, height, dpi=110):
        files = self._files(number, width, height)
        if "pgm" in files and "png" not in files:
            bitmap = read_pnm(files["pgm"].read_bytes(), b"P5")
            check_geometry((bitmap.width, bitmap.height), width, height)
            return bitmap.png(0, 0, bitmap.width, bitmap.height)
        data = files["png"].read_bytes() if "png" in files else self._run(number, dpi, "png")
        check_geometry(png_header(data)[:2], width, height)
        for _ in png_chunks(data):
            pass
        return data

    def bitmap(self, number, width, height, dpi=180):
        files = self._files(number, width, height)
        if "png" in files:
            bitmap = decode_png(files["png"].read_bytes())
        elif "pgm" in files:
            bitmap = read_pnm(files["pgm"].read_bytes(), b"P5")
        else:
            bitmap = read_pnm(self._run(number, dpi, "ppm"), b"P6")
        check_geometry((bitmap.width, bitmap.height), width, height)
        return bitmap

    def horizontal_rules(self, number, width, height):
        files = self._files(number, width, height)
        if "pgm" in files:
            return read_horizontal_rules(files["pgm"], width, height)
        if self.tool and self.pdf_path is not None:
            raster = read_pnm(self._run(number, 144, "pgm"), b"P5")
        elif "png" in files:
            raster = decode_png(files["png"].read_bytes())
        else:
            return []
        return horizontal_segments(raster, width, height)
