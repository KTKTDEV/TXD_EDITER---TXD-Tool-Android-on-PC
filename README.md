# TXD Editor — TXD Tool for Android on PC
> Texture Management Utility for Android Games on PC

> If the project becomes fully complete and stable, I plan to release it as an open-source project.

Desktop app สำหรับเปิด ตรวจสอบ preview export, import, replace และ delete texture ใน GTA SA
Android Texture Database (`.txt/.dat/.toc`) โดยเน้นความเข้ากันได้กับ Friendly City

## ความสามารถ

- UI แบบ simple modern พร้อมค้นหาแบบ debounce และ preview cache
- เลือก texture หลายรายการด้วย checkbox
- Rename เดี่ยว หรือ Batch Rename แบบ `Ex_01`, `Ex_02`, ...
- Copy activity log ลง Clipboard ได้
- เก็บ event/error log พร้อม traceback ที่
  `%USERPROFILE%\.mobile-txd-studio\logs\mobile-txd-studio.log`
- Import PNG/JPEG/TXD, Replace, Delete และ Rename ผ่าน working copy ก่อน Commit
- แปลง EXIF orientation และ ICC color profile ของ PNG/JPEG เป็น sRGB ก่อนเข้ารหัส
- อ่าน TXD ปกติและ wrapper แบบ Z2HM พร้อมตรวจแจ้งไฟล์ XR!Z/LZO โดยเฉพาะ
- Preview ได้ทั้ง DXT1/DXT5, ETC1, RGBA4444, RGBA5551, RGB565 และ RGBA8888

## หลักความปลอดภัย

- ไม่เขียนฐานต้นฉบับจากหน้า UI โดยตรง
- ทุกการแก้ไขทำใน working copy ก่อน
- ตรวจโครงสร้าง DAT/TOC และ hash ก่อน commit
- สร้าง snapshot ของไฟล์ที่ได้รับผลกระทบ
- ใช้ atomic replace และ rollback เมื่อ post-write validation ไม่ผ่าน
- Import PNG/JPEG หลายไฟล์และ Import TXD ได้ โดยชื่อซ้ำจะ Rename อัตโนมัติเป็นค่าเริ่มต้น
- Replace และ Delete แยกเป็นคำสั่งชัดเจน และทำงานผ่าน transaction เดียวกัน
- สร้าง `.tmb` ใหม่เมื่อพบโครงสร้าง record ที่รองรับ; ถ้าเป็น variant ที่ไม่รู้จักจะเก็บ
  ไฟล์เดิมไว้และแสดงคำเตือน

## Requirements

- Windows desktop environment
- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/) for environment and dependency management
- The project dependencies listed in `pyproject.toml`

Install the runtime and development dependencies with:

```powershell
uv sync --extra dev
```

## เริ่มใช้งาน

```powershell
uv sync --extra dev
uv run mobile-txd-studio
```

หรือดับเบิลคลิก `Start-Mobile-TXD-Studio.bat`

เลือกโฟลเดอร์ `texdb` หรือวาง path ลงในช่อง Project แล้วกด `เปิดโปรเจกต์`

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
