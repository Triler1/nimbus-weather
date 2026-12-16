import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import mongomock
import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from pymongo.errors import DuplicateKeyError, PyMongoError

import main
import subscriptions as sub

START = datetime(2026, 12, 16, 8, tzinfo=sub.MOSCOW)


@pytest.fixture
def digest(monkeypatch):
    monkeypatch.setattr(sub, "now", lambda: START)
    monkeypatch.setattr(sub, "SEND_INTERVAL", 0)
    monkeypatch.setattr(sub, "current_text", lambda report: report)
    return sub.DailyDigest(
        sub.UserStore(mongomock.MongoClient().test.users), AsyncMock(), AsyncMock()
    )


def test_restart_and_legacy_subscriptions(digest, monkeypatch):
    db = digest.store.collection
    db.insert_many(
        [{"chat_id": i, "city": "Rome", "schedule": "weather0"} for i in range(1, 102)]
    )
    db.insert_many([{"chat_id": 102, "city": ""}, {"chat_id": 103, "city": "process"}])

    async def run():
        await digest.store.prepare()
        await digest.run()
        restarted = sub.DailyDigest(sub.UserStore(db), digest.weather, digest.bot)
        await restarted.run()
        assert digest.bot.send_message.await_count == 101
        monkeypatch.setattr(sub, "now", lambda: START + timedelta(days=1))
        await restarted.run()
        assert digest.bot.send_message.await_count == 202

    asyncio.run(run())


def test_schedule_and_late_restart(digest, monkeypatch):
    scheduler = AsyncIOScheduler(timezone="UTC")
    monkeypatch.setattr(sub, "now", lambda: START + timedelta(minutes=58))
    digest.install(scheduler)
    job = scheduler.get_job("daily-weather")
    assert job.next_run_time.minute == 58
    assert job.trigger.get_next_fire_time(None, START - timedelta(hours=1)) == START
    assert job.trigger.get_next_fire_time(
        None, START + timedelta(minutes=56)
    ) == START + timedelta(days=1)


def test_concurrent_claim(digest):
    digest.store.collection.insert_one({"chat_id": 1, "city": "Rome"})

    async def run():
        await asyncio.gather(digest.run(), digest.run())

    asyncio.run(run())
    digest.bot.send_message.assert_awaited_once()


def test_cancel_and_restart_signup(digest):
    store = digest.store
    store.collection.insert_one({"chat_id": 1, "city": "Rome"})

    async def lookup(city):
        await store.disable(1)
        await store.disable(1)
        assert await store.begin(1)
        stale = await store.get(1)
        await store.disable(1)
        assert await store.begin(1)
        assert not await store.activate(stale, city)
        assert await store.activate(await store.get(1), city)
        assert (await store.get(1))["first_day"] == "2026-12-17"
        return "report"

    digest.weather.current.side_effect = lookup
    asyncio.run(digest.run())
    digest.bot.send_message.assert_not_called()


def test_cancel_during_lookup(digest):
    digest.store.collection.insert_one({"chat_id": 1, "city": "Rome"})

    async def lookup(city):
        await digest.store.disable(1)
        return "report"

    digest.weather.current.side_effect = lookup
    asyncio.run(digest.run())
    digest.bot.send_message.assert_not_called()


def test_retry_only_before_telegram_attempt(digest):
    db = digest.store.collection
    db.insert_many([{"chat_id": i, "city": "Rome"} for i in range(1, 4)])
    digest.weather.current.side_effect = [sub.WeatherError(), "two", "three", "one"]
    digest.bot.send_message.side_effect = [TimeoutError(), None, None]
    asyncio.run(digest.run())
    asyncio.run(digest.run())
    assert [call.args for call in digest.bot.send_message.await_args_list] == [
        (2, "two"),
        (3, "three"),
        (1, "one"),
    ]
    assert db.find_one({"chat_id": 2})["delivery_state"] == "unconfirmed"


def test_window(digest, monkeypatch):
    db = digest.store.collection
    db.insert_one({"chat_id": 1, "city": ""})

    async def run():
        monkeypatch.setattr(sub, "now", lambda: START - timedelta(minutes=1))
        await digest.store.begin(1)
        assert await digest.store.activate(await digest.store.get(1), "Rome")
        assert (await digest.store.get(1))["first_day"] == "2026-12-16"
        await digest.run()
        digest.weather.current.assert_not_called()
        times = iter([START, START + timedelta(hours=1)])
        monkeypatch.setattr(sub, "now", lambda: next(times))
        await digest.run()
        digest.bot.send_message.assert_not_called()

    asyncio.run(run())


def test_duplicate_users_fail_startup(digest):
    db = digest.store.collection
    db.insert_many([{"chat_id": 1}, {"chat_id": 1}])
    with pytest.raises(DuplicateKeyError):
        asyncio.run(digest.store.prepare())
    assert db.count_documents({}) == 2


def test_failed_write_never_confirms(digest, monkeypatch):
    digest.store.collection.insert_one({"chat_id": 1, "ct": False, "city": "process"})
    monkeypatch.setattr(main, "store", digest.store, raising=False)
    monkeypatch.setattr(main, "bot", digest.bot, raising=False)
    monkeypatch.setattr(main, "weather", digest.weather, raising=False)
    monkeypatch.setattr(digest.store, "update", AsyncMock(side_effect=PyMongoError()))
    with pytest.raises(PyMongoError):
        asyncio.run(
            main.handle_text(
                SimpleNamespace(from_user=SimpleNamespace(id=1), text="Rome")
            )
        )
    digest.bot.send_message.assert_not_called()
