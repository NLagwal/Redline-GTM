#!/home/lag/.local/share/venvs/agent/bin/python
"""Record a crisp ~60-90s demo video of the Redline GTM frontend.

Usage (run from the repository root while backend and frontend are running):
    source ~/.local/share/venvs/agent/bin/activate
    python record_demo.py

Environment overrides:
    BASE_URL=http://localhost:3000
    VIDEO_DIR=./demo_video
    OUTPUT_MP4=redline_gtm_demo.mp4
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright  # type: ignore

BASE_URL = os.getenv("BASE_URL", "http://localhost:3000")
VIDEO_DIR = Path(os.getenv("VIDEO_DIR", "./demo_video"))
OUTPUT_MP4 = Path(os.getenv("OUTPUT_MP4", "redline_gtm_demo.mp4"))
VIEWPORT = {"width": 1280, "height": 720}

REAL_RATIONALE = (
    "We win Series A B2B sales teams that need a 14-day rollout. We accept "
    "losing enterprise IT buyers who require custom admin controls and SSO."
)


def log(message: str) -> None:
    print(f"[record_demo +{time.time() - START:.1f}s] {message}", flush=True)


def pause(page: Page, ms: int) -> None:
    page.wait_for_timeout(ms)


def smooth_scroll_window(page: Page, target_y: float, duration_ms: int = 900) -> None:
    """Animate window scrolling so the recording stays smooth."""
    page.evaluate(
        """({ target, duration }) => new Promise((resolve) => {
            const start = window.scrollY;
            const diff = target - start;
            const t0 = performance.now();
            function step(now) {
                const p = Math.min(1, (now - t0) / duration);
                const ease = p < 0.5
                    ? 2 * p * p
                    : 1 - Math.pow(-2 * p + 2, 2) / 2;
                window.scrollTo(0, start + diff * ease);
                if (p < 1) requestAnimationFrame(step);
                else resolve();
            }
            requestAnimationFrame(step);
        })""",
        {"target": target_y, "duration": duration_ms},
    )


def scroll_to_heading(
    page: Page, name: str, *, offset: int = 96, pause_ms: int = 2200
) -> None:
    heading = page.get_by_role("heading", name=name, exact=True)
    heading.wait_for(state="visible", timeout=15000)
    y = page.evaluate(
        """(el) => {
            const rect = el.getBoundingClientRect();
            return window.scrollY + rect.top;
        }""",
        heading.element_handle(),
    )
    target = max(0, y - offset)
    smooth_scroll_window(page, target, duration_ms=1000)
    pause(page, pause_ms)


def run_flow(page: Page) -> None:
    page.goto(BASE_URL, wait_until="domcontentloaded", timeout=60000)
    page.get_by_role("button", name="Load sample audit", exact=True).wait_for(
        state="visible", timeout=60000
    )
    log("Input screen ready")
    pause(page, 2800)

    # Load preloaded sample audit — deterministic, zero network waits.
    page.get_by_role("button", name="Load sample audit", exact=True).click()
    page.get_by_role("heading", name="Evidence triage", exact=True).wait_for(
        state="visible", timeout=60000
    )
    log("Gate 1 loaded")
    pause(page, 3000)

    decision_pane = page.locator('section[aria-labelledby="gate1-decision-heading"]')
    keep_buttons = decision_pane.get_by_role("button", name=re.compile(r"\bKeep\b"))
    gap_count = keep_buttons.count()
    log(f"Gate 1 gaps: {gap_count}")
    if gap_count == 0:
        raise RuntimeError("No competitor gaps found on Gate 1")

    # Triage every gap (required by Gate 1): reject a couple, keep the rest.
    # Smoothly center each decision and let the video breathe between clicks.
    rejected_indexes = {1, 3}
    for index in range(gap_count):
        decision_pane.locator("li").nth(index).evaluate(
            "el => el.scrollIntoView({ behavior: 'smooth', block: 'center' })"
        )
        pause(page, 260)
        if index in rejected_indexes:
            button = decision_pane.get_by_role("button", name=re.compile(r"\bReject\b")).nth(
                index
            )
        else:
            button = keep_buttons.nth(index)
        button.click(timeout=20000)
        pause(page, 140)

    log("Gate 1 triage complete")
    decision_pane.evaluate("el => el.scrollTo({ top: 0, behavior: 'smooth' })")
    pause(page, 1000)

    # A smooth pass over the evidence column before advancing.
    smooth_scroll_window(page, 420, duration_ms=900)
    pause(page, 900)
    smooth_scroll_window(page, 0, duration_ms=900)
    pause(page, 900)

    page.get_by_role("button", name="Advance to Gate 2", exact=False).click(
        timeout=20000
    )
    page.get_by_role("heading", name="Positioning", exact=True).wait_for(
        state="visible", timeout=30000
    )
    log("Gate 2 loaded")
    pause(page, 3000)

    # Select the first positioning angle.
    first_angle = page.locator("label.radio-card").first
    first_angle.scroll_into_view_if_needed()
    pause(page, 400)
    first_angle.click()
    log("Angle selected")
    pause(page, 1500)

    rationale = page.locator("#gate2-rationale")
    rationale.scroll_into_view_if_needed()
    rationale.click()
    rationale.fill("")
    rationale.press_sequentially("sounds good", delay=75)
    pause(page, 900)
    page.get_by_role("button", name="Submit decision", exact=False).click(
        timeout=20000
    )
    page.get_by_text(
        "Which specific buyer segment are you accepting losing here?",
        exact=False,
    ).wait_for(state="visible", timeout=20000)
    log("Coach pushback visible")
    pause(page, 3500)

    # Replace generic rationale with a substantive trade-off.
    rationale = page.locator("#gate2-rationale")
    rationale.click()
    rationale.fill("")
    rationale.press_sequentially(REAL_RATIONALE, delay=12)
    pause(page, 1000)
    page.get_by_role("button", name="Submit decision", exact=False).click(
        timeout=20000
    )
    page.get_by_text("Gate 2 approved", exact=True).wait_for(
        state="visible", timeout=45000
    )
    log("Final brief loaded")
    pause(page, 3000)

    # Smooth tour through the final brief.
    scroll_to_heading(page, "Scores", pause_ms=1800)
    scroll_to_heading(page, "Hero variants", pause_ms=2600)
    scroll_to_heading(page, "Objection FAQ", pause_ms=2600)
    scroll_to_heading(page, "Experiments", pause_ms=2600)

    # Show experiment checklists lower in the grid.
    current_y = page.evaluate("window.scrollY")
    smooth_scroll_window(page, current_y + 420, duration_ms=900)
    pause(page, 1600)

    # Return to top for export controls.
    smooth_scroll_window(page, 0, duration_ms=1100)
    pause(page, 1200)

    # Click Markdown export.
    log("Exporting Markdown")
    with page.expect_download(timeout=30000) as md_info:
        page.get_by_role("button", name="Markdown", exact=True).click()
    md_download = md_info.value
    md_path = EXPORT_DIR / (md_download.suggested_filename or "redline-brief.md")
    md_download.save_as(str(md_path))
    pause(page, 1800)

    # Click PDF export.
    log("Exporting PDF")
    with page.expect_download(timeout=30000) as pdf_info:
        page.get_by_role("button", name="PDF", exact=True).click()
    pdf_download = pdf_info.value
    pdf_path = EXPORT_DIR / (pdf_download.suggested_filename or "redline-brief.pdf")
    pdf_download.save_as(str(pdf_path))
    pause(page, 2200)

    log("Tour complete")


def convert_to_mp4(webm_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        log("ffmpeg not found; leaving WebM recording in place")
        return
    log(f"Converting {webm_path} -> {OUTPUT_MP4}")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(webm_path),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(OUTPUT_MP4),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr[-4000:], file=sys.stderr)
        raise RuntimeError(f"ffmpeg failed with exit code {result.returncode}")
    log(f"Wrote {OUTPUT_MP4} ({OUTPUT_MP4.stat().st_size / 1_000_000:.2f} MB)")


START = time.time()
EXPORT_DIR = Path("demo_exports")


def main() -> None:
    if VIDEO_DIR.exists():
        try:
            shutil.rmtree(VIDEO_DIR)
        except OSError as exc:
            raise RuntimeError(f"Could not clear {VIDEO_DIR}: {exc}") from exc
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    try:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Could not create {EXPORT_DIR}: {exc}") from exc
    if OUTPUT_MP4.exists():
        OUTPUT_MP4.unlink()

    video_path: Path | None = None
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(
                headless=True,
                executable_path="/usr/sbin/google-chrome-stable",
                args=["--no-sandbox"],
            )
        context = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(VIDEO_DIR),
            record_video_size=VIEWPORT,
            accept_downloads=True,
        )
        page = context.new_page()
        page.set_default_timeout(30000)
        video = page.video
        try:
            run_flow(page)
        finally:
            context.close()
            if video is not None:
                raw = video.path()
                if raw:
                    video_path = Path(raw)
            browser.close()

    if video_path is None or not video_path.exists():
        candidates = sorted(VIDEO_DIR.glob("*.webm"), key=lambda item: item.stat().st_mtime)
        if not candidates:
            raise RuntimeError("No WebM recording was produced.")
        video_path = candidates[-1]
    log(f"Raw recording saved: {video_path}")
    convert_to_mp4(video_path)
    log("Done")


if __name__ == "__main__":
    main()
