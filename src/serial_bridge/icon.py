# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""Vector-rendered Serial-to-Ethernet application icon (Qt + .ico builder)."""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_icon_image(size: int) -> QImage:
    """Render a crisp Serial (DB9) <-> Ethernet (RJ45) icon at ``size`` px."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(size)

    # Rounded dark-navy badge background
    pad = s * 0.04
    radius = s * 0.22
    bg_rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    grad = QLinearGradient(0, pad, 0, s - pad)
    grad.setColorAt(0.0, QColor("#1e293b"))
    grad.setColorAt(1.0, QColor("#0f172a"))
    p.setPen(QPen(QColor("#334155"), max(1.0, s * 0.03)))
    p.setBrush(grad)
    p.drawRoundedRect(bg_rect, radius, radius)

    # Top half-left: DB9 Serial connector (trapezoid D-sub shell + pins)
    shell_pen = QPen(QColor("#38bdf8"), max(1.0, s * 0.045))
    shell_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(shell_pen)
    p.setBrush(QColor("#0c4a6e"))

    db9 = QPainterPath()
    x0, x1 = s * 0.13, s * 0.45
    y0, y1 = s * 0.20, s * 0.50
    inset = s * 0.045
    db9.moveTo(x0, y0)
    db9.lineTo(x1, y0)
    db9.lineTo(x1 - inset, y1)
    db9.lineTo(x0 + inset, y1)
    db9.closeSubpath()
    p.drawPath(db9)

    # DB9 pins (5 top, 4 bottom)
    if size >= 24:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#bae6fd"))
        pr = max(1.0, s * 0.022)
        for i in range(5):
            cx = x0 + (x1 - x0) * (0.20 + i * 0.15)
            p.drawEllipse(QPointF(cx, y0 + (y1 - y0) * 0.35), pr, pr)
        for i in range(4):
            cx = x0 + (x1 - x0) * (0.275 + i * 0.15)
            p.drawEllipse(QPointF(cx, y0 + (y1 - y0) * 0.68), pr, pr)

    # Bottom half-right: RJ45 Ethernet jack (stepped port + gold pins)
    eth_pen = QPen(QColor("#34d399"), max(1.0, s * 0.045))
    eth_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(eth_pen)
    p.setBrush(QColor("#064e3b"))

    ex0, ex1 = s * 0.53, s * 0.87
    ey0, ey1 = s * 0.50, s * 0.82
    tab_w, tab_h = s * 0.13, s * 0.075
    eth = QPainterPath()
    cx_mid = (ex0 + ex1) / 2.0
    eth.moveTo(ex0, ey0 + tab_h)
    eth.lineTo(cx_mid - tab_w / 2.0, ey0 + tab_h)
    eth.lineTo(cx_mid - tab_w / 2.0, ey0)
    eth.lineTo(cx_mid + tab_w / 2.0, ey0)
    eth.lineTo(cx_mid + tab_w / 2.0, ey0 + tab_h)
    eth.lineTo(ex1, ey0 + tab_h)
    eth.lineTo(ex1, ey1)
    eth.lineTo(ex0, ey1)
    eth.closeSubpath()
    p.drawPath(eth)

    # RJ45 gold contact teeth along bottom inside
    if size >= 24:
        tooth_w = max(1.0, s * 0.022)
        p.setPen(QPen(QColor("#fbbf24"), tooth_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i in range(5):
            tx = ex0 + (ex1 - ex0) * (0.22 + i * 0.14)
            p.drawLine(QPointF(tx, ey1 - s * 0.05), QPointF(tx, ey1 - s * 0.15))

    # Bidirectional bridge arrows linking Serial <-> Ethernet
    arrow_w = max(1.2, s * 0.05)
    head = s * 0.085

    # Forward arrow (top-right: Serial -> Ethernet, amber/cyan)
    p.setPen(QPen(QColor("#f59e0b"), arrow_w, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(s * 0.52, s * 0.30), QPointF(s * 0.78, s * 0.30))
    p.drawLine(QPointF(s * 0.78, s * 0.30), QPointF(s * 0.78, s * 0.42))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#f59e0b"))
    p.drawPolygon(QPolygonF([
        QPointF(s * 0.78, s * 0.47),
        QPointF(s * 0.78 - head * 0.75, s * 0.47 - head),
        QPointF(s * 0.78 + head * 0.75, s * 0.47 - head),
    ]))

    # Reverse arrow (bottom-left: Ethernet -> Serial)
    p.setPen(QPen(QColor("#38bdf8"), arrow_w, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(s * 0.46, s * 0.72), QPointF(s * 0.22, s * 0.72))
    p.drawLine(QPointF(s * 0.22, s * 0.72), QPointF(s * 0.22, s * 0.60))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#38bdf8"))
    p.drawPolygon(QPolygonF([
        QPointF(s * 0.22, s * 0.55),
        QPointF(s * 0.22 - head * 0.75, s * 0.55 + head),
        QPointF(s * 0.22 + head * 0.75, s * 0.55 + head),
    ]))

    p.end()
    return img


def build_app_icon() -> QIcon:
    """Build a multi-resolution QIcon for window titlebar and taskbar."""
    icon = QIcon()
    for sz in ICON_SIZES:
        icon.addPixmap(QPixmap.fromImage(render_icon_image(sz)))
    return icon


def write_ico(path: Path) -> None:
    """Write a multi-resolution PNG-compressed Windows .ico file."""
    png_blobs: list[tuple[int, bytes]] = []
    for sz in (16, 24, 32, 48, 64, 128, 256):
        img = render_icon_image(sz)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        png_blobs.append((sz, bytes(buf.data())))

    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    offset = 6 + 16 * len(png_blobs)
    entries = []
    for sz, data in png_blobs:
        dim = 0 if sz >= 256 else sz
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b"".join(entries) + b"".join(d for _, d in png_blobs))
