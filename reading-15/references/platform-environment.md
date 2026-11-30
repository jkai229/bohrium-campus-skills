# Official case environment

The challenge's Resources page lists `scientific-python`, `official-deepseek-harness`, `browser-automation`, PDF text/render tools, OCR, LaTeX, office rendering and font discovery. Those labels do not specify Python/package versions or executable paths. The public ARMI repository currently contains only README.md and task.json; it does not supply the pinned image or environment/resources.yaml. Do not invent their contents or claim that the complete official image was tested locally.

At execution, read the actual case's `environment/resources.yaml`, `execution-contract` and `scientific-tools-provenance` resources. Resolve bundled paths relative to the manifest directory and use its preinstalled tool commands/APIs. Record the actual Python and relevant tool versions. The bundled graph helpers use Python 3.9+ standard library only. They do not require pip, npm, a virtual environment, Docker, Node, sharp, a graph database, a model API key or downloaded model weights. Do not install those to complete this case.

Run with the `scientific-python` interpreter declared by the actual resource configuration. In the following examples, `python3` means that interpreter; `<skill>` means the installed Skill directory, normally `/skills/weekly-skill`:

```bash
python3 <skill>/scripts/platform_runtime.py check --resources /actual/path/environment/resources.yaml --output /app/output/runtime-check.json
python3 <skill>/scripts/example.py --output-dir /app/work/interface-example
```

The example is synthetic and supplies no case answer. The check records the file's exact hash; it does not implement an incomplete YAML parser or treat a plan as an installed environment. If the actual manifest is absent, record that limit and check the available interpreter without `--resources`. Do not replace it with a fabricated official manifest.

## Graph previews

`kg.py export` creates editable SVG using the standard library. Use the supplied `browser-automation` tool to open this actual SVG and capture a PNG. A preinstalled Chromium executable can be used directly:

```bash
python3 <skill>/scripts/platform_runtime.py render --svg /app/output/graph/graph.svg --output /app/output/graph/graph.png --browser-executable /actual/preinstalled/chromium --report /app/output/graph/preview-report.json
```

Use the executable path from the real resource configuration. Do not paste the schematic path above into a command unchanged. Without that option the helper only checks common Chromium commands on PATH; it never searches host-specific app or browser-cache paths. It does not download a browser or bypass a sandbox requirement. If the official browser is available only through an API or a configured wrapper, use that interface directly rather than pretending the Chromium CLI helper covers it.

The CLI screenshot flags follow the [official Chrome Headless command-line reference](https://developer.chrome.com/docs/automation-and-testing/headless-cli). This reference documents invocation, not the presence/version of Chrome in the challenge image.

Inspect the actual resulting image. If the tool cannot render, retain SVG/GraphML/JSON, report `preview_unavailable` with the concrete error and a partial status where previews are required. A prior PNG or another machine's screenshot does not establish rendering in this run. The host Agent supplies scientific reading through the official harness; do not start a second model/harness or assume the submission computer is the evaluation image.
