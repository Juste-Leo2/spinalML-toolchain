# spinalML-toolchain

Custom `oss-cad-suite` repackager for **spinalML** (currently targeting `windows-x64`).

## Included components

- **Yosys**: from `oss-cad-suite` `2026-12-12`
- **Verilator**: from `oss-cad-suite` `2026-09-06` (compatible with SpinalHDL 1.15.0)
- **Apicula**: [`Juste-Leo2/apicula@ddr3-clean`](https://github.com/Juste-Leo2/apicula/tree/ddr3-clean)
- **nextpnr-himbaechel**: [`Juste-Leo2/nextpnr@ddr3-clean`](https://github.com/Juste-Leo2/nextpnr/tree/ddr3-clean) (built with Gowin uarch & static Boost/MinGW runtime)

## Usage (GitHub Actions)

The workflow `.github/workflows/build-windows.yml` is **manual only** (`workflow_dispatch`):

1. Push this repo to GitHub.
2. Open **Actions → Build Windows Toolchain → Run workflow**.
3. Check `create_release` if you want a GitHub Release with the `.tgz` asset, or leave it unchecked to download the workflow artifact first.
4. Once released, point `tools.oss-cad-suite.windows-x64` in `spinalML/cli/config.json` to the release `.tgz` URL.

License : MIT