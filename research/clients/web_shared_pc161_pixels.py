"""Optional Pillow comparison of the synthetic Edge PNGs saved by --keep-evidence."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import gettempdir


def compare(directory, make_sheet=False):
    from PIL import Image, ImageChops, ImageDraw, ImageStat

    directory = Path(directory).resolve(strict=True)
    if directory.parent != Path(gettempdir()).resolve() or not directory.name.startswith("amadeus-shared161-evidence-"):
        raise ValueError("expected this test's isolated screenshot folder")
    stats = {}
    sheet = Image.new("RGB", (2 * 600, 2 * 416 + 2 * 424), "#15171f") if make_sheet else None
    pen = ImageDraw.Draw(sheet) if sheet is not None else None
    for size, dims in (("desktop", (1280, 820)), ("mobile", (390, 844))):
        for page in ("login", "stage", "settings", "agenda", "history"):
            images = []
            for index, surface in enumerate(("cloud", "pc")):
                file = directory / f"{surface}.{size}.{page}.png"
                if file.is_symlink() or file.stat().st_size > 15_000_000:
                    raise ValueError("non-fixture image")
                with Image.open(file) as im:
                    if im.format != "PNG" or im.size != dims:
                        raise ValueError("invalid screenshot dimensions")
                    images.append(im.convert("RGB"))
                if sheet is not None and page in ("login", "stage"):
                    im = images[-1].copy(); im.thumbnail((590, 390), Image.Resampling.LANCZOS)
                    x = index * 600
                    y = (0 if size == "desktop" else 832) + (0 if page == "login" else (416 if size == "desktop" else 424))
                    pen.text((x+5, y+3), f"{surface.upper()} / {size} / {page}", fill="#d5cbb9")
                    sheet.paste(im, (x + (600-im.width)//2, y+23))
            d = ImageChops.difference(*images)
            r, g, b = d.split(); peak = ImageChops.lighter(r, ImageChops.lighter(g, b))
            frac = sum(peak.histogram()[17:]) / (dims[0] * dims[1])
            mae = sum(ImageStat.Stat(d).mean) / 3
            stats[f"{size}.{page}"] = {"changedBeyond16Pct": round(100*frac, 3), "meanAbsChannel": round(mae, 3)}
            if page in ("stage", "login") and (mae > 8.0 or frac > 0.12):
                raise ValueError(f"screenshot mismatch: {size}.{page} ({mae:.3f}, {frac:.3f})")
    if sheet is not None:
        with (directory / "comparison-synthetic.png").open("xb") as out:
            sheet.save(out, "PNG")
    return stats


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("directory")
    parser.add_argument("--sheet", action="store_true")
    args = parser.parse_args()
    print(json.dumps(compare(args.directory, args.sheet)))
