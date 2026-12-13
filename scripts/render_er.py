#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Генератор ER-диаграммы ИС «Санаторно-курортный комплекс».

Рисует логическую модель данных в нотации «вороньей лапки» (crow's foot):
  * прямоугольник — сущность, цвет заголовка — схема PostgreSQL;
  * PK / FK — первичный / внешний ключ;
  * ◆ — поле шифруется в приложении (AES-256-GCM).

Рендер выполняется в удвоенном масштабе с последующим уменьшением —
это даёт сглаживание линий средствами Pillow.

Запуск:
    python scripts/render_er.py [-o diagrams/er.png]

Зависимости: Pillow.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

# --------------------------------------------------------------------------
# Палитра схем
# --------------------------------------------------------------------------
SCHEMA_COLORS = {
    "core":     "#2F6DB5",
    "auth":     "#7B4FB0",
    "med":      "#B23A48",
    "catering": "#C77C0E",
    "fin":      "#2E7D5B",
    "audit":    "#5A6672",
}

SCHEMA_BODY = {
    "core":     "#EDF3FA",
    "auth":     "#F3EEF9",
    "med":      "#FCEEEF",
    "catering": "#FDF4E6",
    "fin":      "#EBF6F0",
    "audit":    "#EFF1F3",
}

SCHEMA_TITLES = {
    "core":     "core — общие данные",
    "auth":     "auth — сессии",
    "med":      "med — медицина",
    "catering": "catering — питание",
    "fin":      "fin — финансы",
    "audit":    "audit — журнал",
}

# --------------------------------------------------------------------------
# Модель
# --------------------------------------------------------------------------
@dataclass
class Entity:
    key: str
    title: str
    schema: str
    col: int
    row: int
    fields: list[tuple[str, str, str]] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


ENTITIES: list[Entity] = [
    # ---------------- строка 0 ----------------
    Entity("roles", "core.roles", "core", 0, 0, [
        ("id", "smallint", "PK"),
        ("code", "text", ""),
        ("name", "text", ""),
    ]),
    Entity("users", "core.users", "core", 1, 0, [
        ("id", "uuid", "PK"),
        ("role_id", "smallint", "FK"),
        ("employee_scope", "text", ""),
        ("email_enc", "bytea", "◆"),
        ("phone_enc", "bytea", "◆"),
        ("full_name_enc", "bytea", "◆"),
        ("password_hash", "text", ""),
        ("status", "enum", ""),
    ]),
    Entity("room_categories", "core.room_categories", "core", 2, 0, [
        ("id", "smallint", "PK"),
        ("code", "text", ""),
        ("name", "text", ""),
        ("capacity", "smallint", ""),
    ]),
    Entity("rooms", "core.rooms", "core", 3, 0, [
        ("id", "integer", "PK"),
        ("category_id", "smallint", "FK"),
        ("number", "text", ""),
        ("floor", "smallint", ""),
        ("status", "enum", ""),
    ]),
    Entity("room_rates", "fin.room_rates", "fin", 4, 0, [
        ("id", "integer", "PK"),
        ("category_id", "smallint", "FK"),
        ("season_from", "date", ""),
        ("season_to", "date", ""),
        ("price_per_night", "numeric", ""),
    ]),

    # ---------------- строка 1 ----------------
    Entity("user_documents", "core.user_documents", "core", 0, 1, [
        ("id", "uuid", "PK"),
        ("user_id", "uuid", "FK"),
        ("doc_type", "enum", ""),
        ("number_enc", "bytea", "◆"),
        ("number_hmac", "bytea", ""),
    ]),
    Entity("health_profiles", "med.health_profiles", "med", 1, 1, [
        ("client_id", "uuid", "PK,FK"),
        ("blood_type_enc", "bytea", "◆"),
        ("allergies_enc", "bytea", "◆"),
        ("chronic_conditions_enc", "bytea", "◆"),
        ("contraindications_enc", "bytea", "◆"),
    ]),
    Entity("bookings", "core.bookings", "core", 2, 1, [
        ("id", "uuid", "PK"),
        ("client_id", "uuid", "FK"),
        ("room_id", "integer", "FK"),
        ("check_in", "date", ""),
        ("check_out", "date", ""),
        ("status", "enum", ""),
        ("notes_enc", "bytea", "◆"),
    ]),
    Entity("invoices", "fin.invoices", "fin", 3, 1, [
        ("id", "uuid", "PK"),
        ("number", "text", ""),
        ("booking_id", "uuid", "FK"),
        ("client_id", "uuid", "FK"),
        ("amount", "numeric", ""),
        ("status", "enum", ""),
    ]),
    Entity("payments", "fin.payments", "fin", 4, 1, [
        ("id", "uuid", "PK"),
        ("invoice_id", "uuid", "FK"),
        ("amount", "numeric", ""),
        ("method", "enum", ""),
        ("status", "enum", ""),
        ("pan_token_enc", "bytea", "◆"),
    ]),

    # ---------------- строка 2 ----------------
    Entity("sessions", "auth.sessions", "auth", 0, 2, [
        ("id", "uuid", "PK"),
        ("user_id", "uuid", "FK"),
        ("refresh_token_hash", "bytea", ""),
        ("csrf_token_hash", "bytea", ""),
        ("expires_at", "timestamptz", ""),
        ("revoked_at", "timestamptz", ""),
    ]),
    Entity("diet_assignments", "med.diet_assignments", "med", 1, 2, [
        ("id", "uuid", "PK"),
        ("booking_id", "uuid", "FK"),
        ("diet_id", "smallint", "FK"),
        ("assigned_by", "uuid", "FK"),
        ("valid_from", "date", ""),
        ("valid_to", "date", ""),
    ]),
    Entity("prescriptions", "med.prescriptions", "med", 2, 2, [
        ("id", "uuid", "PK"),
        ("booking_id", "uuid", "FK"),
        ("client_id", "uuid", "FK"),
        ("procedure_id", "integer", "FK"),
        ("doctor_id", "uuid", "FK"),
        ("diagnosis_enc", "bytea", "◆"),
        ("status", "enum", ""),
    ]),
    Entity("procedures", "med.procedures", "med", 3, 2, [
        ("id", "integer", "PK"),
        ("code", "text", ""),
        ("name", "text", ""),
        ("category", "text", ""),
        ("contraindications_enc", "bytea", "◆"),
    ]),
    Entity("service_prices", "fin.service_prices", "fin", 4, 2, [
        ("id", "integer", "PK"),
        ("procedure_id", "integer", "FK"),
        ("price", "numeric", ""),
        ("valid_from", "date", ""),
    ]),

    # ---------------- строка 3 ----------------
    Entity("audit_events", "audit.events", "audit", 0, 3, [
        ("id", "bigint", "PK"),
        ("occurred_at", "timestamptz", ""),
        ("actor_user_id", "uuid", ""),
        ("action", "text", ""),
        ("outcome", "text", ""),
    ]),
    Entity("diets", "med.diets", "med", 1, 3, [
        ("id", "smallint", "PK"),
        ("code", "text", ""),
        ("name", "text", ""),
    ]),
    Entity("procedure_sessions", "med.procedure_sessions", "med", 2, 3, [
        ("id", "uuid", "PK"),
        ("prescription_id", "uuid", "FK"),
        ("scheduled_at", "timestamptz", ""),
        ("performed_by", "uuid", "FK"),
        ("status", "enum", ""),
    ]),
    Entity("menu_items", "catering.menu_items", "catering", 3, 3, [
        ("id", "integer", "PK"),
        ("name", "text", ""),
        ("meal_type", "enum", ""),
        ("calories", "integer", ""),
        ("diet_tags", "text[]", ""),
    ]),
    Entity("meal_orders", "catering.meal_orders", "catering", 4, 3, [
        ("id", "bigint", "PK"),
        ("booking_id", "uuid", "FK"),
        ("served_on", "date", ""),
        ("meal_type", "enum", ""),
        ("menu_item_id", "integer", "FK"),
    ]),
]

BY_KEY = {e.key: e for e in ENTITIES}

RELATIONS: list[tuple[str, str]] = [
    ("roles", "users"),
    ("users", "user_documents"),
    ("users", "sessions"),
    ("users", "health_profiles"),
    ("users", "bookings"),
    ("room_categories", "rooms"),
    ("room_categories", "room_rates"),
    ("rooms", "bookings"),
    ("bookings", "invoices"),
    ("invoices", "payments"),
    ("bookings", "prescriptions"),
    ("bookings", "diet_assignments"),
    ("bookings", "meal_orders"),
    ("prescriptions", "procedure_sessions"),
    ("procedures", "prescriptions"),
    ("procedures", "service_prices"),
    ("diets", "diet_assignments"),
    ("menu_items", "meal_orders"),
]

# --------------------------------------------------------------------------
# Геометрия (логические единицы; рендер — в S раз крупнее)
# --------------------------------------------------------------------------
S = 2
BOX_W = 470
HEADER_H = 40
ROW_H = 26
PAD_TOP = 6
PAD_BOTTOM = 10
GAP_X = 170
ROW_GAP = 92
MARGIN = 60
TOP = 170
LEGEND_H = 130

INK = "#1B1F24"
GRAY = "#6B7480"
LINE = "#8A94A3"
DARK = "#4B5563"


def sf(v: float) -> int:
    return int(round(v * S))


def spt(p):
    return (p[0] * S, p[1] * S)


def load_font(names: list[str], size: int) -> ImageFont.FreeTypeFont:
    root = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in names:
        path = os.path.join(root, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def box_height(e: Entity) -> float:
    return HEADER_H + PAD_TOP + len(e.fields) * ROW_H + PAD_BOTTOM


def layout() -> tuple[int, int]:
    rows = max(e.row for e in ENTITIES) + 1
    row_heights = [0.0] * rows
    for e in ENTITIES:
        e.w = BOX_W
        e.h = box_height(e)
        row_heights[e.row] = max(row_heights[e.row], e.h)

    y = TOP
    for r, rh in enumerate(row_heights):
        for e in ENTITIES:
            if e.row == r:
                e.y = y + (rh - e.h) / 2
                e.x = MARGIN + e.col * (BOX_W + GAP_X)
        y += rh + ROW_GAP

    width = MARGIN * 2 + 5 * BOX_W + 4 * GAP_X
    height = int(y - ROW_GAP + LEGEND_H + MARGIN)
    return width, height


# --------------------------------------------------------------------------
# Примитивы
# --------------------------------------------------------------------------
def rrect(draw, box, radius, fill, outline, width):
    draw.rounded_rectangle(
        [sf(box[0]), sf(box[1]), sf(box[2]), sf(box[3])],
        radius=sf(radius), fill=fill, outline=outline, width=sf(width),
    )


def text_at(draw, xy, txt, font, fill):
    draw.text((sf(xy[0]), sf(xy[1])), txt, font=font, fill=fill)


def line_pts(draw, pts, fill, width):
    draw.line([spt(p) for p in pts], fill=fill, width=sf(width), joint="curve")


def draw_entity(draw, e: Entity, fonts) -> None:
    head = SCHEMA_COLORS[e.schema]
    body = SCHEMA_BODY[e.schema]
    x0, y0, x1, y1 = e.x, e.y, e.x + e.w, e.y + e.h

    rrect(draw, (x0 + 4, y0 + 4, x1 + 4, y1 + 4), 12, "#D9DEE5", None, 0)
    rrect(draw, (x0, y0, x1, y1), 12, body, head, 3)

    draw.rounded_rectangle(
        [sf(x0), sf(y0), sf(x1), sf(y0 + HEADER_H)],
        radius=sf(12), fill=head,
    )
    draw.rectangle([sf(x0), sf(y0 + HEADER_H - 12), sf(x1), sf(y0 + HEADER_H)], fill=head)
    text_at(draw, (x0 + 16, y0 + 9), e.title, fonts["title"], "white")

    ty = y0 + HEADER_H + PAD_TOP
    for name, typ, mark in e.fields:
        color = INK
        if "PK" in mark:
            color = "#12365E"
        if "◆" in mark:
            color = "#8A1C2B"
        text_at(draw, (x0 + 16, ty + 2), name, fonts["field"], color)
        text_at(draw, (x0 + 196, ty + 3), typ, fonts["type"], GRAY)
        if "◆" in mark:
            # маркер шифрования рисуем примитивом: глиф ◆ есть не во всех шрифтах
            draw.ellipse(
                [sf(x1 - 84), sf(ty + 7), sf(x1 - 74), sf(ty + 17)],
                fill="#8A1C2B",
            )
            text_at(draw, (x1 - 68, ty + 4), "ШИФР", fonts["mark"], "#8A1C2B")
        elif mark:
            text_at(draw, (x1 - 86, ty + 4), mark.replace("PK,FK", "PK FK"), fonts["mark"], color)
        ty += ROW_H

    rrect(draw, (x0, y0, x1, y1), 12, None, head, 3)


def side_towards(a: Entity, b: Entity) -> str:
    dx, dy = b.cx - a.cx, b.cy - a.cy
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "bottom" if dy > 0 else "top"


def anchor(e: Entity, side: str, offset: float):
    if side == "right":
        return (e.x + e.w, e.cy + offset)
    if side == "left":
        return (e.x, e.cy + offset)
    if side == "bottom":
        return (e.cx + offset, e.y + e.h)
    return (e.cx + offset, e.y)


def outward(side: str):
    return {"right": (1, 0), "left": (-1, 0), "bottom": (0, 1), "top": (0, -1)}[side]


def perp(side: str):
    return {"right": (0, 1), "left": (0, 1), "bottom": (1, 0), "top": (1, 0)}[side]


def bezier(p1, c1, c2, p2, steps: int = 40):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((
            u**3 * p1[0] + 3 * u**2 * t * c1[0] + 3 * u * t**2 * c2[0] + t**3 * p2[0],
            u**3 * p1[1] + 3 * u**2 * t * c1[1] + 3 * u * t**2 * c2[1] + t**3 * p2[1],
        ))
    return pts


def draw_relations(draw):
    planned = []
    for parent_key, child_key in RELATIONS:
        p = BY_KEY[parent_key]
        c = BY_KEY[child_key]
        planned.append((p, c, side_towards(p, c), side_towards(c, p)))

    totals: dict[tuple[str, str], int] = {}
    for p, c, ss, ts in planned:
        totals[(p.key, ss)] = totals.get((p.key, ss), 0) + 1
        totals[(c.key, ts)] = totals.get((c.key, ts), 0) + 1

    used: dict[tuple[str, str], int] = {}
    edges = []
    for p, c, ss, ts in planned:
        n1 = totals[(p.key, ss)]
        k1 = used.get((p.key, ss), 0)
        used[(p.key, ss)] = k1 + 1
        o1 = (k1 - (n1 - 1) / 2) * 16

        n2 = totals[(c.key, ts)]
        k2 = used.get((c.key, ts), 0)
        used[(c.key, ts)] = k2 + 1
        o2 = (k2 - (n2 - 1) / 2) * 16

        p1 = anchor(p, ss, o1)
        p2 = anchor(c, ts, o2)
        d1, d2 = outward(ss), outward(ts)
        L = 80
        c1 = (p1[0] + d1[0] * L, p1[1] + d1[1] * L)
        c2 = (p2[0] + d2[0] * L, p2[1] + d2[1] * L)
        pts = bezier(p1, c1, c2, p2)
        line_pts(draw, pts, LINE, 3)
        edges.append((p1, p2, d1, d2, ss, ts))
    return edges


def draw_markers(draw, edges) -> None:
    for p1, p2, d1, d2, ss, ts in edges:
        px, py = perp(ss)
        bx, by = p1[0] + d1[0] * 16, p1[1] + d1[1] * 16
        line_pts(draw, [(bx - px * 9, by - py * 9), (bx + px * 9, by + py * 9)], DARK, 4)

        px, py = perp(ts)
        ax, ay = p2[0] + d2[0] * 22, p2[1] + d2[1] * 22
        for dx, dy in ((0, 0), (px * 10, py * 10), (-px * 10, -py * 10)):
            line_pts(draw, [(ax, ay), (p2[0] + dx, p2[1] + dy)], DARK, 4)


def draw_legend(draw, width, height, fonts) -> None:
    y = height - LEGEND_H + 16
    line_pts(draw, [(MARGIN, y - 16), (width - MARGIN, y - 16)], "#C9D0D8", 2)

    x = MARGIN
    for schema in ("core", "auth", "med", "catering", "fin", "audit"):
        rrect(draw, (x, y, x + 24, y + 24), 6, SCHEMA_COLORS[schema], None, 0)
        text_at(draw, (x + 34, y + 2), SCHEMA_TITLES[schema], fonts["legend"], "#2B323A")
        x += 34 + draw.textlength(SCHEMA_TITLES[schema], font=fonts["legend"]) / S + 30

    prefix = "PK — первичный ключ     FK — внешний ключ     "
    text_at(draw, (MARGIN, y + 44), prefix, fonts["legend"], DARK)
    dx = MARGIN + draw.textlength(prefix, font=fonts["legend"]) / S
    draw.ellipse([sf(dx), sf(y + 52), sf(dx + 10), sf(y + 62)], fill="#8A1C2B")
    text_at(draw, (dx + 18, y + 44), "ШИФР — поле шифруется (AES-256-GCM)", fonts["legend"], DARK)
    text_at(draw, (MARGIN, y + 74),
            "1 : N — связь «один ко многим»: засечка у родителя, «воронья лапка» у потомка",
            fonts["legend"], GRAY)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", default="diagrams/er.png")
    args = parser.parse_args()

    width, height = layout()
    img = Image.new("RGB", (width * S, height * S), "white")
    draw = ImageDraw.Draw(img)

    fonts = {
        "h1": load_font(["segoeuib.ttf", "arialbd.ttf"], 42 * S // 2 * 2),
        "h2": load_font(["segoeui.ttf", "arial.ttf"], 25 * S // 2 * 2),
        "title": load_font(["segoeuib.ttf", "arialbd.ttf"], 21 * S // 2 * 2),
        "field": load_font(["segoeui.ttf", "arial.ttf"], 17 * S // 2 * 2),
        "type": load_font(["segoeui.ttf", "arial.ttf"], 16 * S // 2 * 2),
        "mark": load_font(["segoeuib.ttf", "arialbd.ttf"], 14 * S // 2 * 2),
        "legend": load_font(["segoeui.ttf", "arial.ttf"], 18 * S // 2 * 2),
    }

    text_at(draw, (MARGIN, 24),
            "ER-модель базы данных ИС «Санаторно-курортный комплекс»",
            fonts["h1"], "#12365E")
    text_at(draw, (MARGIN, 82),
            "PostgreSQL 16 · логическая модель · домены core / auth / med / catering / fin / audit",
            fonts["h2"], DARK)
    text_at(draw, (MARGIN, 118),
            "Прямые связи med ↔ fin отсутствуют: взаимодействие только через core",
            fonts["h2"], "#B23A48")

    edges = draw_relations(draw)
    for e in ENTITIES:
        draw_entity(draw, e, fonts)
    draw_markers(draw, edges)
    draw_legend(draw, width, height, fonts)

    img = img.resize((width, height), Image.LANCZOS)

    out = args.output
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    img.save(out, "PNG", optimize=True)
    print(f"saved: {out} ({img.width}x{img.height})")


if __name__ == "__main__":
    main()
