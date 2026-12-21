#!/usr/bin/env python3
"""Draws the gold theme's textures into GoldScout/Textures (used by GoldScout/Theme.lua).

  python tools/make_textures.py      needs Pillow

The files are kept in the repository; run this only after changing a shape here. Shapes are white with an
alpha channel, so Theme.lua can tint them; the two switches carry their own colours. WoW wants uncompressed
32-bit TGA files whose sides are powers of two.
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "GoldScout" / "Textures"
SMOOTH = 8                  # drawn this much larger, then scaled down
SEGMENT = 32                # one of a backdrop edge file's eight squares
CROP = 2                    # the game leaves out 1/16 of each square's sides
UNIT = (SEGMENT - 2 * CROP) / 8.0    # texels per UI unit, at Theme.lua's edgeSize of 8
LINE, RADIUS = 1.1, 3.0     # the border's thickness and corner radius, in UI units


def white(alpha):
    image = Image.new("RGBA", alpha.size, (255, 255, 255, 0))
    image.putalpha(alpha)
    return image


def shape(width, height, draw):
    """An alpha mask of draw(ImageDraw, scale), smoothed."""
    mask = Image.new("L", (width * SMOOTH, height * SMOOTH), 0)
    draw(ImageDraw.Draw(mask), SMOOTH)
    return mask.resize((width, height), Image.LANCZOS)


def border():
    """A backdrop edge file: left, right, top, bottom, then the corners top left, top right, bottom left and
    bottom right. The game turns the top and bottom squares a quarter, so they're drawn like left and right."""
    size, scale = SEGMENT, SMOOTH
    near, thick, radius = CROP * scale, LINE * UNIT * scale, RADIUS * UNIT * scale
    big = size * scale

    def ring(inset, corner):
        mask = Image.new("L", (big, big), 0)
        ImageDraw.Draw(mask).rounded_rectangle((near + inset, near + inset, 3 * big, 3 * big), corner, fill=255)
        return mask
    corner = ImageChops.subtract(ring(0, radius), ring(thick, radius - thick)).resize((size, size), Image.LANCZOS)
    left = shape(size, size, lambda d, s: d.rectangle((near, 0, near + thick - 1, big), fill=255))
    right = left.transpose(Image.FLIP_LEFT_RIGHT)
    squares = [left, right, left, right, corner, corner.transpose(Image.FLIP_LEFT_RIGHT),
               corner.transpose(Image.FLIP_TOP_BOTTOM), corner.transpose(Image.ROTATE_180)]
    strip = Image.new("L", (size * 8, size), 0)
    for i, square in enumerate(squares):
        strip.paste(square, (i * size, 0))
    return white(strip)


def button():
    """A button's fill, top to bottom: light, with a step darker halfway down."""
    image = Image.new("RGBA", (8, 32))
    for y in range(32):
        at = y / 31.0
        shade = 1.0 - 0.26 * at if at < 0.5 else 0.68 - 0.32 * (at - 0.5)
        level = round(255 * shade)
        ImageDraw.Draw(image).line((0, y, 8, y), fill=(level, level, level, 255))
    return image


def switch(track, knob, right):
    """A pill with a round knob: 64x32, the pill filling all but a hair of it."""
    pill = shape(64, 32, lambda d, s: d.rounded_rectangle((s, s, 63 * s, 31 * s), 15 * s, fill=255))
    middle = 48 if right else 16
    dot = shape(64, 32, lambda d, s: d.ellipse(((middle - 9) * s, 7 * s, (middle + 9) * s, 25 * s), fill=255))
    image = Image.new("RGBA", (64, 32), track + (0,))
    image.paste(knob + (255,), (0, 0), dot)
    image.putalpha(pill)
    return image


def close():
    def draw(d, s):
        for a, b in (((9, 9), (23, 23)), ((9, 23), (23, 9))):
            d.line([(a[0] * s, a[1] * s), (b[0] * s, b[1] * s)], fill=255, width=int(2.6 * s))
    return white(shape(32, 32, draw))


def arrow():
    """Points up; Theme.lua flips it for down."""
    return white(shape(32, 32, lambda d, s: d.line([(8 * s, 20 * s), (16 * s, 12 * s), (24 * s, 20 * s)], fill=255,
                                                   width=int(3.4 * s), joint="curve")))


def main():
    OUT.mkdir(exist_ok=True)
    for name, image in {
        "Border": border(),
        "Button": button(),
        "SwitchOff": switch((59, 59, 64), (140, 143, 148), False),
        "SwitchOn": switch((176, 126, 40), (255, 240, 205), True),
        "Close": close(),
        "Arrow": arrow(),
    }.items():
        image.save(OUT / (name + ".tga"))
        print("%s.tga %dx%d" % ((name,) + image.size))


if __name__ == "__main__":
    main()
