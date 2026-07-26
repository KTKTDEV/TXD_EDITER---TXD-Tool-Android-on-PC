# TXD Editor — TXD Tool for Android on PC

> Texture Management Utility for Android Games on PC

> If the project becomes fully complete and stable, I plan to release it as an open-source project.

**Thai:** [README_TH.md](README_TH.md)

Desktop application for opening, inspecting, previewing, exporting, importing,
replacing, and deleting textures in GTA SA Android Texture Databases
(`.txt/.dat/.toc`), with a focus on Friendly City compatibility.

## Features

- Simple modern UI with debounced search and preview caching
- Multi-select textures with checkboxes
- Single or batch rename, for example `Ex_01`, `Ex_02`, ...
- Copy activity logs to the clipboard
- Event and error logs with tracebacks at
  `%USERPROFILE%\.mobile-txd-studio\logs\mobile-txd-studio.log`
- Import PNG/JPEG/TXD, replace, delete, and rename through a working copy before commit
- Convert PNG/JPEG EXIF orientation and ICC color profiles to sRGB before encoding
- Read standard TXD files and Z2HM wrappers, with explicit warnings for XR!Z/LZO files
- Preview DXT1/DXT5, ETC1, RGBA4444, RGBA5551, RGB565, and RGBA8888 textures

## Safety and Data Protection

- The UI never writes directly to the original database
- All edits are made in a working copy first
- DAT/TOC structure and hashes are checked before commit
- Snapshots are created for affected files
- Atomic replacement and rollback are used when post-write validation fails
- Duplicate names from PNG/JPEG and TXD imports are renamed automatically by default
- Replace and delete are separate commands handled in a single transaction
- A new `.tmb` file is created when the record structure is supported; unknown variants
  keep the original file and display a warning

## Requirements

- Windows desktop environment
- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/) for environment and dependency management
- Project dependencies listed in `pyproject.toml`

Install the runtime and development dependencies:

```powershell
uv sync --extra dev
```

## Run

```powershell
uv sync --extra dev
uv run mobile-txd-studio
```

Alternatively, double-click `Start-Mobile-TXD-Studio.bat`.

Select a `texdb` folder or enter its path in the Project field, then click
`Open Project`.

## Build from Source

The Windows build script synchronizes the environment, runs the test suite, and
packages the application with Flet/PyInstaller.

```powershell
.\Build-Windows.ps1
```

The packaged executable is written to:

```text
dist-v0.2.7\MobileTXDStudio\MobileTXDStudio.exe
```
