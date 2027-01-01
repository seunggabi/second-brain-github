"""Record docs/images/demo.gif again: an AI client changes a note, and the user takes the change back.

Usage: uv run --locked python scripts/record_demo.py [FILE]
It needs ffmpeg and the Chromium of Playwright (`uv run playwright install chromium`).

It starts src/demo.py, so it uses made-up notes only. A small MCP client in this file makes the change through the real
server, and no model runs. The pointer is drawn by this file. Waits are cut: each frame is shown as long as it takes to
read it, so the recording says nothing about speed.
"""
import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEFORE = "Water the tomatoes in the morning, not at noon"
AFTER = "Water the tomatoes at noon"
LIMIT = 3_000_000

# A popover is drawn above the dialog of the page, which hides everything else.
POINTER = """() => {
  const pointer = document.createElement('div')
  pointer.id = 'recorded-pointer'
  pointer.popover = 'manual'
  pointer.style.cssText = 'position:fixed;inset:auto;margin:0;padding:0;border:0;width:44px;height:44px;overflow:visible;'
    + 'background:none;pointer-events:none'
  const ring = document.createElement('div')
  ring.style.cssText = 'position:absolute;inset:0;border-radius:50%;box-sizing:border-box'
  const arrow = document.createElement('div')
  arrow.style.cssText = 'position:absolute;left:22px;top:22px;filter:drop-shadow(0 0 1px #fff) drop-shadow(0 0 1px #fff)'
  const shape = document.createElement('div')
  shape.style.cssText = 'width:20px;height:28px;background:#111;'
    + 'clip-path:polygon(0 0,0 82%,27% 63%,45% 100%,63% 92%,45% 57%,85% 57%)'
  arrow.append(shape)
  pointer.append(ring, arrow)
  document.body.append(pointer)
  window.point = (x, y, pressed) => {
    pointer.style.left = x - 22 + 'px'
    pointer.style.top = y - 22 + 'px'
    ring.style.background = pressed ? 'rgb(214 120 20 / 35%)' : 'none'
    ring.style.border = pressed ? '3px solid rgb(214 120 20)' : '0'
    if (pointer.matches(':popover-open')) pointer.hidePopover()
    pointer.showPopover()
  }
}"""


async def change():
    import brain
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import Implementation

    client = Implementation(name="claude-code", version="1")
    async with create_connected_server_and_client_session(brain.server._mcp_server, client_info=client) as session:
        found = await session.call_tool("search_memories", dict(query="tomatoes"))
        note = found.structuredContent or {}
        note = note.get("result", note)
        note = note[0] if isinstance(note, list) else note
        changed = await session.call_tool("update_memory", dict(
            memory_id=note["id"], text=AFTER, project=note["project"], expected_text=BEFORE,
            expected_project=note["project"]))
        if changed.isError or not changed.structuredContent["result"]:
            raise SystemExit("The note was not changed.")


def serve():
    sys.path.insert(0, str(ROOT / "src"))
    import demo
    import uvicorn

    run = uvicorn.Server.run

    def change_and_run(server):
        asyncio.run(change())
        run(server)

    uvicorn.Server.run = change_and_run
    demo.main()


class Recorder:
    def __init__(self, page, folder):
        self.page, self.folder, self.frames, self.at = page, folder, [], (1010, 640)

    def frame(self, seconds, pressed=False):
        self.page.evaluate("([x, y, pressed]) => point(x, y, pressed)", [*self.at, pressed])
        path = self.folder / f"{len(self.frames):04}.png"
        self.page.screenshot(path=path)
        self.frames.append((path, seconds))

    def click(self, target):
        target.wait_for()
        box = target.bounding_box()
        start, end = self.at, (box["x"] + min(box["width"] / 2, 120), box["y"] + box["height"] / 2)
        for step in range(1, 11):
            part = (step / 10) ** 2 * (3 - 2 * step / 10)
            self.at = tuple(a + (b - a) * part for a, b in zip(start, end))
            self.page.mouse.move(*self.at)
            self.frame(0.05)
        self.frame(0.3)
        self.frame(0.3, pressed=True)
        self.page.mouse.click(*self.at)

    def scroll(self, target, distance):
        for _ in range(10):
            target.evaluate("(element, by) => element.scrollBy({top: by, behavior: 'instant'})", distance / 10)
            self.frame(0.05)


def story(page, address, folder):
    page.goto(address)
    page.get_by_role("navigation").get_by_text("Overview", exact=True).click()
    note = page.locator("main").get_by_text(AFTER, exact=True).locator("visible=true").first
    note.wait_for()
    page.get_by_role("heading", name="Overview").evaluate("e => scrollBy({top: e.getBoundingClientRect().top - 24, behavior: 'instant'})")
    page.evaluate(POINTER)
    film = Recorder(page, folder)
    film.frame(3)

    film.click(note)
    dialog = page.locator("dialog[open]")
    history = dialog.get_by_text("History (1)")
    history.wait_for()
    page.wait_for_timeout(500)
    film.frame(2)

    film.scroll(dialog, 420)
    film.click(history)
    restore = dialog.get_by_role("button", name="Restore this version")
    restore.wait_for()
    film.scroll(dialog, 200)
    film.frame(3)

    film.click(restore)
    page.get_by_text("The earlier version is back").wait_for()
    dialog.get_by_text(BEFORE, exact=True).first.wait_for()
    page.wait_for_timeout(500)
    film.frame(4)
    return film.frames


def save(frames, folder, target):
    # The last file is named twice because ffmpeg ignores the duration of the last entry.
    lines = [f"file '{path}'\nduration {seconds}\n" for path, seconds in frames] + [f"file '{frames[-1][0]}'\n"]
    (folder / "frames.txt").write_text("".join(lines), "utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(folder / "frames.txt"),
                    "-filter_complex", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
                    "-fps_mode", "passthrough", str(target)], check=True)
    size = target.stat().st_size
    if size > LIMIT:
        raise SystemExit(f"{target} has {size} bytes, more than {LIMIT}.")
    print(f"{target}: {size} bytes, {len(frames)} frames, {sum(s for _, s in frames):.1f} seconds")


def main():
    from playwright.sync_api import sync_playwright

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs/images/demo.gif"
    demo = subprocess.Popen([sys.executable, __file__, "--serve"], stdout=subprocess.PIPE, text=True)
    try:
        address = next((line.split()[1] for line in demo.stdout if line.startswith("Open ")), None)
        if not address:
            raise SystemExit("The demo did not start.")
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport=dict(width=1200, height=750), locale="en-US", timezone_id="UTC",
                                    color_scheme="light", reduced_motion="reduce")
            frames = story(page, address, Path(folder))
            browser.close()
            save(frames, Path(folder), target)
    finally:
        demo.terminate()
        demo.wait()


if __name__ == "__main__":
    serve() if sys.argv[1:] == ["--serve"] else main()
