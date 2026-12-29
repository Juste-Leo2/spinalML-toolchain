# spinalML-toolchain

Custom `oss-cad-suite` repackager for **spinalML**.

## Supported platforms

- `windows-x64` (`windows-latest`, MSYS2 UCRT64 static build)
- `linux-x64` (`ubuntu-22.04`, glibc ≥ 2.35, static Boost / `libgcc` / `libstdc++`)
- `linux-arm64` (`ubuntu-22.04-arm`, glibc ≥ 2.35, static Boost / `libgcc` / `libstdc++`)
- `darwin-arm64` (`macos-15`, Apple Silicon, macOS ≥ 13.0, static Boost/`zstd` + ad-hoc `codesign`, **optional / off by default**)

> Note: Intel macOS (`darwin-x64`) is not supported because upstream `YosysHQ/oss-cad-suite-build` discontinued `darwin-x64` builds.

## Included components

- **Yosys**: from `oss-cad-suite` `2026-12-12`
- **Verilator**: from `oss-cad-suite` `2026-09-06` (compatible with SpinalHDL 1.15.0)
- **Apicula**: [`Juste-Leo2/apicula@ddr3-clean`](https://github.com/Juste-Leo2/apicula/tree/ddr3-clean)
- **nextpnr-himbaechel**: [`Juste-Leo2/nextpnr@ddr3-clean`](https://github.com/Juste-Leo2/nextpnr/tree/ddr3-clean) (built with Gowin uarch)

## Usage (GitHub Actions)

The multi-platform workflow `.github/workflows/build-toolchain.yml` is **manual only** (`workflow_dispatch`):

1. Push this repo to GitHub.
2. Open **Actions → Build Toolchain (Multi-Platform) → Run workflow**.
3. Check/uncheck the platforms you want (`build_windows_x64`, `build_linux_x64`, `build_linux_arm64` are enabled by default; `build_darwin_arm64` is optional and off by default). Keep `create_release` unchecked for a dry run (artifacts only), or check it to publish a single GitHub Release containing all built `.tgz` assets plus `SHA256SUMS.txt`.
4. Once released, update `tools.oss-cad-suite.*` in `spinalML/cli/config.json` to the release `.tgz` URLs.

The original Windows-only workflow `.github/workflows/build-windows.yml` is kept temporarily as a fallback until the unified workflow has been verified on all targets.

### macOS Gatekeeper note

If you download the `darwin-arm64` archive through a web browser, macOS may quarantine extracted binaries. Remove the quarantine attribute before use:

```bash
xattr -dr com.apple.quarantine oss-cad-suite
```

License : MIT
