#!/usr/bin/env python3
"""Builds Apicula *.msgpack.xz chipdbs without Docker or Gowin IDE install.

Fetches only the Gowin IDE device data layer (`IDE/share/device` and
`IDE/data/device`) from `pepijndevos/apicula:<tag>` via the Docker Hub v2
registry API, then runs `python -m apycula.chipdb_builder <dev> --skip-sdram`
for all supported devices in parallel.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

DEVICES = [
    "GW1N-1",
    "GW1N-2",
    "GW1N-4",
    "GW1N-9",
    "GW1N-9C",
    "GW1NS-4",
    "GW1NZ-1",
    "GW2A-18",
    "GW2A-18C",
    "GW5A-25A",
    "GW5AT-60B",
    "GW5AST-138C",
]

PREFIXES = (
    "usr/src/gowin/IDE/share/device/",
    "usr/src/gowin/IDE/data/device/",
)


def find_curl() -> str:
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        raise RuntimeError("'curl' executable not found in PATH")
    return curl


def curl_json(url: str, headers: list[str] | None = None) -> dict:
    cmd = [find_curl(), "-fsSL", "--http1.1", "--retry", "5", "--retry-delay", "2", "--retry-all-errors"]
    for h in headers or []:
        cmd.extend(["-H", h])
    cmd.append(url)
    out = subprocess.check_output(cmd)
    return json.loads(out.decode("utf-8"))


def find_gowin_layer(repo: str, tag: str) -> tuple[str, str]:
    tok = curl_json(
        f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    )["token"]
    auth_h = f"Authorization: Bearer {tok}"
    manifest = curl_json(
        f"https://registry-1.docker.io/v2/{repo}/manifests/{tag}",
        headers=[
            auth_h,
            "Accept: application/vnd.docker.distribution.manifest.v2+json",
        ],
    )
    config = curl_json(
        f"https://registry-1.docker.io/v2/{repo}/blobs/{manifest['config']['digest']}",
        headers=[auth_h],
    )
    non_empty = [h for h in config["history"] if not h.get("empty_layer")]
    layers = manifest["layers"]
    if len(non_empty) != len(layers):
        raise RuntimeError(f"Layer/history mismatch: {len(layers)} vs {len(non_empty)}")
    for layer, hist in zip(layers, non_empty):
        cmd_str = hist.get("created_by", "")
        if "gowin.tgz" in cmd_str or "cdn.gowinsemi.com" in cmd_str:
            return tok, layer["digest"]
    raise RuntimeError(f"Could not locate Gowin data layer in {repo}:{tag}")


def download_and_extract_gowin_data(repo: str, tag: str, gowin_dir: Path) -> None:
    marker = gowin_dir / ".ready"
    if marker.is_file():
        print(f"[gowin] Reusing cached device data in {gowin_dir}")
        return

    tok, digest = find_gowin_layer(repo, tag)
    layer_tgz = gowin_dir.parent / "gowin_layer.tar.gz"
    layer_tgz.parent.mkdir(parents=True, exist_ok=True)
    print(f"[gowin] Downloading layer {digest[:19]} from {repo}:{tag}...")
    subprocess.run(
        [
            find_curl(),
            "-fL",
            "--http1.1",
            "--retry",
            "5",
            "--retry-delay",
            "2",
            "--retry-all-errors",
            "-H",
            f"Authorization: Bearer {tok}",
            "-o",
            str(layer_tgz),
            f"https://registry-1.docker.io/v2/{repo}/blobs/{digest}",
        ],
        check=True,
    )

    if gowin_dir.exists():
        shutil.rmtree(gowin_dir)
    gowin_dir.mkdir(parents=True, exist_ok=True)

    print(f"[gowin] Extracting IDE/share/device and IDE/data/device -> {gowin_dir}")
    extracted = 0
    with tarfile.open(layer_tgz, "r:gz") as tar:
        for member in tar:
            rel = member.name.lstrip("./")
            if not rel.startswith(PREFIXES):
                continue
            sub_rel = rel[len("usr/src/gowin/") :]
            dest = gowin_dir / sub_rel
            if member.isdir():
                dest.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                dest.parent.mkdir(parents=True, exist_ok=True)
                src_f = tar.extractfile(member)
                if src_f is not None:
                    with src_f, dest.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    extracted += 1
    layer_tgz.unlink(missing_ok=True)
    if extracted == 0:
        raise RuntimeError("No Gowin device files extracted from Docker layer")
    marker.write_text(f"{repo}:{tag}\n", encoding="utf-8")
    print(f"[gowin] Extracted {extracted} device files")


def build_one(python_exe: Path, gowin_dir: Path, out_dir: Path, device: str) -> str:
    env = os.environ.copy()
    env["GOWINHOME"] = str(gowin_dir)
    out_file = out_dir / f"{device}.msgpack.xz"
    cmd = [
        str(python_exe),
        "-m",
        "apycula.chipdb_builder",
        device,
        "--skip-sdram",
        "-o",
        str(out_file),
    ]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not out_file.is_file():
        raise RuntimeError(
            f"chipdb_builder failed for {device} (rc={res.returncode}):\n"
            f"{res.stdout}\n{res.stderr}"
        )
    return f"{device}: {out_file.stat().st_size / 1024:.1f} KiB"


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Apicula *.msgpack.xz chipdbs")
    ap.add_argument("--python", type=Path, default=Path(sys.executable), help="Python with apycula installed")
    ap.add_argument("--gowin-image", default="pepijndevos/apicula")
    ap.add_argument("--gowin-tag", default="1.9.10.03")
    ap.add_argument("--gowin-dir", type=Path, default=Path("work/gowin"))
    ap.add_argument("--output-dir", type=Path, default=Path(".apicula-chipdb"))
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = ap.parse_args()

    gowin_dir = args.gowin_dir.resolve()
    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    download_and_extract_gowin_data(args.gowin_image, args.gowin_tag, gowin_dir)

    python_exe = Path(os.path.abspath(args.python))
    print(f"[apicula] Building {len(DEVICES)} chipdbs with {args.jobs} workers using {python_exe}...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = {
            pool.submit(build_one, python_exe, gowin_dir, out_dir, dev): dev
            for dev in DEVICES
        }
        for fut in concurrent.futures.as_completed(futs):
            print(f"[apicula]   OK {fut.result()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
