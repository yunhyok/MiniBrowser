from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
PNG_PATH = ASSETS / "minibrowser_icon.png"
ICO_PATH = ASSETS / "minibrowser.ico"


def rounded_rectangle(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def make_icon(size=1024):
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    scale = size / 1024

    def p(value):
        return int(round(value * scale))

    rounded_rectangle(
        draw,
        (p(86), p(104), p(938), p(920)),
        p(188),
        fill=(19, 34, 55, 255),
    )
    rounded_rectangle(
        draw,
        (p(122), p(140), p(902), p(884)),
        p(152),
        fill=(24, 47, 75, 255),
        outline=(88, 221, 196, 255),
        width=p(18),
    )

    rounded_rectangle(draw, (p(240), p(214), p(704), p(324)), p(42), fill=(77, 136, 255, 255))
    rounded_rectangle(draw, (p(318), p(170), p(788), p(282)), p(42), fill=(46, 204, 186, 255))
    rounded_rectangle(draw, (p(404), p(126), p(858), p(238)), p(42), fill=(255, 190, 80, 255))

    rounded_rectangle(
        draw,
        (p(190), p(278), p(834), p(760)),
        p(84),
        fill=(245, 249, 255, 255),
        outline=(10, 31, 51, 255),
        width=p(18),
    )
    rounded_rectangle(draw, (p(230), p(326), p(794), p(712)), p(48), fill=(222, 239, 255, 255))

    draw.arc(
        (p(318), p(386), p(706), p(774)),
        start=200,
        end=340,
        fill=(41, 106, 255, 255),
        width=p(46),
    )
    draw.line(
        (p(520), p(430), p(520), p(628)),
        fill=(14, 177, 157, 255),
        width=p(58),
    )
    draw.polygon(
        [
            (p(520), p(696)),
            (p(398), p(572)),
            (p(642), p(572)),
        ],
        fill=(14, 177, 157, 255),
    )

    draw.ellipse((p(326), p(382), p(718), p(774)), outline=(28, 56, 88, 255), width=p(18))
    draw.arc((p(404), p(398), p(640), p(772)), 90, 270, fill=(28, 56, 88, 200), width=p(12))
    draw.arc((p(404), p(398), p(640), p(772)), -90, 90, fill=(28, 56, 88, 200), width=p(12))
    draw.line((p(342), p(578), p(702), p(578)), fill=(28, 56, 88, 200), width=p(12))

    rounded_rectangle(draw, (p(660), p(650), p(792), p(782)), p(34), fill=(255, 190, 80, 255))
    draw.line((p(694), p(708), p(758), p(708)), fill=(19, 34, 55, 255), width=p(22))

    return image


def main():
    ASSETS.mkdir(exist_ok=True)
    image = make_icon()
    image.save(PNG_PATH)
    image.save(
        ICO_PATH,
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Wrote {PNG_PATH}")
    print(f"Wrote {ICO_PATH}")


if __name__ == "__main__":
    main()
