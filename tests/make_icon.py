# -*- coding: utf-8 -*-
"""生成 typewriter 的 icon.ico（纯图形，不依赖字体）。"""

import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "icon.ico")

S = 1024
TOP = (59, 130, 246)
BOT = (17, 43, 116)
WHITE = (255, 255, 255)
KEY = (37, 99, 235)


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def build():
    grad = Image.new("RGB", (1, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.point((0, y), fill=tuple(int(TOP[i] * (1 - t) + BOT[i] * t) for i in range(3)))

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad.resize((S, S)), (0, 0), rounded_mask(S, int(S * 0.23)))
    d = ImageDraw.Draw(img)

    # 键盘底板
    x0, y0, x1, y1 = int(S * 0.11), int(S * 0.30), int(S * 0.89), int(S * 0.72)
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(S * 0.055), fill=WHITE)

    # 四列两排键 + 空格键
    pad = int(S * 0.045)
    gap = int(S * 0.028)
    inner_x0, inner_x1 = x0 + pad, x1 - pad
    inner_y0, inner_y1 = y0 + pad, y1 - pad
    rows = 2
    key_h = (inner_y1 - inner_y0 - gap * (rows + 1)) // 3
    cols = 4
    key_w = (inner_x1 - inner_x0 - gap * (cols - 1)) // cols

    for r in range(rows):
        ky = inner_y0 + gap + r * (key_h + gap)
        for c in range(cols):
            kx = inner_x0 + c * (key_w + gap)
            d.rounded_rectangle(
                [kx, ky, kx + key_w, ky + key_h], radius=int(key_h * 0.28), fill=KEY
            )

    # 空格键
    sp_y = inner_y0 + gap + rows * (key_h + gap)
    sp_h = inner_y1 - sp_y
    if sp_h > int(S * 0.02):
        d.rounded_rectangle(
            [inner_x0, sp_y, inner_x1, inner_y1], radius=int(sp_h * 0.4), fill=KEY
        )

    # 顶部一颗高亮键，暗示"正在敲一个键"
    hl_x = inner_x0 + 2 * (key_w + gap)
    hl_y = inner_y0 + gap
    d.rounded_rectangle(
        [hl_x, hl_y, hl_x + key_w, hl_y + key_h],
        radius=int(key_h * 0.28),
        fill=(250, 204, 21),
    )

    base = img.resize((256, 256), Image.LANCZOS)
    base.save(
        OUT,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("saved", OUT, os.path.getsize(OUT), "bytes")
    img.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "icon-preview.png"))
    img.resize((48, 48), Image.LANCZOS).resize((192, 192), Image.NEAREST).save(
        os.path.join(HERE, "icon-preview-small.png")
    )


if __name__ == "__main__":
    build()
