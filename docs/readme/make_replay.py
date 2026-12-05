"""Build the README replay from the committed dashboard captures."""
from pathlib import Path

from PIL import Image, ImageDraw

DOCS = Path(__file__).resolve().parents[1]
CAPTURES = DOCS.parent / "design" / "build-screens" / "1280"
TIMES = ("0700", "0730", "0800")
DURATIONS = (2600, 2200, 4600)
NAVY = "#101a2d"
EDGE = "#354860"
BLUE = "#83b9ff"
RED = "#ff6866"


def frame(time: str, index: int) -> Image.Image:
    with Image.open(CAPTURES / f"replay-{time}.png") as capture:
        screen = capture.convert("RGB")
    # Keep the map and list fixed when the 08:00 screen inserts a button above them.
    viewport = Image.new("RGB", (1120, 624), screen.getpixel((75, 110)))
    viewport.paste(screen.crop((80, 110, 1200, 295)), (0, 0))
    y = 357 if index == 2 else 301
    viewport.paste(screen.crop((80, y, 1200, y + 439)), (0, 185))

    result = Image.new("RGB", (1152, 680), NAVY)
    draw = ImageDraw.Draw(result)
    draw.rounded_rectangle((0, 0, 1151, 679), radius=16, outline=EDGE, width=2)
    result.paste(viewport, (16, 40))
    draw.ellipse((18, 14, 30, 26), outline=BLUE, width=3)
    draw.ellipse((37, 14, 49, 26), fill=RED)
    for step in range(3):
        x = 1062 + step * 25
        draw.rounded_rectangle((x, 17, x + 17, 22), radius=3,
                               fill=BLUE if step == index else EDGE)
    return result


def main() -> None:
    frames = [frame(time, index) for index, time in enumerate(TIMES)]
    frames[-1].save(DOCS / "readme-replay.png", optimize=True)
    indexed = [im.quantize(colors=256) for im in frames]
    # No loop extension. It stops on the result.
    indexed[0].save(DOCS / "readme-replay.gif", save_all=True, append_images=indexed[1:],
                    duration=DURATIONS, optimize=True, disposal=1)


if __name__ == "__main__":
    main()
