from __future__ import annotations

from pathlib import Path

from mobile_txd_studio.domain import DatabaseVariant


SUPPORTED_VARIANTS = ("dxt", "etc", "pvr", "unc")


def _variants_in_folder(folder: Path) -> list[DatabaseVariant]:
    name = folder.name
    txt_path = folder / f"{name}.txt"
    if not txt_path.is_file():
        return []

    variants: list[DatabaseVariant] = []
    for variant in SUPPORTED_VARIANTS:
        dat_path = folder / f"{name}.{variant}.dat"
        toc_path = folder / f"{name}.{variant}.toc"
        if not dat_path.is_file() or not toc_path.is_file():
            continue
        tmb_path = folder / f"{name}.{variant}.tmb"
        variants.append(
            DatabaseVariant(
                folder=folder,
                name=name,
                variant=variant,
                txt_path=txt_path,
                dat_path=dat_path,
                toc_path=toc_path,
                tmb_path=tmb_path if tmb_path.is_file() else None,
            )
        )
    return variants


def scan_project(root: str | Path) -> list[DatabaseVariant]:
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(root)

    direct = _variants_in_folder(root)
    if direct:
        return direct

    variants: list[DatabaseVariant] = []
    for folder in sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name.lower()):
        variants.extend(_variants_in_folder(folder))
    return variants

