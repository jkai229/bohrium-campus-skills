#!/usr/bin/env python3
"""Inspect the supplied runtime and render with an already installed browser.

Standard library only. Never installs packages, downloads a browser, starts a
container, calls a model API, or searches personal browser profiles.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def save(path, value):
    if path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def browser_path(explicit=None):
    if explicit:
        candidate = shutil.which(str(explicit))
        return str(Path(candidate).resolve()) if candidate else None
    # PATH tools in the execution image only; no host-specific app/cache paths.
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        candidate = shutil.which(name)
        if candidate:
            return str(Path(candidate).resolve())
    return None


def inspect_runtime(resources=None, browser=None):
    manifest = {"status": "not_supplied", "interpretation": "Read the actual case environment/resources.yaml before selecting optional tools; no versions or paths are inferred from a resource label."}
    if resources:
        path = Path(resources).resolve()
        raw = path.read_bytes()
        raw.decode("utf-8")
        manifest = {"status": "readable", "path": str(path), "sha256": hashlib.sha256(raw).hexdigest(),
                    "interpretation": "This records the real supplied file, not a fabricated image manifest. The Agent reads its tool configuration; this helper does not pretend to parse arbitrary YAML."}
    executable = browser_path(browser)
    return {"schema_version": "platform-runtime-v1", "python_executable": sys.executable,
            "python_version": sys.version.split()[0], "core_compatible": sys.version_info >= (3, 9),
            "core_dependencies": "Python standard library only", "resources_manifest": manifest,
            "preview": {"available": bool(executable), "browser_executable": executable,
                        "official_resource": "browser-automation",
                        "limits": "A PATH lookup is not proof of the official image. Use the actual resource configuration; a tool/API-only browser can be used by the Agent directly."},
            "installs_or_downloads": False}


def svg_size(path):
    root = ET.parse(path).getroot()
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("Input must be an actual SVG document.")
    def length(value):
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*", value or "")
        return int(float(match.group(1)) + .5) if match else None
    width, height = length(root.get("width")), length(root.get("height"))
    if width is None or height is None:
        box = [float(x) for x in (root.get("viewBox") or "").replace(",", " ").split()]
        if len(box) != 4:
            raise ValueError("SVG needs numeric width/height or a four-value viewBox.")
        width, height = int(box[2] + .5), int(box[3] + .5)
    if not (1 <= width <= 8192 and 1 <= height <= 8192):
        raise ValueError("Preview dimensions must be 1..8192 px; export a smaller subgraph if needed.")
    return width, height


def png_size(path):
    data = Path(path).read_bytes()
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Browser did not produce a real PNG preview.")
    width, height = struct.unpack(">II", data[16:24])
    if not width or not height:
        raise ValueError("PNG preview has invalid dimensions.")
    return width, height


def render(svg, output, browser=None, timeout=45):
    svg, output = Path(svg).resolve(), Path(output).resolve()
    width, height = svg_size(svg)
    if output.suffix.lower() != ".png":
        raise ValueError("Preview output must end in .png.")
    if output == svg:
        raise ValueError("Preview cannot overwrite its source SVG.")
    executable = browser_path(browser)
    result = {"status": "unavailable", "svg": str(svg), "output": str(output),
              "source_sha256": hashlib.sha256(svg.read_bytes()).hexdigest(),
              "renderer": "preinstalled browser-automation Chromium", "browser_executable": executable,
              "installs_or_downloads": False}
    if not executable:
        result["reason"] = "No preinstalled Chromium executable resolved. Use the supplied browser-automation API/command directly, retain SVG and report preview unavailable; do not install another environment."
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="literature-graph-preview-") as folder:
            shot = Path(folder) / "preview.png"
            argv = [executable, "--headless", "--disable-gpu", "--hide-scrollbars",
                    "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
                    "--force-device-scale-factor=1", "--user-data-dir=" + str(Path(folder) / "profile"),
                    "--window-size=%d,%d" % (width, height), "--screenshot=" + str(shot), svg.as_uri()]
            run = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            result["exit_code"] = run.returncode
            if run.returncode or not shot.is_file():
                result.update(status="failed", reason="The preinstalled browser did not produce a preview.",
                              stderr=run.stderr[-3000:])
                return result
            dimensions = png_size(shot)
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(shot, output)
            result.update(status="rendered", png_dimensions=list(dimensions),
                          png_sha256=hashlib.sha256(output.read_bytes()).hexdigest())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result.update(status="failed", reason=str(exc))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Record the actual Python, supplied manifest and preinstalled renderer.")
    check.add_argument("--resources", type=Path)
    check.add_argument("--browser-executable")
    check.add_argument("--output", type=Path, required=True)
    preview = sub.add_parser("render", help="Render an actual SVG using the supplied image's browser only.")
    preview.add_argument("--svg", type=Path, required=True)
    preview.add_argument("--output", type=Path, required=True)
    preview.add_argument("--browser-executable")
    preview.add_argument("--report", type=Path, required=True)
    args = p.parse_args()
    try:
        if args.command == "check":
            result = inspect_runtime(args.resources, args.browser_executable)
            save(args.output, result)
            code = 0 if result["core_compatible"] else 2
        else:
            result = render(args.svg, args.output, args.browser_executable)
            save(args.report, result)
            code = 0 if result["status"] == "rendered" else 2
    except (OSError, ValueError, ET.ParseError) as exc:
        result = {"status": "error", "reason": str(exc), "installs_or_downloads": False}
        save(args.output if args.command == "check" else args.report, result)
        code = 2
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
