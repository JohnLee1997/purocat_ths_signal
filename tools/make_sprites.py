"""从设计图里抠出五个透明背景的动作，生成 pet_gui/assets/*.png。

用法：
    python tools/make_sprites.py "设计图.png"

只在换了设计图时才需要重跑，生成的 png 已经放在项目里。
做法：按黑色边框切出六格 → 裁掉底部带白色角标的那一条 → 把淡蓝色背景抠成透明 → 去掉边缘的杂色。
巡逻那一格用不上（宠物待在原地不走动）。
"""
import os
import shutil
import sys

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "pet_gui", "assets")

NEAR_BG = 30.0      # 和背景色的 RGB 距离小于它，就算"接近背景"
FRINGE = 2.5        # 离背景这么近的像素，按抗锯齿的过渡色处理

# (动作名, 第几格, 额外裁剪框；None 表示整格)
LAYOUT = [
    ("idle", 0, None),
    ("attack", 2, None),
    ("hurt", 3, None),
    ("excited", 4, None),
    ("rest", 5, None),
]


def panels(sheet):
    """按贯穿整张图的黑色边框线，切出六格。"""
    a = np.asarray(sheet.convert("RGB")).astype(int)
    h, w = a.shape[:2]
    dark = a.sum(axis=2) < 210

    def runs(line):
        idx = np.flatnonzero(line)
        out, start, prev = [], None, None
        for i in idx:
            if start is None:
                start = i
            elif i != prev + 1:
                out.append((start, prev))
                start = i
            prev = i
        return out + [(start, prev)] if start is not None else out

    vx = runs(dark.sum(axis=0) > h * 0.85)
    hy = runs(dark.sum(axis=1) > w * 0.85)
    if len(vx) != 6 or len(hy) != 4:
        raise SystemExit("没找到 3×2 的边框线：横线 %d 条，竖线 %d 条" % (len(hy), len(vx)))
    return [sheet.crop((vx[2 * c][1] + 6, hy[2 * r][1] + 6, vx[2 * c + 1][0] - 6, hy[2 * r + 1][0] - 6))
            for r in range(2) for c in range(3)]


def caption_cut(panel):
    """右下角的白色角标（待机、攻击……）从哪一行开始，再往上留 8 像素作为裁切线。"""
    a = np.asarray(panel).astype(int)
    h, w = a.shape[:2]
    x0, y0 = int(w * 0.80), int(h * 0.88)          # 角标只可能在最角落里，避开画面里的高光和星星
    white = a[y0:, x0:].min(axis=2) > 235
    lab, _ = ndi.label(white)
    tops = [sl[0].start for sl in ndi.find_objects(lab) if sl and sl[0].stop - sl[0].start >= 10]
    return h if not tops else max(h // 2, y0 + min(tops) - 8)


def sprite(panel):
    """抠图：背景是连着图片边缘、颜色接近背景色的那些像素；边缘按抗锯齿过渡色还原。"""
    a = np.asarray(panel.convert("RGB")).astype(np.float32)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(a - bg, axis=2)

    lab, _ = ndi.label(dist < NEAR_BG)
    edge_labels = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    is_bg = np.isin(lab, edge_labels[edge_labels > 0])

    reach = ndi.distance_transform_edt(~is_bg)
    fringe = (~is_bg) & (reach <= FRINGE)
    core = ~(is_bg | fringe)
    _, idx = ndi.distance_transform_edt(~core, return_indices=True)
    cc = a[idx[0], idx[1]]                       # 离它最近的"实心"像素的颜色
    v = cc - bg
    with np.errstate(all="ignore"):
        alpha = np.clip(((a - bg) * v).sum(2) / np.maximum((v * v).sum(2), 1e-6), 0, 1)
        colour = np.clip(bg + (a - bg) / np.maximum(alpha, 0.05)[..., None], 0, 255)

    out = np.zeros(a.shape[:2] + (4,), np.uint8)
    out[core] = np.concatenate([a[core], np.full((int(core.sum()), 1), 255, np.float32)], axis=1).astype(np.uint8)
    keep = fringe & (alpha >= 0.15)
    out[keep] = np.concatenate([colour[keep], (alpha[keep] * 255)[..., None]], axis=1).astype(np.uint8)
    return Image.fromarray(out, "RGBA").crop(Image.fromarray(out[:, :, 3]).getbbox())


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    os.makedirs(ASSETS, exist_ok=True)
    shutil.copy(sys.argv[1], os.path.join(ASSETS, "design_sheet.png"))
    grid = panels(Image.open(sys.argv[1]))
    for name, index, box in LAYOUT:
        panel = grid[index].crop((0, 0, grid[index].width, caption_cut(grid[index])))
        if box:
            panel = panel.crop((box[0], box[1], box[2], panel.height))
        img = sprite(panel)
        img.save(os.path.join(ASSETS, name + ".png"))
        print("%-10s %s" % (name, img.size))


if __name__ == "__main__":
    main()
