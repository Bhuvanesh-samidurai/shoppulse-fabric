"""Render scenes.html to MP4 (no audio). Needs: pip install playwright imageio-ffmpeg, and Chrome.

python render.py            full video, one clip per shot, voice markers
python render.py --stills   one PNG per shot, for a quick layout check
"""
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
FPS = 30
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def open_page(p):
    browser = p.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto((HERE / "scenes.html").as_uri())
    page.wait_for_function("window.render && document.fonts.status === 'loaded'")
    return browser, page


def timing():
    with sync_playwright() as p:
        browser, page = open_page(p)
        starts, end = page.evaluate("[CONTENT.starts, CONTENT.end]")
        browser.close()
    return starts, end


def clip(job):
    n, start, stop = job
    path = OUT / f"shot{n}.mp4"
    ff = subprocess.Popen(
        [FFMPEG, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
         "-an", "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-color_range", "tv", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-r", str(FPS), str(path)],
        stdin=subprocess.PIPE)
    with sync_playwright() as p:
        browser, page = open_page(p)
        for f in range(round(start * FPS), round(stop * FPS)):
            page.evaluate("t => render(t)", f / FPS)
            ff.stdin.write(page.screenshot(type="jpeg", quality=95))
        browser.close()
    ff.stdin.close()
    if ff.wait():
        raise RuntimeError(f"ffmpeg failed on shot {n}")
    print("done", path.name, flush=True)
    return path


def stamp(seconds, sep=","):
    return f"00:{int(seconds) // 60:02d}:{int(seconds) % 60:02d}{sep}000"


def main():
    OUT.mkdir(exist_ok=True)
    starts, end = timing()
    spans = list(zip(starts, starts[1:] + [end]))

    if "--stills" in sys.argv:
        with sync_playwright() as p:
            browser, page = open_page(p)
            for n, (a, b) in enumerate(spans, 1):
                page.evaluate("t => render(t)", a + 13)
                page.screenshot(path=str(OUT / f"still{n}.png"))
            browser.close()
        return

    with ProcessPoolExecutor(max_workers=4) as pool:
        clips = list(pool.map(clip, [(n, a, b) for n, (a, b) in enumerate(spans, 1)]))

    # voice markers: CSV, SRT and MP4 chapters
    (OUT / "voice_markers.csv").write_text(
        "shot,start,end\n" + "".join(f"{n},{stamp(a, '.')},{stamp(b, '.')}\n" for n, (a, b) in enumerate(spans, 1)))
    (OUT / "voice_markers.srt").write_text(
        "".join(f"{n}\n{stamp(a)} --> {stamp(a + 1)}\nVOICE {n}\n\n" for n, (a, _) in enumerate(spans, 1)))
    meta = OUT / "chapters.txt"
    meta.write_text(";FFMETADATA1\n" + "".join(
        f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(a * 1000)}\nEND={round(b * 1000)}\ntitle=Voice {n}\n"
        for n, (a, b) in enumerate(spans, 1)))
    listing = OUT / "clips.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips))

    final = OUT / "ask-once-the-team-answers.mp4"
    subprocess.run(
        [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-i", str(meta), "-map", "0:v", "-map_metadata", "1", "-map_chapters", "1",
         "-c", "copy", "-movflags", "+faststart", str(final)],
        check=True)
    listing.unlink()
    meta.unlink()
    print(json.dumps({"video": str(final), "frames_secs": imageio_ffmpeg.count_frames_and_secs(str(final))}))


if __name__ == "__main__":
    main()
