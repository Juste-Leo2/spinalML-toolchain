#!/usr/bin/env python3
"""Repackages a custom OSS CAD Suite archive for spinalML (Windows x64).

Combines:
  - Base archive (for up-to-date Yosys and runtime libs): e.g. 2026-12-12
  - Verilator archive (for SpinalHDL 1.15-compatible Verilator): e.g. 2026-09-06
  - Custom Apicula (via uv into the bundled Python site-packages)
  - Custom nextpnr-himbaechel binary (pre-built, e.g. via MSYS2 UCRT64 in CI)

Produces a .tgz archive with top-level `oss-cad-suite/` directory, ready to be
consumed by spinalML's installer.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

OSS_CAD_RELEASE_URL = (
    "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/"
    "{rel}/oss-cad-suite-windows-x64-{tag}.tgz"
)


def rel_to_tag(rel: str) -> str:
    return rel.replace("-", "")


def download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        print(f"[cache] Using existing {dest}")
        return
    print(f"[download] {url} -> {dest}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 spinalml-toolchain-builder"},
    )
    with urllib.request.urlopen(req) as resp, dest.open("wb") as f:
        shutil.copyfileobj(resp, f, length=1024 * 1024)


def extract_tgz(archive: Path, dest_dir: Path) -> Path:
    print(f"[extract] {archive.name} -> {dest_dir}")
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(path=dest_dir)
    suite_dir = dest_dir / "oss-cad-suite"
    if not suite_dir.is_dir():
        raise RuntimeError(f"Expected 'oss-cad-suite' directory inside {archive}")
    return suite_dir


def swap_verilator(base_suite: Path, verilator_suite: Path) -> None:
    print("[verilator] Replacing Verilator binaries and share/verilator...")
    base_bin = base_suite / "bin"
    veri_bin = verilator_suite / "bin"

    for old_item in base_bin.glob("verilator*"):
        if old_item.is_dir():
            shutil.rmtree(old_item)
        else:
            old_item.unlink()

    copied = 0
    for new_item in veri_bin.glob("verilator*"):
        target = base_bin / new_item.name
        if new_item.is_dir():
            shutil.copytree(new_item, target)
        else:
            shutil.copy2(new_item, target)
        copied += 1

    base_share = base_suite / "share" / "verilator"
    veri_share = verilator_suite / "share" / "verilator"
    if base_share.exists():
        shutil.rmtree(base_share)
    if not veri_share.is_dir():
        raise RuntimeError(f"Missing share/verilator in {verilator_suite}")
    shutil.copytree(veri_share, base_share)
    print(f"[verilator] Swapped {copied} bin/verilator* entries + share/verilator")


def find_bundled_python_site_packages(suite_dir: Path) -> Path:
    lib_dir = suite_dir / "lib"
    candidates = sorted(
        p for p in lib_dir.glob("python3.*") if p.is_dir() and (p / "site-packages").is_dir()
    )
    if not candidates:
        raise RuntimeError(f"Could not find python3.*/site-packages under {lib_dir}")
    return candidates[-1] / "site-packages"


def install_apicula(
    suite_dir: Path,
    apicula_repo: str,
    apicula_ref: str,
    apicula_chipdb_dir: Path | None = None,
) -> None:
    site_packages = find_bundled_python_site_packages(suite_dir)
    print(f"[apicula] Target site-packages: {site_packages}")

    # Preserve upstream *.msgpack.xz only as fallback when no custom chipdb dir is supplied.
    chipdb_backup = suite_dir.parent / "_apycula_msgpack_backup"
    if chipdb_backup.exists():
        shutil.rmtree(chipdb_backup)
    apycula_pkg_dir = site_packages / "apycula"
    if apicula_chipdb_dir is None and apycula_pkg_dir.is_dir():
        msgpacks = list(apycula_pkg_dir.glob("*.msgpack.xz"))
        if msgpacks:
            chipdb_backup.mkdir(parents=True, exist_ok=True)
            for mp in msgpacks:
                shutil.copy2(mp, chipdb_backup / mp.name)
            print(f"[apicula] Backed up {len(msgpacks)} upstream *.msgpack.xz chipdb files")

    # Remove existing apycula package & dist-info so no stale Python files remain.
    for stale in sorted(site_packages.iterdir()):
        if not stale.name.lower().startswith("apycula"):
            continue
        if stale.is_dir():
            shutil.rmtree(stale)
        elif stale.exists():
            stale.unlink()

    uv_bin = shutil.which("uv")
    if not uv_bin:
        raise RuntimeError("'uv' executable not found in PATH")

    pkg_spec = f"git+{apicula_repo}@{apicula_ref}"
    cmd = [
        uv_bin,
        "pip",
        "install",
        "--target",
        str(site_packages),
        "--no-deps",
        "--reinstall",
        pkg_spec,
    ]
    print(f"[apicula] Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)

    apycula_pkg_dir.mkdir(parents=True, exist_ok=True)
    if apicula_chipdb_dir is not None:
        if not apicula_chipdb_dir.is_dir():
            raise FileNotFoundError(f"Apicula chipdb directory not found: {apicula_chipdb_dir}")
        custom_msgpacks = sorted(apicula_chipdb_dir.glob("*.msgpack.xz"))
        if not custom_msgpacks:
            raise RuntimeError(f"No *.msgpack.xz files found in {apicula_chipdb_dir}")
        for mp in custom_msgpacks:
            shutil.copy2(mp, apycula_pkg_dir / mp.name)
        print(f"[apicula] Installed {len(custom_msgpacks)} custom *.msgpack.xz chipdb files from {apicula_chipdb_dir}")
    elif chipdb_backup.is_dir():
        restored = 0
        for mp in chipdb_backup.glob("*.msgpack.xz"):
            dest = apycula_pkg_dir / mp.name
            if not dest.exists():
                shutil.copy2(mp, dest)
                restored += 1
        shutil.rmtree(chipdb_backup, ignore_errors=True)
        print(f"[apicula] Restored {restored} upstream *.msgpack.xz chipdb files")

    if not (apycula_pkg_dir / "GW2A-18C.msgpack.xz").is_file():
        raise RuntimeError(f"Missing GW2A-18C.msgpack.xz in {apycula_pkg_dir}")


def resolve_nextpnr_chipdb_dir(nextpnr_bin: Path, explicit_dir: Path | None) -> Path:
    candidates = (
        [explicit_dir]
        if explicit_dir is not None
        else [
            nextpnr_bin.parent / "share" / "himbaechel" / "gowin",
            nextpnr_bin.parent.parent / "share" / "nextpnr" / "himbaechel" / "gowin",
        ]
    )
    for cand in candidates:
        if cand is not None and cand.is_dir() and list(cand.glob("chipdb-*.bin")):
            return cand
    raise FileNotFoundError(
        "Could not locate compiled Gowin chipdb-*.bin files; pass --nextpnr-chipdb-dir "
        f"(checked: {', '.join(str(c) for c in candidates if c is not None)})"
    )


def install_nextpnr(
    suite_dir: Path,
    nextpnr_bin: Path,
    nextpnr_chipdb_dir: Path | None = None,
) -> None:
    if not nextpnr_bin.is_file():
        raise FileNotFoundError(f"Custom nextpnr binary not found: {nextpnr_bin}")
    dest = suite_dir / "bin" / "nextpnr-himbaechel.exe"
    print(f"[nextpnr] Replacing {dest} <- {nextpnr_bin}")
    shutil.copy2(nextpnr_bin, dest)

    chipdb_src = resolve_nextpnr_chipdb_dir(nextpnr_bin, nextpnr_chipdb_dir)
    chipdb_dest = suite_dir / "share" / "nextpnr" / "himbaechel" / "gowin"
    chipdb_dest.mkdir(parents=True, exist_ok=True)
    for stale in chipdb_dest.glob("chipdb-*.bin"):
        stale.unlink()
    bins = sorted(chipdb_src.glob("chipdb-*.bin"))
    for bin_file in bins:
        shutil.copy2(bin_file, chipdb_dest / bin_file.name)
    print(f"[nextpnr] Installed {len(bins)} chipdb-*.bin files into {chipdb_dest}")


def run_smoke_tests(suite_dir: Path) -> None:
    print("[smoke] Verifying bundled tools...")
    env = os.environ.copy()
    bin_dir = str(suite_dir / "bin")
    lib_dir = str(suite_dir / "lib")
    env["PATH"] = f"{bin_dir}{os.pathsep}{lib_dir}{os.pathsep}{env.get('PATH', '')}"
    env["VERILATOR_ROOT"] = str(suite_dir / "share" / "verilator")
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)

    checks = [
        [str(suite_dir / "bin" / "yosys.exe"), "-V"],
        [str(suite_dir / "bin" / "verilator_bin.exe"), "--version"],
        [str(suite_dir / "bin" / "nextpnr-himbaechel.exe"), "--version"],
        [str(suite_dir / "bin" / "gowin_pack.exe"), "--help"],
    ]
    py_candidates = [
        suite_dir / "bin" / "python3.exe",
        suite_dir / "lib" / "python3.exe",
    ]
    py_exe = next((p for p in py_candidates if p.is_file()), None)
    if py_exe is not None:
        checks.append([str(py_exe), "-m", "apycula.gowin_pack", "--help"])
    for cmd in checks:
        print(f"[smoke] $ {' '.join(cmd)}")
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            print(res.stdout)
            print(res.stderr, file=sys.stderr)
            raise RuntimeError(f"Smoke test failed ({res.returncode}): {' '.join(cmd)}")
        first_line = (res.stdout or res.stderr).strip().splitlines()[0] if (res.stdout or res.stderr).strip() else "OK"
        print(f"[smoke]   -> {first_line}")

    # End-to-end GW2A-18C PnR + pack check to verify chipdb-*.bin and *.msgpack.xz compatibility.
    with tempfile.TemporaryDirectory(prefix="smoke_gw2a_") as tmp:
        tmp_dir = Path(tmp)
        synth_json = tmp_dir / "top.json"
        pnr_json = tmp_dir / "pnr.json"
        fs_out = tmp_dir / "top.fs"
        synth_json.write_text(
            json.dumps(
                {
                    "creator": "spinalml-toolchain-smoke",
                    "modules": {
                        "top": {
                            "attributes": {"top": "00000000000000000000000000000001"},
                            "ports": {},
                            "cells": {},
                            "netnames": {},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        pnr_cmd = [
            str(suite_dir / "bin" / "nextpnr-himbaechel.exe"),
            "--device",
            "GW2A-LV18PG256C8/I7",
            "--vopt",
            "family=GW2A-18C",
            "--json",
            str(synth_json),
            "--write",
            str(pnr_json),
        ]
        pack_cmd = [
            str(suite_dir / "bin" / "gowin_pack.exe"),
            "-d",
            "GW2A-18C",
            "-o",
            str(fs_out),
            str(pnr_json),
        ]
        for cmd in (pnr_cmd, pack_cmd):
            print(f"[smoke] $ {' '.join(cmd)}")
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if res.returncode != 0:
                print(res.stdout)
                print(res.stderr, file=sys.stderr)
                raise RuntimeError(f"GW2A smoke test failed ({res.returncode}): {' '.join(cmd)}")
        if not fs_out.is_file():
            raise RuntimeError("GW2A smoke test did not produce top.fs")
        print(f"[smoke]   -> GW2A-18C nextpnr + gowin_pack OK ({fs_out.stat().st_size} bytes)")


def pack_tgz(suite_dir: Path, output_tgz: Path) -> None:
    output_tgz.parent.mkdir(parents=True, exist_ok=True)
    print(f"[pack] Creating {output_tgz} (this may take a few minutes)...")
    with tarfile.open(output_tgz, "w:gz", compresslevel=6) as tar:
        tar.add(suite_dir, arcname="oss-cad-suite")
    size_mb = output_tgz.stat().st_size / (1024 * 1024)
    print(f"[pack] Done: {output_tgz} ({size_mb:.1f} MB)")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Repackage custom oss-cad-suite for spinalML (Windows x64)")
    ap.add_argument("--yosys-suite-rel", default="2026-12-12", help="Base oss-cad-suite release (for Yosys)")
    ap.add_argument("--verilator-suite-rel", default="2026-09-06", help="oss-cad-suite release for Verilator 5.0")
    ap.add_argument("--apicula-repo", default="https://github.com/Juste-Leo2/apicula.git")
    ap.add_argument("--apicula-ref", default="ddr3-clean")
    ap.add_argument(
        "--apicula-chipdb-dir",
        type=Path,
        default=None,
        help="Directory with pre-built Apicula *.msgpack.xz files matching apicula-ref",
    )
    ap.add_argument("--nextpnr-bin", type=Path, required=True, help="Path to built nextpnr-himbaechel.exe")
    ap.add_argument(
        "--nextpnr-chipdb-dir",
        type=Path,
        default=None,
        help="Directory with compiled Gowin chipdb-*.bin files matching nextpnr-bin",
    )
    ap.add_argument("--workdir", type=Path, default=Path("work"), help="Temporary working directory")
    ap.add_argument("--output", type=Path, default=Path("dist/oss-cad-suite-windows-x64-custom.tgz"))
    ap.add_argument("--skip-smoke", action="store_true", help="Skip tool smoke tests")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    work = args.workdir.resolve()
    downloads = work / "downloads"
    base_extract = work / "base"
    veri_extract = work / "verilator"

    for d in (base_extract, veri_extract):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    yosys_tag = rel_to_tag(args.yosys_suite_rel)
    veri_tag = rel_to_tag(args.verilator_suite_rel)

    base_tgz = downloads / f"oss-cad-suite-windows-x64-{yosys_tag}.tgz"
    veri_tgz = downloads / f"oss-cad-suite-windows-x64-{veri_tag}.tgz"

    download_file(OSS_CAD_RELEASE_URL.format(rel=args.yosys_suite_rel, tag=yosys_tag), base_tgz)
    download_file(OSS_CAD_RELEASE_URL.format(rel=args.verilator_suite_rel, tag=veri_tag), veri_tgz)

    base_suite = extract_tgz(base_tgz, base_extract)
    veri_suite = extract_tgz(veri_tgz, veri_extract)

    swap_verilator(base_suite, veri_suite)
    install_apicula(
        base_suite,
        args.apicula_repo,
        args.apicula_ref,
        args.apicula_chipdb_dir.resolve() if args.apicula_chipdb_dir else None,
    )
    install_nextpnr(
        base_suite,
        args.nextpnr_bin.resolve(),
        args.nextpnr_chipdb_dir.resolve() if args.nextpnr_chipdb_dir else None,
    )

    if not args.skip_smoke:
        run_smoke_tests(base_suite)

    pack_tgz(base_suite, args.output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
