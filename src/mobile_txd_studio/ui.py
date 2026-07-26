from __future__ import annotations

import asyncio
import io
import logging
import traceback
import uuid
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import flet as ft
from mobile_txd_studio.txd_import import load_txd_compatible

from mobile_txd_studio.backend import FriendlyCityBackend
from mobile_txd_studio.domain import (
    ChangeDetail,
    DatabaseVariant,
    Severity,
    StagedReplacement,
    TextureSummary,
    ValidationReport,
)
from mobile_txd_studio.i18n import tr
from mobile_txd_studio.scanner import scan_project
from mobile_txd_studio.settings import (
    app_temp_dir,
    configure_event_logger,
    load_language,
    load_last_project,
    save_language,
    save_last_project,
)
from mobile_txd_studio.transaction import TextureTransaction
from mobile_txd_studio.validator import validate_database


ACCENT = "#5EEAD4"
ACCENT_DARK = "#123B3A"
PANEL = "#111821"
PANEL_ALT = "#16202B"
BORDER = "#263443"
TEXT_MUTED = "#94A3B8"
GOOD = "#6EE7A8"
WARN = "#FBBF5A"
BAD = "#FB7185"
BACKGROUND = "#0B0F14"


class MobileTxdStudioApp:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.backend = FriendlyCityBackend()
        self.transaction = TextureTransaction(self.backend)
        self.event_logger, self.log_path = configure_event_logger()
        self.clipboard = ft.Clipboard()
        self.project_root: Path | None = None
        self.databases: list[DatabaseVariant] = []
        self.selected_database: DatabaseVariant | None = None
        self.textures: list[TextureSummary] = []
        self.selected_texture: TextureSummary | None = None
        self.staged: list[StagedReplacement] = []
        self.current_report: ValidationReport | None = None
        self.last_changes: list[ChangeDetail] = []
        self.last_changes_completed = False
        self.language = load_language()
        self.visible_limit = 300
        self.selected_texture_names: set[str] = set()
        self.filtered_texture_names: list[str] = []
        self.texture_tiles: dict[str, ft.ListTile] = {}
        self.preview_cache: OrderedDict[str, bytes] = OrderedDict()
        self.log_lines: list[str] = []
        self._search_generation = 0
        self._preview_generation = 0

        self.language_picker = ft.Dropdown(
            value=self.language,
            width=150,
            dense=True,
            on_select=self.change_language,
            options=[
                ft.DropdownOption(key="en", text="English"),
                ft.DropdownOption(key="th", text="ไทย"),
            ],
        )

        self.project_path = ft.TextField(
            value=load_last_project(),
            hint_text=self.t("project_hint"),
            dense=True,
            expand=True,
            on_submit=self.open_project,
        )
        self.open_button = ft.Button(
            self.t("open_database"),
            icon=ft.Icons.FOLDER_OPEN,
            bgcolor=ACCENT,
            color=ft.Colors.BLACK,
            on_click=self.open_project,
        )
        self.database_list = ft.ListView(expand=True, spacing=4, padding=8)
        self.search = ft.TextField(
            hint_text=self.t("search_hint"),
            prefix_icon=ft.Icons.SEARCH,
            dense=True,
            on_change=self.filter_textures,
        )
        self.texture_list = ft.ListView(
            expand=True,
            spacing=1,
            item_extent=56,
            build_controls_on_demand=True,
        )
        self.texture_count = ft.Text(self.t("no_database"), color=TEXT_MUTED, size=12)
        self.selection_count = ft.Text(self.t("selected_count", count=0), color=TEXT_MUTED, size=12)
        self.select_visible_button = ft.Button(
            self.t("select_visible"),
            icon=ft.Icons.SELECT_ALL,
            on_click=self.toggle_select_visible,
            disabled=True,
        )
        self.clear_selection_button = ft.IconButton(
            icon=ft.Icons.DESELECT,
            tooltip=self.t("clear_selection"),
            on_click=self.clear_selection,
            disabled=True,
        )
        self.rename_button = ft.Button(
            self.t("rename"),
            icon=ft.Icons.DRIVE_FILE_RENAME_OUTLINE,
            on_click=self.show_rename_dialog,
            disabled=True,
        )
        self.preview = ft.Image(
            src=b"",
            fit=ft.BoxFit.CONTAIN,
            width=310,
            height=310,
            border_radius=8,
            error_content=ft.Text("ไม่มี preview", color=TEXT_MUTED),
        )
        self.texture_title = ft.Text(
            self.t("choose_texture"),
            size=20,
            weight=ft.FontWeight.W_600,
        )
        self.texture_meta = ft.Text(
            self.t("texture_details_hint"),
            selectable=True,
            color=TEXT_MUTED,
            size=12,
        )
        self.import_mode = ft.Dropdown(
            label=self.t("storage_format"),
            value="inherit",
            dense=True,
            options=[
                ft.DropdownOption(key="inherit", text=self.t("inherit")),
                ft.DropdownOption(key="with_alpha", text="DXT5 / With alpha"),
                ft.DropdownOption(key="without_alpha", text="DXT1 / Opaque"),
                ft.DropdownOption(
                    key="uncompressed_with_alpha",
                    text="Raw mobile + alpha",
                ),
                ft.DropdownOption(
                    key="uncompressed_without_alpha",
                    text="RGB565 / ไม่มี alpha",
                ),
                ft.DropdownOption(
                    key="uncompressed_32bpp",
                    text="RGBA8888 / 32bpp",
                ),
            ],
        )
        self.max_size = ft.Dropdown(
            label=self.t("max_size"),
            value="0",
            dense=True,
            options=[
                ft.DropdownOption(key="0", text=self.t("keep_size")),
                ft.DropdownOption(key="256", text="256 px"),
                ft.DropdownOption(key="512", text="512 px"),
                ft.DropdownOption(key="1024", text="1024 px"),
                ft.DropdownOption(key="2048", text="2048 px"),
            ],
        )
        self.duplicate_policy = ft.Dropdown(
            label=self.t("duplicate_policy"),
            value="rename",
            dense=True,
            options=[
                ft.DropdownOption(key="rename", text=self.t("auto_rename")),
                ft.DropdownOption(key="skip", text=self.t("skip")),
                ft.DropdownOption(key="replace", text=self.t("replace_existing")),
            ],
        )
        self.add_button = ft.Button(
            self.t("import_texture"),
            icon=ft.Icons.ADD_PHOTO_ALTERNATE,
            on_click=self.pick_add_png,
            disabled=True,
        )
        self.stage_button = ft.Button(
            self.t("replace_texture"),
            icon=ft.Icons.FIND_REPLACE,
            on_click=self.pick_replacement,
            disabled=True,
        )
        self.delete_button = ft.Button(
            self.t("delete"),
            icon=ft.Icons.DELETE_OUTLINE,
            color=BAD,
            on_click=self.stage_delete,
            disabled=True,
        )
        self.export_button = ft.Button(
            "Export PNG",
            icon=ft.Icons.SAVE_ALT,
            on_click=self.export_selected,
            disabled=True,
        )
        self.txd_button = ft.Button(
            self.t("import_txd"),
            icon=ft.Icons.LAYERS,
            on_click=self.pick_txd,
            disabled=True,
        )
        self.validation_badge = ft.Text(self.t("ready"), color=TEXT_MUTED)
        self.staged_count = ft.Text("0 staged", color=TEXT_MUTED)
        self.dry_run_button = ft.Button(
            self.t("dry_run"),
            icon=ft.Icons.RULE,
            on_click=self.run_dry_run,
            disabled=True,
        )
        self.commit_button = ft.Button(
            self.t("commit"),
            icon=ft.Icons.CHECK_CIRCLE,
            bgcolor=GOOD,
            color=ft.Colors.BLACK,
            on_click=self.confirm_commit,
            disabled=True,
        )
        self.clear_stage_button = ft.IconButton(
            icon=ft.Icons.CLEAR_ALL,
            tooltip=self.t("clear_stage"),
            on_click=self.clear_stage,
            disabled=True,
        )
        self.copy_log_button = ft.IconButton(
            icon=ft.Icons.CONTENT_COPY,
            tooltip=self.t("copy_log"),
            on_click=self.copy_log,
        )
        self.activity = ft.ListView(
            height=116,
            spacing=2,
            padding=8,
            auto_scroll=True,
        )
        self.progress = ft.ProgressBar(visible=False, color=ACCENT)
        self.status_text = ft.Text(self.t("ready"), color=TEXT_MUTED, size=12)
        self.change_summary = ft.Text(self.t("no_changes"), color=TEXT_MUTED, size=11)
        self.change_details = ft.Column(spacing=4, tight=True)

        self.header_title = ft.Text("TXD Editor", size=18, weight=ft.FontWeight.BOLD)
        self.header_subtitle = ft.Text(
            "TXD Tool for Android on PC • Texture Management Utility",
            size=11,
            color=TEXT_MUTED,
        )
        self.database_heading = ft.Text("", size=11, weight=ft.FontWeight.BOLD, color=TEXT_MUTED)
        self.inspector_heading = ft.Text("", size=11, weight=ft.FontWeight.BOLD, color=TEXT_MUTED)
        self.management_heading = ft.Text("", size=10, color=TEXT_MUTED)
        self.details_heading = ft.Text("", size=10, color=TEXT_MUTED)
        self.check_heading = ft.Text("", weight=ft.FontWeight.W_600)
        self.log_heading = ft.Text("", size=11, color=TEXT_MUTED, weight=ft.FontWeight.BOLD)

    def t(self, key: str, **values: object) -> str:
        return tr(self.language, key, **values)

    def change_language(self, event) -> None:
        self.language = event.control.value if event.control.value in {"en", "th"} else "en"
        save_language(self.language)
        self.apply_language()

    def apply_language(self) -> None:
        self.page.title = "TXD Editor — TXD Tool"
        self.language_picker.label = self.t("language")
        self.project_path.hint_text = self.t("project_hint")
        self.open_button.text = self.t("open_database")
        self.search.hint_text = self.t("search_hint")
        self.select_visible_button.text = self.t("select_visible")
        self.clear_selection_button.tooltip = self.t("clear_selection")
        self.rename_button.text = self.t("rename")
        self.import_mode.label = self.t("storage_format")
        self.import_mode.options[0].text = self.t("inherit")
        self.max_size.label = self.t("max_size")
        self.max_size.options[0].text = self.t("keep_size")
        self.duplicate_policy.label = self.t("duplicate_policy")
        self.duplicate_policy.options[0].text = self.t("auto_rename")
        self.duplicate_policy.options[1].text = self.t("skip")
        self.duplicate_policy.options[2].text = self.t("replace_existing")
        self.add_button.text = self.t("import_texture")
        self.stage_button.text = self.t("replace_texture")
        self.delete_button.text = self.t("delete")
        self.txd_button.text = self.t("import_txd")
        self.dry_run_button.text = self.t("dry_run")
        self.commit_button.text = self.t("commit")
        self.clear_stage_button.tooltip = self.t("clear_stage")
        self.copy_log_button.tooltip = self.t("copy_log")
        self.header_title.value = "TXD Editor"
        self.header_subtitle.value = "TXD Tool for Android on PC • Texture Management Utility"
        self.database_heading.value = self.t("texture_databases")
        self.inspector_heading.value = self.t("texture_details")
        self.management_heading.value = self.t("texture_management")
        self.details_heading.value = self.t("texture_details")
        self.check_heading.value = self.t("database_check")
        self.log_heading.value = self.t("event_log")
        self._render_textures(update=False)
        self._render_stage_actions(update=False)
        self._render_validation(self.current_report, update=False) if self.current_report else self._render_change_details()
        self.page.update()

    def build(self) -> None:
        self.page.title = "TXD Editor — TXD Tool"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.bgcolor = BACKGROUND
        self.page.padding = 0
        self.page.window.width = 1460
        self.page.window.height = 900
        self.page.window.min_width = 1100
        self.page.window.min_height = 700

        header = ft.Container(
            bgcolor=PANEL,
            border=ft.Border(bottom=ft.BorderSide(1, BORDER)),
            padding=ft.Padding.symmetric(horizontal=20, vertical=14),
            content=ft.Row(
                [
                    ft.Container(
                        width=40,
                        height=40,
                        bgcolor=ACCENT_DARK,
                        border_radius=12,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Icon(ft.Icons.GRID_VIEW_ROUNDED, color=ACCENT),
                    ),
                    ft.Column(
                        [
                            self.header_title,
                            self.header_subtitle,
                        ],
                        spacing=0,
                    ),
                    ft.Container(width=14),
                    self.project_path,
                    ft.IconButton(
                        icon=ft.Icons.FOLDER,
                        tooltip="เลือกโฟลเดอร์",
                        on_click=self.pick_project_folder,
                    ),
                    self.open_button,
                    self.language_picker,
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        left_panel = ft.Container(
            width=255,
            bgcolor=PANEL,
            border=ft.Border(right=ft.BorderSide(1, BORDER)),
            content=ft.Column(
                [
                    self._panel_heading(self.database_heading, ft.Icons.STORAGE),
                    self.database_list,
                ],
                spacing=0,
                expand=True,
            ),
        )

        center_panel = ft.Container(
            expand=True,
            bgcolor=BACKGROUND,
            padding=16,
            content=ft.Column(
                [
                    ft.Row(
                        [
                            self.search,
                            ft.IconButton(
                                icon=ft.Icons.REFRESH,
                                tooltip="โหลดฐานใหม่",
                                on_click=self.reload_database,
                            ),
                        ]
                    ),
                    ft.Row(
                        [
                            self.texture_count,
                            ft.Container(expand=True),
                            self.selection_count,
                            self.select_visible_button,
                            self.clear_selection_button,
                            self.rename_button,
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(
                        expand=True,
                        bgcolor=PANEL,
                        border=ft.Border.all(1, BORDER),
                        border_radius=14,
                        padding=6,
                        content=self.texture_list,
                    ),
                ],
                expand=True,
            ),
        )

        inspector = ft.Container(
            width=390,
            bgcolor=PANEL,
            border=ft.Border(left=ft.BorderSide(1, BORDER)),
            padding=16,
            content=ft.Column(
                [
                    self._panel_heading(self.inspector_heading, ft.Icons.TUNE),
                    ft.Container(
                        bgcolor="#0D1014",
                        border=ft.Border.all(1, BORDER),
                        border_radius=14,
                        alignment=ft.Alignment.CENTER,
                        padding=8,
                        content=self.preview,
                    ),
                    self.texture_title,
                    self.texture_meta,
                    ft.Divider(color=BORDER),
                    self.import_mode,
                    self.max_size,
                    self.duplicate_policy,
                    self.management_heading,
                    ft.Row([self.add_button, self.txd_button], wrap=True),
                    self.details_heading,
                    ft.Row(
                        [
                            self.stage_button,
                            self.delete_button,
                            self.export_button,
                        ],
                        wrap=True,
                    ),
                    ft.Divider(color=BORDER),
                    ft.Row(
                        [
                            self.check_heading,
                            self.validation_badge,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Row(
                        [
                            self.staged_count,
                            self.clear_stage_button,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Row([self.dry_run_button, self.commit_button]),
                    self.change_summary,
                    self.change_details,
                ],
                scroll=ft.ScrollMode.AUTO,
            ),
        )

        footer = ft.Container(
            bgcolor=PANEL,
            border=ft.Border(top=ft.BorderSide(1, BORDER)),
            content=ft.Column(
                [
                    self.progress,
                    ft.Row(
                        [
                            ft.Container(
                                expand=True,
                                content=ft.Column(
                                    [
                                        ft.Row(
                                            [
                                                self.log_heading,
                                                ft.Container(expand=True),
                                                ft.Text(
                                                    str(self.log_path),
                                                    size=9,
                                                    color=TEXT_MUTED,
                                                ),
                                                self.copy_log_button,
                                            ],
                                        ),
                                        self.activity,
                                    ],
                                    spacing=0,
                                ),
                            ),
                            ft.Container(
                                width=250,
                                padding=12,
                                content=self.status_text,
                            ),
                        ]
                    ),
                ],
                spacing=0,
            ),
        )

        self.page.add(
            ft.Column(
                [
                    header,
                    ft.Row(
                        [left_panel, center_panel, inspector],
                        expand=True,
                        spacing=0,
                    ),
                    footer,
                ],
                expand=True,
                spacing=0,
            )
        )
        self.apply_language()
        self.log("Ready — select a Texture Database folder to begin")

    def _panel_heading(self, text: str | ft.Text, icon: ft.IconData) -> ft.Container:
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            border=ft.Border(bottom=ft.BorderSide(1, BORDER)),
            content=ft.Row(
                [
                    ft.Icon(icon, size=16, color=ACCENT),
                    text if isinstance(text, ft.Text) else ft.Text(text, size=11, weight=ft.FontWeight.BOLD, color=TEXT_MUTED),
                ]
            ),
        )

    def log(
        self,
        message: str,
        *,
        color: str = TEXT_MUTED,
        update: bool = True,
    ) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        line = f"{timestamp}  {message}"
        self.log_lines.append(line)
        self.log_lines = self.log_lines[-500:]
        self.activity.controls.append(
            ft.Text(line, size=11, color=color, selectable=True)
        )
        if len(self.activity.controls) > 200:
            self.activity.controls.pop(0)
        self.status_text.value = message
        level = (
            "ERROR"
            if color == BAD
            else "WARNING"
            if color == WARN
            else "INFO"
        )
        self.event_logger.log(getattr(logging, level), message)
        if update:
            self.page.update()

    async def copy_log(self, _event=None) -> None:
        await self.clipboard.set("\n".join(self.log_lines))
        self.log("Copy log ลง Clipboard แล้ว", color=GOOD)

    def log_exception(self, context: str, exc: Exception) -> None:
        self.event_logger.exception("%s: %s", context, exc)
        self.log(f"{context}: {exc}", color=BAD)

    def show_error_dialog(
        self,
        title: str,
        message: str,
        *,
        details: str | None = None,
    ) -> None:
        """Show a short actionable error without hiding the full log."""
        content: list[ft.Control] = [
            ft.Text(message, selectable=True),
            ft.Text(
                "รายละเอียดเต็มถูกบันทึกใน Activity Log และไฟล์ .log แล้ว",
                size=11,
                color=TEXT_MUTED,
            ),
        ]
        if details:
            content.append(
                ft.Container(
                    bgcolor=BACKGROUND,
                    border=ft.Border.all(1, BORDER),
                    border_radius=8,
                    padding=8,
                    content=ft.Text(
                        details,
                        size=10,
                        color=TEXT_MUTED,
                        selectable=True,
                    ),
                )
            )
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Row(
                    [ft.Icon(ft.Icons.ERROR_OUTLINE, color=BAD), ft.Text(title)]
                ),
                content=ft.Column(content, tight=True, width=520),
                actions=[
                    ft.Button(
                        "คัดลอก Log",
                        icon=ft.Icons.CONTENT_COPY,
                        on_click=self.copy_log,
                    ),
                    ft.Button("ปิด", on_click=lambda _event: self.page.pop_dialog()),
                ],
            )
        )

    def set_busy(self, busy: bool, message: str = "") -> None:
        self.progress.visible = busy
        self.open_button.disabled = busy
        if message:
            self.status_text.value = message
        self.page.update()

    async def pick_project_folder(self, _event=None) -> None:
        picker = ft.FilePicker()
        selected = await picker.get_directory_path(
            dialog_title="เลือกโฟลเดอร์ texdb"
        )
        if selected:
            self.project_path.value = selected
            self.page.update()
            await self.open_project()

    async def open_project(self, _event=None) -> None:
        raw_path = self.project_path.value.strip()
        if not raw_path:
            self.log("กรุณาเลือกโฟลเดอร์โปรเจกต์", color=WARN)
            return
        self.set_busy(True, "กำลังสแกนฐาน texture...")
        try:
            root = Path(raw_path).expanduser().resolve()
            databases = await asyncio.to_thread(scan_project, root)
            if not databases:
                raise ValueError("ไม่พบชุด .txt/.dat/.toc ที่รองรับ")
            self.project_root = root
            self.databases = databases
            self.selected_database = None
            self.textures = []
            self.staged.clear()
            self.selected_texture_names.clear()
            self.preview_cache.clear()
            save_last_project(root)
            self._render_databases(update=False)
            self._render_textures(update=False)
            self.log(f"พบ {len(databases)} database variants ใน {root}", color=GOOD)
            await self.select_database(databases[0])
        except Exception as exc:
            self.log_exception("เปิดโปรเจกต์ไม่สำเร็จ", exc)
        finally:
            self.set_busy(False)

    def _render_databases(self, *, update: bool = True) -> None:
        self.database_list.controls.clear()
        for database in self.databases:
            selected = database == self.selected_database
            writable = database.variant == "dxt"
            self.database_list.controls.append(
                ft.ListTile(
                    leading=ft.Icon(
                        ft.Icons.FOLDER_ZIP,
                        color=ACCENT if writable else TEXT_MUTED,
                    ),
                    title=ft.Text(database.name, size=13),
                    subtitle=ft.Text(
                        f"{database.variant.upper()} • "
                        f"{database.dat_path.stat().st_size / 1024 / 1024:.1f} MB",
                        size=10,
                        color=TEXT_MUTED,
                    ),
                    trailing=ft.Icon(
                        ft.Icons.EDIT if writable else ft.Icons.VISIBILITY,
                        size=15,
                        color=GOOD if writable else TEXT_MUTED,
                    ),
                    selected=selected,
                    selected_tile_color=PANEL_ALT,
                    on_click=lambda _e, db=database: self.page.run_task(
                        self.select_database, db
                    ),
                )
            )
        if update:
            self.page.update()

    async def select_database(
        self,
        database: DatabaseVariant,
        *,
        scroll_to_bottom: bool = False,
    ) -> None:
        previous_database = self.selected_database
        self.set_busy(True, f"กำลังเปิด {database.name}.{database.variant}...")
        try:
            textures, report = await asyncio.gather(
                asyncio.to_thread(self.backend.list_textures, database),
                asyncio.to_thread(validate_database, database),
            )
            self.selected_database = database
            if previous_database != database:
                self.last_changes = []
                self.last_changes_completed = False
            self.textures = textures
            self.selected_texture = None
            self.selected_texture_names.clear()
            self.preview_cache.clear()
            self.current_report = report
            self.search.value = ""
            self._render_databases(update=False)
            self._render_textures(update=False)
            self._render_validation(report, update=False)
            self._render_selection(update=False)
            self.log(
                f"เปิด {database.name}.{database.variant}: "
                f"{len(textures):,} textures",
                color=GOOD if report.is_valid else BAD,
            )
            if scroll_to_bottom and textures:
                # Imported textures are appended to the database. Reveal them
                # after commit so the user does not need to drag a long list.
                await self.texture_list.scroll_to(offset=-1, duration=180)
        except Exception as exc:
            self.log_exception("เปิดฐานไม่สำเร็จ", exc)
            self.show_error_dialog("เปิดฐานไม่สำเร็จ", str(exc))
        finally:
            self.set_busy(False)

    async def reload_database(self, _event=None) -> None:
        if self.selected_database:
            await self.select_database(self.selected_database)

    def filter_textures(self, _event=None) -> None:
        self._search_generation += 1
        generation = self._search_generation
        self.page.run_task(self._debounced_filter, generation)

    async def _debounced_filter(self, generation: int) -> None:
        await asyncio.sleep(0.16)
        if generation == self._search_generation:
            self._render_textures()

    def _render_textures(self, *, update: bool = True) -> None:
        query = self.search.value.strip().lower() if self.search.value else ""
        filtered = [
            texture
            for texture in self.textures
            if not query or query in texture.name.lower()
        ]
        shown = filtered[: self.visible_limit]
        self.filtered_texture_names = [texture.name for texture in shown]
        self.texture_list.controls.clear()
        self.texture_tiles.clear()
        staged_jobs = {
            job.texture_name: job
            for job in self.staged
            if job.database == self.selected_database
        }
        for texture in shown:
            selected = (
                self.selected_texture is not None
                and texture.name == self.selected_texture.name
            )
            staged_job = staged_jobs.get(texture.name)
            action = staged_job.action if staged_job else None
            staged = staged_job is not None
            stage_label = (
                f"→ {staged_job.new_name}"
                if staged_job and staged_job.action == "rename"
                else action.upper()
                if action
                else f"0x{texture.offset:X}"
            )
            tile = ft.ListTile(
                    leading=ft.Checkbox(
                        value=texture.name in self.selected_texture_names,
                        active_color=ACCENT,
                        on_change=lambda event, name=texture.name: (
                            self.toggle_texture_selection(name, event)
                        ),
                    ),
                    title=ft.Text(texture.name, size=13),
                    subtitle=ft.Text(
                        f"{texture.width}×{texture.height} • {texture.encoding_name}",
                        size=10,
                        color=TEXT_MUTED,
                    ),
                    trailing=ft.Text(
                        stage_label,
                        color=BAD if action == "delete" else WARN if staged else TEXT_MUTED,
                        size=9,
                    ),
                    selected=selected,
                    selected_tile_color=PANEL_ALT,
                    shape=ft.RoundedRectangleBorder(radius=10),
                    on_click=lambda _e, item=texture: self.page.run_task(
                        self.select_texture, item
                    ),
                )
            self.texture_tiles[texture.name] = tile
            self.texture_list.controls.append(tile)
        suffix = "" if len(filtered) <= self.visible_limit else self.t(
            "shown_suffix", count=len(shown)
        )
        self.texture_count.value = self.t(
            "textures_found", count=len(filtered), suffix=suffix
        )
        self._update_selection_controls()
        if update:
            self.page.update()

    def toggle_texture_selection(self, name: str, event) -> None:
        if bool(event.control.value):
            self.selected_texture_names.add(name)
        else:
            self.selected_texture_names.discard(name)
        self._update_selection_controls()
        self.page.update()

    def toggle_select_visible(self, _event=None) -> None:
        visible = set(self.filtered_texture_names)
        if visible and visible.issubset(self.selected_texture_names):
            self.selected_texture_names.difference_update(visible)
        else:
            self.selected_texture_names.update(visible)
        self._render_textures()

    def clear_selection(self, _event=None) -> None:
        self.selected_texture_names.clear()
        self._render_textures()

    def _update_selection_controls(self) -> None:
        count = len(self.selected_texture_names)
        self.selection_count.value = self.t("selected_count", count=count)
        self.clear_selection_button.disabled = count == 0
        has_rename_target = bool(count or self.selected_texture)
        self.rename_button.disabled = not (
            has_rename_target
            and self.selected_database is not None
            and self.selected_database.variant == "dxt"
        )
        self.select_visible_button.disabled = not self.filtered_texture_names

    def _rename_targets(self) -> list[str]:
        if self.selected_texture_names:
            return [
                texture.name
                for texture in self.textures
                if texture.name in self.selected_texture_names
            ]
        return [self.selected_texture.name] if self.selected_texture else []

    async def show_rename_dialog(self, _event=None) -> None:
        if not self.selected_database:
            return
        targets = self._rename_targets()
        if not targets:
            return

        single_name = ft.TextField(
            label="ชื่อใหม่",
            value=targets[0] if len(targets) == 1 else "",
            autofocus=len(targets) == 1,
        )
        prefix = ft.TextField(label="ชื่อขึ้นต้น", value="Ex_", expand=True)
        start = ft.TextField(label="เริ่มที่", value="1", width=110)
        digits = ft.Dropdown(
            label="จำนวนหลัก",
            value="2",
            width=120,
            options=[
                ft.DropdownOption(key="1", text="1"),
                ft.DropdownOption(key="2", text="2"),
                ft.DropdownOption(key="3", text="3"),
                ft.DropdownOption(key="4", text="4"),
            ],
        )
        if len(targets) == 1:
            content = ft.Column(
                [
                    ft.Text(
                        f"{targets[0]} → ชื่อใหม่",
                        color=TEXT_MUTED,
                        size=12,
                    ),
                    single_name,
                ],
                tight=True,
                width=420,
            )
        else:
            content = ft.Column(
                [
                    ft.Text(
                        f"เลือกไว้ {len(targets)} textures • "
                        "เรียงตามลำดับที่แสดงในฐาน",
                        color=TEXT_MUTED,
                        size=12,
                    ),
                    ft.Row([prefix, start, digits]),
                    ft.Text(
                        f"ตัวอย่าง: Ex_01 … Ex_{len(targets):02d}",
                        color=ACCENT,
                        size=12,
                    ),
                ],
                tight=True,
                width=460,
            )

        async def apply_rename(_event=None) -> None:
            try:
                if len(targets) == 1:
                    new_names = [single_name.value.strip()]
                else:
                    first_number = int(start.value)
                    width = int(digits.value)
                    new_names = [
                        f"{prefix.value}{number:0{width}d}"
                        for number in range(
                            first_number,
                            first_number + len(targets),
                        )
                    ]
                if any(not name for name in new_names):
                    raise ValueError("ชื่อใหม่ต้องไม่ว่าง")
                if len({name.casefold() for name in new_names}) != len(new_names):
                    raise ValueError("ชื่อใหม่ซ้ำกัน")
                for old_name, new_name in zip(targets, new_names, strict=True):
                    self._stage_job(
                        StagedReplacement(
                            database=self.selected_database,
                            texture_name=old_name,
                            new_name=new_name,
                            action="rename",
                        )
                    )
                self.page.pop_dialog()
                self.log(
                    f"Stage Rename {len(targets)} รายการ: "
                    f"{targets[0]} → {new_names[0]}",
                    color=WARN,
                )
                self._render_textures()
                self._render_stage_actions()
            except Exception as exc:
                self.log(f"ตั้งค่า Rename ไม่สำเร็จ: {exc}", color=BAD)
                self.show_error_dialog("ตั้งค่า Rename ไม่สำเร็จ", str(exc))

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(
                "เปลี่ยนชื่อหลายรายการ" if len(targets) > 1 else "เปลี่ยนชื่อ Texture"
            ),
            content=content,
            actions=[
                ft.Button("ยกเลิก", on_click=lambda _e: self.page.pop_dialog()),
                ft.Button(
                    "เตรียมเปลี่ยนชื่อ",
                    icon=ft.Icons.DRIVE_FILE_RENAME_OUTLINE,
                    bgcolor=ACCENT,
                    color=ft.Colors.BLACK,
                    on_click=apply_rename,
                ),
            ],
        )
        self.page.show_dialog(dialog)

    async def select_texture(self, texture: TextureSummary) -> None:
        if not self.selected_database:
            return
        previous = self.selected_texture
        self.selected_texture = texture
        self._preview_generation += 1
        generation = self._preview_generation
        if previous and previous.name in self.texture_tiles:
            self.texture_tiles[previous.name].selected = False
            self.texture_tiles[previous.name].update()
        if texture.name in self.texture_tiles:
            self.texture_tiles[texture.name].selected = True
            self.texture_tiles[texture.name].update()
        cache_key = (
            f"{self.selected_database.dat_path}:"
            f"{self.selected_database.dat_path.stat().st_mtime_ns}:"
            f"{texture.name}"
        )
        cached = self.preview_cache.get(cache_key)
        if cached is not None:
            self.preview_cache.move_to_end(cache_key)
            self.preview.src = cached
            self._show_texture_details(texture)
            self._render_selection()
            return
        self.set_busy(True, f"กำลัง decode {texture.name}...")
        try:
            image = await asyncio.to_thread(
                self.backend.export_image,
                self.selected_database,
                texture.name,
            )
            if generation != self._preview_generation:
                return
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            preview_bytes = buffer.getvalue()
            self.preview.src = preview_bytes
            self.preview_cache[cache_key] = preview_bytes
            while len(self.preview_cache) > 24:
                self.preview_cache.popitem(last=False)
            self._show_texture_details(texture)
        except Exception as exc:
            self.preview.src = b""
            self.texture_title.value = texture.name
            self.texture_meta.value = f"Preview ไม่รองรับ: {exc}"
            self.event_logger.exception("Preview %s ไม่สำเร็จ", texture.name)
            self.log(f"Preview {texture.name} ไม่สำเร็จ: {exc}", color=WARN)
        finally:
            if generation == self._preview_generation:
                self._render_selection()
                self.set_busy(False)

    def _show_texture_details(self, texture: TextureSummary) -> None:
        self.texture_title.value = texture.name
        props = " ".join(
            f"{key}={value}" for key, value in texture.properties.items()
        )
        self.texture_meta.value = (
            f"{texture.width} × {texture.height}\n"
            f"{texture.encoding_name} (0x{texture.encoding:04X})\n"
            f"offset 0x{texture.offset:X} • record {texture.stored_size:,} bytes\n"
            f"mip chain: {'มี' if texture.has_mip_chain else 'ไม่มี'} • "
            f"RLE: 0x{texture.rle_indicator:02X}\n"
            f"{props}"
        )

    def _render_selection(self, *, update: bool = True) -> None:
        writable = (
            self.selected_database is not None
            and self.selected_database.variant == "dxt"
        )
        has_texture = self.selected_texture is not None
        self.stage_button.disabled = not (writable and has_texture)
        self.delete_button.disabled = not (writable and has_texture)
        self.add_button.disabled = not writable
        self.export_button.disabled = not has_texture
        self.txd_button.disabled = not writable
        self._update_selection_controls()
        self._render_stage_actions(update=False)
        if update:
            self.page.update()

    def _max_size_value(self) -> int | None:
        value = int(self.max_size.value or "0")
        return value or None

    def _stage_job(self, job: StagedReplacement) -> None:
        self.staged = [
            existing
            for existing in self.staged
            if not (
                existing.database == job.database
                and existing.texture_name.casefold() == job.texture_name.casefold()
            )
        ]
        self.staged.append(job)

    def _reserved_texture_names(self) -> set[str]:
        names = {texture.name.casefold() for texture in self.textures}
        if self.selected_database:
            names.update(
                job.texture_name.casefold()
                for job in self.staged
                if job.database == self.selected_database and job.action == "add"
            )
            names.update(
                job.new_name.casefold()
                for job in self.staged
                if (
                    job.database == self.selected_database
                    and job.action == "rename"
                    and job.new_name
                )
            )
        return names

    @staticmethod
    def _unique_texture_name(name: str, reserved: set[str]) -> str:
        if name.casefold() not in reserved:
            return name
        index = 1
        while f"{name}_{index}".casefold() in reserved:
            index += 1
        return f"{name}_{index}"

    def _resolve_import_action(
        self,
        name: str,
        reserved: set[str],
    ) -> tuple[str, str] | None:
        if name.casefold() not in reserved:
            return name, "add"
        policy = self.duplicate_policy.value or "rename"
        if policy == "skip":
            return None
        if policy == "replace":
            existing = next(
                (
                    texture.name
                    for texture in self.textures
                    if texture.name.casefold() == name.casefold()
                ),
                None,
            )
            if existing is not None:
                return existing, "replace"
        return self._unique_texture_name(name, reserved), "add"

    async def pick_add_png(self, _event=None) -> None:
        if not self.selected_database:
            return
        picker = ft.FilePicker()
        files = await picker.pick_files(
            dialog_title="เลือก PNG/JPEG เพื่อนำเข้าเป็น texture ใหม่",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["png", "jpg", "jpeg"],
            allow_multiple=True,
        )
        if not files:
            return
        reserved = self._reserved_texture_names()
        added = replaced = skipped = 0
        for selected in files:
            if not selected.path:
                continue
            source = Path(selected.path)
            resolved = self._resolve_import_action(source.stem, reserved)
            if resolved is None:
                skipped += 1
                continue
            texture_name, action = resolved
            self._stage_job(
                StagedReplacement(
                    database=self.selected_database,
                    texture_name=texture_name,
                    source_path=source,
                    import_mode=self.import_mode.value or "inherit",
                    max_size=self._max_size_value(),
                    action=action,
                )
            )
            reserved.add(texture_name.casefold())
            if action == "replace":
                replaced += 1
            else:
                added += 1
        self.log(
            f"Image: Add {added}, Replace {replaced}, ข้าม {skipped}",
            color=GOOD if added or replaced else WARN,
        )
        self._render_textures()
        self._render_stage_actions()

    async def pick_replacement(self, _event=None) -> None:
        if not self.selected_database or not self.selected_texture:
            return
        picker = ft.FilePicker()
        files = await picker.pick_files(
            dialog_title=f"เลือก PNG/JPEG สำหรับ {self.selected_texture.name}",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["png", "jpg", "jpeg"],
            allow_multiple=False,
        )
        if not files or not files[0].path:
            return
        job = StagedReplacement(
            database=self.selected_database,
            texture_name=self.selected_texture.name,
            source_path=Path(files[0].path),
            import_mode=self.import_mode.value or "inherit",
            max_size=self._max_size_value(),
            action="replace",
        )
        self._stage_job(job)
        self.log(
            f"Stage Replace {job.texture_name} ← {job.source_path.name}",
            color=WARN,
        )
        self._render_textures()
        self._render_stage_actions()

    def stage_delete(self, _event=None) -> None:
        if not self.selected_database or not self.selected_texture:
            return
        name = self.selected_texture.name
        self._stage_job(
            StagedReplacement(
                database=self.selected_database,
                texture_name=name,
                action="delete",
            )
        )
        self.log(f"Stage Delete {name}", color=BAD)
        self._render_textures()
        self._render_stage_actions()

    async def pick_txd(self, _event=None) -> None:
        if not self.selected_database:
            return
        picker = ft.FilePicker()
        files = await picker.pick_files(
            dialog_title="เลือก TXD เพื่อนำเข้า texture",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["txd"],
            allow_multiple=False,
        )
        if not files or not files[0].path:
            return
        txd_path = Path(files[0].path)
        self.set_busy(True, f"กำลังอ่าน {txd_path.name}...")
        try:
            max_size = self._max_size_value()
            txd_textures = await asyncio.to_thread(
                load_txd_compatible,
                txd_path,
                max_size=max_size,
            )
            reserved = self._reserved_texture_names()
            stage_dir = app_temp_dir() / f"txd-{uuid.uuid4().hex}"
            stage_dir.mkdir(parents=True, exist_ok=False)
            added = 0
            replaced = 0
            skipped = 0
            for texture in txd_textures:
                resolved = self._resolve_import_action(texture.name, reserved)
                if resolved is None:
                    skipped += 1
                    continue
                texture_name, action = resolved
                png_path = stage_dir / f"{uuid.uuid4().hex}.png"
                texture.image.save(png_path, format="PNG")
                job = StagedReplacement(
                    database=self.selected_database,
                    texture_name=texture_name,
                    source_path=png_path,
                    import_mode=self.import_mode.value or "inherit",
                    max_size=max_size,
                    action=action,
                )
                self._stage_job(job)
                reserved.add(texture_name.casefold())
                if action == "replace":
                    replaced += 1
                else:
                    added += 1
            self.log(
                f"TXD: Add {added}, Replace {replaced}, ข้าม {skipped}",
                color=GOOD if added or replaced else WARN,
            )
            self._render_textures()
            self._render_stage_actions()
        except Exception as exc:
            self.log_exception("อ่าน TXD ไม่สำเร็จ", exc)
            self.show_error_dialog("อ่าน TXD ไม่สำเร็จ", str(exc))
        finally:
            self.set_busy(False)

    async def export_selected(self, _event=None) -> None:
        if not self.selected_database or not self.selected_texture:
            return
        self.set_busy(True, f"กำลัง export {self.selected_texture.name}...")
        try:
            image = await asyncio.to_thread(
                self.backend.export_image,
                self.selected_database,
                self.selected_texture.name,
            )
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            picker = ft.FilePicker()
            destination = await picker.save_file(
                dialog_title="บันทึก PNG",
                file_name=f"{self.selected_texture.name}.png",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["png"],
                src_bytes=buffer.getvalue(),
            )
            if destination:
                self.log(f"Export {self.selected_texture.name} → {destination}", color=GOOD)
        except Exception as exc:
            self.log_exception("Export ไม่สำเร็จ", exc)
            self.show_error_dialog("Export ไม่สำเร็จ", str(exc))
        finally:
            self.set_busy(False)

    def _jobs_for_selected(self) -> list[StagedReplacement]:
        if not self.selected_database:
            return []
        return [
            job for job in self.staged if job.database == self.selected_database
        ]

    def _render_stage_actions(self, *, update: bool = True) -> None:
        jobs = self._jobs_for_selected()
        self.staged_count.value = f"{len(jobs)} staged"
        enabled = bool(jobs and self.selected_database and self.project_root)
        self.dry_run_button.disabled = not enabled
        self.commit_button.disabled = not enabled
        self.clear_stage_button.disabled = not jobs
        if update:
            self.page.update()

    def _render_change_details(self) -> None:
        self.change_details.controls.clear()
        if not self.last_changes:
            self.change_summary.value = self.t("no_changes")
            return
        summary_key = (
            "completed_changes" if self.last_changes_completed else "planned_changes"
        )
        self.change_summary.value = self.t(summary_key, count=len(self.last_changes))
        action_keys = {
            "add": "add",
            "replace": "replace",
            "delete": "delete_action",
            "rename": "rename_action",
        }
        action_colors = {
            "add": GOOD,
            "replace": ACCENT,
            "delete": BAD,
            "rename": WARN,
        }
        for change in self.last_changes[:12]:
            action = self.t(action_keys.get(change.action, change.action))
            if change.action == "rename":
                detail = f"{change.texture_name} → {change.new_name}"
            elif change.action == "delete":
                aliases = [name for name in change.removed_names if name != change.texture_name]
                detail = change.texture_name
                if aliases:
                    detail += f" • {self.t('removed_aliases')}: {', '.join(aliases[:3])}"
            else:
                parts = [change.texture_name]
                if change.width and change.height:
                    parts.append(f"{change.width}×{change.height}")
                if change.encoding_name:
                    parts.append(change.encoding_name)
                if change.source_path:
                    parts.append(f"{self.t('source')}: {change.source_path.name}")
                detail = " • ".join(parts)
            self.change_details.controls.append(
                ft.Row(
                    [
                        ft.Text(action, size=10, color=action_colors.get(change.action, TEXT_MUTED), weight=ft.FontWeight.BOLD),
                        ft.Text(detail, size=10, selectable=True, expand=True),
                    ],
                    spacing=8,
                )
            )
        if len(self.last_changes) > 12:
            self.change_details.controls.append(
                ft.Text(f"+{len(self.last_changes) - 12} more", size=10, color=TEXT_MUTED)
            )

    def clear_stage(self, _event=None) -> None:
        if not self.selected_database:
            return
        self.staged = [
            job for job in self.staged if job.database != self.selected_database
        ]
        self.log("ล้างรายการ Stage ของฐานปัจจุบันแล้ว")
        self._render_textures()
        self._render_stage_actions()

    async def run_dry_run(self, _event=None) -> None:
        await self._execute_transaction(dry_run=True)

    async def confirm_commit(self, _event=None) -> None:
        jobs = self._jobs_for_selected()
        if not jobs:
            return

        async def commit_now(_event=None) -> None:
            self.page.pop_dialog()
            await self._execute_transaction(dry_run=False)

        dialog = ft.AlertDialog(
            modal=True,
            title="ยืนยันการ Commit",
            content=ft.Text(
                f"กำลังทำ {len(jobs)} รายการลง "
                f"{self.selected_database.name}.{self.selected_database.variant}\n\n"
                "ควรปิดเกมก่อนดำเนินการ ระบบจะสร้าง backup และ rollback "
                "อัตโนมัติถ้าตรวจหลังเขียนไม่ผ่าน"
            ),
            actions=[
                ft.Button("ยกเลิก", on_click=lambda _e: self.page.pop_dialog()),
                ft.Button(
                    "Commit",
                    icon=ft.Icons.CHECK,
                    bgcolor=GOOD,
                    color=ft.Colors.BLACK,
                    on_click=commit_now,
                ),
            ],
        )
        self.page.show_dialog(dialog)

    async def _execute_transaction(self, dry_run: bool) -> None:
        if not self.selected_database or not self.project_root:
            return
        jobs = self._jobs_for_selected()
        self.set_busy(
            True,
            "กำลังตรวจ Working copy..." if dry_run else "กำลัง backup และ commit...",
        )
        try:
            result = await asyncio.to_thread(
                self.transaction.execute,
                self.selected_database,
                jobs,
                project_root=self.project_root,
                dry_run=dry_run,
            )
            self.current_report = result.report
            self.last_changes = result.changes
            self.last_changes_completed = result.success and not dry_run
            self._render_validation(result.report)
            self.log(result.message, color=GOOD if result.success else BAD)
            if not result.success:
                self.show_error_dialog("ทำรายการไม่สำเร็จ", result.message)
            if result.backup_path:
                self.log(f"Backup: {result.backup_path}", color=TEXT_MUTED)
            if result.success and not dry_run:
                self.staged = [
                    job
                    for job in self.staged
                    if job.database != self.selected_database
                ]
                await self.select_database(
                    self.selected_database,
                    scroll_to_bottom=any(job.action == "add" for job in jobs),
                )
        except Exception as exc:
            self.log_exception("Transaction ล้มเหลว", exc)
            trace = traceback.format_exc()
            self.activity.controls.append(
                ft.Text(trace, size=9, color=BAD, selectable=True)
            )
            self.show_error_dialog("ทำรายการไม่สำเร็จ", str(exc), details=trace)
        finally:
            self._render_stage_actions()
            self.set_busy(False)

    def _render_validation(
        self,
        report: ValidationReport,
        *,
        update: bool = True,
    ) -> None:
        if report.is_valid:
            self.validation_badge.value = (
                f"{self.t('pass')} • {report.texture_count:,} textures"
            )
            self.validation_badge.color = GOOD if not report.warnings else WARN
        else:
            self.validation_badge.value = self.t("errors", count=len(report.errors))
            self.validation_badge.color = BAD
        self.validation_badge.tooltip = "\n".join(
            f"[{issue.severity.value}] {issue.texture_name or '-'}: {issue.message}"
            for issue in report.issues[:30]
        )
        for issue in report.issues:
            if issue.severity is Severity.ERROR:
                self.log(
                    f"Validation {issue.code}: {issue.texture_name or ''} "
                    f"{issue.message}",
                    color=BAD,
                    update=False,
                )
        self._render_change_details()
        if update:
            self.page.update()


def create_app(page: ft.Page) -> None:
    app = MobileTxdStudioApp(page)
    app.build()
