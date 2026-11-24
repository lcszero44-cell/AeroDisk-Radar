"""
AeroDisk Radar — Exclusive High-Resolution Icon Generator (Pillow)
Generates assets/aerodisk.ico (256x256, 128x128, 64x64, 32x32) with 4x supersampling:
- Dark rounded square background (#111827) with subtle metallic border
- Concentric Emerald Green (#10B981) circular storage radar rings & subtle sweep glow
- Three glossy orbiting spheres/bubbles in Amber Orange (#F59E0B) and Gold (#FBBF24 / #FDE68A)
- Zero lightning bolts, zero blue/cyan accents
"""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter


def _draw_glossy_sphere(
    base: Image.Image,
    cx: float,
    cy: float,
    r: float,
    outer_color: tuple[int, int, int, int],
    inner_color: tuple[int, int, int, int],
    rim_color: tuple[int, int, int, int],
) -> None:
    # Soft ambient glow behind the sphere
    glow_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    gr = r * 1.48
    gd.ellipse([cx - gr, cy - gr, cx + gr, cy + gr], fill=(outer_color[0], outer_color[1], outer_color[2], 95))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=r * 0.45))
    base.alpha_composite(glow_layer)

    # Sphere body with concentric gradient shading
    sphere = Image.new("RGBA", base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sphere)
    steps = 18
    for i in range(steps):
        t = i / (steps - 1)
        cur_r = r * (1.0 - t * 0.72)
        ox = cx - r * 0.22 * t
        oy = cy - r * 0.24 * t
        col = tuple(int(outer_color[c] + (inner_color[c] - outer_color[c]) * t) for c in range(3)) + (255,)
        sd.ellipse([ox - cur_r, oy - cur_r, ox + cur_r, oy + cur_r], fill=col)

    # Subtle bright rim
    sd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=rim_color, width=max(3, int(r * 0.1)))

    # Crisp specular highlight
    hr_x = r * 0.34
    hr_y = r * 0.22
    hx = cx - r * 0.28
    hy = cy - r * 0.32
    sd.ellipse([hx - hr_x, hy - hr_y, hx + hr_x, hy + hr_y], fill=(255, 251, 235, 195))

    base.alpha_composite(sphere)


def generate_aerodisk_icon(output_path: Path) -> None:
    # Render at 1024x1024 for razor-sharp anti-aliasing
    S = 1024
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 1. Dark Rounded Square Backdrop (#111827) + Metallic Border
    bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(bg)
    pad = 44
    radius = 216
    # Outer metallic bevel
    d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=radius, fill=(17, 24, 39, 255), outline=(107, 114, 128, 220), width=14)
    # Inner graphite recessed ring
    d.rounded_rectangle([pad + 18, pad + 18, S - pad - 18, S - pad - 18], radius=radius - 14, fill=(13, 17, 26, 255), outline=(55, 65, 81, 180), width=6)
    img.alpha_composite(bg)

    cx, cy = S / 2, S / 2

    # 2. Subtle Emerald Thermal Radar Sweep Glow
    sweep = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    swd = ImageDraw.Draw(sweep)
    radar_r = 352
    for idx in range(6):
        start_a = -68 + idx * 11
        end_a = start_a + 16
        alpha = max(12, 74 - idx * 11)
        swd.pieslice(
            [cx - radar_r, cy - radar_r, cx + radar_r, cy + radar_r],
            start=start_a,
            end=end_a,
            fill=(16, 185, 129, alpha),
        )
    sweep = sweep.filter(ImageFilter.GaussianBlur(radius=14))
    img.alpha_composite(sweep)

    # 3. Concentric Emerald Green Radar Rings + Subtle Crosshair
    rings_glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rgd = ImageDraw.Draw(rings_glow)
    ring_specs = [
        (352, (16, 185, 129, 235), 14),
        (252, (52, 211, 153, 210), 11),
        (148, (16, 185, 129, 195), 9),
    ]
    for r, col, w in ring_specs:
        rgd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=w + 8)
    rings_glow = rings_glow.filter(ImageFilter.GaussianBlur(radius=10))
    img.alpha_composite(rings_glow)

    rings_sharp = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rsd = ImageDraw.Draw(rings_sharp)
    # Crosshairs (subtle emerald)
    rsd.line([cx - 350, cy, cx + 350, cy], fill=(16, 185, 129, 68), width=5)
    rsd.line([cx, cy - 350, cx, cy + 350], fill=(16, 185, 129, 68), width=5)
    # Crisp concentric rings
    for r, col, w in ring_specs:
        rsd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=w)
    # Radar sweep leading arm
    arm_angle = math.radians(-58)
    ax = cx + math.cos(arm_angle) * 352
    ay = cy + math.sin(arm_angle) * 352
    rsd.line([cx, cy, ax, ay], fill=(52, 211, 153, 230), width=8)
    # Center emerald hub core
    rsd.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=(16, 185, 129, 255), outline=(167, 243, 208, 255), width=6)
    img.alpha_composite(rings_sharp)

    # 4. Three Orbiting Spheres/Bubbles in Amber Orange & Warm Gold
    # Large Amber Sphere (Drive C: bubble on outer/mid orbit - upper right)
    a1 = math.radians(-38)
    _draw_glossy_sphere(
        img,
        cx + math.cos(a1) * 252,
        cy + math.sin(a1) * 252,
        r=86,
        outer_color=(217, 119, 6, 255),   # Deep Amber #D97706
        inner_color=(251, 191, 36, 255),  # Bright Gold #FBBF24
        rim_color=(254, 243, 199, 235),
    )

    # Medium Gold Sphere (Drive D: bubble on outer orbit - lower left)
    a2 = math.radians(142)
    _draw_glossy_sphere(
        img,
        cx + math.cos(a2) * 308,
        cy + math.sin(a2) * 308,
        r=66,
        outer_color=(245, 158, 11, 255),  # Amber #F59E0B
        inner_color=(253, 230, 138, 255), # Warm Gold #FDE68A
        rim_color=(255, 251, 235, 230),
    )

    # Smaller Warm Amber Satellite Bubble (inner/mid orbit - lower right)
    a3 = math.radians(48)
    _draw_glossy_sphere(
        img,
        cx + math.cos(a3) * 168,
        cy + math.sin(a3) * 168,
        r=46,
        outer_color=(234, 88, 12, 255),   # Thermal Amber-Orange #EA580C
        inner_color=(251, 191, 36, 255),  # Gold #FBBF24
        rim_color=(254, 243, 199, 220),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Save multi-resolution ICO (256, 128, 64, 32)
    sizes = [(256, 256), (128, 128), (64, 64), (32, 32)]
    img_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    img_256.save(output_path, format="ICO", sizes=sizes)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "assets" / "aerodisk.ico"
    generate_aerodisk_icon(out)
    print(f"AeroDisk Radar icon generated: {out}")
