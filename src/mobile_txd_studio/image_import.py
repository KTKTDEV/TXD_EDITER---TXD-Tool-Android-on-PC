from __future__ import annotations

import io

from PIL import Image, ImageCms, ImageOps


def normalize_source_image(image: Image.Image) -> Image.Image:
    """Apply camera orientation and convert embedded color profiles to sRGB."""
    oriented = ImageOps.exif_transpose(image)
    icc_profile = oriented.info.get("icc_profile")
    if not icc_profile:
        return oriented.convert("RGBA").copy()

    try:
        source_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        srgb_profile = ImageCms.createProfile("sRGB")
        alpha = oriented.getchannel("A") if "A" in oriented.getbands() else None
        rgb = ImageCms.profileToProfile(
            oriented.convert("RGB"),
            source_profile,
            srgb_profile,
            outputMode="RGB",
        )
        rgba = rgb.convert("RGBA")
        if alpha is not None:
            rgba.putalpha(alpha)
        return rgba
    except (ImageCms.PyCMSError, OSError, ValueError):
        # Broken/mismatched ICC metadata must not make an otherwise valid image
        # impossible to import.
        return oriented.convert("RGBA").copy()
