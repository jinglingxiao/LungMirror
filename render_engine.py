"""
LungMirror 渲染引擎 — 程序化肺部图像生成
使用 Pillow + NumPy 生成戒烟壁纸，无需外部图片素材
风格：参考医学插图（平滑肺形 + 软骨环气管 + 深红支气管树）
"""

import math
import random
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from config import get_screen_resolution

# ---------------------------------------------------------------------------
# 超采样常量 — 以 2x 内部分辨率渲染后 Lanczos 降采样，实现高质量抗锯齿
# ---------------------------------------------------------------------------

RENDER_SCALE = 2  # 超采样倍率（2=2x 渲染后降采样，文字和边缘更清晰）

def _s(px) -> int:
    """将像素值按 RENDER_SCALE 缩放（用于字号、线宽、间距等绝对像素值）"""
    return int(px * RENDER_SCALE)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

PANEL_STYLE = {
    "background": (15, 20, 25, 160),       # 深色毛玻璃感
    "border_radius": 18,
    "padding": 30,
    "width": 320,                           # 加宽卡片
    "accent_quit": (80, 220, 120, 255),     # 绿色：戒烟成就
    "accent_health": (90, 185, 255, 255),   # 蓝色：健康度
    "accent_warn": (255, 170, 60, 255),     # 橙色：里程碑
    "accent_danger": (240, 80, 60, 255),    # 红色：危险
    "divider_color": (255, 255, 255, 25),   # 分隔线
    "label_color": (180, 190, 200, 180),    # 标签颜色（灰蓝）
    "value_glow": True,                     # 数值发光效果
}

STATUS_TEXTS = {
    "smoking_light": [
        "少量焦油也在抑制纤毛的摆动",
        "气道黏液分泌量正在增加",
        "停下来，损伤就停止增加",
    ],
    "smoking_heavy": [
        "焦油正在大面积覆盖肺泡壁",
        "肺部自洁通道再次被堵塞",
        "气道软骨正在承受今天的刺激",
    ],
    "quit_1": "血氧运输功能已恢复正常",
    "quit_2": "纤毛已重新开始摆动，气道更敏感了",
    "quit_3": "尼古丁已基本代谢完毕",
    "quit_7": "嗅觉和味觉正在悄悄苏醒",
    "quit_14": "肺功能提升幅度开始可被检测到",
    "quit_30": "气道上皮细胞再生完成，肺自洁功能恢复",
    "quit_90": "肺功能已提升 5%-10%，你能感觉到吗",
    "quit_180": "通气换气功能提升 10%-20%，活动后气喘基本消失",
    "quit_365": "气道焦油已清理完毕，心血管风险降低 50%",
    "quit_730": "小气道细微结构持续重塑修复中",
    "quit_1825": "肺癌风险已降至持续吸烟者的一半",
    "quit_3650": "肺癌风险降至 30%-50%，肺功能降速与健康人持平",
    "quit_stable": "肺部衰老节奏已与健康人群同步",
    "quit_generic": [
        "每一天都让肺更接近它本来的样子",
        "纤毛还在工作，正在清扫多年的积累",
        "肺泡壁正在喘一口气",
        "你的肺记得每一天的坚持",
    ],
    "damage_reversible": "损伤仍可完全修复，现在戒烟是最佳时机",
    "damage_partial": "部分损伤已不可逆，但戒烟能终止恶化",
    "damage_irreversible": "器质性损伤无法消除，但戒烟能救你的命",
}

# 颜色锚点（参考图医学插图风格 — 健康粉色系）
_COLOR_STOPS = [
    (0,   (100, 55, 50)),
    (35,  (150, 85, 80)),
    (60,  (210, 130, 125)),
    (80,  (235, 145, 140)),
    (100, (248, 170, 165)),
]

_BG_TOP = (22, 52, 50)
_BG_BOT = (30, 65, 62)

# 支气管树颜色（参考图核心特征：深红/栗色）
_BRONCHI_COLOR = (139, 58, 58)

# 气管颜色（浅桃色 + 软骨环纹理）
_TRACHEA_TUBE = (245, 195, 185)
_TRACHEA_RING = (230, 175, 165)

# 肺轮廓描边色
_LUNG_STROKE = (255, 240, 238, 180)

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def today_seed() -> int:
    d = date.today()
    return d.year * 10000 + d.month * 100 + d.day


def _lerp_color(c1: tuple, c2: tuple, t: float) -> tuple:
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def lung_color(score: float) -> tuple:
    score = max(0.0, min(100.0, score))
    for i in range(len(_COLOR_STOPS) - 1):
        s0, c0 = _COLOR_STOPS[i]
        s1, c1 = _COLOR_STOPS[i + 1]
        if score <= s1:
            t = (score - s0) / (s1 - s0) if s1 != s0 else 0.0
            return _lerp_color(c0, c1, t)
    return _COLOR_STOPS[-1][1]


def _clamp(v, lo=0, hi=255):
    return max(lo, min(hi, int(v)))


def _load_font(size: int, bold: bool = False, light: bool = False) -> ImageFont.FreeTypeFont:
    """加载中文字体 — 优先微软雅黑系列"""
    if bold:
        candidates = [
            "C:/Windows/Fonts/msyhbd.ttc",   # 雅黑粗体
            "C:/Windows/Fonts/simhei.ttf",   # 黑体
            "C:/Windows/Fonts/msyh.ttc",
        ]
    elif light:
        candidates = [
            "C:/Windows/Fonts/msyhl.ttc",    # 雅黑细体
            "C:/Windows/Fonts/Dengl.ttf",    # 等线细体
            "C:/Windows/Fonts/msyh.ttc",
        ]
    else:
        candidates = [
            "C:/Windows/Fonts/msyh.ttc",     # 微软雅黑（首选）
            "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simhei.ttf",
        ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    try:
        return ImageFont.truetype("arial.ttf", size)
    except Exception:
        return ImageFont.load_default()


# ---------------------------------------------------------------------------
# 肺形生成（平滑有机曲线 — 贝塞尔拟合）
# ---------------------------------------------------------------------------

def _cubic_bezier(p0, p1, p2, p3, steps=12) -> list:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        x = u**3*p0[0] + 3*u**2*t*p1[0] + 3*u*t**2*p2[0] + t**3*p3[0]
        y = u**3*p0[1] + 3*u**2*t*p1[1] + 3*u*t**2*p2[1] + t**3*p3[1]
        pts.append((x, y))
    return pts


def _generate_lung_polygon(cx: float, cy: float, h: float,
                           side: str = "right") -> list[tuple]:
    """
    生成单侧肺部轮廓 — 平滑有机曲线（贝塞尔拟合）
    右肺宽短，左脑窄长+心脏切迹(cardiac notch)
    """
    if side == "right":
        w = h * 0.48
        top_y = cy - h * 0.46
        bot_y = cy + h * 0.38
    else:
        w = h * 0.38
        top_y = cy - h * 0.50
        bot_y = cy + h * 0.42

    sign = 1 if side == "right" else -1
    all_points = []

    apex = (cx + sign * w * 0.10, top_y)

    # 上外侧弧：apex → 最宽点
    shoulder_outer = (cx + sign * w * 1.02, cy - h * 0.08)
    all_points += _cubic_bezier(
        apex,
        (cx + sign * w * 0.30, top_y + h * 0.04),
        (cx + sign * w * 0.75, top_y + h * 0.10),
        shoulder_outer, steps=14,
    )

    # 中下外侧弧：最宽点 → 底部外角
    bottom_outer = (cx + sign * w * 0.32, bot_y)
    all_points += _cubic_bezier(
        shoulder_outer,
        (cx + sign * w * 1.00, cy + h * 0.08),
        (cx + sign * w * 0.80, cy + h * 0.24),
        bottom_outer, steps=14,
    )

    # 底部圆角
    if side == "right":
        bottom_inner = (cx + sign * w * 0.06, bot_y - h * 0.03)
    else:
        bottom_inner = (cx + sign * w * 0.05, bot_y - h * 0.04)

    all_points += _cubic_bezier(
        bottom_outer,
        (cx + sign * w * 0.22, bot_y + h * 0.01),
        (cx + sign * w * 0.10, bot_y),
        bottom_inner, steps=8,
    )

    # 内侧缘
    if side == "right":
        mid_inner = (cx + sign * w * 0.04, cy + h * 0.04)
        upper_inner = (cx + sign * w * 0.07, cy - h * 0.12)
        all_points += _cubic_bezier(
            bottom_inner, mid_inner, upper_inner,
            (cx + sign * w * 0.09, top_y + h * 0.16), steps=12,
        )
    else:
        # 左肺心脏切迹
        notch_bottom = (cx - sign * w * 0.06, cy + h * 0.18)
        notch_top = (cx - sign * w * 0.04, cy + h * 0.06)
        post_notch = (cx + sign * w * 0.03, cy - h * 0.06)
        upper_inner = (cx + sign * w * 0.06, cy - h * 0.14)
        all_points += _cubic_bezier(bottom_inner, notch_bottom, notch_bottom, notch_bottom, steps=6)
        all_points += _cubic_bezier(notch_bottom, notch_top, notch_top, post_notch, steps=8)
        all_points += _cubic_bezier(post_notch, upper_inner, upper_inner, (cx + sign * w * 0.09, top_y + h * 0.17), steps=10)

    all_points.append(apex)
    return all_points


def _get_lung_bounds(cx, cy, h, side="right") -> tuple:
    pts = _generate_lung_polygon(cx, cy, h, side)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _point_in_polygon(px, py, polygon) -> bool:
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


# ---------------------------------------------------------------------------
# 五维度参数计算
# ---------------------------------------------------------------------------

def _compute_params(score: float, seed: int):
    rng = random.Random(seed)
    spot_offset = rng.randint(-5, 5)
    hue_shift = rng.randint(-2, 2)
    gloss_offset_x = rng.randint(-8, 8)
    gloss_offset_y = rng.randint(-8, 8)
    vessel_alpha_shift = rng.randint(-3, 3)

    base_color = lung_color(score)
    r = _clamp(base_color[0] + hue_shift * 2)
    g = _clamp(base_color[1] + hue_shift)
    b = _clamp(base_color[2] + hue_shift)
    main_color = (r, g, b)

    tar_density = (1 - score / 100) ** 1.5
    bullae_count = max(0, int((30 - score) / 6)) if score < 30 else 0

    if score < 40:
        airway_width = 0.35 + (score / 40) * 0.15
    else:
        airway_width = 0.50 + ((score - 40) / 60) * 0.50

    gloss = (score / 100) ** 0.8
    vessel_visibility = max(0.0, (score - 35) / 65)

    return {
        "main_color": main_color,
        "tar_density": tar_density,
        "bullae_count": bullae_count,
        "airway_width": airway_width,
        "gloss": gloss,
        "vessel_visibility": vessel_visibility,
        "spot_offset": spot_offset,
        "hue_shift": hue_shift,
        "gloss_offset": (gloss_offset_x, gloss_offset_y),
        "vessel_alpha_shift": vessel_alpha_shift,
    }


# ---------------------------------------------------------------------------
# Layer 1: 背景
# ---------------------------------------------------------------------------

def _render_background(w, h, score) -> Image.Image:
    """渐变背景 — NumPy 向量化（比逐行 Python 循环快 10 倍+）"""
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    ys = np.arange(h, dtype=np.float32).reshape(-1, 1)
    ratio = ys / h
    arr[:, :, 0] = np.uint8(_BG_TOP[0] + (_BG_BOT[0] - _BG_TOP[0]) * ratio)
    arr[:, :, 1] = np.uint8(_BG_TOP[1] + (_BG_BOT[1] - _BG_TOP[1]) * ratio)
    arr[:, :, 2] = np.uint8(_BG_TOP[2] + (_BG_BOT[2] - _BG_TOP[2]) * ratio)
    arr[:, :, 3] = 255
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------------------
# Layer 2: 肺部轮廓（平滑曲线 + 白色描边）
# ---------------------------------------------------------------------------

def _render_lung_outline(w, h, score, params) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    lung_h = h * 0.40
    cx = w * 0.42
    cy = h * 0.48
    fill_color = params["main_color"] + (255,)

    for side in ["right", "left"]:
        pts = _generate_lung_polygon(cx, cy, lung_h, side)
        if len(pts) >= 3:
            flat = [(int(p[0]), int(p[1])) for p in pts]
            draw.polygon(flat, fill=fill_color)
            # 手动绘制描边（超采样下需要更粗的线条才清晰）
            outline_width = _s(2)
            for i in range(len(flat)):
                p1 = flat[i]
                p2 = flat[(i + 1) % len(flat)]
                draw.line([p1, p2], fill=_LUNG_STROKE, width=outline_width)
    return img


# ---------------------------------------------------------------------------
# 气道渲染（参考图风格：软骨环气管 + 深红色支气管树）
# ---------------------------------------------------------------------------

def _draw_bronchi_branch(draw, x, y, angle, length, width,
                         depth, max_depth, rng, bounds, poly):
    """递归绘制支气管分支 — 深红色"""
    if depth > max_depth or length < _s(4) or width < 1.0:
        return
    end_x = x + length * math.cos(angle)
    end_y = y + length * math.sin(angle)
    end_x = max(bounds[0] + 3, min(bounds[2] - 3, end_x))
    end_y = max(bounds[1] + 3, min(bounds[3] - 3, end_y))
    darkness = 1 - depth * 0.12
    br_color = (
        _clamp(int(_BRONCHI_COLOR[0] * darkness)),
        _clamp(int(_BRONCHI_COLOR[1] * darkness * 0.85)),
        _clamp(int(_BRONCHI_COLOR[2] * darkness * 0.85)),
        _clamp(220 - depth * 20),
    )
    draw.line([(int(x), int(y)), (int(end_x), int(end_y))],
              fill=br_color, width=max(1, int(width)))
    branch_count = 2 if depth > 2 else rng.choice([2, 2, 3])
    for _ in range(branch_count):
        spread = 0.45 + depth * 0.15
        new_angle = angle + rng.uniform(-spread, spread)
        new_length = length * rng.uniform(0.60, 0.78)
        new_width = width * rng.uniform(0.55, 0.70)
        _draw_bronchi_branch(draw, end_x, end_y, new_angle,
                             new_length, new_width, depth + 1,
                             max_depth, rng, bounds, poly)


def _render_airways(w, h, score, params) -> Image.Image:
    """
    完整气道系统：
    1) 气管 — 浅桃色垂直管 + 水平软骨环纹理
    2) 主支气管 — 从分叉点到肺门
    3) 支气管树 — 深红色多层递归分支（参考图最突出特征）
    """
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    lung_h = h * 0.40
    cx = w * 0.42
    cy = h * 0.48
    wf = params["airway_width"]

    right_poly = _generate_lung_polygon(cx, cy, lung_h, "right")
    left_poly = _generate_lung_polygon(cx, cy, lung_h, "left")
    rw = lung_h * 0.48
    lw = lung_h * 0.38

    # ── 1) 气管 Trachea（带软骨环）──
    trachea_top = cy - lung_h * 0.62
    bifurcation = cy - lung_h * 0.30
    tw = max(_s(4), int(_s(14) * wf))

    draw.rectangle(
        [int(cx - tw // 2), int(trachea_top), int(cx + tw // 2), int(bifurcation)],
        fill=_TRACHEA_TUBE + (230,),
    )
    ring_spacing = max(_s(6), int(tw * 0.7))
    ring_y = int(trachea_top) + ring_spacing
    while ring_y < int(bifurcation):
        draw.line(
            [(int(cx - tw // 2 + _s(1)), ring_y), (int(cx + tw // 2 - _s(1)), ring_y)],
            fill=_TRACHEA_RING + (180,), width=max(1, tw // 8),
        )
        ring_y += ring_spacing

    # ── 2) 主支气管 Main Bronchi ──
    bw_main = max(_s(3), int(_s(9) * wf))

    right_hilum_x = cx + rw * 0.15
    right_hilum_y = cy - lung_h * 0.04
    draw.line([(int(cx), int(bifurcation)), (int(right_hilum_x), int(right_hilum_y))],
              fill=_BRONCHI_COLOR + (235,), width=bw_main)

    left_hilum_x = cx - lw * 0.10
    left_hilum_y = cy + h * 0.01
    draw.line([(int(cx), int(bifurcation)), (int(left_hilum_x), int(left_hilum_y))],
              fill=_BRONCHI_COLOR + (235,), width=bw_main)

    # ── 3) 支气管树 Bronchial Tree（深红色多层递归）──
    rng = random.Random(today_seed() + 500)
    max_depth = 6 if score >= 70 else (5 if score >= 40 else 4)

    for side in ["right", "left"]:
        sign = 1 if side == "right" else -1
        poly = right_poly if side == "right" else left_poly
        curr_w = rw if side == "right" else lw

        if side == "right":
            hx, hy = right_hilum_x, right_hilum_y
            base_angles = [-0.65, -0.15, 0.35]
            base_lengths = [curr_w * 0.28, curr_w * 0.22, curr_w * 0.26]
        else:
            hx, hy = left_hilum_x, left_hilum_y
            base_angles = [-2.55, -2.05, -1.50]
            base_lengths = [curr_w * 0.28, curr_w * 0.22, curr_w * 0.26]

        bnd = _get_lung_bounds(cx, cy, lung_h, side)
        for ang_idx in range(len(base_angles)):
            a = base_angles[ang_idx]
            L = base_lengths[ang_idx]
            _draw_bronchi_branch(draw, hx, hy, a, L, bw_main * 0.55, 1,
                                 max_depth, rng, bnd, poly)

    return img


# ---------------------------------------------------------------------------
# Layer 3: 焦油斑点
# ---------------------------------------------------------------------------

def _render_tar_spots(w, h, score, params, seed) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if params["tar_density"] < 0.02:
        return img
    draw = ImageDraw.Draw(img)
    rng = random.Random(seed + 100)
    offset = params["spot_offset"]
    lung_h = h * 0.40
    cx = w * 0.42
    cy = h * 0.48
    right_poly = _generate_lung_polygon(cx, cy, lung_h, "right")
    left_poly = _generate_lung_polygon(cx, cy, lung_h, "left")

    num_spots = int(params["tar_density"] * 180)
    for _ in range(num_spots):
        side = rng.choice(["right", "left"])
        poly = right_poly if side == "right" else left_poly
        curr_w = lung_h * 0.48 if side == "right" else lung_h * 0.38
        sign = 1 if side == "right" else -1
        for _ in range(5):
            sx = cx + sign * rng.uniform(curr_w * 0.08, curr_w * 0.88) + offset
            sy = cy + rng.uniform(-lung_h * 0.32, lung_h * 0.28) + offset
            if _point_in_polygon(sx, sy, poly):
                break
        spot_r = rng.uniform(_s(2), _s(8) + params["tar_density"] * _s(6))
        darkness = rng.uniform(0.5, 1.0) * params["tar_density"]
        spot_color = (_clamp(30+20*(1-darkness)), _clamp(15+10*(1-darkness)),
                     _clamp(5), _clamp(180*darkness))
        draw.ellipse([sx-spot_r, sy-spot_r, sx+spot_r, sy+spot_r], fill=spot_color)

    for i in range(params["bullae_count"]):
        side = rng.choice(["right", "left"])
        poly = right_poly if side == "right" else left_poly
        curr_w = lung_h * 0.48 if side == "right" else lung_h * 0.38
        sign = 1 if side == "right" else -1
        bx = cx + sign * rng.uniform(curr_w * 0.15, curr_w * 0.75)
        by = cy + rng.uniform(-lung_h * 0.22, lung_h * 0.18)
        br = rng.uniform(_s(8), _s(20))
        bi = (_clamp(80+40*(1-params["tar_density"])), _clamp(70+30*(1-params["tar_density"])),
               _clamp(60+20*(1-params["tar_density"])), 120)
        draw.ellipse([bx-br, by-br, bx+br, by+br], fill=bi, outline=(40,20,10,160), width=_s(2))
    return img


# ---------------------------------------------------------------------------
# Layer 4: 血管
# ---------------------------------------------------------------------------

def _draw_vessel_branch(draw, x, y, angle, length, width, depth, max_depth, alpha_base, rng):
    if depth > max_depth or length < _s(3) or width < 1.0:
        return
    end_x = x + length * math.cos(angle)
    end_y = y + length * math.sin(angle)
    alpha = _clamp(alpha_base * (1 - depth * 0.15))
    vc = (_clamp(140+rng.randint(-15,15)), _clamp(50+rng.randint(-10,10)),
          _clamp(50+rng.randint(-10,10)), alpha)
    draw.line([(int(x),int(y)), (int(end_x),int(end_y))], fill=vc, width=max(1,int(width)))
    branch_count = rng.choice([1,2,2,2])
    for _ in range(branch_count):
        na = angle + rng.uniform(-0.7, 0.7)
        nl = length * rng.uniform(0.55, 0.75)
        nw = width * 0.6
        _draw_vessel_branch(draw, end_x, end_y, na, nl, nw, depth+1, max_depth, alpha_base, rng)


def _render_vessels(w, h, score, params, seed) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    vis = params["vessel_visibility"]
    if vis < 0.03:
        return img
    draw = ImageDraw.Draw(img)
    rng = random.Random(seed + 200)
    alpha_base = _clamp(255 * vis + params["vessel_alpha_shift"])
    lung_h = h * 0.40
    cx = w * 0.42
    cy = h * 0.48
    right_poly = _generate_lung_polygon(cx, cy, lung_h, "right")
    left_poly = _generate_lung_polygon(cx, cy, lung_h, "left")
    rw = lung_h * 0.48
    lw = lung_h * 0.38

    for side in ["right", "left"]:
        sign = 1 if side == "right" else -1
        cw = rw if side == "right" else lw
        hx = cx + sign * cw * 0.15 if side == "right" else cx - cw * 0.12
        hy = cy - lung_h * 0.05 if side == "right" else cy - lung_h * 0.02
        num_main = rng.randint(2, 4)
        for _ in range(num_main):
            if side == "right":
                angle = rng.uniform(-0.9, 0.8)
            else:
                angle = rng.uniform(math.pi - 0.8, math.pi + 0.9)
            ml = cw * rng.uniform(0.15, 0.26)
            ex = hx + ml * math.cos(angle)
            ey = hy + ml * math.sin(angle)
            bounds = _get_lung_bounds(cx, cy, lung_h, side)
            ex = max(bounds[0]+5, min(bounds[2]-5, ex))
            ey = max(bounds[1]+5, min(bounds[3]-5, ey))
            _draw_vessel_branch(draw, hx, hy, angle, ml, _s(3.5)*vis, 0, 4, alpha_base, rng)
    return img


# ---------------------------------------------------------------------------
# Layer 5: 纹理
# ---------------------------------------------------------------------------

def _render_texture(w, h, score, params, seed) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lung_h = h * 0.40
    cx = w * 0.42
    cy = h * 0.48
    rng = random.Random(seed + 300)
    rng_np = np.random.RandomState(seed + 300)
    noise_arr = rng_np.randint(0, 30, size=(h//4, w//4), dtype=np.uint8)
    noise_alpha = _clamp(20 + 15*(1-score/100))
    noise_rgba = np.zeros((h//4, w//4, 4), dtype=np.uint8)
    noise_rgba[:,:,0] = noise_arr; noise_rgba[:,:,1]=noise_arr; noise_rgba[:,:,2]=noise_arr; noise_rgba[:,:,3]=noise_alpha
    noise_img = Image.fromarray(noise_rgba,"RGBA").resize((w,h), Image.BILINEAR)
    mask = Image.new("L",(w,h),0); md = ImageDraw.Draw(mask)
    for side in ["right","left"]:
        pts = _generate_lung_polygon(cx, cy, lung_h, side)
        if len(pts)>=3:
            md.polygon([(int(p[0]),int(p[1])) for p in pts], fill=255)
    result = Image.new("RGBA",(w,h),(0,0,0,0)); result.paste(noise_img, mask=mask)
    return result


# ---------------------------------------------------------------------------
# Layer 6: 高光
# ---------------------------------------------------------------------------

def _render_gloss(w, h, score, params) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gloss = params["gloss"]
    if gloss < 0.02:
        return img
    lung_h = h * 0.40
    cx = w * 0.42; cy = h * 0.48
    ox, oy = params["gloss_offset"]
    gcx = cx + ox; gcy = cy - lung_h*0.15 + oy
    radius = int(lung_h * 0.5)
    draw = ImageDraw.Draw(img)
    steps = max(1, int(radius*gloss))
    for i in range(steps, 0, -1):
        ratio = i/steps; r = int(radius*ratio)
        alpha = _clamp(40*gloss*(1-ratio))
        if r<2: continue
        draw.ellipse([gcx-r,gcy-r,gcx+r,gcy+r], fill=(255,255,255,alpha))
    return img


# ---------------------------------------------------------------------------
# Layer 7: 信息面板
# ---------------------------------------------------------------------------

def _rounded_rect(draw, xy, radius, fill):
    x0,y0,x1,y1 = xy
    draw.rectangle([x0+radius,y0,x1-radius,y1], fill=fill)
    draw.rectangle([x0,y0+radius,x1,y1-radius], fill=fill)
    draw.pieslice([x0,y0,x0+2*radius,y0+2*radius],180,270,fill=fill)
    draw.pieslice([x1-2*radius,y0,x1,y0+2*radius],270,360,fill=fill)
    draw.pieslice([x0,y1-2*radius,x0+2*radius,y1],90,180,fill=fill)
    draw.pieslice([x1-2*radius,y1-2*radius,x1,y1],0,90,fill=fill)


def _draw_progress_bar(draw, x, y, w, h, progress, color):
    """绘制进度条 — 圆角矩形，无边框，无黑色横线"""
    # 背景（纯色不透明，避免边缘黑线）
    bg_color = (25, 30, 36, 255)
    r = max(1, h // 3)  # 圆角半径
    # 圆角背景
    _rounded_rect(draw, (x, y, x + w, y + h), r, bg_color)
    # 填充条
    bar_w = max(0, int(w * min(1.0, progress)))
    if bar_w > r * 2:
        _rounded_rect(draw, (x + _s(1), y + _s(1), x + bar_w - _s(1), y + h - _s(1)), r - 1, color)
    elif bar_w > 0:
        draw.rectangle([x, y, x + bar_w, y + h], fill=color)
    # 高光线
    highlight_y = y + h // 3
    if bar_w > _s(4):
        draw.line([(x + r, highlight_y), (x + bar_w - r, highlight_y)],
                  fill=(255, 255, 255, 50), width=_s(1))


def _draw_divider(draw, x, y, width):
    """绘制水平分隔线"""
    draw.line([(x, y), (x + width, y)], fill=PANEL_STYLE["divider_color"], width=_s(1))


def _draw_glow_text(draw, pos, text, font, fill):
    """绘制带微光效果的文字（在文字下方偏移1px画暗影）"""
    x, y = pos
    r, g, b, a = fill
    # 暗影
    draw.text((x + _s(1), y + _s(1)), text, fill=(0, 0, 0, min(180, a)), font=font)
    # 主文字
    draw.text((x, y), text, fill=fill, font=font)


def _render_info_panel(w, h, streak_days, cigarettes_avoided,
                       health_score, next_milestone, days_to_milestone) -> Image.Image:
    """渲染右侧信息面板 — 现代卡片风格，大字清晰（超采样版）"""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pw = _s(320)
    pad = _s(24)
    br = _s(18)
    bg = PANEL_STYLE["background"]

    panel_x = w - pw - _s(40)
    panel_y = int(h * 0.15)

    # ── 先计算内容高度以自适应卡片 ──
    # 各区块高度估算（超采样像素）— 增加行间距避免拥挤
    section_heights = [
        _s(24) + _s(56) + _s(14),   # 1) 连续戒烟: label + value + divider
        _s(24) + _s(56) + _s(14),   # 2) 累计少吸
        _s(26) + _s(68) + _s(14),   # 3) 健康度（含进度条）
        _s(24) + _s(28) + _s(26) + _s(14),  # 4) 里程碑
        _s(24) + _s(26),            # 5) 当前阶段
    ]
    content_h = sum(section_heights) + pad * 2 + _s(10)  # padding top+bottom + top accent
    panel_h = content_h

    # ── 卡片背景 ──
    _rounded_rect(draw, (panel_x, panel_y, panel_x + pw, panel_y + panel_h), br, bg)

    # ── 卡片顶部装饰线 ──
    accent_top = PANEL_STYLE["accent_quit"]
    draw.rectangle([panel_x + br, panel_y, panel_x + pw - br, panel_y + _s(3)],
                   fill=accent_top[:3] + (120,))

    # ── 字体加载（超采样：字号 ×RENDER_SCALE）──
    f_title = _load_font(_s(22), bold=True)       # 标题：戒烟天数等
    f_value = _load_font(_s(48), bold=True)        # 大数值
    f_label = _load_font(_s(15), light=True)       # 标签文字
    f_small = _load_font(_s(14))                   # 小说明文字
    f_health_val = _load_font(_s(56), bold=True)   # 健康度大字

    px = panel_x + pad
    py = panel_y + pad + _s(6)
    content_w = pw - pad * 2   # 内容可用宽度

    # ── 1) 连续戒烟 ──
    draw.text((px, py), "连续戒烟", fill=PANEL_STYLE["label_color"], font=f_label)
    py += _s(22)
    _draw_glow_text(draw, (px, py), f"{streak_days}", f_value, PANEL_STYLE["accent_quit"])
    day_font = _load_font(_s(18))
    draw.text((px + int(f_value.getlength(f"{streak_days}")) + _s(6), py + _s(22)),
              "天", fill=(200, 210, 200, 180), font=day_font)
    py += _s(54)

    _draw_divider(draw, px, py, content_w)
    py += _s(12)

    # ── 2) 累计少吸 ──
    draw.text((px, py), "累计少吸", fill=PANEL_STYLE["label_color"], font=f_label)
    py += _s(22)
    _draw_glow_text(draw, (px, py), f"{cigarettes_avoided}", f_value, PANEL_STYLE["accent_quit"])
    draw.text((px + int(f_value.getlength(f"{cigarettes_avoided}")) + _s(6), py + _s(22)),
              "支", fill=(200, 210, 200, 180), font=day_font)
    py += _s(54)

    _draw_divider(draw, px, py, content_w)
    py += _s(12)

    # ── 3) 健康度 ──
    draw.text((px, py), "肺部健康度", fill=PANEL_STYLE["label_color"], font=f_label)
    py += _s(24)
    if health_score < 40:
        h_color = PANEL_STYLE["accent_danger"]
    elif health_score < 70:
        h_color = PANEL_STYLE["accent_warn"]
    else:
        h_color = PANEL_STYLE["accent_health"]
    _draw_glow_text(draw, (px, py), f"{int(health_score)}", f_health_val, h_color)
    # 进度条在数值右侧
    bar_x = px + int(f_health_val.getlength(f"{int(health_score)}")) + _s(12)
    bar_y = py + _s(18)
    bar_w = content_w - (bar_x - px)
    bar_h = _s(16)
    if bar_w > _s(40):
        _draw_progress_bar(draw, bar_x, bar_y, bar_w, bar_h, health_score / 100.0, h_color)
    py += _s(64)

    _draw_divider(draw, px, py, content_w)
    py += _s(12)

    # ── 4) 下个里程碑 ──
    draw.text((px, py), "下个里程碑", fill=PANEL_STYLE["label_color"], font=f_label)
    py += _s(22)
    ms_font = _load_font(_s(16), bold=True)
    ms_text = f"{next_milestone[0]}天 — {next_milestone[1]}"
    _draw_glow_text(draw, (px, py), ms_text, ms_font, PANEL_STYLE["accent_warn"])
    py += _s(26)
    draw.text((px, py), f"还需坚持 {days_to_milestone} 天",
              fill=(150, 160, 170, 180), font=f_small)
    py += _s(26)

    _draw_divider(draw, px, py, content_w)
    py += _s(12)

    # ── 5) 当前状态 ──
    draw.text((px, py), "当前阶段", fill=PANEL_STYLE["label_color"], font=f_label)
    py += _s(22)
    if health_score < 40:
        dt, dc = "器质性损伤阶段", PANEL_STYLE["accent_danger"]
    elif health_score < 70:
        dt, dc = "部分可逆恢复期", (255, 220, 100, 255)
    else:
        dt, dc = "良性恢复期", PANEL_STYLE["accent_quit"]
    dt_font = _load_font(_s(16), bold=True)
    _draw_glow_text(draw, (px, py), dt, dt_font, dc)

    return img


# ---------------------------------------------------------------------------
# 状态文本选择
# ---------------------------------------------------------------------------

def get_status_text(health_score, streak_days, cigarettes_today, reversible) -> str:
    rng = random.Random(today_seed())
    if cigarettes_today > 0:
        return rng.choice(STATUS_TEXTS["smoking_light"]) if cigarettes_today <= 5 else rng.choice(STATUS_TEXTS["smoking_heavy"])
    for key in ["quit_3650","quit_1825","quit_730","quit_365","quit_180","quit_90","quit_30","quit_14","quit_7","quit_3","quit_2","quit_1"]:
        if streak_days >= int(key.replace("quit_","")):
            return STATUS_TEXTS[key]
    if streak_days >= 3650: return STATUS_TEXTS["quit_stable"]
    if streak_days > 0: return rng.choice(STATUS_TEXTS["quit_generic"])
    if reversible: return STATUS_TEXTS["damage_reversible"]
    elif health_score < 40: return STATUS_TEXTS["damage_irreversible"]
    else: return STATUS_TEXTS["damage_partial"]


# ---------------------------------------------------------------------------
# 主渲染入口
# ---------------------------------------------------------------------------

def generate_lung_image(
    health_score: float,
    streak_days: int = 0,
    cigarettes_avoided: int = 0,
    next_milestone: tuple = (30, "肺自洁功能恢复"),
    days_to_milestone: int = 30,
    cigarettes_today: int = 0,
    resolution: tuple = None,
) -> Image.Image:
    """
    生成肺部壁纸 — 使用 RENDER_SCALE 倍超采样渲染后 Lanczos 降采样

    流程：
    1. 获取目标物理分辨率 (w, h) — 如 1920×1080
    2. 以 (w×RENDER_SCALE, h×RENDER_SCALE) 内部分辨率渲染所有图层
    3. 用 Image.LANCZOS 高质量降采样到 (w, h)
    4. 可选轻锐化增强文字边缘
    """
    if resolution is None:
        resolution = get_screen_resolution()
    w, h = resolution

    # ── 超采样内部分辨率 ──
    rw, rh = w * RENDER_SCALE, h * RENDER_SCALE
    seed = today_seed()
    params = _compute_params(health_score, seed)

    # ── 在 2x 分辨率下渲染所有图层 ──
    canvas = _render_background(rw, rh, health_score)
    canvas = Image.alpha_composite(canvas, _render_lung_outline(rw, rh, health_score, params))
    canvas = Image.alpha_composite(canvas, _render_airways(rw, rh, health_score, params))
    canvas = Image.alpha_composite(canvas, _render_tar_spots(rw, rh, health_score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_vessels(rw, rh, health_score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_texture(rw, rh, health_score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_gloss(rw, rh, health_score, params))
    canvas = Image.alpha_composite(canvas, _render_info_panel(rw, rh, streak_days, cigarettes_avoided, health_score, next_milestone, days_to_milestone))
    _draw_status_text(canvas, rw, rh, health_score, streak_days, cigarettes_today)

    # ── Lanczos 高质量降采样到目标分辨率 ──
    canvas = canvas.resize((w, h), Image.LANCZOS)

    # ── 轻锐化：补偿 Lanczos 降采样带来的轻微柔化，让文字更利落 ──
    canvas = canvas.filter(ImageFilter.UnsharpMask(radius=1, percent=120, threshold=2))

    return canvas


def _draw_status_text(img, w, h, health_score, streak_days, cigarettes_today):
    """绘制肺部下方的状态提示文字 — 大字清晰，带投影"""
    reversible = health_score >= 40
    text = get_status_text(health_score, streak_days, cigarettes_today, reversible)
    draw = ImageDraw.Draw(img)

    # 字号按分辨率缩放（1920x1080 基准为 22px）
    base_size = max(18, int(h * 0.0204))
    font = _load_font(base_size, bold=True)

    lung_h = h * 0.40
    text_y = int(h * 0.48 + lung_h * 0.48 + 24)
    text_x = int(w * 0.42)

    # 居中计算
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    x = text_x - tw // 2

    # 文字颜色 — 根据状态变化
    if cigarettes_today > 0:
        text_color = (255, 180, 130, 240)    # 橙色（正在吸烟）
    elif health_score < 40:
        text_color = (255, 140, 120, 240)    # 红色（危险）
    elif health_score < 70:
        text_color = (255, 220, 150, 240)    # 黄色（恢复中）
    else:
        text_color = (160, 230, 180, 240)    # 绿色（良好）

    # 投影 + 主文字
    draw.text((x + _s(2), text_y + _s(2)), text, fill=(0, 0, 0, 140), font=font)
    draw.text((x, text_y), text, fill=text_color, font=font)


# ---------------------------------------------------------------------------
# 色标比对卡生成 — 1~100 健康度肺部横向长图（无信息面板）
# ---------------------------------------------------------------------------

def _render_lung_only(w, h, score, params, seed):
    """仅渲染肺部核心图层（背景+肺形+气道+焦油+血管+纹理+高光），不含信息面板和状态文字
    正确处理 RENDER_SCALE：先以 2x 内部分辨率渲染，再 Lanczos 降采样到目标尺寸
    """
    rw, rh = w * RENDER_SCALE, h * RENDER_SCALE
    canvas = _render_background(rw, rh, score)
    canvas = Image.alpha_composite(canvas, _render_lung_outline(rw, rh, score, params))
    canvas = Image.alpha_composite(canvas, _render_airways(rw, rh, score, params))
    canvas = Image.alpha_composite(canvas, _render_tar_spots(rw, rh, score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_vessels(rw, rh, score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_texture(rw, rh, score, params, seed))
    canvas = Image.alpha_composite(canvas, _render_gloss(rw, rh, score, params))
    # Lanczos 降采样到目标分辨率
    canvas = canvas.resize((w, h), Image.LANCZOS)
    return canvas


def generate_color_scale_card(
    scores=None,
    cell_width: int = 65,
    cell_height: int = 78,
    cols: int = 20,
    label_h: int = 16,
    gap_x: int = 3,
    gap_y: int = 5,
    output_path: str = None,
) -> Image.Image:
    """
    生成 1~100 健康度色标比对卡 — 纯肺部图横向排列，带健康度数字标注

    默认尺寸按 1080p 屏幕 90% 宽度设计（~1380px），5行20列一次显示完。

    Args:
        scores: 要生成的健康度列表，默认 range(1, 101)
        cell_width: 每个单元格宽度（像素，最终输出分辨率）
        cell_height: 每个单元格高度（像素）
        cols: 每行多少个（超过则换行）
        label_h: 底部数字标注区高度
        gap_x: 水平间距
        gap_y: 垂直间距
        output_path: 如指定则保存到文件

    Returns:
        PIL.Image — 色标比对卡图像（RGBA）
    """
    if scores is None:
        scores = list(range(1, 101))

    rows = (len(scores) + cols - 1) // cols

    # 总画布尺寸
    total_w = cols * (cell_width + gap_x) - gap_x + 8   # 左右边距各4px
    total_h = rows * (cell_height + gap_y + label_h) - gap_y + 8 + 24  # +24 标题区

    card_canvas = Image.new("RGBA", (total_w, total_h), (18, 48, 45, 255))
    card_draw = ImageDraw.Draw(card_canvas)

    # 标题
    title_font = _load_font(12, bold=True)
    title_text = "LungMirror 肺部健康度色标"
    tbbox = card_draw.textbbox((0, 0), title_text, font=title_font)
    tw = tbbox[2] - tbbox[0]
    card_draw.text(((total_w - tw) // 2, 4), title_text,
                   fill=(200, 220, 210, 230), font=title_font)

    # 偏移：标题下方开始
    offset_y = 24
    font_score = _load_font(10, bold=True)
    font_stage = _load_font(7, light=True)

    for idx, score in enumerate(scores):
        col = idx % cols
        row = idx // cols
        x = 4 + col * (cell_width + gap_x)
        y = offset_y + row * (cell_height + gap_y + label_h)

        # ── 用固定种子保证同一分数每次渲染一致 ──
        seed = 20260615 + score * 137
        params = _compute_params(float(score), seed)

        # 渲染纯肺部图（内部2x渲染+降采样）
        try:
            lung_img = _render_lung_only(cell_width, cell_height, float(score), params, seed)
        except Exception:
            # 降级：纯色方块
            base_color = lung_color(float(score))
            lung_img = Image.new("RGBA", (cell_width, cell_height),
                                 base_color + (255,))

        # 圆角矩形裁剪蒙版
        mask = Image.new("L", (cell_width, cell_height), 0)
        mdraw = ImageDraw.Draw(mask)
        r = min(5, cell_width // 10, cell_height // 10)
        _rounded_rect(mdraw, (0, 0, cell_width - 1, cell_height - 1), r, 255)

        # 贴到画布上（带圆角蒙版）
        cell_with_mask = Image.new("RGBA", (cell_width, cell_height), (0, 0, 0, 0))
        cell_with_mask.paste(lung_img, mask=mask)
        card_canvas.paste(cell_with_mask, (x, y), cell_with_mask)

        # 边框
        border_overlay = Image.new("RGBA", (cell_width, cell_height), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(border_overlay)
        border_color = (255, 255, 255, 35)
        bdraw.rectangle([0, 0, cell_width - 1, cell_height - 1], outline=border_color, width=1)
        card_canvas.paste(border_overlay, (x, y), border_overlay)

        # ── 数字标注 ──
        score_text = str(score)
        sw = card_draw.textlength(score_text, font=font_score)
        sx = x + (cell_width - sw) // 2
        sy = y + cell_height + 2

        # 颜色随分数渐变
        if score < 35:
            scolor = (255, 120, 110, 255)
        elif score < 60:
            scolor = (255, 190, 90, 255)
        elif score < 80:
            scolor = (120, 200, 255, 255)
        else:
            scolor = (100, 235, 160, 255)

        card_draw.text((sx, sy), score_text, fill=scolor, font=font_score)

        # 阶段标签（紧凑模式，只标关键分界）
        show_stage = score in (1, 30, 31, 55, 56, 80, 81, 100)
        if show_stage:
            if score <= 30:
                stage = "损伤"
                stage_color = (255, 100, 100, 180)
            elif score <= 55:
                stage = "恢复"
                stage_color = (255, 200, 80, 180)
            elif score <= 80:
                stage = "好转"
                stage_color = (100, 190, 255, 180)
            else:
                stage = "健康"
                stage_color = (80, 230, 140, 180)

            stw = card_draw.textlength(stage, font=font_stage)
            card_draw.text((x + (cell_width - stw) // 2, sy + 10), stage,
                        fill=stage_color, font=font_stage)

    if output_path:
        card_canvas.save(output_path, "PNG")

    return card_canvas
