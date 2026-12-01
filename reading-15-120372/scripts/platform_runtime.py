#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""platform_runtime.py — 记录评测环境的实际运行时事实（不解析 YAML、不假装环境已装）。

用法:
  python3 platform_runtime.py check [--resources /path/to/resources.yaml] --output out.json

动作:
  1. 若 --resources 给出且文件存在，记录其绝对路径、字节数与 SHA256；
     不存在则记录 missing（不伪造官方 manifest）。
  2. 记录当前 Python 解释器（sys.executable）、版本、平台。
  3. 探测常见可用工具是否在 PATH（python3/pdftotext/pdftoppm/git/chromium 等），
     只报告「是否找到」，不推断版本号之外的配置。

定位：给评测留下「实际用了哪个解释器、resources 版本是什么」的可核验记录，
对应题面「不要发明环境内容」的诚实要求。仅依赖 Python 标准库。
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import sys


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("check")
    ap.add_argument("--resources")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    resources = None
    if args.resources:
        p = os.path.abspath(args.resources)
        if os.path.isfile(p):
            resources = {"path": p, "bytes": os.path.getsize(p),
                         "sha256": sha256_of(p)}
        else:
            resources = {"path": p, "status": "missing",
                         "note": "resources.yaml 未提供或路径不存在，不伪造其内容"}

    tools = {}
    for name in ("python3", "python", "pdftotext", "pdftoppm", "git", "chromium",
                 "chromium-browser", "google-chrome", "latex", "pdflatex"):
        tools[name] = shutil.which(name)

    report = {
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "platform": platform.platform(),
        "resources_yaml": resources,
        "tools_on_path": tools,
        "note": "仅记录事实；resources.yaml 内容由 Agent 按实际文件读取，本脚本不解析 YAML",
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
