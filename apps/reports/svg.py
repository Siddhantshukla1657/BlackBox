from datetime import datetime
from html import escape

from analysis.types import ChannelSeries


def render_72h_svg(
    channels: list[ChannelSeries],
    window_start: datetime,
    window_end: datetime,
    marker_title: str,
) -> str:
    """Render an inline SVG strip of the 72h window ending at the marker."""
    width = 760
    gutter = 112
    axis_h = 24
    strip_h = 34
    comparable = [ch for ch in channels if ch.kind != "note"]
    height = axis_h + max(1, len(comparable)) * strip_h + 8
    plot_w = width - gutter - 12
    span_s = max(1.0, (window_end - window_start).total_seconds())

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'role="img" class="bb-report-svg">',
        f"<title>72-hour trace before {escape(marker_title)}</title>",
        (
            f"<desc>Multi-channel trace from {window_start.strftime('%Y-%m-%d %H:%M UTC')} "
            f"to {window_end.strftime('%Y-%m-%d %H:%M UTC')} "
            f"across {len(comparable)} channels.</desc>"
        ),
        (
            f'<rect x="0" y="0" width="{width}" height="{height}" '
            'fill="#F5F6F6" stroke="#26292C" stroke-width="1"/>'
        ),
        (
            f'<line x1="{gutter}" y1="0" x2="{gutter}" y2="{height}" '
            'stroke="#26292C" stroke-width="1"/>'
        ),
        (
            f'<line x1="0" y1="{axis_h}" x2="{width}" y2="{axis_h}" '
            'stroke="#26292C" stroke-width="1"/>'
        ),
        (
            '<text x="8" y="16" font-family="Archivo, sans-serif" '
            'font-size="10" font-weight="600" fill="#4D5258">72 h window</text>'
        ),
        (
            f'<text x="{gutter + 6}" y="16" font-family="Archivo, sans-serif" '
            'font-size="10" fill="#4D5258">-72 h</text>'
        ),
        (
            f'<text x="{gutter + plot_w * 0.5:.1f}" y="16" '
            'font-family="Archivo, sans-serif" font-size="10" fill="#4D5258">-36 h</text>'
        ),
        (
            f'<text x="{gutter + plot_w - 36}" y="16" '
            'font-family="Archivo, sans-serif" font-size="10" fill="#4D5258">Marker</text>'
        ),
    ]

    for idx, ch in enumerate(comparable):
        sy = axis_h + idx * strip_h
        parts.append(
            f'<text x="8" y="{sy + strip_h / 2 + 4:.1f}" font-family="Archivo, sans-serif" '
            f'font-size="11" font-weight="600" fill="#26292C">{escape(ch.name)}</text>'
        )
        pts = sorted(
            [
                (ts, val)
                for ts, val in ch.events
                if window_start <= ts <= window_end
            ],
            key=lambda item: item[0],
        )
        if not pts:
            parts.append(
                f'<rect x="{gutter + 2}" y="{sy + 4}" width="{plot_w - 4}" height="{strip_h - 8}" '
                'fill="#E3E5E3" stroke="#C4C8C8" stroke-dasharray="3,3"/>'
            )
        else:
            nums = [v if v is not None else 1.0 for _, v in pts]
            min_v = min(nums)
            max_v = max(nums)
            if max_v == min_v:
                min_v -= 1.0
                max_v += 1.0

            coords: list[tuple[float, float]] = []
            for ts, val in pts:
                x = gutter + ((ts - window_start).total_seconds() / span_s) * plot_w
                v = val if val is not None else 1.0
                norm = (v - min_v) / (max_v - min_v)
                y = (sy + strip_h - 6) - norm * (strip_h - 12)
                coords.append((x, y))

            if ch.kind == "tap":
                base_y = sy + strip_h - 5
                for x, y in coords:
                    parts.append(
                        f'<line x1="{x:.1f}" y1="{base_y:.1f}" x2="{x:.1f}" y2="{y:.1f}" '
                        'stroke="#26292C" stroke-width="1.4"/>'
                    )
            else:
                path_d = " ".join(
                    f"{'M' if i == 0 else 'L'} {x:.1f} {y:.1f}"
                    for i, (x, y) in enumerate(coords)
                )
                parts.append(
                    f'<path d="{path_d}" fill="none" stroke="#26292C" stroke-width="1.3"/>'
                )
                for x, y in coords:
                    parts.append(
                        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.8" fill="#26292C"/>'
                    )

        parts.append(
            f'<line x1="0" y1="{sy + strip_h}" x2="{width}" y2="{sy + strip_h}" '
            'stroke="#C4C8C8" stroke-width="1"/>'
        )

    # Marker anchor line at the right edge of the 72h window
    marker_x = gutter + plot_w
    parts.append(
        f'<line x1="{marker_x:.1f}" y1="{axis_h}" x2="{marker_x:.1f}" y2="{height - 4}" '
        'stroke="#E8480C" stroke-width="2"/>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
