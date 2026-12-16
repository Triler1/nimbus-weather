"""Daily delivery in Moscow time. MongoDB is the source of truth."""

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram.utils.exceptions import TelegramAPIError
from pymongo.errors import PyMongoError

from weather import WeatherError
from weather_text import current_text

MOSCOW = ZoneInfo("Europe/Moscow")
HOUR = 8
SEND_INTERVAL = 0.05
PENDING = "process"
logger = logging.getLogger(__name__)


def now():
    return datetime.now(MOSCOW)


class UserStore:
    """Keep synchronous PyMongo calls and cursor iteration off the event loop."""

    def __init__(self, collection):
        self.collection = collection

    async def prepare(self):
        await asyncio.to_thread(
            self.collection.create_index, "chat_id", unique=True, sparse=True
        )

    async def get(self, chat_id):
        return await asyncio.to_thread(self.collection.find_one, {"chat_id": chat_id})

    async def update(self, query, changes, **kwargs):
        return await asyncio.to_thread(
            self.collection.update_one, query, changes, **kwargs
        )

    async def begin(self, chat_id):
        result = await self.update(
            {"chat_id": chat_id, "city": {"$in": ["", PENDING]}},
            {
                "$set": {"city": PENDING, "ct": False, "forecast": False},
                "$inc": {"subscription_version": 1},
            },
        )
        return bool(result.matched_count)

    async def activate(self, user, city):
        instant = now()
        first_day = instant.date() + timedelta(days=int(instant.hour >= HOUR))
        result = await self.update(
            {
                "chat_id": user["chat_id"],
                "city": PENDING,
                "subscription_version": user.get("subscription_version"),
            },
            {
                "$set": {"city": city, "first_day": first_day.isoformat()},
                "$unset": {"schedule": ""},
                "$inc": {"subscription_version": 1},
            },
        )
        return bool(result.modified_count)

    async def disable(self, chat_id):
        await self.update(
            {"chat_id": chat_id, "city": {"$ne": ""}},
            {
                "$set": {"city": ""},
                "$unset": {"schedule": "", "first_day": ""},
                "$inc": {"subscription_version": 1},
            },
        )

    @staticmethod
    def eligible(day):
        return {
            "chat_id": {"$gt": 0},
            "city": {"$type": "string", "$nin": ["", PENDING]},
            "$and": [
                {
                    "$or": [
                        {"first_day": {"$exists": False}},
                        {"first_day": {"$lte": day}},
                    ]
                },
                {
                    "$or": [
                        {"last_attempt_day": {"$exists": False}},
                        {"last_attempt_day": {"$lt": day}},
                    ]
                },
            ],
        }

    async def due(self, day):
        def load():
            return list(
                self.collection.find(
                    self.eligible(day),
                    {"chat_id": 1, "city": 1, "subscription_version": 1},
                )
            )

        return await asyncio.to_thread(load)

    async def claim(self, row, day):
        # The same document holds both the subscription and the daily claim.
        # A cancellation or resubscription during the lookup invalidates this row.
        query = self.eligible(day)
        query.update(
            {
                "_id": row["_id"],
                "chat_id": row["chat_id"],
                "city": row["city"],
                "subscription_version": row.get("subscription_version"),
            }
        )
        result = await self.update(
            query, {"$set": {"last_attempt_day": day, "delivery_state": "attempting"}}
        )
        return bool(result.modified_count)

    async def finish(self, row, day, state):
        await self.update(
            {"_id": row["_id"], "last_attempt_day": day},
            {"$set": {"delivery_state": state}},
        )


class DailyDigest:
    def __init__(self, store, weather, bot):
        self.store = store
        self.weather = weather
        self.bot = bot

    def install(self, scheduler):
        # First tick at 08:00. Later ticks catch restarts and failed weather lookups.
        instant = now()
        options = {"next_run_time": instant} if instant.hour == HOUR else {}
        scheduler.add_job(
            self.run,
            "cron",
            timezone=MOSCOW,
            hour=HOUR,
            minute="*/5",
            id="daily-weather",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=300,
            **options,
        )

    async def run(self):
        instant = now()
        if instant.hour != HOUR:
            return
        day = instant.date().isoformat()
        rows = await self.store.due(day)
        for row in rows:
            if (
                not isinstance(row["city"], str)
                or not row["city"].strip()
                or not isinstance(row["chat_id"], int)
            ):
                continue
            try:
                text = current_text(await self.weather.current(row["city"]))
                check = now()
                if check.hour != HOUR or check.date() != instant.date():
                    break
                if not await self.store.claim(row, day):
                    continue
                await self._send(row, day, text)
            except (WeatherError, PyMongoError) as exc:
                logger.warning("Daily weather unavailable (%s)", type(exc).__name__)

    async def _send(self, row, day, text):
        # Never blindly retry an ambiguous Telegram delivery.
        try:
            await self.bot.send_message(row["chat_id"], text, parse_mode="HTML")
        except (TelegramAPIError, TimeoutError, OSError) as exc:
            logger.warning("Daily delivery unconfirmed (%s)", type(exc).__name__)
            state = "unconfirmed"
        else:
            state = "sent"
        await self.store.finish(row, day, state)
        await asyncio.sleep(SEND_INTERVAL)
