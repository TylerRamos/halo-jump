import os

import pytest

from halojump import catalog, settings
from halojump.cli import Setup


def test_catalog_keeps_text_models_and_prices():
    ms = catalog.parse(
        [
            {
                "id": "openai/gpt-oss-20b",
                "name": "gpt-oss-20b",
                "pricing": {"prompt": "0.00000005", "completion": "0.0000002"},
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "context_length": 131072,
            },
            {"id": "openai/gpt-oss-safeguard-20b", "architecture": {"output_modalities": ["text"]}},
            {"id": "x/draw", "architecture": {"output_modalities": ["image"]}},
            {
                "id": "openrouter/auto",
                "pricing": {"prompt": "-1", "completion": "-1"},
                "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            },
        ]
    )
    assert [m["id"] for m in ms] == ["openai/gpt-oss-20b", "openrouter/auto"]
    assert ms[0]["input"] == 0.05 and ms[0]["good"] and not ms[0]["vision"]
    assert ms[1]["input"] is None and ms[1]["vision"]
    assert catalog.base_id("a/b:nitro") == "a/b" and catalog.base_id("a/b:free") == "a/b:free"


def test_picking_a_model_and_key(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    save, apply = settings.save, settings.apply
    monkeypatch.setattr(settings, "save", lambda c: save(c, path))
    load = settings.load
    monkeypatch.setattr(settings, "load", lambda p=path: load(p))
    monkeypatch.setattr(settings, "apply", lambda: apply(path))
    for k in ("HALO_MODEL", "HALO_API_KEY", "HALO_API_BASE", "HALO_VISION_MODEL"):
        monkeypatch.setenv(k, "x")
        monkeypatch.delenv(k)
    monkeypatch.setenv("HALO_REASONING", "low")

    class A:
        planner = None
        mode = "ask"
        next_setup = None

    a = A()
    s = Setup(a)
    assert not s.info()["has_key"]
    s.set_key("sk-or-v1-0123456789abcdefWXYZ")
    shown = s.info()["key"]
    assert shown.startswith("sk-or-•") and shown.endswith("•WXYZ") and "0123" not in shown and "cdef" not in shown
    assert "short" not in settings.masked("short") and settings.masked("") == ""
    assert settings.api_base() == settings.OPENROUTER and s.info()["has_key"]
    assert path.stat().st_mode & 0o077 == 0
    s._models = [{"id": "m/sees", "vision": True, "supports": ["temperature"]}]
    s.set_model("m/sees")
    planner, vision = a.next_setup
    assert planner.model == "m/sees" and planner.reasoning == "" and planner.json_mode is False and vision == ""
    assert s.info()["model"] == "m/sees"  # shown as picked right away, not after the next request
    from halojump.cli import fit, make_planner, vision_model  # and after a restart, with no model list loaded

    again = fit(make_planner())
    assert again.model == "m/sees" and again.reasoning == "" and vision_model() == ""
    assert "secret" not in str(s.info())


def test_a_saved_model_that_cannot_plan_is_skipped(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    monkeypatch.setenv("HALO_MODEL", "openai/gpt-oss-120b:nitro")
    settings.save({"model": "openai/gpt-oss-safeguard-20b"}, path)
    settings.apply(path)
    assert os.environ["HALO_MODEL"] == "openai/gpt-oss-120b:nitro"


@pytest.mark.parametrize(
    "base, want", [(None, "openrouter.ai"), ("", "openrouter.ai"), ("http://127.0.0.1:11434/v1", "127.0.0.1:11434")]
)
def test_an_empty_env_file_still_uses_the_key_saved_in_the_app(monkeypatch, base, want):
    """.env was emptied. The key and model were still in the app's settings, and it went looking for Ollama."""
    from halojump.cli import make_planner

    monkeypatch.setenv("HALO_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setenv("HALO_API_KEY", "k")
    monkeypatch.setenv("HALO_API_BASE", base or "")
    if base is None:
        monkeypatch.delenv("HALO_API_BASE")
    assert want in make_planner().url
