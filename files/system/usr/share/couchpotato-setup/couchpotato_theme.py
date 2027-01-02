import math
import random

import pygame


def hex_color(value, fallback):
    try:
        text = value.lstrip("#")
        if len(text) == 6:
            return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
    except (AttributeError, ValueError):
        pass
    return fallback


def mix(first, second, amount):
    return tuple(int(first[index] + (second[index] - first[index]) * amount) for index in range(3))


class AuroraBackground:
    def __init__(self, theme):
        self.small_size = (480, 270)
        self.animations = theme.animations
        top = theme.colors["bg_top"]
        bottom = theme.colors["bg_bottom"]
        self.gradient = pygame.Surface(self.small_size)
        for y in range(self.small_size[1]):
            amount = y / (self.small_size[1] - 1)
            pygame.draw.line(self.gradient, mix(top, bottom, amount), (0, y), (self.small_size[0], y))
        accent = theme.accent
        specs = [
            (mix(accent, (40, 30, 80), 0.55), 420, (0.20, 0.25), (0.10, 0.08), 67.0, 0.0, 26),
            (mix(accent, (20, 70, 80), 0.70), 520, (0.75, 0.70), (0.12, 0.09), 83.0, 2.1, 20),
            (mix(accent, (70, 40, 90), 0.65), 360, (0.55, 0.15), (0.09, 0.07), 53.0, 4.2, 22),
        ]
        self.blobs = []
        for color, diameter, base, amplitude, period, phase, alpha in specs:
            self.blobs.append({
                "surface": self._make_blob(diameter, color, alpha),
                "base": base,
                "amplitude": amplitude,
                "period": period,
                "phase": phase,
            })
        rng = random.Random(7)
        self.dust = [
            {
                "x": rng.random(),
                "y": rng.random(),
                "speed": rng.uniform(0.002, 0.006),
                "phase": rng.uniform(0, math.tau),
                "size": 1,
            }
            for _ in range(24)
        ]

    def _make_blob(self, diameter, color, alpha):
        surface = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
        center = diameter // 2
        steps = 48
        for step in range(steps, 0, -1):
            radius = int(center * step / steps)
            strength = (1 - step / steps) ** 2
            value = int(alpha * strength)
            if value > 0:
                pygame.draw.circle(surface, color + (value,), (center, center), radius)
        return surface

    def render(self, target, moment):
        if not self.animations:
            moment = 0.0
        small = pygame.Surface(self.small_size)
        small.blit(self.gradient, (0, 0))
        width, height = self.small_size
        for blob in self.blobs:
            angle = moment * math.tau / blob["period"] + blob["phase"]
            x = (blob["base"][0] + blob["amplitude"][0] * math.sin(angle)) * width
            y = (blob["base"][1] + blob["amplitude"][1] * math.cos(angle)) * height
            rect = blob["surface"].get_rect(center=(int(x), int(y)))
            small.blit(blob["surface"], rect)
        for mote in self.dust:
            x = (mote["x"] + moment * mote["speed"]) % 1.0 * width
            y = (mote["y"] + 0.01 * math.sin(moment / 9 + mote["phase"])) * height
            alpha = max(6, 18 + int(12 * math.sin(moment / 3 + mote["phase"])))
            pygame.draw.circle(small, (200, 210, 230, alpha), (int(x), int(y)), mote["size"])
        target.blit(pygame.transform.smoothscale(small, target.get_size()), (0, 0))


class Theme:
    def __init__(self, config, width, height):
        self.width = width
        self.height = height
        self.scale = height / 1080.0
        self.animations = bool(config.get("animations", True))
        self.accent = hex_color(config.get("accent", "#7AA2F7"), (122, 162, 247))
        self.colors = {
            "bg_top": (11, 13, 20),
            "bg_bottom": (16, 24, 40),
            "text": (235, 239, 245),
            "muted": (175, 183, 196),
            "border": (100, 106, 120),
            "panel": (18, 24, 36, 232),
            "success": (158, 206, 106),
            "running": (224, 175, 104),
            "failure": (247, 118, 142),
        }
        self.background = AuroraBackground(self)
        self._fonts = {}
        self._panels = {}

    def size(self, value):
        return max(1, int(round(value * self.scale)))

    def font(self, size, mono=False, bold=False):
        key = (size, mono, bold)
        if key not in self._fonts:
            names = "dejavusansmono,liberationmono,monospace" if mono else "dejavusans,liberationsans,arial"
            path = pygame.font.match_font(names, bold=bold)
            self._fonts[key] = pygame.font.Font(path, self.size(size)) if path else pygame.font.Font(None, self.size(size))
        return self._fonts[key]

    def render_background(self, surface, moment):
        self.background.render(surface, moment)

    def panel(self, surface, rect, radius=18):
        rect = pygame.Rect(rect)
        key = (rect.size, radius)
        if key not in self._panels:
            panel = pygame.Surface(rect.size, pygame.SRCALPHA)
            radius_px = self.size(radius)
            pygame.draw.rect(panel, self.colors["panel"], (0, 0, rect.width, rect.height), border_radius=radius_px)
            border = mix(self.colors["border"], self.colors["bg_top"], 0.35)
            pygame.draw.rect(panel, border, (0, 0, rect.width, rect.height), width=max(1, self.size(1)), border_radius=radius_px)
            self._panels[key] = panel
        surface.blit(self._panels[key], rect.topleft)

    def focus_ring(self, surface, rect):
        rect = pygame.Rect(rect)
        outer = rect.inflate(self.size(8), self.size(8))
        pygame.draw.rect(surface, mix(self.accent, self.colors["bg_top"], 0.55), outer, width=max(1, self.size(2)), border_radius=self.size(14))
        pygame.draw.rect(surface, self.accent, rect, width=max(2, self.size(2)), border_radius=self.size(10))

    def key_cap(self, surface, x, y, label, primary=False):
        font = self.font(24, mono=True, bold=True)
        text = font.render(label, True, self.colors["text"])
        rect = pygame.Rect(x, y, text.get_width() + self.size(24), self.size(38))
        border = self.accent if primary else mix(self.colors["border"], self.colors["text"], 0.35)
        fill = mix(self.colors["bg_top"], self.colors["panel"][:3], 0.5)
        pygame.draw.rect(surface, fill, rect, border_radius=self.size(8))
        pygame.draw.rect(surface, border, rect, width=max(1, self.size(2)), border_radius=self.size(8))
        surface.blit(text, text.get_rect(center=rect.center))
        return rect.width

    def footer(self, surface, items):
        x = self.size(60)
        y = self.height - self.size(74)
        font = self.font(25)
        for key, label, primary in items:
            width = self.key_cap(surface, x, y, key, primary)
            x += width + self.size(10)
            text = font.render(label, True, self.colors["muted"])
            surface.blit(text, (x, y + self.size(4)))
            x += text.get_width() + self.size(34)

    def icon(self, surface, kind, x, y, size, moment):
        if kind == "countdown":
            color = self.accent
        else:
            color = self.colors.get(kind, self.colors["muted"])
        center = (int(x + size / 2), int(y + size / 2))
        radius = max(2, int(size * 0.38))
        if kind == "pending":
            pygame.draw.circle(surface, self.colors["border"], center, radius, width=max(1, self.size(2)))
        elif kind == "running":
            if self.animations:
                start = (moment * 240) % 360
                rect = pygame.Rect(center[0] - radius, center[1] - radius, radius * 2, radius * 2)
                pygame.draw.arc(surface, color, rect, math.radians(start), math.radians(start + 270), max(2, self.size(3)))
            else:
                pygame.draw.circle(surface, color, center, radius, width=max(2, self.size(2)))
        elif kind == "success":
            points = [
                (center[0] - radius, center[1]),
                (center[0] - radius // 4, center[1] + radius // 2),
                (center[0] + radius, center[1] - radius // 2),
            ]
            pygame.draw.lines(surface, color, False, points, max(2, self.size(3)))
        elif kind == "failure":
            offset = radius // 2
            pygame.draw.line(surface, color, (center[0] - offset, center[1] - offset), (center[0] + offset, center[1] + offset), max(2, self.size(3)))
            pygame.draw.line(surface, color, (center[0] + offset, center[1] - offset), (center[0] - offset, center[1] + offset), max(2, self.size(3)))
        elif kind == "countdown":
            pygame.draw.circle(surface, color, center, max(2, self.size(4)))
        else:
            pygame.draw.circle(surface, self.colors["border"], center, max(1, self.size(2)))

    def fit_text(self, font, text, color, max_width):
        if font.size(text)[0] <= max_width:
            return font.render(text, True, color)
        shortened = text
        while shortened and font.size(shortened + "...")[0] > max_width:
            shortened = shortened[:-1]
        return font.render(shortened.rstrip() + "...", True, color)

    def log_line(self, surface, x, y, line, moment, max_width=None):
        tone = line.get("tone", "normal")
        color = self.colors["text"]
        if tone == "muted":
            color = self.colors["muted"]
        elif tone == "failure":
            color = self.colors["failure"]
        elif tone == "accent":
            color = self.accent
        self.icon(surface, line.get("icon", "info"), x, y + self.size(4), self.size(26), moment)
        font = self.font(29, mono=True)
        if max_width is not None:
            text = self.fit_text(font, line["text"], color, max_width)
        else:
            text = font.render(line["text"], True, color)
        surface.blit(text, (x + self.size(44), y))

    def max_log_lines(self):
        return max(1, int((self.height - self.size(320)) // self.size(46)))

    def draw_log(self, screen, lines, footer_items, moment, scroll=0):
        self.render_background(screen, moment)
        margin = self.size(60)
        title = self.font(42, bold=True).render("couchpotato-setup", True, self.colors["text"])
        screen.blit(title, (margin, self.size(36)))
        pygame.draw.rect(screen, self.accent, (margin, self.size(92), self.size(72), self.size(4)), border_radius=self.size(2))
        panel_rect = pygame.Rect(margin, self.size(120), self.width - 2 * margin, self.height - self.size(120) - self.size(110) - margin)
        self.panel(screen, panel_rect)
        line_height = self.size(46)
        max_lines = max(1, (panel_rect.height - self.size(32)) // line_height)
        end = max(0, len(lines) - scroll)
        start = max(0, end - max_lines)
        x = panel_rect.x + self.size(28)
        y = panel_rect.y + self.size(20)
        max_text_width = panel_rect.width - self.size(28 + 44 + 20)
        for line in lines[start:end]:
            self.log_line(screen, x, y, line, moment, max_text_width)
            y += line_height
        self.footer(screen, footer_items)
        if start > 0 or end < len(lines):
            hint = self.font(22).render(f"{start + 1}-{end} of {len(lines)} lines", True, self.colors["muted"])
            screen.blit(hint, (self.width - margin - hint.get_width(), self.height - self.size(60)))

    def draw_availability(self, screen, message, selected, moment):
        self.render_background(screen, moment)
        margin = self.size(60)
        title = self.font(42, bold=True).render("Gamebox Library Unavailable", True, self.colors["failure"])
        screen.blit(title, (margin, self.size(36)))
        pygame.draw.rect(screen, self.colors["failure"], (margin, self.size(92), self.size(72), self.size(4)), border_radius=self.size(2))

        panel_rect = pygame.Rect(margin, self.size(140), self.width - 2 * margin, self.size(220))
        self.panel(screen, panel_rect)
        msg_font = self.font(28, mono=True)
        words = message.split()
        lines = []
        current_line = ""
        max_width = panel_rect.width - self.size(56)
        for word in words:
            trial = (current_line + " " + word).strip()
            if msg_font.size(trial)[0] <= max_width:
                current_line = trial
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        if current_line:
            lines.append(current_line)
        y = panel_rect.y + self.size(24)
        for line in lines[:4]:
            text = msg_font.render(line, True, self.colors["text"])
            screen.blit(text, (panel_rect.x + self.size(28), y))
            y += self.size(40)

        hint = self.font(24).render(
            "The configured library location has not been changed.",
            True, self.colors["muted"],
        )
        screen.blit(hint, (margin, panel_rect.bottom + self.size(20)))

        options = [
            ("Retry", "Re-check the library now"),
            ("Start Steam Anyway", "Skip library-dependent setup for this session"),
            ("Return to Desktop", "Exit without starting Steam"),
        ]
        option_y = panel_rect.bottom + self.size(70)
        row_height = self.size(56)
        for index, (label, description) in enumerate(options):
            rect = pygame.Rect(margin, option_y + index * row_height, self.width - 2 * margin, row_height - self.size(8))
            if index == selected:
                self.focus_ring(screen, rect)
            color = self.colors["text"] if index == selected else self.colors["muted"]
            label_text = self.font(30, bold=index == selected).render(label, True, color)
            screen.blit(label_text, (rect.x + self.size(24), rect.y + self.size(4)))
            desc_text = self.fit_text(self.font(22), description, self.colors["muted"], rect.width - self.size(48) - label_text.get_width())
            screen.blit(desc_text, (rect.x + self.size(36) + label_text.get_width(), rect.y + self.size(10)))

        self.footer(screen, [("A", "select", True), ("B", "desktop", False)])

    def draw_choice(self, screen, title, subtitle, options, selected, moment, warning=None,
                    footer=None, title_color=None):
        self.render_background(screen, moment)
        margin = self.size(60)
        color = title_color or self.colors["text"]
        title_text = self.font(42, bold=True).render(title, True, color)
        screen.blit(title_text, (margin, self.size(36)))
        pygame.draw.rect(screen, color, (margin, self.size(92), self.size(72), self.size(4)), border_radius=self.size(2))

        y = self.size(120)
        if subtitle:
            for line in self._wrap_text(subtitle, self.font(26), self.width - 2 * margin):
                text = self.font(26).render(line, True, self.colors["muted"])
                screen.blit(text, (margin, y))
                y += self.size(36)
            y += self.size(12)

        if warning:
            warn_lines = self._wrap_text(warning, self.font(25, bold=True), self.width - 2 * margin)
            for line in warn_lines:
                text = self.font(25, bold=True).render(line, True, self.colors["failure"])
                screen.blit(text, (margin, y))
                y += self.size(34)
            y += self.size(12)

        row_height = self.size(64)
        available = self.height - y - self.size(120) - margin
        visible = max(1, min(len(options), int(available // row_height)))
        panel_height = visible * row_height + self.size(24)
        panel_rect = pygame.Rect(margin, y, self.width - 2 * margin, panel_height)
        self.panel(screen, panel_rect)
        offset = max(0, min(selected - visible + 1, len(options) - visible))
        for row, option in enumerate(options[offset:offset + visible]):
            index = offset + row
            label = option["label"] if isinstance(option, dict) else str(option)
            detail = option.get("detail", "") if isinstance(option, dict) else ""
            disabled = option.get("disabled", False) if isinstance(option, dict) else False
            rect = pygame.Rect(panel_rect.x + self.size(16), panel_rect.y + self.size(12) + row * row_height,
                               panel_rect.width - self.size(32), row_height - self.size(8))
            if index == selected and not disabled:
                self.focus_ring(screen, rect)
            if disabled:
                color = self.colors["border"]
            elif index == selected:
                color = self.colors["text"]
            else:
                color = self.colors["muted"]
            label_text = self.fit_text(self.font(28, bold=index == selected), label, color, rect.width - self.size(36))
            screen.blit(label_text, (rect.x + self.size(18), rect.y + self.size(4)))
            if detail:
                detail_text = self.fit_text(self.font(20), detail, self.colors["muted"], rect.width - self.size(36))
                screen.blit(detail_text, (rect.x + self.size(18), rect.y + self.size(34)))
        if len(options) > visible:
            hint = self.font(20).render(f"{offset + 1}-{offset + visible} of {len(options)}", True, self.colors["muted"])
            screen.blit(hint, (self.width - margin - hint.get_width(), panel_rect.bottom + self.size(8)))
        self.footer(screen, footer or [("A", "select", True), ("B", "back", False)])

    def _wrap_text(self, text, font, max_width):
        lines = []
        current = ""
        for word in text.split():
            trial = (current + " " + word).strip()
            if font.size(trial)[0] <= max_width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def draw_picker(self, screen, current, entries, selected, mapping_lines, moment):
        self.render_background(screen, moment)
        margin = self.size(60)
        title = self.font(42, bold=True).render("Choose ROM folder", True, self.colors["text"])
        screen.blit(title, (margin, self.size(36)))
        path_text = self.fit_text(self.font(26, mono=True), str(current), self.colors["muted"], self.width - 2 * margin)
        screen.blit(path_text, (margin, self.size(96)))
        row_height = self.size(48)
        available = self.height - self.size(150) - self.size(250) - margin
        visible = max(1, min(len(entries), (available - self.size(24)) // row_height))
        panel_rect = pygame.Rect(margin, self.size(150), self.width - 2 * margin, visible * row_height + self.size(24))
        self.panel(screen, panel_rect)
        offset = max(0, min(selected - visible + 1, len(entries) - visible))
        for row, (_, label, _) in enumerate(entries[offset:offset + visible]):
            index = offset + row
            rect = pygame.Rect(panel_rect.x + self.size(16), panel_rect.y + self.size(12) + row * row_height, panel_rect.width - self.size(32), row_height - self.size(4))
            if index == selected:
                self.focus_ring(screen, rect)
            color = self.colors["text"] if index == selected else self.colors["muted"]
            text = self.fit_text(self.font(28, mono=True), label, color, rect.width - self.size(36))
            screen.blit(text, (rect.x + self.size(18), rect.y + (rect.height - text.get_height()) // 2))
        y = panel_rect.bottom + self.size(22)
        for line in mapping_lines:
            text = self.fit_text(self.font(24, mono=True), line, self.colors["muted"], self.width - 2 * margin)
            screen.blit(text, (margin, y))
            y += self.size(32)
        self.footer(screen, [("A", "open / use folder", True), ("B", "cancel", False)])
