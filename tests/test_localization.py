import json
import string
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pygame

from ui import i18n
from ui.app import App
from ui.renderer import REASON_LABELS, Renderer, localize_event, localize_failure
from engine.tournament import Tournament
from tests.helpers import make_match, make_spec


class LocalizationTests(unittest.TestCase):
    def test_all_catalogs_have_the_same_keys_and_placeholders(self):
        formatter = string.Formatter()
        english = i18n.TRANSLATIONS["en"]
        for language, catalog in i18n.TRANSLATIONS.items():
            self.assertEqual(set(catalog), set(english), language)
            for key, text in catalog.items():
                with self.subTest(language=language, key=key):
                    expected = {name for _, name, _, _ in formatter.parse(english[key]) if name}
                    actual = {name for _, name, _, _ in formatter.parse(text) if name}
                    self.assertEqual(actual, expected)

    def test_language_preference_is_persisted_and_defaults_to_english(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config" / "settings.json"
            self.assertEqual(i18n.load_language(path), "en")
            for code in i18n.LANGUAGES:
                i18n.save_language(code, path)
                self.assertEqual(i18n.load_language(path), code)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"language": "es"})
            with self.assertRaises(ValueError):
                i18n.save_language("invalid", path)
            self.assertEqual(i18n.load_language(path), "es")
            for malformed in ('{', '{"language": []}', '{"language": "xx"}', '[]'):
                path.write_text(malformed, encoding="utf-8")
                with self.assertWarns(RuntimeWarning):
                    self.assertEqual(i18n.load_language(path), "en")

    def test_logging_preferences_preserve_the_language_setting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(i18n.load_logging_settings(path), ("off", True))
            i18n.save_language("ru", path)
            i18n.save_logging_settings("decisions", False, path)
            self.assertEqual(i18n.load_language(path), "ru")
            self.assertEqual(i18n.load_logging_settings(path), ("decisions", False))
            with self.assertRaises(ValueError):
                i18n.save_logging_settings("unknown", True, path)

    def test_events_are_localized_without_mutating_engine_data(self):
        events = [
            ({"type": "round", "text": "Раунд 2: закупка"}, "Round 2: buy phase"),
            ({"type": "planted", "text": "Бомба заложена на точке A (bot-1)"},
             "Bomb planted at A (bot-1)"),
            ({"type": "defused", "text": "Бомба разминирована (bot-2)"},
             "Bomb defused (bot-2)"),
            ({"type": "bomb_pickup", "text": "bot-1 подобрал бомбу"},
             "bot-1 picked up the bomb"),
            ({"type": "round_end", "text": "Раунд 2: team — бомба взорвана (бонус проигравшим $1400)"},
             "Round 2: team — bomb exploded (loss bonus $1400)"),
        ]
        for event, expected in events:
            original = event.copy()
            self.assertEqual(localize_event("en", event), expected)
            self.assertEqual(event, original)
            for code in i18n.LANGUAGES:
                self.assertTrue(localize_event(code, event))
        for reason in REASON_LABELS:
            for code in i18n.LANGUAGES:
                self.assertTrue(i18n.translate(code, f"reason_{reason}"))

    def test_failure_messages_translate_system_text_but_preserve_bot_errors(self):
        examples = {
            "bot-1: превышен лимит 50 мс в update()": "bot-1: 50 ms limit exceeded in update()",
            "bot-1: превышен лимит в setup()": "bot-1: time limit exceeded in setup()",
            "bot-1: таймаут": "bot-1: timeout",
            "игрок 1: конструктор не ответил за 1.0 с":
                "player 1: constructor did not respond within 1.0 s",
            "игрок 2: ValueError: ошибка бота": "player 2: ValueError: ошибка бота",
            "bot-1: ValueError: таймаут": "bot-1: ValueError: таймаут",
            "класс бота не найден": "bot class not found",
        }
        for reason, expected in examples.items():
            with self.subTest(reason=reason):
                self.assertEqual(localize_failure("en", reason), expected)
                for code in i18n.LANGUAGES:
                    self.assertTrue(localize_failure(code, reason))

    def test_flag_menu_changes_and_saves_language(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch("ui.i18n.settings_path", return_value=path):
                app = App()
                try:
                    app.screen_name = "menu"
                    app.draw()
                    pygame.event.post(pygame.event.Event(
                        pygame.MOUSEBUTTONDOWN, button=1, pos=(1530, 40)))
                    app.handle_events()
                    self.assertTrue(app._language_menu_open)
                    app.draw()
                    pygame.event.post(pygame.event.Event(
                        pygame.MOUSEBUTTONDOWN, button=1, pos=(1450, 120)))
                    app.handle_events()
                    self.assertEqual(app.language, "ru")
                    self.assertEqual(app.renderer.language, "ru")
                    self.assertEqual(i18n.load_language(path), "ru")
                    self.assertFalse(app._language_menu_open)
                finally:
                    app._close_run()
                    pygame.quit()

    def test_save_failure_keeps_previous_language_and_notifies(self):
        app = App.__new__(App)
        app.language = "en"
        app._language_menu_open = True
        app._toast = lambda message: setattr(app, "notice", message)
        with patch("ui.i18n.save_language", side_effect=OSError("read-only")):
            app._select_language("de")
        self.assertEqual(app.language, "en")
        self.assertIn("read-only", app.notice)
        self.assertFalse(app._language_menu_open)

    def test_settings_screen_persists_logging_choices(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch("ui.i18n.settings_path", return_value=path):
                app = App()
                try:
                    self.assertEqual((app.match_logging, app.log_tournaments),
                                     ("off", True))
                    app._cycle_match_logging()
                    app._toggle_tournament_logging()
                    self.assertEqual(i18n.load_logging_settings(path),
                                     ("decisions", False))
                    app.screen_name = "settings"
                    app.draw()
                finally:
                    app._close_run()
                    pygame.quit()

    def test_finished_match_finalizes_its_log(self):
        app = App.__new__(App)
        app.match = type("FinishedMatch", (), {"finished": True})()
        app.paused = False
        with patch.object(app, "_finalize_match_log") as finalize:
            app._advance_match(0.0)
        finalize.assert_called_once_with(app.match)

    def test_screens_render_in_every_language(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("ui.i18n.settings_path", return_value=Path(directory) / "settings.json"):
                app = App()
            app.match = make_match()
            tournament = Tournament([make_spec("alpha"), make_spec("beta")], team_size=1)
            try:
                for code in i18n.LANGUAGES:
                    with self.subTest(language=code):
                        app.language = code
                        app.renderer.set_language(code)
                        for screen in ("menu", "settings", "match_setup",
                                       "tournament_setup", "match"):
                            app.screen_name = screen
                            app.draw()
                        app.renderer.draw_tournament_final(app.screen, tournament)
                        with patch("ui.renderer.draw_text") as draw:
                            app.renderer._banner(app.screen, app.tr("double_forfeit"), "", (255, 0, 0))
                        title_font, title = draw.call_args_list[0].args[1:3]
                        self.assertLessEqual(title_font.size(title)[0], 608)
            finally:
                app._close_run()
                tournament.close()
                pygame.quit()


if __name__ == "__main__":
    unittest.main()
