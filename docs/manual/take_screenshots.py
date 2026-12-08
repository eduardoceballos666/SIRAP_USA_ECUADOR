"""Retake the manual's sign-in and Canadian screenshots in English and Spanish.

    python docs/manual/screenshot_server.py 8790 &        # the application with a simulated reading
    python docs/manual/take_screenshots.py [http://127.0.0.1:8790]

Needs Playwright and a Chromium-based browser (``python -m playwright install chromium``, or set ``SIRAP_CHROME`` to an
installed Chrome). It overwrites ``screenshots/<lang>/`` files:

* sign-in: ``01_login`` (Ecuador), ``30_login_usa``, ``30_login_canada`` and ``22_mobile_login``;
* Canada: ``31_canada_recognition``, ``32_canada_first_frame``, ``33_canada_confirmed`` and ``36_canada_vehicle_details``.

The demo password is typed but never shown (password fields are masked) and never printed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8790").rstrip("/")
PASSWORD = os.environ.get("SIRAP_DEMO_PASSWORD", "sirap2026")
TEXT = {  # visible labels the script clicks, per interface language
    "es": {"upload": "Subir archivo", "analyze": "Analizar fotograma", "back": "Volver al video", "frame1": "1/2", "frame2": "2/2"},
    "en": {"upload": "Upload file", "analyze": "Analyze frame", "back": "Return to video", "frame1": "1/2", "frame2": "2/2"},
}


def chrome_path() -> str | None:
    path = os.environ.get("SIRAP_CHROME")
    if path:
        return path
    for candidate in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if Path(candidate).exists():
            return candidate
    return None  # Playwright's own Chromium


DEMO_SCENE_SOURCE = ROOT / "data/samples/garita1_GSA-1234.jpg"
PLATE_CENTRE = (364, 254)  # screenshot_server.py reads the plate inside (314, 229)-(414, 279)


def draw_demo_scene(out: Path) -> Path:
    """The repository's sample photograph with an ORIGINAL plate drawn over its own one (no third-party plate image).

    The plate (ONTARIO / DEMO123 / DEMO PLATE) is fictitious. It is drawn six times larger and scaled down, then
    softened slightly so it blends with the sample photograph.
    """
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    scene = Image.open(DEMO_SCENE_SOURCE).convert("RGB")
    k = 6
    width, height = 100 * k, 50 * k
    plate = Image.new("RGB", (width, height), (246, 247, 244))
    draw = ImageDraw.Draw(plate)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=4 * k, outline=(24, 40, 92), width=int(1.6 * k),
                           fill=(246, 247, 244))
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    size = 24
    while draw.textlength("DEMO123", font=ImageFont.truetype(bold, size * k)) > 88 * k:
        size -= 1
    for text, top, font_size, colour in (("ONTARIO", 4, 7, (24, 40, 92)), ("DEMO123", 16, size, (20, 24, 34)),
                                         ("DEMO PLATE", 41, 5, (24, 40, 92))):
        font = ImageFont.truetype(bold, int(font_size * k))
        draw.text(((width - draw.textlength(text, font=font)) / 2, top * k), text, font=font, fill=colour)
    plate = plate.resize((100, 50), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.35))
    scene.paste(plate, (PLATE_CENTRE[0] - 50, PLATE_CENTRE[1] - 25))
    scene.save(out, quality=92)
    return out


def demo_video(workdir: Path) -> Path:
    """A few seconds of the Canadian demo scene with light noise, so two frames are really distinct."""
    scene, video = draw_demo_scene(workdir / "canada_demo_scene.jpg"), workdir / "canada_demo_video.webm"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-i", str(scene), "-vf",
                    "noise=alls=3:allf=t,format=yuv420p", "-t", "12", "-r", "10", "-c:v", "libvpx", "-b:v", "2M", str(video)],
                   check=True)
    return video


def context(browser, lang: str, *, mobile: bool = False, country: str = "usa", height: int = 900):
    if mobile:
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    else:
        ctx = browser.new_context(viewport={"width": 1440, "height": height})
    ctx.add_init_script(f"localStorage.setItem('sirap_language', '{lang}'); localStorage.setItem('sirap_country', '{country}');")
    return ctx


def login_page(browser, lang: str, country: str, out: Path, *, mobile: bool = False) -> None:
    ctx = context(browser, lang, mobile=mobile, country=country)
    page = ctx.new_page()
    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.select_option("#login-country", country)
    page.fill("#u", "operador")
    page.wait_for_timeout(400)
    page.screenshot(path=str(out), full_page=False)
    ctx.close()


def sign_in(page, user: str, country: str) -> None:
    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.select_option("#login-country", country)
    page.fill("#u", user)
    page.fill("#p", PASSWORD)
    page.click("form button.btn-primary")
    page.wait_for_url(f"**/{country}/**", timeout=15000)
    page.wait_for_load_state("networkidle")


def canada(browser, lang: str, shots: Path, scene: Path, video: Path) -> None:
    labels = TEXT[lang]
    ctx = context(browser, lang, country="canada")
    page = ctx.new_page()
    sign_in(page, "operador", "canada")
    page.wait_for_timeout(600)
    page.screenshot(path=str(shots / "31_canada_recognition.png"))

    page.get_by_role("button", name=labels["upload"]).click()  # shows the file field
    page.set_input_files("input[type=file]", str(scene))  # one photograph: a single frame, so 1/2
    page.wait_for_function("t => document.body.innerText.includes(t)", arg=labels["frame1"], timeout=20000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(shots / "32_canada_first_frame.png"))

    page.set_input_files("input[type=file]", str(video))  # a video: a second, distinct frame confirms the reading
    page.get_by_role("button", name=labels["analyze"]).wait_for(timeout=15000)
    page.wait_for_timeout(1500)
    if labels["frame2"] not in page.inner_text("body"):
        page.get_by_role("button", name=labels["analyze"]).click()
    page.wait_for_function("t => document.body.innerText.includes(t)", arg=labels["frame2"], timeout=20000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2500)  # the vehicle lookup answers in the background
    page.screenshot(path=str(shots / "33_canada_confirmed.png"))
    page.locator(".vehicle-panel").first.screenshot(path=str(shots / "36_canada_vehicle_details.png"))

    ctx.close()


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="sirap_shots_"))
    video = demo_video(work)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"])
        for lang in ("en", "es"):
            shots = HERE / "screenshots" / lang
            login_page(browser, lang, "ecuador", shots / "01_login.png")
            login_page(browser, lang, "usa", shots / "30_login_usa.png")
            login_page(browser, lang, "canada", shots / "30_login_canada.png")
            login_page(browser, lang, "usa", shots / "22_mobile_login.png", mobile=True)
            canada(browser, lang, shots, video.with_name("canada_demo_scene.jpg"), video)
            print("screenshots written:", shots)
        browser.close()


if __name__ == "__main__":
    main()
