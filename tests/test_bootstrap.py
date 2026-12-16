import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
import requests

import main
from settings import Settings


def test_import_is_idle():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from unittest.mock import patch
with patch('pymongo.MongoClient') as mongo, patch('aiogram.Bot') as bot, patch('apscheduler.schedulers.asyncio.AsyncIOScheduler') as scheduler:
    import main
    for obj in (mongo, bot, scheduler):
        obj.assert_not_called()
""",
        ],
        check=True,
    )


def test_required_keys_and_precedence(tmp_path):
    path = tmp_path / ".env"
    path.write_text("WEATHER_API_KEY=file-key\nMONGODB_URI=mongodb://localhost\n")
    with patch.dict(os.environ, {"WEATHER_API_KEY": "override"}, clear=True):
        with pytest.raises(ValueError, match="^Missing settings: TELEGRAM_BOT_TOKEN$"):
            Settings.load(path)
        os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
        settings = Settings.load(path)
        assert settings.weather_api_key == "override"
        assert "override" not in repr(settings)
        os.environ["MONGODB_URI"] = "bad-uri"
        with pytest.raises(ValueError, match="^Invalid MONGODB_URI$"):
            Settings.load(path)


@pytest.fixture
def config(monkeypatch):
    settings = Settings("123456:" + "x" * 35, "dummy-key", "mongodb://localhost")
    monkeypatch.setattr(main, "settings", settings, raising=False)
    return settings


def test_polling_and_cleanup(config):
    def polling(dp, on_startup, on_shutdown):
        assert dp.bot is main.bot
        assert len(dp.message_handlers.handlers) == 7
        assert len(dp.callback_query_handlers.handlers) == 3

        async def lifecycle():
            assert not main.scheduler.running
            await on_startup(dp)
            assert main.scheduler.running
            await on_shutdown(dp)
            await asyncio.sleep(0)
            assert not main.scheduler.running

        asyncio.run(lifecycle())

    with (
        patch.object(Settings, "load", return_value=config),
        patch.object(main.pymongo, "MongoClient") as mongo,
        patch.object(main.executor, "start_polling", side_effect=polling) as poll,
    ):
        main.main()
        poll.assert_called_once()
        mongo.return_value.close.assert_called_once()


def test_start_and_current_weather(config, monkeypatch):
    db = Mock()
    db.find_one.return_value = {"city": "", "ct": False, "forecast": False}
    bot = AsyncMock()
    monkeypatch.setattr(main, "bot", bot, raising=False)
    monkeypatch.setattr(main, "coll", db, raising=False)
    monkeypatch.setattr(main, "morph", main.pymorphy3.MorphAnalyzer(), raising=False)
    msg = SimpleNamespace(
        from_user=SimpleNamespace(id=42, first_name="A&B"), text="Москва"
    )
    asyncio.run(main.start_command(msg))
    assert bot.send_message.call_args.kwargs["reply_markup"] is main.kb
    assert "A&amp;B" in bot.send_message.call_args.args[1]
    assert db.update_one.call_args.kwargs["upsert"]
    db.find_one.return_value["ct"] = True
    data = {
        "location": {"name": "Москва"},
        "current": {
            "temp_c": 12,
            "humidity": 60,
            "wind_kph": 5,
            "wind_dir": "SW",
            "condition": {"text": "Ясно"},
        },
    }
    with patch.object(
        main.requests, "get", return_value=Mock(status_code=200, json=lambda: data)
    ):
        asyncio.run(main.handle_text(msg))
    assert "12°C" in bot.send_message.call_args.kwargs["text"]


def test_forecast_params(config):
    data = {"location": {}, "forecast": {}}
    with patch.object(
        main.requests, "get", return_value=Mock(status_code=200, json=lambda: data)
    ) as get:
        assert main.fetch_weather("A & B", 3) == data
        get.assert_called_once_with(
            "https://api.weatherapi.com/v1/forecast.json",
            params={"key": "dummy-key", "q": "A & B", "days": 3, "lang": "ru"},
            timeout=(3, 8),
            allow_redirects=False,
        )


@pytest.mark.parametrize(
    "response,error",
    [
        (Mock(status_code=400, json=lambda: {"error": {"code": 1006}}), LookupError),
        (Mock(status_code=403, json=lambda: {"error": {"code": 2007}}), RuntimeError),
        (Mock(status_code=500, json=Mock(side_effect=ValueError())), RuntimeError),
        (requests.Timeout("dummy-key"), RuntimeError),
    ],
)
def test_error_does_not_expose_key(config, response, error):
    with (
        patch.object(main.requests, "get", side_effect=[response]),
        pytest.raises(error) as caught,
    ):
        main.fetch_weather("Москва")
    assert "dummy-key" not in str(caught.value)
    assert caught.value.__context__ is None


def test_invalid_token_closes_client():
    config = Settings("invalid", "dummy", "mongodb://localhost")
    with patch.object(Settings, "load", return_value=config), patch.object(
        main.pymongo, "MongoClient"
    ) as mongo, pytest.raises(SystemExit, match="^Invalid TELEGRAM_BOT_TOKEN$"):
        main.main()
    mongo.return_value.close.assert_called_once()
