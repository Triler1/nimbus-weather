import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

import main
from settings import Settings
from weather import CurrentReport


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
            assert main.weather._client.is_closed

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
    monkeypatch.setattr(main, "store", main.UserStore(db), raising=False)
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
            "is_day": 1,
            "condition": {"text": "Ясно", "code": 1000},
        },
    }
    service = AsyncMock()
    service.current.return_value = CurrentReport.model_validate(data)
    monkeypatch.setattr(main, "weather", service, raising=False)
    asyncio.run(main.handle_text(msg))
    service.current.assert_awaited_once_with("Москва")
    assert "12°C" in bot.send_message.call_args.args[1]


def test_invalid_token_closes_client():
    config = Settings("invalid", "dummy", "mongodb://localhost")
    with (
        patch.object(Settings, "load", return_value=config),
        patch.object(main.pymongo, "MongoClient") as mongo,
        pytest.raises(SystemExit, match="^Invalid TELEGRAM_BOT_TOKEN$"),
    ):
        main.main()
    mongo.return_value.close.assert_called_once()
