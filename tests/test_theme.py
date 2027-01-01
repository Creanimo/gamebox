import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import helpers

try:
    theme_module = helpers.load_theme()
    import pygame
except ImportError:
    theme_module = None
    pygame = None


@unittest.skipIf(theme_module is None, "pygame is not installed")
class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        pygame.font.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def test_hex_color_and_mix(self):
        self.assertEqual(theme_module.hex_color("#7AA2F7", (0, 0, 0)), (122, 162, 247))
        self.assertEqual(theme_module.hex_color("invalid", (1, 2, 3)), (1, 2, 3))
        self.assertEqual(theme_module.mix((0, 0, 0), (100, 150, 200), 0.5), (50, 75, 100))

    def test_accent_and_reduce_motion_config(self):
        theme = theme_module.Theme({"accent": "#9ECE6A", "animations": False}, 640, 360)
        self.assertEqual(theme.accent, (158, 206, 106))
        self.assertFalse(theme.animations)

    def test_fit_text_truncates(self):
        font = pygame.font.Font(None, 24)
        theme = theme_module.Theme({}, 640, 360)
        rendered = theme.fit_text(font, "x" * 500, (255, 255, 255), 120)
        self.assertLessEqual(rendered.get_width(), 120)
        short = theme.fit_text(font, "ok", (255, 255, 255), 120)
        self.assertEqual(short.get_width(), font.size("ok")[0])

    def test_background_reuses_surfaces_and_renders(self):
        theme = theme_module.Theme({}, 320, 180)
        target = pygame.Surface((320, 180))
        small = theme.background.small
        scaled = theme.background.scaled
        theme.render_background(target, 1.0)
        theme.render_background(target, 2.0)
        self.assertIs(theme.background.small, small)
        self.assertIs(theme.background.scaled, scaled)

    def test_log_and_picker_draw_smoke(self):
        theme = theme_module.Theme({"accent": "#9ECE6A", "animations": False}, 640, 360)
        screen = pygame.Surface((640, 360))
        lines = [
            {"icon": "info", "text": "ROM folder: /tmp/roms", "tone": "muted"},
            {"icon": "running", "text": "Scanning ROMs", "tone": "normal"},
            {"icon": "success", "text": "Emulation ready", "tone": "normal"},
            {"icon": "countdown", "text": "Starting Steam in 3", "tone": "accent"},
            {"icon": "failure", "text": "A very long failure message " * 20, "tone": "failure"},
        ]
        theme.draw_log(screen, lines, [("A", "retry", True), ("B", "desktop", False)], 1.0)
        current = helpers.ROOT
        entries = [
            ("select", "[Use this folder]", current),
            ("parent", "..", current.parent),
            ("enter", "files/", current / "files"),
        ]
        theme.draw_picker(screen, current, entries, 2, ["GBA -> RetroArch (mGBA)"], 1.0)

    def test_scale_for_4k(self):
        theme = theme_module.Theme({}, 3840, 2160)
        self.assertEqual(theme.size(100), 200)
        self.assertGreater(theme.max_log_lines(), 10)


if __name__ == "__main__":
    unittest.main()
