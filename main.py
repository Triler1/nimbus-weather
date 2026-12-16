import logging
from html import escape

import pymongo
from aiogram import Bot, Dispatcher, executor, types
from aiogram.dispatcher.filters import Text
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.exceptions import ValidationError
from apscheduler.jobstores.base import ConflictingIdError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from settings import Settings
from weather import QuotaExceeded, UnknownCity, WeatherError, WeatherService
from weather_text import current_text, forecast_text

bot: Bot
coll: pymongo.collection.Collection
scheduler: AsyncIOScheduler
settings: Settings
weather: WeatherService

kb = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
kb.add(KeyboardButton("Текущая погода"))
kb.add(KeyboardButton("Прогноз погоды"))
kb.add(KeyboardButton("🔔 Включить уведомление"))
kb.add(KeyboardButton("💵 Поддержать автора"))

kb1 = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
kb1.add(KeyboardButton("Текущая погода"))
kb1.add(KeyboardButton("Прогноз погоды"))
kb1.add(KeyboardButton("🔕 Выключить уведомление"))
kb1.add(KeyboardButton("💵 Поддержать автора"))

ikb = InlineKeyboardMarkup(row_width=3)

ikb.add(InlineKeyboardButton(text="1", callback_data="1"))
ikb.insert(InlineKeyboardButton(text="2", callback_data="2"))
ikb.insert(InlineKeyboardButton(text="3", callback_data="3"))

ikb1 = InlineKeyboardMarkup(row_width=1)

ikb1.add(
    InlineKeyboardButton(
        text="DonationAlerts", url="https://www.donationalerts.com/r/triler2"
    )
)


async def on_startup(dispatcher):
    global weather
    # HTTPX logs complete URLs, including the WeatherAPI key, at INFO.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    weather = WeatherService(settings.weather_api_key)
    scheduler.start()


async def on_shutdown(dispatcher):
    try:
        if scheduler.running:
            scheduler.shutdown(wait=False)
    finally:
        if "weather" in globals():
            await weather.aclose()


async def start_command(msg: types.Message):
    user_id = msg.from_user.id
    coll.update_one(
        {"chat_id": user_id},
        {
            "$setOnInsert": {
                "city": "",
                "ct": False,
                "schedule": "",
                "number": 0,
                "forecast": False,
            }
        },
        upsert=True,
    )
    user = coll.find_one({"chat_id": user_id})
    subscribed = user["city"] not in ("", "process")
    await bot.send_message(
        user_id,
        f"✌️ Привет <b>{escape(msg.from_user.first_name)}</b>, я 🤖 <b>Погодный Бот</b>! "
        "Я могу узнать погоду в любом городе. Просто выберите нужную опцию.",
        reply_markup=kb1 if subscribed else kb,
        parse_mode="HTML",
    )
    await bot.send_sticker(
        msg.from_user.id,
        "CAACAgIAAxkBAAM9YXfH5sCS-41cwfqE5wF6I25R3U4AAqkRAALI5XFJY-8zAfzb5vghBA",
    )


async def current_weather(message: types.Message):
    await bot.send_message(
        chat_id=message.from_user.id,
        text="<i>Введите название города, в котором хотите узнать погоду:</i>",
        parse_mode="html",
    )
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"ct": True}})


async def choose_days(message: types.Message):
    await bot.send_message(
        chat_id=message.from_user.id,
        text="<i>Выберите количество дней прогноза:</i>",
        reply_markup=ikb,
        parse_mode="html",
    )


async def subscribe(message: types.Message):
    for ct in coll.find({"chat_id": message.from_user.id}):
        if ct["city"] == "":
            await bot.send_message(
                chat_id=message.from_user.id,
                text="<i>Введите название города, уведомления о котором хотите получать:</i>",
                parse_mode="html",
            )
            coll.update_one(
                {"chat_id": message.from_user.id}, {"$set": {"city": "process"}}
            )
        elif ct["city"] == "process":
            await bot.send_message(
                chat_id=message.from_user.id,
                text="<i>Введите название города, уведомления о котором хотите получать:</i>",
                parse_mode="html",
            )
        else:
            await bot.send_message(
                chat_id=message.from_user.id,
                text="<i>Уведомление уже включено.</i>",
                reply_markup=kb1,
            )


async def unsubscribe(message: types.Message):
    ct = coll.find_one({"chat_id": message.from_user.id}) or {}
    notifications = ct.get("city", "")
    if notifications != "" and notifications != "process":
        scheduler.remove_job(f"{ct['schedule']}")
        coll.update_one({"chat_id": message.from_user.id}, {"$set": {"city": ""}})
        coll.update_one({"chat_id": message.from_user.id}, {"$set": {"schedule": ""}})
        await bot.send_message(
            chat_id=message.from_user.id,
            text="<i>Уведомление о погоде отключено.</i>",
            reply_markup=kb,
            parse_mode="html",
        )
    else:
        await bot.send_message(
            chat_id=message.from_user.id,
            text="<i>Включите уведомление.</i>",
            reply_markup=kb,
            parse_mode="html",
        )


async def buy(message: types.Message):
    await bot.send_message(
        message.chat.id,
        "<i>📈 Каждый донат мотивирует развивать проект</i>",
        reply_markup=ikb1,
        parse_mode="html",
    )


async def one_day(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 1}})
    await bot.send_message(
        chat_id=message.from_user.id,
        text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>",
        parse_mode="html",
    )
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})


async def two_days(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 2}})
    await bot.send_message(
        chat_id=message.from_user.id,
        text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>",
        parse_mode="html",
    )
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})


async def three_days(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 3}})
    await bot.send_message(
        chat_id=message.from_user.id,
        text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>",
        parse_mode="html",
    )
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})


async def send_daily_weather(user_id: int, city: str):
    try:
        report = await weather.current(city)
    except WeatherError as exc:
        logging.getLogger(__name__).warning(
            "Daily weather unavailable (%s)", type(exc).__name__
        )
        return
    await bot.send_message(user_id, current_text(report), parse_mode="HTML")


async def handle_text(message: types.Message):
    user_id = message.from_user.id
    query = {"chat_id": user_id}
    user = coll.find_one(query)
    if not user:
        return await start_command(message)
    city = message.text.strip()
    menu = kb if user["city"] in ("", "process") else kb1
    try:
        if user["ct"]:
            report = await weather.current(city)
            await bot.send_message(
                user_id, current_text(report), reply_markup=menu, parse_mode="HTML"
            )
            coll.update_one(query, {"$set": {"ct": False}})
        elif user["city"] == "process":
            await weather.current(city)
            # Another message may have completed the subscription during the request.
            for i in range(100):
                schedule = f"weather{i}"
                if not coll.find_one({"schedule": schedule}):
                    break
            else:
                await bot.send_message(
                    user_id, "Сейчас нет свободных мест для уведомлений."
                )
                return
            saved = coll.update_one(
                {**query, "city": "process"},
                {"$set": {"city": city, "schedule": schedule}},
            )
            if not saved.modified_count:
                return
            try:
                scheduler.add_job(
                    send_daily_weather,
                    "cron",
                    hour=5,
                    id=schedule,
                    args=(user_id, city),
                )
            except (ConflictingIdError, RuntimeError, ValueError):
                # Do not advertise an active subscription if registration failed.
                coll.update_one(
                    {**query, "schedule": schedule, "city": city},
                    {"$set": {"city": "process", "schedule": ""}},
                )
                logging.getLogger(__name__).error(
                    "Failed to register daily weather job"
                )
                await bot.send_message(
                    user_id, "Не удалось включить уведомления. Введите город ещё раз."
                )
                return
            await bot.send_message(
                user_id,
                "✅ Уведомление о погоде включено.\n🕗 Время уведомления 8:00 по МСК.",
                reply_markup=kb1,
            )
        elif user["forecast"]:
            report = await weather.forecast(city, user["number"])
            await bot.send_message(user_id, forecast_text(report), parse_mode="HTML")
            coll.update_one(query, {"$set": {"forecast": False}})
        else:
            await bot.send_message(
                user_id, "Выберите нужную функцию.", reply_markup=menu
            )
    except UnknownCity:
        await bot.send_message(user_id, "✖️ Город не найден. Повторите попытку.")
    except QuotaExceeded:
        await bot.send_message(
            user_id, "Лимит запросов к сервису погоды исчерпан. Попробуйте позже."
        )
    except WeatherError as exc:
        logging.getLogger(__name__).warning(
            "Weather unavailable (%s)", type(exc).__name__
        )
        await bot.send_message(
            user_id, "Сервис погоды временно недоступен. Попробуйте позже."
        )


def build_dispatcher(config, client):
    global settings, bot, coll, scheduler
    settings = config
    try:
        bot = Bot(token=config.telegram_bot_token)
    except ValidationError:
        raise SystemExit("Invalid TELEGRAM_BOT_TOKEN") from None
    dp = Dispatcher(bot)
    coll = client.test.users
    scheduler = AsyncIOScheduler(timezone="UTC")
    dp.register_message_handler(start_command, commands=["start"])
    dp.register_message_handler(current_weather, Text(equals="Текущая погода"))
    dp.register_message_handler(choose_days, Text(equals="Прогноз погоды"))
    dp.register_message_handler(subscribe, Text(equals="🔔 Включить уведомление"))
    dp.register_message_handler(unsubscribe, Text(equals="🔕 Выключить уведомление"))
    dp.register_message_handler(buy, Text(equals="💵 Поддержать автора"))
    dp.register_callback_query_handler(one_day, text="1")
    dp.register_callback_query_handler(two_days, text="2")
    dp.register_callback_query_handler(three_days, text="3")
    dp.register_message_handler(handle_text)
    return dp


def main():
    try:
        config = Settings.load()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    try:
        client = pymongo.MongoClient(config.mongodb_uri, serverSelectionTimeoutMS=5000)
    except (ValueError, pymongo.errors.PyMongoError):
        raise SystemExit("Invalid MONGODB_URI") from None
    try:
        dp = build_dispatcher(config, client)
        executor.start_polling(dp, on_startup=on_startup, on_shutdown=on_shutdown)
    finally:
        client.close()


if __name__ == "__main__":
    main()
