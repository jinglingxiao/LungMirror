"""Windows desktop wallpaper management for LungMirror."""

import ctypes
import shutil
import threading
from pathlib import Path

from PIL import Image

from config import get_cache_dir


def set_wallpaper(image_path: str):
    """Set Windows desktop wallpaper using SystemParametersInfoW."""
    SPI_SETDESKWALLPAPER = 20
    SPIF_UPDATEINIFILE = 0x01
    SPIF_SENDCHANGE = 0x02
    ctypes.windll.user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, image_path,
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    )


def update_wallpaper_smooth(new_image: Image.Image, cache_path: str):
    """
    Smooth wallpaper replacement:
    1. Save new image as temp file
    2. Atomic replace cache file
    3. Convert to BMP (Windows API requires BMP for reliability)
    4. Call Windows API to refresh wallpaper
    """
    # Save as temp PNG first
    tmp_path = cache_path + ".tmp.png"
    new_image.save(tmp_path, "PNG")

    # Atomic replace
    shutil.move(tmp_path, cache_path)

    # Save as BMP for Windows API (PNG support is unreliable)
    # 必须先转 RGBA→RGB，否则 BMP 转换可能出现半透明边缘黑化
    bmp_path = cache_path.replace(".png", ".bmp")
    if new_image.mode == "RGBA":
        rgb_image = Image.new("RGB", new_image.size, (0, 0, 0))
        rgb_image.paste(new_image, mask=new_image.split()[3])
    else:
        rgb_image = new_image
    rgb_image.save(bmp_path, "BMP")

    # Set wallpaper
    set_wallpaper(bmp_path)


def get_cache_path() -> str:
    """Return the wallpaper cache path."""
    cache_dir = get_cache_dir()
    return str(Path(cache_dir) / "wallpaper.png")


def generate_and_set_wallpaper(
    health_score,
    streak_days,
    cigarettes_avoided,
    next_milestone,
    days_to_milestone,
    cigarettes_today,
    cache_path,
):
    """Generate lung image and set as wallpaper."""
    from render_engine import generate_lung_image

    image = generate_lung_image(
        health_score=health_score,
        streak_days=streak_days,
        cigarettes_avoided=cigarettes_avoided,
        next_milestone=next_milestone,
        days_to_milestone=days_to_milestone,
        cigarettes_today=cigarettes_today,
    )
    update_wallpaper_smooth(image, cache_path)


def generate_and_set_async(
    health_score,
    streak_days,
    cigarettes_avoided,
    next_milestone,
    days_to_milestone,
    cigarettes_today,
    cache_path=None,
):
    """Run wallpaper update in a background thread."""
    if cache_path is None:
        cache_path = get_cache_path()

    thread = threading.Thread(
        target=generate_and_set_wallpaper,
        args=(
            health_score,
            streak_days,
            cigarettes_avoided,
            next_milestone,
            days_to_milestone,
            cigarettes_today,
            cache_path,
        ),
        daemon=True,
    )
    thread.start()
    return thread
