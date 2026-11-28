"""A buyer's report (1.6.2): newer "AQ." Gemini keys were refused, and there was no place for own instructions."""

import pytest

from clipstudio import boost
from clipstudio.boost import Booster, BoostError, build_prompt


@pytest.fixture
def vault(monkeypatch):
    kept = {}
    monkeypatch.setattr(boost.vault, "put", kept.__setitem__)
    monkeypatch.setattr(boost.vault, "get", kept.get)
    monkeypatch.setattr(boost.vault, "delete", lambda name: kept.pop(name, None))
    monkeypatch.setattr(boost, "ollama_models", lambda session=None: [])
    return kept


@pytest.mark.parametrize("key", ["AQ." + "Ab8_-x" * 8, "AIza" + "y" * 35])
def test_both_gemini_key_styles_are_accepted(tmp_path, vault, key):
    Booster(tmp_path).save("gemini_api", f"  {key}\n")
    assert vault["gemini_api_key"] == key


@pytest.mark.parametrize("key", ["sk-ant-" + "x" * 40, "AQ.short", "AQx" + "y" * 40, "AQ." + "a b" * 20])
def test_other_text_is_not_a_gemini_key(tmp_path, vault, key):
    with pytest.raises(BoostError, match="AQ"):
        Booster(tmp_path).save("gemini_api", key)


def test_instructions_survive_mode_changes_and_reach_gemini(tmp_path, vault, monkeypatch):
    booster = Booster(tmp_path)
    booster.save_instructions("  Prefer clutch plays.\r\nSkip quiet parts.  ")
    booster.save("gemini_api", "AQ." + "k" * 40)
    booster.forget_key()
    booster.save("gemini_api", "AQ." + "k" * 40)
    assert booster.status()["instructions"] == "Prefer clutch plays.\nSkip quiet parts."
    sent = {}
    monkeypatch.setattr(boost, "_ask_gemini_api", lambda prompt, key, system: sent.update(system=system) or "{}")
    booster.ask("moments")
    assert sent["system"].startswith(boost.SYSTEM) and "Prefer clutch plays." in sent["system"]
    booster.save_instructions("")
    booster.ask("moments")
    assert sent["system"] == boost.SYSTEM


def test_claude_app_gets_instructions_with_the_prompt(tmp_path, vault, monkeypatch):
    booster = Booster(tmp_path)
    booster.save("claude")
    booster.save_instructions("Prefer roasts.")
    sent = []
    monkeypatch.setattr(boost, "_ask_claude_cli", sent.append)
    booster.ask("Moments:")
    assert "Prefer roasts." in sent[0] and sent[0].endswith("Moments:")


def test_too_long_instructions_are_refused(tmp_path, vault):
    with pytest.raises(BoostError, match="4000"):
        Booster(tmp_path).save_instructions("a" * 4001)


def test_signals_are_shown_to_the_ai():
    text = build_prompt([{"id": "0", "start": 0, "end": 20, "score": 0.5, "text": "no way", "signals": ["chat went wild"]}])
    assert "signals: chat went wild" in text
