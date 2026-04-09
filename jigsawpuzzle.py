"""
Jigsaw Puzzle Game — Python + Pygame
=====================================
Запуск: python puzzle.py
Зависимости: pip install pygame pillow
"""

import pygame
import pygame.gfxdraw
import sys
import os
import math
import random
import time
import traceback
import logging
from pathlib import Path
from PIL import Image, ImageFilter
import io

# ── Настройка логирования ──────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),               # в консоль
        logging.FileHandler("puzzle_errors.log",         # и в файл
                            encoding="utf-8"),
    ]
)
log = logging.getLogger("puzzle")

# ── Константы ──────────────────────────────────────────────────────────────────

WINDOW_W, WINDOW_H = 1200, 800
FPS = 60
TRAY_W = 200          # ширина лотка с деталями слева
BOARD_PAD = 20        # отступ игрового поля
TAB_RATIO = 0.30      # размер «ушка» относительно стороны детали
SNAP_DIST_RATIO = 0.3 # расстояние прилипания (доля от стороны детали)
POINTS_PER_PIECE = 10 # очков за каждую деталь
BONUS_POINTS = 500    # бонус за полную сборку

# ── Цветовая палитра ───────────────────────────────────────────────────────────

PALETTE = {
    "bg":            (18,  18,  24),
    "board_bg":      (26,  26,  36),
    "tray_bg":       (22,  22,  30),
    "panel":         (32,  32,  44),
    "border":        (55,  55,  75),
    "accent":        (99, 179, 237),
    "accent2":       (154, 117, 242),
    "text":          (230, 230, 240),
    "text_muted":    (120, 120, 140),
    "snap_glow":     (99, 179, 237, 180),
    "select_glow":   (154, 117, 242, 200),
    "success":       (72, 199, 142),
    "white":         (255, 255, 255),
    "shadow":        (0,   0,   0,  120),
    "grid_line":     (45,  45,  62),
}

DIFFICULTY = {
    "3×3":   3,
    "5×5":   5,
    "8×8":   8,
    "12×12": 12,
}

# ── Безопасная загрузка изображений ───────────────────────────────────────────

def safe_load_image_pil(path: str) -> Image.Image:
    """
    Загружает изображение через Pillow с поддержкой кириллических путей.

    Проблема: pygame.image.load() и PIL.Image.open() на Windows иногда
    не могут открыть файлы с кириллицей в пути, потому что внутри
    используют C-функции, которые не понимают UTF-8 пути.

    Решение: читаем файл как байты через Python (Path.read_bytes),
    а потом передаём байты в PIL через io.BytesIO — тогда путь
    вообще не участвует в открытии файла.
    """
    p = Path(path)

    if not p.exists():
        raise FileNotFoundError(f"Файл не найден: {path!r}")

    if not p.is_file():
        raise ValueError(f"Это не файл: {path!r}")

    suffix = p.suffix.lower()
    supported = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tiff", ".tif"}
    if suffix not in supported:
        raise ValueError(
            f"Неподдерживаемый формат {suffix!r}. "
            f"Поддерживаются: {', '.join(sorted(supported))}"
        )

    log.debug("Загружаю изображение: %s", path)

    # Читаем байты через Python — работает с любыми путями, включая кириллицу
    raw_bytes = p.read_bytes()
    img = Image.open(io.BytesIO(raw_bytes))
    img.load()  # принудительно декодируем пиксели прямо здесь

    log.debug(
        "Изображение загружено: размер=%dx%d, режим=%s, формат=%s",
        img.width, img.height, img.mode, img.format
    )
    return img


def safe_load_surface_pygame(path: str) -> pygame.Surface:
    """
    Загружает изображение как pygame.Surface с поддержкой кириллических путей.
    Используется для превью на экране выбора.
    """
    p = Path(path)
    raw_bytes = p.read_bytes()
    buf = io.BytesIO(raw_bytes)
    surf = pygame.image.load(buf)
    return surf

# ── Утилиты ────────────────────────────────────────────────────────────────────

def fmt_time(secs: float) -> str:
    m = int(secs) // 60
    s = int(secs) % 60
    return f"{m}:{s:02d}"


def lerp(a, b, t):
    return a + (b - a) * t


def dist(p1, p2):
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def draw_rounded_rect(surf, color, rect, radius=12, border=0, border_color=None):
    """Рисует прямоугольник с закруглёнными углами."""
    x, y, w, h = rect
    radius = min(radius, w // 2, h // 2)
    pygame.draw.rect(surf, color, (x + radius, y, w - 2*radius, h))
    pygame.draw.rect(surf, color, (x, y + radius, w, h - 2*radius))
    pygame.draw.circle(surf, color, (x + radius, y + radius), radius)
    pygame.draw.circle(surf, color, (x + w - radius, y + radius), radius)
    pygame.draw.circle(surf, color, (x + radius, y + h - radius), radius)
    pygame.draw.circle(surf, color, (x + w - radius, y + h - radius), radius)
    if border and border_color:
        pygame.draw.rect(surf, border_color, (x + radius, y, w - 2*radius, h), border)
        pygame.draw.rect(surf, border_color, (x, y + radius, w, h - 2*radius), border)
        pygame.draw.circle(surf, border_color, (x + radius, y + radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + w - radius, y + radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + radius, y + h - radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + w - radius, y + h - radius), radius, border)


# ── Генерация формы пазла ──────────────────────────────────────────────────────

def tab_points(p1, p2, direction: int, steps=20):
    """
    Генерирует точки для одного края пазла с «ушком» (направление +1/-1)
    или прямого края (0). Возвращает список (x, y).
    """
    if direction == 0:
        return [p1, p2]

    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length  # нормаль

    tab = TAB_RATIO * direction  # знак задаёт «ушко» или «гнездо»

    # Параметры сплайна Безье для реалистичного ушка
    pts = []
    for i in range(steps + 1):
        t = i / steps
        # Базовая точка на прямой
        bx = x1 + dx * t
        by = y1 + dy * t

        # Форма ушка через колоколообразную функцию
        bell = math.sin(math.pi * t) ** 2
        # Сужение у основания ушка
        neck_mask = 1.0
        if t < 0.25 or t > 0.75:
            neck_factor = min(t / 0.25, (1 - t) / 0.25)
            neck_mask = 0.15 + 0.85 * neck_factor ** 0.5

        offset = tab * length * bell * neck_mask
        pts.append((bx + nx * offset, by + ny * offset))

    return pts


def build_piece_polygon(col, row, pw, ph, tabs, cols, rows) -> tuple:
    """
    Строит полигон детали (col, row) в локальных координатах (origin = 0,0).
    tabs — список списков: tabs[row][col] = {'top', 'right', 'bottom', 'left'}.
    Каждое значение: +1 (ушко наружу), -1 (гнездо внутрь), 0 (прямой край).
    Возвращает (список точек (x,y), запас extra в пикселях).

    Граничные условия уже записаны в tabs (_generate_tabs гарантирует 0
    на внешних краях), поэтому дополнительных if/else здесь не нужно.
    """
    # ── Валидация ─────────────────────────────────────────────────────────
    if not (0 <= row < rows):
        raise IndexError(f"row={row} вне диапазона [0, {rows})")
    if not (0 <= col < cols):
        raise IndexError(f"col={col} вне диапазона [0, {cols})")
    if len(tabs) != rows:
        raise ValueError(f"tabs имеет {len(tabs)} строк, ожидалось {rows}")
    if len(tabs[row]) != cols:
        raise ValueError(
            f"tabs[{row}] имеет {len(tabs[row])} столбцов, ожидалось {cols}"
        )
    cell = tabs[row][col]
    for key in ('top', 'right', 'bottom', 'left'):
        if key not in cell:
            raise KeyError(
                f"tabs[{row}][{col}] не содержит ключа {key!r}. "
                f"Доступные ключи: {list(cell.keys())}"
            )

    # ── Читаем направления прямо из таблицы ───────────────────────────────
    top_dir    = cell['top']
    right_dir  = cell['right']
    bottom_dir = cell['bottom']
    left_dir   = cell['left']

    extra = int(min(pw, ph) * TAB_RATIO)  # запас за края для ушков
    ox, oy = extra, extra                 # сдвиг, чтобы ушки не обрезались

    # Четыре угла «ядра» детали
    tl = (ox,      oy)
    tr = (ox + pw, oy)
    br = (ox + pw, oy + ph)
    bl = (ox,      oy + ph)

    # Нормаль для верхнего и нижнего краёв смотрит в противоположную сторону
    # от «естественной» нормали вектора (слева направо / справа налево),
    # поэтому умножаем на -1, чтобы ушко торчало наружу при dir=+1.
    pts = []
    pts += tab_points(tl, tr, -top_dir)    # верх:  нормаль наружу = вверх
    pts += tab_points(tr, br,  right_dir)  # право: нормаль наружу = вправо
    pts += tab_points(br, bl, -bottom_dir) # низ:   нормаль наружу = вниз
    pts += tab_points(bl, tl,  left_dir)   # лево:  нормаль наружу = влево
    return pts, extra


# ── Класс детали пазла ─────────────────────────────────────────────────────────

class PuzzlePiece:
    def __init__(self, col, row, pw, ph, tabs, cols, rows, source_img):
        self.col = col
        self.row = row
        self.pw = pw          # ширина «ядра» детали
        self.ph = ph          # высота «ядра» детали
        self.snapped = False
        self.selected = False
        self.z = 0            # порядок отрисовки

        # Вычисляем полигон и запас для ушков
        polygon, self.extra = build_piece_polygon(col, row, pw, ph, tabs, cols, rows)
        self.polygon = polygon
        canvas_w = pw + self.extra * 2
        canvas_h = ph + self.extra * 2

        # ── Рендерим текстуру детали ───────────────────────────────────────
        self.surface = self._render(source_img, col, row, pw, ph, polygon, canvas_w, canvas_h)
        self.canvas_w = canvas_w
        self.canvas_h = canvas_h

        # Позиция левого верхнего угла canvas детали на экране
        self.x = 0.0
        self.y = 0.0

        # Анимация прилипания
        self.snap_anim = 0.0     # 0.0→1.0 при snap
        self.snap_from = (0, 0)

    def _render(self, source_img, col, row, pw, ph, polygon, canvas_w, canvas_h):
        """Создаёт pygame.Surface с вырезанной текстурой детали."""
        surf = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        surf.fill((0, 0, 0, 0))

        # Маска по форме
        mask_surf = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        mask_surf.fill((0, 0, 0, 0))
        int_pts = [(int(x), int(y)) for x, y in polygon]
        if len(int_pts) >= 3:
            pygame.draw.polygon(mask_surf, (255, 255, 255, 255), int_pts)

        # Вырезаем нужный регион из исходного изображения
        region = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        region.fill((0, 0, 0, 0))
        src_x = col * pw - self.extra
        src_y = row * ph - self.extra
        region.blit(source_img, (0, 0), (src_x, src_y, canvas_w, canvas_h))

        # Применяем маску
        region.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        surf.blit(region, (0, 0))

        # Контур детали
        pygame.draw.polygon(surf, (0, 0, 0, 90), int_pts, 2)
        pygame.draw.polygon(surf, (255, 255, 255, 40), int_pts, 1)

        return surf

    @property
    def target_x(self):
        """X позиции детали в «собранном» состоянии (на игровом поле)."""
        return self.col * self.pw - self.extra

    @property
    def target_y(self):
        """Y позиции детали в «собранном» состоянии (на игровом поле)."""
        return self.row * self.ph - self.extra

    def draw(self, surf, board_ox, board_oy):
        """Рисует деталь на экране. board_ox/oy — смещение игрового поля."""
        sx = int(self.x) + board_ox
        sy = int(self.y) + board_oy

        # Тень
        shadow = pygame.Surface((self.canvas_w + 8, self.canvas_h + 8), pygame.SRCALPHA)
        shadow.fill((0, 0, 0, 0))
        shadow_pts = [(int(x) + 4, int(y) + 4) for x, y in self.polygon]
        if len(shadow_pts) >= 3:
            pygame.draw.polygon(shadow, (0, 0, 0, 60), shadow_pts)
        surf.blit(shadow, (sx - 4, sy - 4))

        # Сама деталь
        surf.blit(self.surface, (sx, sy))

        # Подсветка при выборе
        if self.selected:
            glow = pygame.Surface((self.canvas_w, self.canvas_h), pygame.SRCALPHA)
            glow.fill((0, 0, 0, 0))
            int_pts = [(int(x), int(y)) for x, y in self.polygon]
            if len(int_pts) >= 3:
                pygame.draw.polygon(glow, (*PALETTE["accent2"][:3], 80), int_pts)
                pygame.draw.polygon(glow, (*PALETTE["accent2"][:3], 200), int_pts, 3)
            surf.blit(glow, (sx, sy))

        # Анимация прилипания — вспышка
        if self.snap_anim > 0:
            alpha = int(self.snap_anim * 180)
            glow2 = pygame.Surface((self.canvas_w, self.canvas_h), pygame.SRCALPHA)
            glow2.fill((0, 0, 0, 0))
            int_pts = [(int(x), int(y)) for x, y in self.polygon]
            if len(int_pts) >= 3:
                pygame.draw.polygon(glow2, (*PALETTE["accent"][:3], alpha), int_pts, 4)
            surf.blit(glow2, (sx, sy))
            self.snap_anim = max(0, self.snap_anim - 0.08)

    def contains_point(self, px, py, board_ox, board_oy):
        """Проверяет, попала ли точка (px,py) экрана внутрь детали."""
        lx = px - board_ox - self.x
        ly = py - board_oy - self.y
        # Быстрая проверка AABB
        if not (0 <= lx <= self.canvas_w and 0 <= ly <= self.canvas_h):
            return False
        # Точная проверка по полигону
        n = len(self.polygon)
        inside = False
        j = n - 1
        for i in range(n):
            xi, yi = self.polygon[i]
            xj, yj = self.polygon[j]
            if ((yi > ly) != (yj > ly)) and (lx < (xj - xi) * (ly - yi) / (yj - yi + 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    def check_snap(self, board_ox, board_oy):
        """Возвращает True, если деталь достаточно близко к своей позиции."""
        tx = self.target_x
        ty = self.target_y
        snap_d = SNAP_DIST_RATIO * min(self.pw, self.ph)
        return dist((self.x, self.y), (tx, ty)) < snap_d

    def snap(self):
        """Защёлкивает деталь на место."""
        self.snap_from = (self.x, self.y)
        self.x = self.target_x
        self.y = self.target_y
        self.snapped = True
        self.selected = False
        self.snap_anim = 1.0


# ── Экран выбора ───────────────────────────────────────────────────────────────

class SetupScreen:
    def __init__(self, game):
        self.game = game
        self.selected_diff = "5×5"
        self.image_path = None
        self.image_preview = None
        self.hover = None
        self.btn_load = pygame.Rect(0, 0, 0, 0)
        self.btn_start = pygame.Rect(0, 0, 0, 0)
        self.diff_buttons = {}
        self.error_msg = ""
        self.error_timer = 0

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if self.btn_load.collidepoint(mx, my):
                self._open_file_dialog()
            elif self.btn_start.collidepoint(mx, my):
                if self.image_path:
                    self.game.start_game(self.image_path, DIFFICULTY[self.selected_diff])
                else:
                    self.error_msg = "Пожалуйста, выберите изображение"
                    self.error_timer = 120
            for label, rect in self.diff_buttons.items():
                if rect.collidepoint(mx, my):
                    self.selected_diff = label

    def _open_file_dialog(self):
        """Открывает диалог выбора файла через tkinter."""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)
            path = filedialog.askopenfilename(
                title="Выберите изображение",
                filetypes=[("Изображения", "*.png *.jpg *.jpeg *.bmp *.gif *.webp")]
            )
            root.destroy()

            if not path:
                log.debug("Пользователь отменил выбор файла")
                return

            log.info("Выбран файл: %s", path)

            # Проверяем что файл читается ДО того, как сохраняем путь
            try:
                surf = safe_load_surface_pygame(path)
            except Exception as load_err:
                # Подробный лог с трейсбеком
                log.error(
                    "Не удалось загрузить превью:\n%s",
                    traceback.format_exc()
                )
                self.error_msg = f"Не удалось открыть файл: {type(load_err).__name__}: {load_err}"
                self.error_timer = 240
                return

            self.image_path = path

            # Масштабируем превью
            pw, ph = surf.get_size()
            ratio = min(280 / pw, 180 / ph)
            nw, nh = max(1, int(pw * ratio)), max(1, int(ph * ratio))
            self.image_preview = pygame.transform.smoothscale(surf, (nw, nh))
            log.debug("Превью создано: %dx%d", nw, nh)

        except Exception as e:
            log.error("Ошибка диалога выбора файла:\n%s", traceback.format_exc())
            self.error_msg = f"Ошибка: {type(e).__name__}: {e}"
            self.error_timer = 240

    def draw(self, surf):
        surf.fill(PALETTE["bg"])

        cx = WINDOW_W // 2
        font_title = self.game.fonts["title"]
        font_body  = self.game.fonts["body"]
        font_small = self.game.fonts["small"]

        # Заголовок
        t = font_title.render("Jigsaw Puzzle", True, PALETTE["text"])
        surf.blit(t, (cx - t.get_width()//2, 50))
        sub = font_small.render("Соберите пазл из своей фотографии", True, PALETTE["text_muted"])
        surf.blit(sub, (cx - sub.get_width()//2, 100))

        # Карточка настроек
        card_w, card_h = 520, 420
        card_x = cx - card_w // 2
        card_y = 140
        draw_rounded_rect(surf, PALETTE["panel"], (card_x, card_y, card_w, card_h), 16)
        pygame.draw.rect(surf, PALETTE["border"], (card_x, card_y, card_w, card_h), 1, 16)

        y = card_y + 30

        # Секция изображения
        lbl = font_body.render("Изображение", True, PALETTE["text_muted"])
        surf.blit(lbl, (card_x + 30, y))
        y += 30

        # Кнопка загрузки
        self.btn_load = pygame.Rect(card_x + 30, y, card_w - 60, 44)
        mx, my = pygame.mouse.get_pos()
        load_hover = self.btn_load.collidepoint(mx, my)
        btn_color = PALETTE["accent"] if load_hover else PALETTE["border"]
        draw_rounded_rect(surf, PALETTE["board_bg"], self.btn_load, 8)
        pygame.draw.rect(surf, btn_color, self.btn_load, 1, 8)
        load_lbl = "  Изображение выбрано" if self.image_path else "  Выбрать изображение"
        load_icon = font_body.render("+" if not self.image_path else "✓", True,
                                     PALETTE["success"] if self.image_path else PALETTE["accent"])
        load_txt = font_body.render(load_lbl, True,
                                    PALETTE["success"] if self.image_path else PALETTE["text"])
        surf.blit(load_icon, (self.btn_load.x + 14, self.btn_load.y + 11))
        surf.blit(load_txt, (self.btn_load.x + 34, self.btn_load.y + 11))
        y += 54

        # Превью
        if self.image_preview:
            pw, ph = self.image_preview.get_size()
            px = card_x + (card_w - pw) // 2
            draw_rounded_rect(surf, PALETTE["board_bg"], (px - 4, y - 4, pw + 8, ph + 8), 8)
            surf.blit(self.image_preview, (px, y))
            y += ph + 20
        else:
            y += 10

        # Сложность
        sep_y = y
        pygame.draw.line(surf, PALETTE["border"], (card_x + 20, sep_y), (card_x + card_w - 20, sep_y))
        y += 16
        lbl2 = font_body.render("Сложность", True, PALETTE["text_muted"])
        surf.blit(lbl2, (card_x + 30, y))
        y += 30

        self.diff_buttons = {}
        btn_w = (card_w - 60 - 10*3) // 4
        for i, label in enumerate(DIFFICULTY.keys()):
            bx = card_x + 30 + i * (btn_w + 10)
            rect = pygame.Rect(bx, y, btn_w, 40)
            self.diff_buttons[label] = rect
            is_sel = label == self.selected_diff
            is_hover = rect.collidepoint(mx, my)
            bg = PALETTE["accent"] if is_sel else (PALETTE["board_bg"] if not is_hover else PALETTE["border"])
            draw_rounded_rect(surf, bg, rect, 8)
            if not is_sel:
                pygame.draw.rect(surf, PALETTE["border"], rect, 1, 8)
            txt_col = PALETTE["bg"] if is_sel else PALETTE["text"]
            t = font_body.render(label, True, txt_col)
            surf.blit(t, (rect.centerx - t.get_width()//2, rect.centery - t.get_height()//2))

        y += 56

        # Кнопка старт
        self.btn_start = pygame.Rect(card_x + 30, y, card_w - 60, 48)
        start_hover = self.btn_start.collidepoint(mx, my)
        start_bg = PALETTE["accent2"] if start_hover else PALETTE["accent"]
        draw_rounded_rect(surf, start_bg, self.btn_start, 10)
        start_t = font_body.render("Начать игру", True, PALETTE["bg"])
        surf.blit(start_t, (self.btn_start.centerx - start_t.get_width()//2,
                            self.btn_start.centery - start_t.get_height()//2))

        # Сообщение об ошибке
        if self.error_timer > 0:
            err_t = font_small.render(self.error_msg, True, (240, 80, 80))
            surf.blit(err_t, (cx - err_t.get_width()//2, card_y + card_h + 12))
            self.error_timer -= 1

        # Подсказки
        hints = [
            "Перетаскивайте детали на поле",
            "Детали автоматически встанут на место вблизи правильной позиции",
            "Нажмите S — перемешать, R — начать заново, ESC — меню",
        ]
        hy = WINDOW_H - 80
        for hint in hints:
            ht = font_small.render(hint, True, PALETTE["text_muted"])
            surf.blit(ht, (cx - ht.get_width()//2, hy))
            hy += 20


# ── Игровая сцена ──────────────────────────────────────────────────────────────

class GameScene:
    def __init__(self, game, image_path: str, grid: int):
        self.game = game
        self.grid = grid
        self.pieces: list[PuzzlePiece] = []
        self.dragging: PuzzlePiece | None = None
        self.drag_offset = (0, 0)
        self.score = 0
        self.start_time = time.time()
        self.elapsed = 0.0
        self.finished = False
        self.finish_time = 0.0
        self.z_counter = 0

        # Размеры игрового поля (справа от лотка)
        self.board_ox = TRAY_W + BOARD_PAD
        self.board_oy = 80  # оставляем место для шапки

        board_w = WINDOW_W - self.board_ox - BOARD_PAD
        board_h = WINDOW_H - self.board_oy - BOARD_PAD

        # Загрузка и масштабирование изображения
        try:
            pil_img = safe_load_image_pil(image_path)
        except FileNotFoundError as e:
            log.error("Файл не найден: %s", e)
            raise RuntimeError(f"Файл не найден: {image_path}") from e
        except ValueError as e:
            log.error("Неверный файл: %s", e)
            raise RuntimeError(str(e)) from e
        except Exception as e:
            log.error(
                "Не удалось загрузить изображение %r:\n"
                "  Тип ошибки : %s\n"
                "  Сообщение  : %s\n%s",
                image_path,
                type(e).__name__,
                e,
                traceback.format_exc(),
            )
            raise RuntimeError(
                f"Не удалось открыть изображение.\n"
                f"Тип ошибки: {type(e).__name__}\n"
                f"Сообщение: {e}"
            ) from e

        pil_img = pil_img.convert("RGBA")
        aspect = pil_img.width / pil_img.height
        if board_w / board_h > aspect:
            ih = board_h
            iw = int(ih * aspect)
        else:
            iw = board_w
            ih = int(iw / aspect)
        iw = (iw // grid) * grid
        ih = (ih // grid) * grid
        pil_img = pil_img.resize((iw, ih), Image.LANCZOS)

        # Конвертируем в pygame.Surface
        raw = pil_img.tobytes("raw", "RGBA")
        self.source_surf = pygame.image.fromstring(raw, (iw, ih), "RGBA").convert_alpha()
        self.img_w = iw
        self.img_h = ih
        self.pw = iw // grid
        self.ph = ih // grid

        # Генерируем случайные вкладки.
        #
        # Структура: список списков, tabs[row][col] — словарь с 4 направлениями.
        #
        # Почему НЕ dict с кортеж-ключами {(r,c): ...}:
        #   build_piece_polygon обращается как tabs[row][col] — это вложенный
        #   доступ list[int][int], а не dict[(int,int)]. При dict-варианте
        #   tabs[row] ищет ключ int(row) среди кортежей → KeyError: 0.
        #
        # Граничные условия (0 = прямой край) записаны прямо в структуру,
        # чтобы build_piece_polygon просто читал tabs[r][c]['right'] без if/else.
        self.tabs = self._generate_tabs(grid, grid)

        # Санитарная проверка — немедленно поймает структурную ошибку
        assert len(self.tabs) == grid, (
            f"tabs: ожидалось {grid} строк, получено {len(self.tabs)}"
        )
        for r in range(grid):
            assert len(self.tabs[r]) == grid, (
                f"tabs[{r}]: ожидалось {grid} столбцов, получено {len(self.tabs[r])}"
            )
            for c in range(grid):
                cell = self.tabs[r][c]
                required = {'top', 'right', 'bottom', 'left'}
                missing = required - cell.keys()
                assert not missing, (
                    f"tabs[{r}][{c}] не содержит ключей: {missing}"
                )
                for key, val in cell.items():
                    assert val in (-1, 0, 1), (
                        f"tabs[{r}][{c}][{key!r}] = {val!r}, ожидалось -1, 0 или 1"
                    )

        log.debug("tabs сгенерированы: %dx%d, структура корректна", grid, grid)

        # Создаём детали
        self._create_pieces()
        self._scatter_pieces()

        # Кнопки
        self.btn_shuffle  = pygame.Rect(TRAY_W + BOARD_PAD, 20, 110, 36)
        self.btn_restart  = pygame.Rect(TRAY_W + BOARD_PAD + 120, 20, 110, 36)
        self.btn_menu     = pygame.Rect(TRAY_W + BOARD_PAD + 240, 20, 90, 36)

    @staticmethod
    def _generate_tabs(rows: int, cols: int) -> list:
        """
        Создаёт таблицу вкладок (ушков/гнёзд) для пазла размером rows×cols.

        Возвращает список списков: tabs[r][c] — dict с ключами
        'top', 'right', 'bottom', 'left', каждый ±1 или 0.

        Правила:
          • Внешние края всегда 0 (прямые).
          • Смежные детали: если tabs[r][c]['right'] == +1,
            то tabs[r][c+1]['left'] == -1 (ушко + гнездо).
          • Значения генерируются только для правого и нижнего краёв,
            противоположные стороны соседей заполняются автоматически —
            так гарантируется физически корректное соединение.
        """
        # Шаг 1 — инициализируем всю таблицу нулями
        tabs = [
            [{'top': 0, 'right': 0, 'bottom': 0, 'left': 0} for _ in range(cols)]
            for _ in range(rows)
        ]

        # Шаг 2 — горизонтальные внутренние границы (между col и col+1)
        for r in range(rows):
            for c in range(cols - 1):      # последний столбец — внешний край, 0
                direction = random.choice([-1, 1])
                tabs[r][c]['right']    =  direction   # ушко (±1)
                tabs[r][c + 1]['left'] = -direction   # парное гнездо (∓1)

        # Шаг 3 — вертикальные внутренние границы (между row и row+1)
        for r in range(rows - 1):          # последняя строка — внешний край, 0
            for c in range(cols):
                direction = random.choice([-1, 1])
                tabs[r][c]['bottom']     =  direction
                tabs[r + 1][c]['top']    = -direction

        # Внешние края автоматически остаются 0 (из инициализации)
        return tabs

    def _create_pieces(self):
        g = self.grid
        for r in range(g):
            for c in range(g):
                p = PuzzlePiece(c, r, self.pw, self.ph, self.tabs, g, g, self.source_surf)
                self.pieces.append(p)

    def _scatter_pieces(self):
        """
        Размещает все детали в центре игровой зоны (справа от лотка)
        со случайным смещением, гарантируя что ни одна деталь не выйдет
        за границы экрана.

        Система координат
        -----------------
        p.x / p.y — позиция левого верхнего угла canvas детали
        ОТНОСИТЕЛЬНО board_ox / board_oy (не абсолютные экранные!).

        В draw():  sx = int(p.x) + board_ox  →  абсолютный X на экране.

        Поэтому все вычисления ведём в «board-координатах»,
        вычитая board_ox / board_oy только один раз в самом конце.
        """
        extra = self.pieces[0].extra if self.pieces else 0
        canvas_w = self.pw + extra * 2   # полный размер холста детали (с ушками)
        canvas_h = self.ph + extra * 2

        # ── 1. Доступная игровая зона в BOARD-координатах ─────────────────
        # board-координата = экранная − board_ox (или board_oy).
        # Зона начинается от 0 (сразу за лотком/шапкой) и идёт до правого/нижнего края.
        zone_bx0 = 0                              # левый край зоны  (board X)
        zone_by0 = 0                              # верхний край зоны (board Y)
        zone_bx1 = WINDOW_W - self.board_ox       # правый край зоны  (board X)
        zone_by1 = WINDOW_H - self.board_oy       # нижний край зоны  (board Y)

        zone_bw = zone_bx1 - zone_bx0
        zone_bh = zone_by1 - zone_by0

        # ── 2. Центр зоны и верхний левый угол сетки пазлов ──────────────
        # Сетка собирается из ячеек pw×ph (без ушков),
        # и центрируется внутри игровой зоны.
        total_grid_w = self.grid * self.pw
        total_grid_h = self.grid * self.ph

        center_bx = zone_bx0 + zone_bw // 2
        center_by = zone_by0 + zone_bh // 2

        # Верхний левый угол ЯДРА первой детали (col=0, row=0)
        grid_origin_bx = center_bx - total_grid_w // 2
        grid_origin_by = center_by - total_grid_h // 2

        # ── 3. Случайное смещение — 25% от размера ядра детали ───────────
        # Достаточно для «перемешанного» вида, но не даёт деталям
        # разлетаться далеко от центра.
        SPREAD_X = self.pw * 1.2
        SPREAD_Y = self.ph * 1.2

        # ── 4. Допустимый диапазон p.x / p.y (clamp-пределы) ────────────
        # p.x — это позиция левого верхнего угла CANVAS (не ядра).
        # Canvas = ядро + extra со всех сторон.
        # Чтобы canvas полностью оставался в зоне:
        #   левый край canvas  >= zone_bx0  →  p.x >= zone_bx0
        #   правый край canvas <= zone_bx1  →  p.x <= zone_bx1 − canvas_w
        clamp_bx_min = zone_bx0
        clamp_bx_max = zone_bx1 - canvas_w
        clamp_by_min = zone_by0
        clamp_by_max = zone_by1 - canvas_h

        # Защита: если зона меньше одного canvas (очень маленькое окно),
        # не допускаем инвертирования диапазона.
        clamp_bx_max = max(clamp_bx_min, clamp_bx_max)
        clamp_by_max = max(clamp_by_min, clamp_by_max)

        # ── 5. Расставляем детали ─────────────────────────────────────────
        random.shuffle(self.pieces)   # случайный z-порядок
        for i, p in enumerate(self.pieces):
            p.z = i
            p.snapped = False

            # Позиция ЯДРА этой детали внутри сетки (board-координаты)
            cell_bx = grid_origin_bx + p.col * self.pw
            cell_by = grid_origin_by + p.row * self.ph

            # Позиция CANVAS = позиция ядра − extra (canvas начинается левее/выше)
            canvas_bx = cell_bx - extra
            canvas_by = cell_by - extra

            # Добавляем случайное смещение
            angle = random.uniform(0, 2 * math.pi)
            radius = random.uniform(0, SPREAD_X)

            offset_x = math.cos(angle) * radius
            offset_y = math.sin(angle) * radius

            canvas_bx += offset_x
            canvas_by += offset_y

            # Clamp: холст остаётся целиком в пределах игровой зоны
            p.x = float(max(clamp_bx_min, min(clamp_bx_max, canvas_bx)))
            p.y = float(max(clamp_by_min, min(clamp_by_max, canvas_by)))

    def _bring_to_front(self, piece):
        self.z_counter += 1
        piece.z = self.z_counter

    def handle_event(self, event):
        if self.finished:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.game.go_setup()
            if event.type == pygame.MOUSEBUTTONDOWN:
                self.game.go_setup()
            return

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.game.go_setup()
            elif event.key == pygame.K_s:
                self._scatter_pieces()
            elif event.key == pygame.K_r:
                self._scatter_pieces()

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            # Кнопки
            if self.btn_shuffle.collidepoint(mx, my):
                self._scatter_pieces(); return
            if self.btn_restart.collidepoint(mx, my):
                self._scatter_pieces()
                for p in self.pieces:
                    p.snapped = False
                self.score = 0; self.start_time = time.time(); self.finished = False
                return
            if self.btn_menu.collidepoint(mx, my):
                self.game.go_setup(); return

            # Выбор детали (сверху вниз по z)
            sorted_pieces = sorted(
                [p for p in self.pieces if not p.snapped],
                key=lambda p: -p.z
            )
            for p in sorted_pieces:
                if p.contains_point(mx, my, self.board_ox, self.board_oy):
                    self.dragging = p
                    p.selected = True
                    self._bring_to_front(p)
                    self.drag_offset = (mx - p.x - self.board_ox, my - p.y - self.board_oy)
                    break

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.dragging:
                p = self.dragging
                p.selected = False
                if p.check_snap(self.board_ox, self.board_oy):
                    p.snap()
                    self.score += POINTS_PER_PIECE
                    # Проверка победы
                    if all(pc.snapped for pc in self.pieces):
                        self.score += BONUS_POINTS
                        self.finish_time = time.time() - self.start_time
                        self.finished = True
                self.dragging = None

        if event.type == pygame.MOUSEMOTION:
            if self.dragging:
                mx, my = event.pos
                self.dragging.x = mx - self.drag_offset[0] - self.board_ox
                self.dragging.y = my - self.drag_offset[1] - self.board_oy

    def draw(self, surf):
        surf.fill(PALETTE["bg"])

        # ── Шапка ─────────────────────────────────────────────────────────
        draw_rounded_rect(surf, PALETTE["panel"], (0, 0, WINDOW_W, 68), 0)
        pygame.draw.line(surf, PALETTE["border"], (0, 68), (WINDOW_W, 68))

        # Кнопки управления
        mx, my = pygame.mouse.get_pos()
        for btn, label, color in [
            (self.btn_shuffle, "Перемешать", PALETTE["border"]),
            (self.btn_restart, "Начать заново", PALETTE["border"]),
            (self.btn_menu,    "Меню", PALETTE["border"]),
        ]:
            is_h = btn.collidepoint(mx, my)
            bg = PALETTE["board_bg"] if is_h else PALETTE["tray_bg"]
            draw_rounded_rect(surf, bg, btn, 8)
            pygame.draw.rect(surf, PALETTE["accent"] if is_h else PALETTE["border"], btn, 1, 8)
            t = self.game.fonts["small"].render(label, True, PALETTE["text"])
            surf.blit(t, (btn.centerx - t.get_width()//2, btn.centery - t.get_height()//2))

        # Статы
        font_body = self.game.fonts["body"]
        font_small = self.game.fonts["small"]
        snapped = sum(1 for p in self.pieces if p.snapped)
        total = len(self.pieces)
        elapsed = time.time() - self.start_time if not self.finished else self.finish_time

        stats = [
            ("Очки",  str(self.score)),
            ("Время", fmt_time(elapsed)),
            (f"Детали", f"{snapped}/{total}"),
        ]
        sx = WINDOW_W - 320
        for i, (lbl, val) in enumerate(stats):
            bx = sx + i * 105
            lt = font_small.render(lbl, True, PALETTE["text_muted"])
            vt = font_body.render(val, True, PALETTE["text"])
            surf.blit(lt, (bx, 14))
            surf.blit(vt, (bx, 32))

        # ── Лоток ─────────────────────────────────────────────────────────
        draw_rounded_rect(surf, PALETTE["tray_bg"], (0, 68, TRAY_W, WINDOW_H - 68), 0)
        pygame.draw.line(surf, PALETTE["border"], (TRAY_W, 68), (TRAY_W, WINDOW_H))
        tray_lbl = font_small.render("ДЕТАЛИ", True, PALETTE["text_muted"])
        surf.blit(tray_lbl, (12, 80))

        # ── Игровое поле ───────────────────────────────────────────────────
        # Фон поля (очерченная область под сборку)
        field_rect = (self.board_ox, self.board_oy, self.img_w, self.img_h)
        draw_rounded_rect(surf, PALETTE["board_bg"], field_rect, 8)
        pygame.draw.rect(surf, PALETTE["grid_line"], field_rect, 1, 8)

        # Сетка
        for r in range(self.grid + 1):
            y = self.board_oy + r * self.ph
            pygame.draw.line(surf, PALETTE["grid_line"],
                             (self.board_ox, y), (self.board_ox + self.img_w, y))
        for c in range(self.grid + 1):
            x = self.board_ox + c * self.pw
            pygame.draw.line(surf, PALETTE["grid_line"],
                             (x, self.board_oy), (x, self.board_oy + self.img_h))

        # ── Детали — сначала снятые, потом не снятые ───────────────────────
        sorted_pieces = sorted(self.pieces, key=lambda p: p.z)

        for p in sorted_pieces:
            if p.snapped:
                p.draw(surf, self.board_ox, self.board_oy)

        for p in sorted_pieces:
            if not p.snapped and p is not self.dragging:
                p.draw(surf, self.board_ox, self.board_oy)

        if self.dragging:
            self.dragging.draw(surf, self.board_ox, self.board_oy)

        # ── Прогресс-бар ───────────────────────────────────────────────────
        bar_w = self.img_w
        bar_x = self.board_ox
        bar_y = self.board_oy + self.img_h + 8
        if bar_y + 6 < WINDOW_H:
            pygame.draw.rect(surf, PALETTE["board_bg"], (bar_x, bar_y, bar_w, 4), 0, 2)
            fill = int(bar_w * snapped / max(total, 1))
            pygame.draw.rect(surf, PALETTE["accent"], (bar_x, bar_y, fill, 4), 0, 2)

        # ── Экран победы ───────────────────────────────────────────────────
        if self.finished:
            overlay = pygame.Surface((WINDOW_W, WINDOW_H), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 160))
            surf.blit(overlay, (0, 0))

            cw, ch = 380, 280
            cx, cy = WINDOW_W//2 - cw//2, WINDOW_H//2 - ch//2
            draw_rounded_rect(surf, PALETTE["panel"], (cx, cy, cw, ch), 16)
            pygame.draw.rect(surf, PALETTE["accent"], (cx, cy, cw, ch), 1, 16)

            font_title = self.game.fonts["title"]
            sc_t = font_title.render(str(self.score), True, PALETTE["accent"])
            surf.blit(sc_t, (cx + cw//2 - sc_t.get_width()//2, cy + 30))

            pts = font_small.render("очков", True, PALETTE["text_muted"])
            surf.blit(pts, (cx + cw//2 - pts.get_width()//2, cy + 80))

            win_t = font_body.render("Пазл собран!", True, PALETTE["text"])
            surf.blit(win_t, (cx + cw//2 - win_t.get_width()//2, cy + 110))

            time_t = font_small.render(f"Время: {fmt_time(self.finish_time)}", True, PALETTE["text_muted"])
            surf.blit(time_t, (cx + cw//2 - time_t.get_width()//2, cy + 145))

            grid_t = font_small.render(f"Сложность: {self.grid}x{self.grid}  •  Деталей: {total}", True, PALETTE["text_muted"])
            surf.blit(grid_t, (cx + cw//2 - grid_t.get_width()//2, cy + 168))

            again_btn = pygame.Rect(cx + 40, cy + 210, cw - 80, 44)
            is_h = again_btn.collidepoint(mx, my)
            draw_rounded_rect(surf, PALETTE["accent2"] if is_h else PALETTE["accent"], again_btn, 10)
            ag_t = font_body.render("Играть снова", True, PALETTE["bg"])
            surf.blit(ag_t, (again_btn.centerx - ag_t.get_width()//2,
                             again_btn.centery - ag_t.get_height()//2))
            self._win_btn = again_btn
        else:
            self._win_btn = None

    def handle_win_click(self, pos):
        if self.finished and hasattr(self, '_win_btn') and self._win_btn:
            if self._win_btn.collidepoint(pos):
                self.game.go_setup()


# ── Главный класс игры ─────────────────────────────────────────────────────────

class Game:
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((WINDOW_W, WINDOW_H))
        pygame.display.set_caption("Jigsaw Puzzle")
        self.clock = pygame.time.Clock()

        # Шрифты — используем системные для стабильности
        self.fonts = {
            "title": pygame.font.SysFont("Arial", 28, bold=True),
            "body":  pygame.font.SysFont("Arial", 16),
            "small": pygame.font.SysFont("Arial", 13),
        }
        # Попробуем использовать более красивый шрифт если есть
        for fname in ["Helvetica Neue", "Segoe UI", "SF Pro Display", "Ubuntu"]:
            try:
                f = pygame.font.SysFont(fname, 28, bold=True)
                if f:
                    self.fonts["title"] = f
                    self.fonts["body"]  = pygame.font.SysFont(fname, 16)
                    self.fonts["small"] = pygame.font.SysFont(fname, 13)
                    break
            except:
                pass

        self.scene = SetupScreen(self)

    def start_game(self, image_path: str, grid: int):
        log.info("Запуск игры: путь=%r, сетка=%dx%d", image_path, grid, grid)
        try:
            self.scene = GameScene(self, image_path, grid)
            log.info("Игровая сцена создана успешно")
        except Exception as e:
            # Выводим тип ошибки + сообщение + полный трейсбек
            log.error(
                "Не удалось создать игровую сцену:\n"
                "  Тип   : %s\n"
                "  Текст : %s\n%s",
                type(e).__name__,
                e,
                traceback.format_exc(),
            )
            # Показываем ошибку пользователю на экране настроек
            if isinstance(self.scene, SetupScreen):
                self.scene.error_msg = (
                    f"{type(e).__name__}: {e}"[:90]  # обрезаем если очень длинное
                )
                self.scene.error_timer = 300

    def go_setup(self):
        self.scene = SetupScreen(self)

    def run(self):
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit()
                self.scene.handle_event(event)
                if isinstance(self.scene, GameScene) and event.type == pygame.MOUSEBUTTONDOWN:
                    self.scene.handle_win_click(event.pos)

            self.scene.draw(self.screen)
            pygame.display.flip()
            self.clock.tick(FPS)


if __name__ == "__main__":
    Game().run()
=======
"""
Jigsaw Puzzle Game — Python + Pygame
=====================================
Запуск: python puzzle.py
Зависимости: pip install pygame pillow
"""

import pygame
import pygame.gfxdraw
import sys
import os
import math
import random
import time
import traceback
import logging
from pathlib import Path
from PIL import Image, ImageFilter
import io

# ── Настройка логирования ──────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),               # в консоль
        logging.FileHandler("puzzle_errors.log",         # и в файл
                            encoding="utf-8"),
    ]
)
log = logging.getLogger("puzzle")

# ── Константы ──────────────────────────────────────────────────────────────────

WINDOW_W, WINDOW_H = 1200, 800
FPS = 60
TRAY_W = 200          # ширина лотка с деталями слева
BOARD_PAD = 20        # отступ игрового поля
TAB_RATIO = 0.30      # размер «ушка» относительно стороны детали
SNAP_DIST_RATIO = 0.3 # расстояние прилипания (доля от стороны детали)
POINTS_PER_PIECE = 10 # очков за каждую деталь
BONUS_POINTS = 500    # бонус за полную сборку

# ── Цветовая палитра ───────────────────────────────────────────────────────────

PALETTE = {
    "bg":            (18,  18,  24),
    "board_bg":      (26,  26,  36),
    "tray_bg":       (22,  22,  30),
    "panel":         (32,  32,  44),
    "border":        (55,  55,  75),
    "accent":        (99, 179, 237),
    "accent2":       (154, 117, 242),
    "text":          (230, 230, 240),
    "text_muted":    (120, 120, 140),
    "snap_glow":     (99, 179, 237, 180),
    "select_glow":   (154, 117, 242, 200),
    "success":       (72, 199, 142),
    "white":         (255, 255, 255),
    "shadow":        (0,   0,   0,  120),
    "grid_line":     (45,  45,  62),
}

DIFFICULTY = {
    "3×3":   3,
    "5×5":   5,
    "8×8":   8,
    "12×12": 12,
}

# ── Безопасная загрузка изображений ───────────────────────────────────────────

def safe_load_image_pil(path: str) -> Image.Image:
    """
    Загружает изображение через Pillow с поддержкой кириллических путей.

    Проблема: pygame.image.load() и PIL.Image.open() на Windows иногда
    не могут открыть файлы с кириллицей в пути, потому что внутри
    используют C-функции, которые не понимают UTF-8 пути.

    Решение: читаем файл как байты через Python (Path.read_bytes),
    а потом передаём байты в PIL через io.BytesIO — тогда путь
    вообще не участвует в открытии файла.
    """
    p = Path(path)

    if not p.exists():
        raise FileNotFoundError(f"Файл не найден: {path!r}")

    if not p.is_file():
        raise ValueError(f"Это не файл: {path!r}")

    suffix = p.suffix.lower()
    supported = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tiff", ".tif"}
    if suffix not in supported:
        raise ValueError(
            f"Неподдерживаемый формат {suffix!r}. "
            f"Поддерживаются: {', '.join(sorted(supported))}"
        )

    log.debug("Загружаю изображение: %s", path)

    # Читаем байты через Python — работает с любыми путями, включая кириллицу
    raw_bytes = p.read_bytes()
    img = Image.open(io.BytesIO(raw_bytes))
    img.load()  # принудительно декодируем пиксели прямо здесь

    log.debug(
        "Изображение загружено: размер=%dx%d, режим=%s, формат=%s",
        img.width, img.height, img.mode, img.format
    )
    return img


def safe_load_surface_pygame(path: str) -> pygame.Surface:
    """
    Загружает изображение как pygame.Surface с поддержкой кириллических путей.
    Используется для превью на экране выбора.
    """
    p = Path(path)
    raw_bytes = p.read_bytes()
    buf = io.BytesIO(raw_bytes)
    surf = pygame.image.load(buf)
    return surf

# ── Утилиты ────────────────────────────────────────────────────────────────────

def fmt_time(secs: float) -> str:
    m = int(secs) // 60
    s = int(secs) % 60
    return f"{m}:{s:02d}"


def lerp(a, b, t):
    return a + (b - a) * t


def dist(p1, p2):
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def draw_rounded_rect(surf, color, rect, radius=12, border=0, border_color=None):
    """Рисует прямоугольник с закруглёнными углами."""
    x, y, w, h = rect
    radius = min(radius, w // 2, h // 2)
    pygame.draw.rect(surf, color, (x + radius, y, w - 2*radius, h))
    pygame.draw.rect(surf, color, (x, y + radius, w, h - 2*radius))
    pygame.draw.circle(surf, color, (x + radius, y + radius), radius)
    pygame.draw.circle(surf, color, (x + w - radius, y + radius), radius)
    pygame.draw.circle(surf, color, (x + radius, y + h - radius), radius)
    pygame.draw.circle(surf, color, (x + w - radius, y + h - radius), radius)
    if border and border_color:
        pygame.draw.rect(surf, border_color, (x + radius, y, w - 2*radius, h), border)
        pygame.draw.rect(surf, border_color, (x, y + radius, w, h - 2*radius), border)
        pygame.draw.circle(surf, border_color, (x + radius, y + radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + w - radius, y + radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + radius, y + h - radius), radius, border)
        pygame.draw.circle(surf, border_color, (x + w - radius, y + h - radius), radius, border)


# ── Генерация формы пазла ──────────────────────────────────────────────────────

def tab_points(p1, p2, direction: int, steps=20):
    """
    Генерирует точки для одного края пазла с «ушком» (направление +1/-1)
    или прямого края (0). Возвращает список (x, y).
    """
    if direction == 0:
        return [p1, p2]

    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length  # нормаль

    tab = TAB_RATIO * direction  # знак задаёт «ушко» или «гнездо»

    # Параметры сплайна Безье для реалистичного ушка
    pts = []
    for i in range(steps + 1):
        t = i / steps
        # Базовая точка на прямой
        bx = x1 + dx * t
        by = y1 + dy * t

        # Форма ушка через колоколообразную функцию
        bell = math.sin(math.pi * t) ** 2
        # Сужение у основания ушка
        neck_mask = 1.0
        if t < 0.25 or t > 0.75:
            neck_factor = min(t / 0.25, (1 - t) / 0.25)
            neck_mask = 0.15 + 0.85 * neck_factor ** 0.5

        offset = tab * length * bell * neck_mask
        pts.append((bx + nx * offset, by + ny * offset))

    return pts


def build_piece_polygon(col, row, pw, ph, tabs, cols, rows) -> tuple:
    """
    Строит полигон детали (col, row) в локальных координатах (origin = 0,0).
    tabs — список списков: tabs[row][col] = {'top', 'right', 'bottom', 'left'}.
    Каждое значение: +1 (ушко наружу), -1 (гнездо внутрь), 0 (прямой край).
    Возвращает (список точек (x,y), запас extra в пикселях).

    Граничные условия уже записаны в tabs (_generate_tabs гарантирует 0
    на внешних краях), поэтому дополнительных if/else здесь не нужно.
    """
    # ── Валидация ─────────────────────────────────────────────────────────
    if not (0 <= row < rows):
        raise IndexError(f"row={row} вне диапазона [0, {rows})")
    if not (0 <= col < cols):
        raise IndexError(f"col={col} вне диапазона [0, {cols})")
    if len(tabs) != rows:
        raise ValueError(f"tabs имеет {len(tabs)} строк, ожидалось {rows}")
    if len(tabs[row]) != cols:
        raise ValueError(
            f"tabs[{row}] имеет {len(tabs[row])} столбцов, ожидалось {cols}"
        )
    cell = tabs[row][col]
    for key in ('top', 'right', 'bottom', 'left'):
        if key not in cell:
            raise KeyError(
                f"tabs[{row}][{col}] не содержит ключа {key!r}. "
                f"Доступные ключи: {list(cell.keys())}"
            )

    # ── Читаем направления прямо из таблицы ───────────────────────────────
    top_dir    = cell['top']
    right_dir  = cell['right']
    bottom_dir = cell['bottom']
    left_dir   = cell['left']

    extra = int(min(pw, ph) * TAB_RATIO)  # запас за края для ушков
    ox, oy = extra, extra                 # сдвиг, чтобы ушки не обрезались

    # Четыре угла «ядра» детали
    tl = (ox,      oy)
    tr = (ox + pw, oy)
    br = (ox + pw, oy + ph)
    bl = (ox,      oy + ph)

    # Нормаль для верхнего и нижнего краёв смотрит в противоположную сторону
    # от «естественной» нормали вектора (слева направо / справа налево),
    # поэтому умножаем на -1, чтобы ушко торчало наружу при dir=+1.
    pts = []
    pts += tab_points(tl, tr, -top_dir)    # верх:  нормаль наружу = вверх
    pts += tab_points(tr, br,  right_dir)  # право: нормаль наружу = вправо
    pts += tab_points(br, bl, -bottom_dir) # низ:   нормаль наружу = вниз
    pts += tab_points(bl, tl,  left_dir)   # лево:  нормаль наружу = влево
    return pts, extra


# ── Класс детали пазла ─────────────────────────────────────────────────────────

class PuzzlePiece:
    def __init__(self, col, row, pw, ph, tabs, cols, rows, source_img):
        self.col = col
        self.row = row
        self.pw = pw          # ширина «ядра» детали
        self.ph = ph          # высота «ядра» детали
        self.snapped = False
        self.selected = False
        self.z = 0            # порядок отрисовки

        # Вычисляем полигон и запас для ушков
        polygon, self.extra = build_piece_polygon(col, row, pw, ph, tabs, cols, rows)
        self.polygon = polygon
        canvas_w = pw + self.extra * 2
        canvas_h = ph + self.extra * 2

        # ── Рендерим текстуру детали ───────────────────────────────────────
        self.surface = self._render(source_img, col, row, pw, ph, polygon, canvas_w, canvas_h)
        self.canvas_w = canvas_w
        self.canvas_h = canvas_h

        # Позиция левого верхнего угла canvas детали на экране
        self.x = 0.0
        self.y = 0.0

        # Анимация прилипания
        self.snap_anim = 0.0     # 0.0→1.0 при snap
        self.snap_from = (0, 0)

    def _render(self, source_img, col, row, pw, ph, polygon, canvas_w, canvas_h):
        """Создаёт pygame.Surface с вырезанной текстурой детали."""
        surf = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        surf.fill((0, 0, 0, 0))

        # Маска по форме
        mask_surf = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        mask_surf.fill((0, 0, 0, 0))
        int_pts = [(int(x), int(y)) for x, y in polygon]
        if len(int_pts) >= 3:
            pygame.draw.polygon(mask_surf, (255, 255, 255, 255), int_pts)

        # Вырезаем нужный регион из исходного изображения
        region = pygame.Surface((canvas_w, canvas_h), pygame.SRCALPHA)
        region.fill((0, 0, 0, 0))
        src_x = col * pw - self.extra
        src_y = row * ph - self.extra
        region.blit(source_img, (0, 0), (src_x, src_y, canvas_w, canvas_h))

        # Применяем маску
        region.blit(mask_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        surf.blit(region, (0, 0))

        # Контур детали
        pygame.draw.polygon(surf, (0, 0, 0, 90), int_pts, 2)
        pygame.draw.polygon(surf, (255, 255, 255, 40), int_pts, 1)

        return surf

    @property
    def target_x(self):
        """X позиции детали в «собранном» состоянии (на игровом поле)."""
        return self.col * self.pw - self.extra

    @property
    def target_y(self):
        """Y позиции детали в «собранном» состоянии (на игровом поле)."""
        return self.row * self.ph - self.extra

    def draw(self, surf, board_ox, board_oy):
        """Рисует деталь на экране. board_ox/oy — смещение игрового поля."""
        sx = int(self.x) + board_ox
        sy = int(self.y) + board_oy

        # Тень
        shadow = pygame.Surface((self.canvas_w + 8, self.canvas_h + 8), pygame.SRCALPHA)
        shadow.fill((0, 0, 0, 0))
        shadow_pts = [(int(x) + 4, int(y) + 4) for x, y in self.polygon]
        if len(shadow_pts) >= 3:
            pygame.draw.polygon(shadow, (0, 0, 0, 60), shadow_pts)
        surf.blit(shadow, (sx - 4, sy - 4))

        # Сама деталь
        surf.blit(self.surface, (sx, sy))

        # Подсветка при выборе
        if self.selected:
            glow = pygame.Surface((self.canvas_w, self.canvas_h), pygame.SRCALPHA)
            glow.fill((0, 0, 0, 0))
            int_pts = [(int(x), int(y)) for x, y in self.polygon]
            if len(int_pts) >= 3:
                pygame.draw.polygon(glow, (*PALETTE["accent2"][:3], 80), int_pts)
                pygame.draw.polygon(glow, (*PALETTE["accent2"][:3], 200), int_pts, 3)
            surf.blit(glow, (sx, sy))

        # Анимация прилипания — вспышка
        if self.snap_anim > 0:
            alpha = int(self.snap_anim * 180)
            glow2 = pygame.Surface((self.canvas_w, self.canvas_h), pygame.SRCALPHA)
            glow2.fill((0, 0, 0, 0))
            int_pts = [(int(x), int(y)) for x, y in self.polygon]
            if len(int_pts) >= 3:
                pygame.draw.polygon(glow2, (*PALETTE["accent"][:3], alpha), int_pts, 4)
            surf.blit(glow2, (sx, sy))
            self.snap_anim = max(0, self.snap_anim - 0.08)

    def contains_point(self, px, py, board_ox, board_oy):
        """Проверяет, попала ли точка (px,py) экрана внутрь детали."""
        lx = px - board_ox - self.x
        ly = py - board_oy - self.y
        # Быстрая проверка AABB
        if not (0 <= lx <= self.canvas_w and 0 <= ly <= self.canvas_h):
            return False
        # Точная проверка по полигону
        n = len(self.polygon)
        inside = False
        j = n - 1
        for i in range(n):
            xi, yi = self.polygon[i]
            xj, yj = self.polygon[j]
            if ((yi > ly) != (yj > ly)) and (lx < (xj - xi) * (ly - yi) / (yj - yi + 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    def check_snap(self, board_ox, board_oy):
        """Возвращает True, если деталь достаточно близко к своей позиции."""
        tx = self.target_x
        ty = self.target_y
        snap_d = SNAP_DIST_RATIO * min(self.pw, self.ph)
        return dist((self.x, self.y), (tx, ty)) < snap_d

    def snap(self):
        """Защёлкивает деталь на место."""
        self.snap_from = (self.x, self.y)
        self.x = self.target_x
        self.y = self.target_y
        self.snapped = True
        self.selected = False
        self.snap_anim = 1.0


# ── Экран выбора ───────────────────────────────────────────────────────────────

class SetupScreen:
    def __init__(self, game):
        self.game = game
        self.selected_diff = "5×5"
        self.image_path = None
        self.image_preview = None
        self.hover = None
        self.btn_load = pygame.Rect(0, 0, 0, 0)
        self.btn_start = pygame.Rect(0, 0, 0, 0)
        self.diff_buttons = {}
        self.error_msg = ""
        self.error_timer = 0

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if self.btn_load.collidepoint(mx, my):
                self._open_file_dialog()
            elif self.btn_start.collidepoint(mx, my):
                if self.image_path:
                    self.game.start_game(self.image_path, DIFFICULTY[self.selected_diff])
                else:
                    self.error_msg = "Пожалуйста, выберите изображение"
                    self.error_timer = 120
            for label, rect in self.diff_buttons.items():
                if rect.collidepoint(mx, my):
                    self.selected_diff = label

    def _open_file_dialog(self):
        """Открывает диалог выбора файла через tkinter."""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)
            path = filedialog.askopenfilename(
                title="Выберите изображение",
                filetypes=[("Изображения", "*.png *.jpg *.jpeg *.bmp *.gif *.webp")]
            )
            root.destroy()

            if not path:
                log.debug("Пользователь отменил выбор файла")
                return

            log.info("Выбран файл: %s", path)

            # Проверяем что файл читается ДО того, как сохраняем путь
            try:
                surf = safe_load_surface_pygame(path)
            except Exception as load_err:
                # Подробный лог с трейсбеком
                log.error(
                    "Не удалось загрузить превью:\n%s",
                    traceback.format_exc()
                )
                self.error_msg = f"Не удалось открыть файл: {type(load_err).__name__}: {load_err}"
                self.error_timer = 240
                return

            self.image_path = path

            # Масштабируем превью
            pw, ph = surf.get_size()
            ratio = min(280 / pw, 180 / ph)
            nw, nh = max(1, int(pw * ratio)), max(1, int(ph * ratio))
            self.image_preview = pygame.transform.smoothscale(surf, (nw, nh))
            log.debug("Превью создано: %dx%d", nw, nh)

        except Exception as e:
            log.error("Ошибка диалога выбора файла:\n%s", traceback.format_exc())
            self.error_msg = f"Ошибка: {type(e).__name__}: {e}"
            self.error_timer = 240

    def draw(self, surf):
        surf.fill(PALETTE["bg"])

        cx = WINDOW_W // 2
        font_title = self.game.fonts["title"]
        font_body  = self.game.fonts["body"]
        font_small = self.game.fonts["small"]

        # Заголовок
        t = font_title.render("Jigsaw Puzzle", True, PALETTE["text"])
        surf.blit(t, (cx - t.get_width()//2, 50))
        sub = font_small.render("Соберите пазл из своей фотографии", True, PALETTE["text_muted"])
        surf.blit(sub, (cx - sub.get_width()//2, 100))

        # Карточка настроек
        card_w, card_h = 520, 420
        card_x = cx - card_w // 2
        card_y = 140
        draw_rounded_rect(surf, PALETTE["panel"], (card_x, card_y, card_w, card_h), 16)
        pygame.draw.rect(surf, PALETTE["border"], (card_x, card_y, card_w, card_h), 1, 16)

        y = card_y + 30

        # Секция изображения
        lbl = font_body.render("Изображение", True, PALETTE["text_muted"])
        surf.blit(lbl, (card_x + 30, y))
        y += 30

        # Кнопка загрузки
        self.btn_load = pygame.Rect(card_x + 30, y, card_w - 60, 44)
        mx, my = pygame.mouse.get_pos()
        load_hover = self.btn_load.collidepoint(mx, my)
        btn_color = PALETTE["accent"] if load_hover else PALETTE["border"]
        draw_rounded_rect(surf, PALETTE["board_bg"], self.btn_load, 8)
        pygame.draw.rect(surf, btn_color, self.btn_load, 1, 8)
        load_lbl = "  Изображение выбрано" if self.image_path else "  Выбрать изображение"
        load_icon = font_body.render("+" if not self.image_path else "✓", True,
                                     PALETTE["success"] if self.image_path else PALETTE["accent"])
        load_txt = font_body.render(load_lbl, True,
                                    PALETTE["success"] if self.image_path else PALETTE["text"])
        surf.blit(load_icon, (self.btn_load.x + 14, self.btn_load.y + 11))
        surf.blit(load_txt, (self.btn_load.x + 34, self.btn_load.y + 11))
        y += 54

        # Превью
        if self.image_preview:
            pw, ph = self.image_preview.get_size()
            px = card_x + (card_w - pw) // 2
            draw_rounded_rect(surf, PALETTE["board_bg"], (px - 4, y - 4, pw + 8, ph + 8), 8)
            surf.blit(self.image_preview, (px, y))
            y += ph + 20
        else:
            y += 10

        # Сложность
        sep_y = y
        pygame.draw.line(surf, PALETTE["border"], (card_x + 20, sep_y), (card_x + card_w - 20, sep_y))
        y += 16
        lbl2 = font_body.render("Сложность", True, PALETTE["text_muted"])
        surf.blit(lbl2, (card_x + 30, y))
        y += 30

        self.diff_buttons = {}
        btn_w = (card_w - 60 - 10*3) // 4
        for i, label in enumerate(DIFFICULTY.keys()):
            bx = card_x + 30 + i * (btn_w + 10)
            rect = pygame.Rect(bx, y, btn_w, 40)
            self.diff_buttons[label] = rect
            is_sel = label == self.selected_diff
            is_hover = rect.collidepoint(mx, my)
            bg = PALETTE["accent"] if is_sel else (PALETTE["board_bg"] if not is_hover else PALETTE["border"])
            draw_rounded_rect(surf, bg, rect, 8)
            if not is_sel:
                pygame.draw.rect(surf, PALETTE["border"], rect, 1, 8)
            txt_col = PALETTE["bg"] if is_sel else PALETTE["text"]
            t = font_body.render(label, True, txt_col)
            surf.blit(t, (rect.centerx - t.get_width()//2, rect.centery - t.get_height()//2))

        y += 56

        # Кнопка старт
        self.btn_start = pygame.Rect(card_x + 30, y, card_w - 60, 48)
        start_hover = self.btn_start.collidepoint(mx, my)
        start_bg = PALETTE["accent2"] if start_hover else PALETTE["accent"]
        draw_rounded_rect(surf, start_bg, self.btn_start, 10)
        start_t = font_body.render("Начать игру", True, PALETTE["bg"])
        surf.blit(start_t, (self.btn_start.centerx - start_t.get_width()//2,
                            self.btn_start.centery - start_t.get_height()//2))

        # Сообщение об ошибке
        if self.error_timer > 0:
            err_t = font_small.render(self.error_msg, True, (240, 80, 80))
            surf.blit(err_t, (cx - err_t.get_width()//2, card_y + card_h + 12))
            self.error_timer -= 1

        # Подсказки
        hints = [
            "Перетаскивайте детали на поле",
            "Детали автоматически встанут на место вблизи правильной позиции",
            "Нажмите S — перемешать, R — начать заново, ESC — меню",
        ]
        hy = WINDOW_H - 80
        for hint in hints:
            ht = font_small.render(hint, True, PALETTE["text_muted"])
            surf.blit(ht, (cx - ht.get_width()//2, hy))
            hy += 20


# ── Игровая сцена ──────────────────────────────────────────────────────────────

class GameScene:
    def __init__(self, game, image_path: str, grid: int):
        self.game = game
        self.grid = grid
        self.pieces: list[PuzzlePiece] = []
        self.dragging: PuzzlePiece | None = None
        self.drag_offset = (0, 0)
        self.score = 0
        self.start_time = time.time()
        self.elapsed = 0.0
        self.finished = False
        self.finish_time = 0.0
        self.z_counter = 0

        # Размеры игрового поля (справа от лотка)
        self.board_ox = TRAY_W + BOARD_PAD
        self.board_oy = 80  # оставляем место для шапки

        board_w = WINDOW_W - self.board_ox - BOARD_PAD
        board_h = WINDOW_H - self.board_oy - BOARD_PAD

        # Загрузка и масштабирование изображения
        try:
            pil_img = safe_load_image_pil(image_path)
        except FileNotFoundError as e:
            log.error("Файл не найден: %s", e)
            raise RuntimeError(f"Файл не найден: {image_path}") from e
        except ValueError as e:
            log.error("Неверный файл: %s", e)
            raise RuntimeError(str(e)) from e
        except Exception as e:
            log.error(
                "Не удалось загрузить изображение %r:\n"
                "  Тип ошибки : %s\n"
                "  Сообщение  : %s\n%s",
                image_path,
                type(e).__name__,
                e,
                traceback.format_exc(),
            )
            raise RuntimeError(
                f"Не удалось открыть изображение.\n"
                f"Тип ошибки: {type(e).__name__}\n"
                f"Сообщение: {e}"
            ) from e

        pil_img = pil_img.convert("RGBA")
        aspect = pil_img.width / pil_img.height
        if board_w / board_h > aspect:
            ih = board_h
            iw = int(ih * aspect)
        else:
            iw = board_w
            ih = int(iw / aspect)
        iw = (iw // grid) * grid
        ih = (ih // grid) * grid
        pil_img = pil_img.resize((iw, ih), Image.LANCZOS)

        # Конвертируем в pygame.Surface
        raw = pil_img.tobytes("raw", "RGBA")
        self.source_surf = pygame.image.fromstring(raw, (iw, ih), "RGBA").convert_alpha()
        self.img_w = iw
        self.img_h = ih
        self.pw = iw // grid
        self.ph = ih // grid

        # Генерируем случайные вкладки.
        #
        # Структура: список списков, tabs[row][col] — словарь с 4 направлениями.
        #
        # Почему НЕ dict с кортеж-ключами {(r,c): ...}:
        #   build_piece_polygon обращается как tabs[row][col] — это вложенный
        #   доступ list[int][int], а не dict[(int,int)]. При dict-варианте
        #   tabs[row] ищет ключ int(row) среди кортежей → KeyError: 0.
        #
        # Граничные условия (0 = прямой край) записаны прямо в структуру,
        # чтобы build_piece_polygon просто читал tabs[r][c]['right'] без if/else.
        self.tabs = self._generate_tabs(grid, grid)

        # Санитарная проверка — немедленно поймает структурную ошибку
        assert len(self.tabs) == grid, (
            f"tabs: ожидалось {grid} строк, получено {len(self.tabs)}"
        )
        for r in range(grid):
            assert len(self.tabs[r]) == grid, (
                f"tabs[{r}]: ожидалось {grid} столбцов, получено {len(self.tabs[r])}"
            )
            for c in range(grid):
                cell = self.tabs[r][c]
                required = {'top', 'right', 'bottom', 'left'}
                missing = required - cell.keys()
                assert not missing, (
                    f"tabs[{r}][{c}] не содержит ключей: {missing}"
                )
                for key, val in cell.items():
                    assert val in (-1, 0, 1), (
                        f"tabs[{r}][{c}][{key!r}] = {val!r}, ожидалось -1, 0 или 1"
                    )

        log.debug("tabs сгенерированы: %dx%d, структура корректна", grid, grid)

        # Создаём детали
        self._create_pieces()
        self._scatter_pieces()

        # Кнопки
        self.btn_shuffle  = pygame.Rect(TRAY_W + BOARD_PAD, 20, 110, 36)
        self.btn_restart  = pygame.Rect(TRAY_W + BOARD_PAD + 120, 20, 110, 36)
        self.btn_menu     = pygame.Rect(TRAY_W + BOARD_PAD + 240, 20, 90, 36)

    @staticmethod
    def _generate_tabs(rows: int, cols: int) -> list:
        """
        Создаёт таблицу вкладок (ушков/гнёзд) для пазла размером rows×cols.

        Возвращает список списков: tabs[r][c] — dict с ключами
        'top', 'right', 'bottom', 'left', каждый ±1 или 0.

        Правила:
          • Внешние края всегда 0 (прямые).
          • Смежные детали: если tabs[r][c]['right'] == +1,
            то tabs[r][c+1]['left'] == -1 (ушко + гнездо).
          • Значения генерируются только для правого и нижнего краёв,
            противоположные стороны соседей заполняются автоматически —
            так гарантируется физически корректное соединение.
        """
        # Шаг 1 — инициализируем всю таблицу нулями
        tabs = [
            [{'top': 0, 'right': 0, 'bottom': 0, 'left': 0} for _ in range(cols)]
            for _ in range(rows)
        ]

        # Шаг 2 — горизонтальные внутренние границы (между col и col+1)
        for r in range(rows):
            for c in range(cols - 1):      # последний столбец — внешний край, 0
                direction = random.choice([-1, 1])
                tabs[r][c]['right']    =  direction   # ушко (±1)
                tabs[r][c + 1]['left'] = -direction   # парное гнездо (∓1)

        # Шаг 3 — вертикальные внутренние границы (между row и row+1)
        for r in range(rows - 1):          # последняя строка — внешний край, 0
            for c in range(cols):
                direction = random.choice([-1, 1])
                tabs[r][c]['bottom']     =  direction
                tabs[r + 1][c]['top']    = -direction

        # Внешние края автоматически остаются 0 (из инициализации)
        return tabs

    def _create_pieces(self):
        g = self.grid
        for r in range(g):
            for c in range(g):
                p = PuzzlePiece(c, r, self.pw, self.ph, self.tabs, g, g, self.source_surf)
                self.pieces.append(p)

    def _scatter_pieces(self):
        """
        Размещает все детали в центре игровой зоны (справа от лотка)
        со случайным смещением, гарантируя что ни одна деталь не выйдет
        за границы экрана.

        Система координат
        -----------------
        p.x / p.y — позиция левого верхнего угла canvas детали
        ОТНОСИТЕЛЬНО board_ox / board_oy (не абсолютные экранные!).

        В draw():  sx = int(p.x) + board_ox  →  абсолютный X на экране.

        Поэтому все вычисления ведём в «board-координатах»,
        вычитая board_ox / board_oy только один раз в самом конце.
        """
        extra = self.pieces[0].extra if self.pieces else 0
        canvas_w = self.pw + extra * 2   # полный размер холста детали (с ушками)
        canvas_h = self.ph + extra * 2

        # ── 1. Доступная игровая зона в BOARD-координатах ─────────────────
        # board-координата = экранная − board_ox (или board_oy).
        # Зона начинается от 0 (сразу за лотком/шапкой) и идёт до правого/нижнего края.
        zone_bx0 = 0                              # левый край зоны  (board X)
        zone_by0 = 0                              # верхний край зоны (board Y)
        zone_bx1 = WINDOW_W - self.board_ox       # правый край зоны  (board X)
        zone_by1 = WINDOW_H - self.board_oy       # нижний край зоны  (board Y)

        zone_bw = zone_bx1 - zone_bx0
        zone_bh = zone_by1 - zone_by0

        # ── 2. Центр зоны и верхний левый угол сетки пазлов ──────────────
        # Сетка собирается из ячеек pw×ph (без ушков),
        # и центрируется внутри игровой зоны.
        total_grid_w = self.grid * self.pw
        total_grid_h = self.grid * self.ph

        center_bx = zone_bx0 + zone_bw // 2
        center_by = zone_by0 + zone_bh // 2

        # Верхний левый угол ЯДРА первой детали (col=0, row=0)
        grid_origin_bx = center_bx - total_grid_w // 2
        grid_origin_by = center_by - total_grid_h // 2

        # ── 3. Случайное смещение — 25% от размера ядра детали ───────────
        # Достаточно для «перемешанного» вида, но не даёт деталям
        # разлетаться далеко от центра.
        SPREAD_X = self.pw * 1.2
        SPREAD_Y = self.ph * 1.2

        # ── 4. Допустимый диапазон p.x / p.y (clamp-пределы) ────────────
        # p.x — это позиция левого верхнего угла CANVAS (не ядра).
        # Canvas = ядро + extra со всех сторон.
        # Чтобы canvas полностью оставался в зоне:
        #   левый край canvas  >= zone_bx0  →  p.x >= zone_bx0
        #   правый край canvas <= zone_bx1  →  p.x <= zone_bx1 − canvas_w
        clamp_bx_min = zone_bx0
        clamp_bx_max = zone_bx1 - canvas_w
        clamp_by_min = zone_by0
        clamp_by_max = zone_by1 - canvas_h

        # Защита: если зона меньше одного canvas (очень маленькое окно),
        # не допускаем инвертирования диапазона.
        clamp_bx_max = max(clamp_bx_min, clamp_bx_max)
        clamp_by_max = max(clamp_by_min, clamp_by_max)

        # ── 5. Расставляем детали ─────────────────────────────────────────
        random.shuffle(self.pieces)   # случайный z-порядок
        for i, p in enumerate(self.pieces):
            p.z = i
            p.snapped = False

            # Позиция ЯДРА этой детали внутри сетки (board-координаты)
            cell_bx = grid_origin_bx + p.col * self.pw
            cell_by = grid_origin_by + p.row * self.ph

            # Позиция CANVAS = позиция ядра − extra (canvas начинается левее/выше)
            canvas_bx = cell_bx - extra
            canvas_by = cell_by - extra

            # Добавляем случайное смещение
            angle = random.uniform(0, 2 * math.pi)
            radius = random.uniform(0, SPREAD_X)

            offset_x = math.cos(angle) * radius
            offset_y = math.sin(angle) * radius

            canvas_bx += offset_x
            canvas_by += offset_y

            # Clamp: холст остаётся целиком в пределах игровой зоны
            p.x = float(max(clamp_bx_min, min(clamp_bx_max, canvas_bx)))
            p.y = float(max(clamp_by_min, min(clamp_by_max, canvas_by)))

    def _bring_to_front(self, piece):
        self.z_counter += 1
        piece.z = self.z_counter

    def handle_event(self, event):
        if self.finished:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.game.go_setup()
            if event.type == pygame.MOUSEBUTTONDOWN:
                self.game.go_setup()
            return

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.game.go_setup()
            elif event.key == pygame.K_s:
                self._scatter_pieces()
            elif event.key == pygame.K_r:
                self._scatter_pieces()

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            # Кнопки
            if self.btn_shuffle.collidepoint(mx, my):
                self._scatter_pieces(); return
            if self.btn_restart.collidepoint(mx, my):
                self._scatter_pieces()
                for p in self.pieces:
                    p.snapped = False
                self.score = 0; self.start_time = time.time(); self.finished = False
                return
            if self.btn_menu.collidepoint(mx, my):
                self.game.go_setup(); return

            # Выбор детали (сверху вниз по z)
            sorted_pieces = sorted(
                [p for p in self.pieces if not p.snapped],
                key=lambda p: -p.z
            )
            for p in sorted_pieces:
                if p.contains_point(mx, my, self.board_ox, self.board_oy):
                    self.dragging = p
                    p.selected = True
                    self._bring_to_front(p)
                    self.drag_offset = (mx - p.x - self.board_ox, my - p.y - self.board_oy)
                    break

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.dragging:
                p = self.dragging
                p.selected = False
                if p.check_snap(self.board_ox, self.board_oy):
                    p.snap()
                    self.score += POINTS_PER_PIECE
                    # Проверка победы
                    if all(pc.snapped for pc in self.pieces):
                        self.score += BONUS_POINTS
                        self.finish_time = time.time() - self.start_time
                        self.finished = True
                self.dragging = None

        if event.type == pygame.MOUSEMOTION:
            if self.dragging:
                mx, my = event.pos
                self.dragging.x = mx - self.drag_offset[0] - self.board_ox
                self.dragging.y = my - self.drag_offset[1] - self.board_oy

    def draw(self, surf):
        surf.fill(PALETTE["bg"])

        # ── Шапка ─────────────────────────────────────────────────────────
        draw_rounded_rect(surf, PALETTE["panel"], (0, 0, WINDOW_W, 68), 0)
        pygame.draw.line(surf, PALETTE["border"], (0, 68), (WINDOW_W, 68))

        # Кнопки управления
        mx, my = pygame.mouse.get_pos()
        for btn, label, color in [
            (self.btn_shuffle, "Перемешать", PALETTE["border"]),
            (self.btn_restart, "Начать заново", PALETTE["border"]),
            (self.btn_menu,    "Меню", PALETTE["border"]),
        ]:
            is_h = btn.collidepoint(mx, my)
            bg = PALETTE["board_bg"] if is_h else PALETTE["tray_bg"]
            draw_rounded_rect(surf, bg, btn, 8)
            pygame.draw.rect(surf, PALETTE["accent"] if is_h else PALETTE["border"], btn, 1, 8)
            t = self.game.fonts["small"].render(label, True, PALETTE["text"])
            surf.blit(t, (btn.centerx - t.get_width()//2, btn.centery - t.get_height()//2))

        # Статы
        font_body = self.game.fonts["body"]
        font_small = self.game.fonts["small"]
        snapped = sum(1 for p in self.pieces if p.snapped)
        total = len(self.pieces)
        elapsed = time.time() - self.start_time if not self.finished else self.finish_time

        stats = [
            ("Очки",  str(self.score)),
            ("Время", fmt_time(elapsed)),
            (f"Детали", f"{snapped}/{total}"),
        ]
        sx = WINDOW_W - 320
        for i, (lbl, val) in enumerate(stats):
            bx = sx + i * 105
            lt = font_small.render(lbl, True, PALETTE["text_muted"])
            vt = font_body.render(val, True, PALETTE["text"])
            surf.blit(lt, (bx, 14))
            surf.blit(vt, (bx, 32))

        # ── Лоток ─────────────────────────────────────────────────────────
        draw_rounded_rect(surf, PALETTE["tray_bg"], (0, 68, TRAY_W, WINDOW_H - 68), 0)
        pygame.draw.line(surf, PALETTE["border"], (TRAY_W, 68), (TRAY_W, WINDOW_H))
        tray_lbl = font_small.render("ДЕТАЛИ", True, PALETTE["text_muted"])
        surf.blit(tray_lbl, (12, 80))

        # ── Игровое поле ───────────────────────────────────────────────────
        # Фон поля (очерченная область под сборку)
        field_rect = (self.board_ox, self.board_oy, self.img_w, self.img_h)
        draw_rounded_rect(surf, PALETTE["board_bg"], field_rect, 8)
        pygame.draw.rect(surf, PALETTE["grid_line"], field_rect, 1, 8)

        # Сетка
        for r in range(self.grid + 1):
            y = self.board_oy + r * self.ph
            pygame.draw.line(surf, PALETTE["grid_line"],
                             (self.board_ox, y), (self.board_ox + self.img_w, y))
        for c in range(self.grid + 1):
            x = self.board_ox + c * self.pw
            pygame.draw.line(surf, PALETTE["grid_line"],
                             (x, self.board_oy), (x, self.board_oy + self.img_h))

        # ── Детали — сначала снятые, потом не снятые ───────────────────────
        sorted_pieces = sorted(self.pieces, key=lambda p: p.z)

        for p in sorted_pieces:
            if p.snapped:
                p.draw(surf, self.board_ox, self.board_oy)

        for p in sorted_pieces:
            if not p.snapped and p is not self.dragging:
                p.draw(surf, self.board_ox, self.board_oy)

        if self.dragging:
            self.dragging.draw(surf, self.board_ox, self.board_oy)

        # ── Прогресс-бар ───────────────────────────────────────────────────
        bar_w = self.img_w
        bar_x = self.board_ox
        bar_y = self.board_oy + self.img_h + 8
        if bar_y + 6 < WINDOW_H:
            pygame.draw.rect(surf, PALETTE["board_bg"], (bar_x, bar_y, bar_w, 4), 0, 2)
            fill = int(bar_w * snapped / max(total, 1))
            pygame.draw.rect(surf, PALETTE["accent"], (bar_x, bar_y, fill, 4), 0, 2)

        # ── Экран победы ───────────────────────────────────────────────────
        if self.finished:
            overlay = pygame.Surface((WINDOW_W, WINDOW_H), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 160))
            surf.blit(overlay, (0, 0))

            cw, ch = 380, 280
            cx, cy = WINDOW_W//2 - cw//2, WINDOW_H//2 - ch//2
            draw_rounded_rect(surf, PALETTE["panel"], (cx, cy, cw, ch), 16)
            pygame.draw.rect(surf, PALETTE["accent"], (cx, cy, cw, ch), 1, 16)

            font_title = self.game.fonts["title"]
            sc_t = font_title.render(str(self.score), True, PALETTE["accent"])
            surf.blit(sc_t, (cx + cw//2 - sc_t.get_width()//2, cy + 30))

            pts = font_small.render("очков", True, PALETTE["text_muted"])
            surf.blit(pts, (cx + cw//2 - pts.get_width()//2, cy + 80))

            win_t = font_body.render("Пазл собран!", True, PALETTE["text"])
            surf.blit(win_t, (cx + cw//2 - win_t.get_width()//2, cy + 110))

            time_t = font_small.render(f"Время: {fmt_time(self.finish_time)}", True, PALETTE["text_muted"])
            surf.blit(time_t, (cx + cw//2 - time_t.get_width()//2, cy + 145))

            grid_t = font_small.render(f"Сложность: {self.grid}x{self.grid}  •  Деталей: {total}", True, PALETTE["text_muted"])
            surf.blit(grid_t, (cx + cw//2 - grid_t.get_width()//2, cy + 168))

            again_btn = pygame.Rect(cx + 40, cy + 210, cw - 80, 44)
            is_h = again_btn.collidepoint(mx, my)
            draw_rounded_rect(surf, PALETTE["accent2"] if is_h else PALETTE["accent"], again_btn, 10)
            ag_t = font_body.render("Играть снова", True, PALETTE["bg"])
            surf.blit(ag_t, (again_btn.centerx - ag_t.get_width()//2,
                             again_btn.centery - ag_t.get_height()//2))
            self._win_btn = again_btn
        else:
            self._win_btn = None

    def handle_win_click(self, pos):
        if self.finished and hasattr(self, '_win_btn') and self._win_btn:
            if self._win_btn.collidepoint(pos):
                self.game.go_setup()


# ── Главный класс игры ─────────────────────────────────────────────────────────

class Game:
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((WINDOW_W, WINDOW_H))
        pygame.display.set_caption("Jigsaw Puzzle")
        self.clock = pygame.time.Clock()

        # Шрифты — используем системные для стабильности
        self.fonts = {
            "title": pygame.font.SysFont("Arial", 28, bold=True),
            "body":  pygame.font.SysFont("Arial", 16),
            "small": pygame.font.SysFont("Arial", 13),
        }
        # Попробуем использовать более красивый шрифт если есть
        for fname in ["Helvetica Neue", "Segoe UI", "SF Pro Display", "Ubuntu"]:
            try:
                f = pygame.font.SysFont(fname, 28, bold=True)
                if f:
                    self.fonts["title"] = f
                    self.fonts["body"]  = pygame.font.SysFont(fname, 16)
                    self.fonts["small"] = pygame.font.SysFont(fname, 13)
                    break
            except:
                pass

        self.scene = SetupScreen(self)

    def start_game(self, image_path: str, grid: int):
        log.info("Запуск игры: путь=%r, сетка=%dx%d", image_path, grid, grid)
        try:
            self.scene = GameScene(self, image_path, grid)
            log.info("Игровая сцена создана успешно")
        except Exception as e:
            # Выводим тип ошибки + сообщение + полный трейсбек
            log.error(
                "Не удалось создать игровую сцену:\n"
                "  Тип   : %s\n"
                "  Текст : %s\n%s",
                type(e).__name__,
                e,
                traceback.format_exc(),
            )
            # Показываем ошибку пользователю на экране настроек
            if isinstance(self.scene, SetupScreen):
                self.scene.error_msg = (
                    f"{type(e).__name__}: {e}"[:90]  # обрезаем если очень длинное
                )
                self.scene.error_timer = 300

    def go_setup(self):
        self.scene = SetupScreen(self)

    def run(self):
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit()
                self.scene.handle_event(event)
                if isinstance(self.scene, GameScene) and event.type == pygame.MOUSEBUTTONDOWN:
                    self.scene.handle_win_click(event.pos)

            self.scene.draw(self.screen)
            pygame.display.flip()
            self.clock.tick(FPS)


if __name__ == "__main__":
    Game().run()

