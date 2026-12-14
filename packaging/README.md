# Installers

Build with `python3 tools/build_installers.py --version X.Y.Z`.
Output lands in `dist/` with `installers-manifest.json` and
`SHA256SUMS.txt`.

Honesty rule: the host platform gets a built bundle. Other
platforms get their installer script labelled
`script-only-unverified` in the manifest until a person runs it
once on that platform and records the result. A Linux host never
claims a proven Windows or macOS installer.

- Linux: `just-hire-me-<version>-linux.tar.gz`, extract and run
  `./install-linux.sh`. Installs to `~/.local/share/just-hire-me`,
  launcher at `~/.local/bin/just-hire-me`.
- macOS: `install-macos.sh`, installs to
  `~/Library/Application Support/JustHireMe`.
- Windows: `install-windows.ps1`, installs to
  `%LOCALAPPDATA%\JustHireMe` with a `just-hire-me.bat` launcher.

Every installer: no admin rights, no network calls, no secrets
asked for, an existing `jaw.db` is backed up and never overwritten,
and `tools/doctor.py` runs at the end so problems are named at
install time, not discovered later.
