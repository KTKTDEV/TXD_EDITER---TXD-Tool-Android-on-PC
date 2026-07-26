# TXD Editor — เครื่องมือ TXD สำหรับ Android บน PC

> โปรแกรมจัดการ Texture สำหรับเกม Android บน PC

> หากโปรเจกต์เสร็จสมบูรณ์และมีความเสถียรเพียงพอ ผมมีแผนจะเปิดซอร์สโปรเจกต์นี้

**English:** [README.md](README.md)

โปรแกรม Desktop สำหรับเปิด ตรวจสอบ ดูตัวอย่าง export, import, replace และลบ
Texture ใน GTA SA Android Texture Database (`.txt/.dat/.toc`)
โดยเน้นความเข้ากันได้กับ Friendly City

## ความสามารถ

- UI แบบเรียบง่ายและทันสมัย พร้อมค้นหาแบบ debounce และระบบ cache สำหรับ preview
- เลือก Texture หลายรายการด้วย checkbox
- Rename เดี่ยว หรือ Batch Rename เช่น `Ex_01`, `Ex_02`, ...
- Copy activity log ลง Clipboard
- เก็บ event/error log พร้อม traceback ที่
  `%USERPROFILE%\.mobile-txd-studio\logs\mobile-txd-studio.log`
- Import PNG/JPEG/TXD, Replace, Delete และ Rename ผ่าน working copy ก่อน Commit
- แปลง EXIF orientation และ ICC color profile ของ PNG/JPEG เป็น sRGB ก่อนเข้ารหัส
- อ่าน TXD ปกติและ wrapper แบบ Z2HM พร้อมแจ้งเตือนไฟล์ XR!Z/LZO อย่างชัดเจน
- Preview ได้ทั้ง DXT1/DXT5, ETC1, RGBA4444, RGBA5551, RGB565 และ RGBA8888

## ความปลอดภัยและการป้องกันข้อมูล

- UI จะไม่เขียนฐานข้อมูลต้นฉบับโดยตรง
- ทุกการแก้ไขทำใน working copy ก่อน
- ตรวจโครงสร้าง DAT/TOC และ hash ก่อน Commit
- สร้าง snapshot ของไฟล์ที่ได้รับผลกระทบ
- ใช้ atomic replace และ rollback เมื่อ post-write validation ไม่ผ่าน
- ชื่อซ้ำจากการ Import PNG/JPEG และ TXD จะถูก Rename อัตโนมัติตามค่าเริ่มต้น
- Replace และ Delete เป็นคำสั่งแยกกัน และทำงานผ่าน transaction เดียวกัน
- สร้างไฟล์ `.tmb` ใหม่เมื่อพบโครงสร้าง record ที่รองรับ หากเป็น variant ที่ไม่รู้จัก
  จะเก็บไฟล์เดิมไว้และแสดงคำเตือน

## ความต้องการของระบบ

- Windows desktop environment
- Python 3.11 ขึ้นไป
- [uv](https://docs.astral.sh/uv/) สำหรับจัดการ environment และ dependencies
- Dependencies ของโปรเจกต์ตามที่ระบุไว้ใน `pyproject.toml`

ติดตั้ง runtime และ development dependencies ด้วยคำสั่ง:

```powershell
uv sync --extra dev
```

## วิธีใช้งาน

```powershell
uv sync --extra dev
uv run mobile-txd-studio
```

หรือดับเบิลคลิกไฟล์ `Start-Mobile-TXD-Studio.bat`

เลือกโฟลเดอร์ `texdb` หรือวาง path ลงในช่อง Project แล้วกด `เปิดโปรเจกต์`

## การ Build จาก Source

สคริปต์ Build สำหรับ Windows จะ sync environment, รัน test suite
และ package โปรแกรมด้วย Flet/PyInstaller

```powershell
.\Build-Windows.ps1
```

ไฟล์ executable ที่ package แล้วจะอยู่ที่:

```text
dist-v0.2.7\MobileTXDStudio\MobileTXDStudio.exe
```
