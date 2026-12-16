import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

import main
from weather import (
    AccessDenied,
    CurrentReport,
    InvalidResponse,
    QuotaExceeded,
    UnknownCity,
    WeatherError,
    WeatherService,
)
from weather_text import current_text, forecast_text


def current(direction="N", code=1000):
    return {
        "location": {"name": "A & B"},
        "current": {
            "temp_c": -2,
            "humidity": 80,
            "wind_kph": 18,
            "wind_dir": direction,
            "is_day": 0,
            "condition": {"code": code, "text": "<Ясно>"},
        },
    }


def forecast(days):
    return {
        "location": {"name": "A & B"},
        "forecast": {
            "forecastday": [
                {
                    "date": f"2026-12-0{i + 1}",
                    "day": {
                        "avgtemp_c": -1,
                        "avghumidity": 77.0,
                        "maxwind_kph": 36,
                        "condition": {"text": "Снег", "code": 1225},
                    },
                }
                for i in range(days)
            ]
        },
    }


@pytest.mark.parametrize("days", [1, 2, 3])
def test_forecast(days):
    def respond(req):
        assert req.url.scheme == "https"
        assert req.url.host == "api.weatherapi.com"
        assert req.url.path == "/v1/forecast.json"
        assert dict(req.url.params) == {
            "q": "A & B",
            "lang": "ru",
            "key": "fake",
            "days": str(days),
        }
        return httpx.Response(200, json=forecast(days))

    async def run():
        svc = WeatherService("fake", transport=httpx.MockTransport(respond))
        try:
            report = await svc.forecast(" A & B ", days)
            text = forecast_text(report)
            assert "A &amp; B" in text
            assert text.count("🌨️") == days
            assert text.count("10 м/с") == days
            assert ("1 день" if days == 1 else f"{days} дня") in text
        finally:
            await svc.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    "status,data,error",
    [
        (400, {"error": {"code": 1006}}, UnknownCity),
        (401, {}, AccessDenied),
        (403, {"error": {"code": 2009}}, AccessDenied),
        (403, {"error": {"code": 2007}}, QuotaExceeded),
        (429, {}, QuotaExceeded),
        (503, {}, WeatherError),
        (302, {}, WeatherError),
        (200, None, InvalidResponse),
        (200, {"current": {}}, InvalidResponse),
        (200, [], InvalidResponse),
        (0, None, WeatherError),
    ],
)
def test_failures(status, data, error):
    def respond(req):
        if not status:
            raise httpx.ReadTimeout(str(req.url))
        if data is None:
            return httpx.Response(status, content=b"not-json")
        return httpx.Response(status, json=data)

    async def run():
        svc = WeatherService("hidden-key", transport=httpx.MockTransport(respond))
        try:
            with pytest.raises(error) as caught:
                await svc.current("City")
            assert type(caught.value) is error
            assert "hidden-key" not in str(caught.value)
            assert caught.value.__context__ is None
        finally:
            await svc.aclose()

    asyncio.run(run())


def test_forecast_length():
    async def run():
        svc = WeatherService(
            "fake",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=forecast(1))
            ),
        )
        try:
            with pytest.raises(InvalidResponse):
                await svc.forecast("City", 3)
            with pytest.raises(ValueError):
                await svc.forecast("City", 4)
        finally:
            await svc.aclose()

    asyncio.run(run())


def test_directions_and_conditions():
    directions = [
        "N",
        "NNE",
        "NE",
        "ENE",
        "E",
        "ESE",
        "SE",
        "SSE",
        "S",
        "SSW",
        "SW",
        "WSW",
        "W",
        "WNW",
        "NW",
        "NNW",
    ]
    labels = [
        "С",
        "ССВ",
        "СВ",
        "ВСВ",
        "В",
        "ВЮВ",
        "ЮВ",
        "ЮЮВ",
        "Ю",
        "ЮЮЗ",
        "ЮЗ",
        "ЗЮЗ",
        "З",
        "ЗСЗ",
        "СЗ",
        "ССЗ",
    ]
    for direction, label in zip(directions, labels, strict=True):
        text = current_text(CurrentReport.model_validate(current(direction)))
        assert text.endswith("ветра " + label)
        assert "🌙 &lt;Ясно&gt;" in text
        assert "5 м/с" in text
    unknown = current_text(CurrentReport.model_validate(current("?", 9999)))
    assert unknown.endswith("—") and "⛈" not in unknown


@pytest.fixture
def chat(monkeypatch):
    db = Mock()
    bot = AsyncMock()
    monkeypatch.setattr(main, "bot", bot, raising=False)
    monkeypatch.setattr(main, "coll", db, raising=False)
    monkeypatch.setattr(main, "scheduler", Mock(), raising=False)
    return db, bot


def message(uid):
    return SimpleNamespace(from_user=SimpleNamespace(id=uid), text="A & B")


def test_pending_weather_does_not_block_second_user(chat, monkeypatch):
    db, bot = chat
    db.find_one.side_effect = lambda query: {
        "ct": query["chat_id"] == 1,
        "city": "",
        "forecast": False,
    }

    async def run():
        started = asyncio.Event()
        release = asyncio.Event()

        async def respond(req):
            assert req.url.path == "/v1/current.json"
            started.set()
            await release.wait()
            return httpx.Response(200, json=current())

        service = WeatherService("fake", transport=httpx.MockTransport(respond))
        monkeypatch.setattr(main, "weather", service, raising=False)
        try:
            async with asyncio.timeout(3):
                first = asyncio.create_task(main.handle_text(message(1)))
                await started.wait()
                await main.handle_text(message(2))
                assert bot.send_message.call_args.args[0] == 2 and not first.done()
                release.set()
                await first
                assert bot.send_message.call_args.args[0] == 1
        finally:
            await service.aclose()

    asyncio.run(run())


def test_subscription_and_daily_delivery(chat, monkeypatch):
    db, bot = chat
    svc = AsyncMock()
    svc.current.return_value = CurrentReport.model_validate(current())
    monkeypatch.setattr(main, "weather", svc, raising=False)
    db.find_one.side_effect = [{"ct": False, "city": "process"}, None]
    asyncio.run(main.handle_text(message(5)))
    job = main.scheduler.add_job.call_args
    assert job.kwargs["args"] == (5, "A & B")
    asyncio.run(job.args[0](*job.kwargs["args"]))
    assert bot.send_message.call_args.args == (
        5,
        current_text(svc.current.return_value),
    )
    svc.current.side_effect = WeatherError
    asyncio.run(main.send_daily_weather(5, "A & B"))
    assert bot.send_message.await_count == 2


def test_unknown_city_keeps_subscription_pending(chat, monkeypatch):
    db, bot = chat
    svc = AsyncMock()
    svc.current.side_effect = UnknownCity
    monkeypatch.setattr(main, "weather", svc, raising=False)
    db.find_one.return_value = {"ct": False, "city": "process"}
    asyncio.run(main.handle_text(message(5)))
    db.update_one.assert_not_called()
    main.scheduler.add_job.assert_not_called()
    assert "Город не найден" in bot.send_message.call_args.args[1]


def test_scheduler_failure_restores_pending_state(chat, monkeypatch):
    db, bot = chat
    monkeypatch.setattr(main, "weather", AsyncMock(), raising=False)
    main.scheduler.add_job.side_effect = RuntimeError()
    db.find_one.side_effect = [{"ct": False, "city": "process"}, None]
    asyncio.run(main.handle_text(message(8)))
    assert db.update_one.call_args.args == (
        {"chat_id": 8, "schedule": "weather0", "city": "A & B"},
        {"$set": {"city": "process", "schedule": ""}},
    )
    assert "Не удалось" in bot.send_message.call_args.args[1]


def test_forecast_handler(chat, monkeypatch):
    db, bot = chat
    db.find_one.return_value = {"city": "", "ct": False, "forecast": True, "number": 3}
    service = WeatherService(
        "fake",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=forecast(3))
        ),
    )
    monkeypatch.setattr(main, "weather", service, raising=False)

    async def run():
        try:
            await main.handle_text(message(5))
        finally:
            await service.aclose()

    asyncio.run(run())
    assert bot.send_message.call_args.args[1].count("🌨️") == 3
    db.update_one.assert_called_once_with({"chat_id": 5}, {"$set": {"forecast": False}})
