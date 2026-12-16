import logging
from html import escape

import pymongo
import pymorphy3
import requests
from aiogram import Bot, Dispatcher, executor, types
from aiogram.dispatcher.filters import Text
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.exceptions import ValidationError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from settings import Settings

bot: Bot
coll: pymongo.collection.Collection
scheduler: AsyncIOScheduler
morph: pymorphy3.MorphAnalyzer
settings: Settings


def fetch_weather(city: str, days: int | None = None) -> dict:
    endpoint = "forecast" if days is not None else "current"
    params = {"key": settings.weather_api_key, "q": city, "lang": "ru"}
    if days is not None:
        params["days"] = days
    try:
        response = requests.get(
            f"https://api.weatherapi.com/v1/{endpoint}.json",
            params=params, timeout=(3, 8), allow_redirects=False,
        )
        data = response.json()
        if isinstance(data, dict):
            if data.get("error", {}).get("code") == 1006:
                raise LookupError("City not found")
            expected = "forecast" if days is not None else "current"
            if response.status_code == 200 and expected in data and "location" in data:
                return data
    except (requests.RequestException, ValueError, AttributeError):
        pass
    # Never propagate a request exception containing the URL and API key.
    raise RuntimeError("Weather service unavailable")


async def weather_for(user_id, city, days=None):
    try:
        return fetch_weather(city, days)
    except LookupError:
        text = "✖️ Город не найден. Повторите попытку."
    except RuntimeError:
        text = "Сервис погоды временно недоступен. Попробуйте позже."
    await bot.send_message(user_id, text)
    return None


kb = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
kb.add(KeyboardButton('Текущая погода'))
kb.add(KeyboardButton("Прогноз погоды"))
kb.add(KeyboardButton("🔔 Включить уведомление"))
kb.add(KeyboardButton('💵 Поддержать автора'))

kb1 = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
kb1.add(KeyboardButton('Текущая погода'))
kb1.add(KeyboardButton("Прогноз погоды"))
kb1.add(KeyboardButton('🔕 Выключить уведомление'))
kb1.add(KeyboardButton('💵 Поддержать автора'))

ikb = InlineKeyboardMarkup(row_width=3)

ikb.add(InlineKeyboardButton(text='1', callback_data='1'))
ikb.insert(InlineKeyboardButton(text='2', callback_data='2'))
ikb.insert(InlineKeyboardButton(text='3', callback_data='3'))

ikb1 = InlineKeyboardMarkup(row_width=1)

ikb1.add(InlineKeyboardButton(text='DonationAlerts', url="https://www.donationalerts.com/r/triler2"))


async def on_startup(dispatcher):
    scheduler.start()


async def on_shutdown(dispatcher):
    if scheduler.running:
        scheduler.shutdown(wait=False)


async def start_command(msg: types.Message):
    user_id = msg.from_user.id
    coll.update_one(
        {"chat_id": user_id},
        {"$setOnInsert": {"city": "", "ct": False, "schedule": "", "number": 0, "forecast": False}},
        upsert=True,
    )
    user = coll.find_one({"chat_id": user_id})
    subscribed = user["city"] not in ("", "process")
    await bot.send_message(
        user_id,
        f"✌️ Привет <b>{escape(msg.from_user.first_name)}</b>, я 🤖 <b>Погодный Бот</b>! "
        "Я могу узнать погоду в любом городе. Просто выберите нужную опцию.",
        reply_markup=kb1 if subscribed else kb, parse_mode="HTML",
    )
    await bot.send_sticker(msg.from_user.id, "CAACAgIAAxkBAAM9YXfH5sCS-41cwfqE5wF6I25R3U4AAqkRAALI5XFJY-8zAfzb5vghBA")

async def current_weather(message: types.Message):
    await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, в котором хотите узнать погоду:</i>", parse_mode='html')
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"ct": True}})

async def choose_days(message: types.CallbackQuery):
    await bot.send_message(chat_id=message.from_user.id, text="<i>Выберите количество дней прогноза:</i>", reply_markup=ikb, parse_mode='html')

async def subscribe(message: types.Message):
  for ct in coll.find({"chat_id": message.from_user.id}):
    if (ct['city'] == ""):
        await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, уведомления о котором хотите получать:</i>", parse_mode='html')
        coll.update_one({"chat_id": message.from_user.id}, {"$set": {"city": "process"}})
    elif (ct['city'] == "process"):
        await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, уведомления о котором хотите получать:</i>", parse_mode='html')
    else:
        await bot.send_message(chat_id=message.from_user.id, text="<i>Уведомление уже включено.</i>", reply_markup=kb1)

async def unsubscribe(message: types.Message):
  ct = coll.find_one({"chat_id": message.from_user.id}) or {}
  notifications = ct.get("city", "")
  if (notifications != "" and notifications != "process"):
    scheduler.remove_job(f"{ct['schedule']}")
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"city": ""}})
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"schedule": ""}})
    await bot.send_message(chat_id=message.from_user.id, text="<i>Уведомление о погоде отключено.</i>", reply_markup=kb, parse_mode='html')
  else:
    await bot.send_message(chat_id=message.from_user.id, text="<i>Включите уведомление.</i>", reply_markup=kb, parse_mode='html')

async def buy(message: types.Message):
    await bot.send_message(message.chat.id, '<i>📈 Каждый донат мотивирует развивать проект</i>', reply_markup=ikb1, parse_mode='html')
    
async def one_day(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 1}})
    await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>", parse_mode='html')
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})

async def two_days(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 2}})
    await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>", parse_mode='html')
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})

async def three_days(message: types.CallbackQuery):
    await bot.delete_message(message.from_user.id, message.message.message_id)
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"number": 3}})
    await bot.send_message(chat_id=message.from_user.id, text="<i>Введите название города, о котором хотите узнать прогноз погоды:</i>", parse_mode='html')
    coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": True}})

async def handle_text(message: types.Message):
    user_id = message.from_user.id
    ct = coll.find_one({"chat_id": user_id})
    if not ct:
        return await start_command(message)
    current = ct["ct"]
    notifications = ct["city"]

    async def save_weather():
        try:
            weather = fetch_weather(save_city)
        except (LookupError, RuntimeError):
            logging.getLogger(__name__).warning("Scheduled weather request failed")
            return
        if (weather['current']['condition']['text'] == 'Ясно'):
            emoji = '🌕'
        elif (weather['current']['condition']['text'] == 'Солнечно'):
            emoji = '☀️'
        elif (weather['current']['condition']['text'] == 'Переменная облачность'):
            emoji = '⛅️'
        elif (weather['current']['condition']['text'] == 'Облачно'):
            emoji = '🌥'
        elif (weather['current']['condition']['text'] == 'Пасмурно'):
            emoji = '☁️'
        elif (weather['current']['condition']['text'] == 'Дымка' or weather['current']['condition']['text'] == 'Туман' or weather['current']['condition']['text'] == 'Переохлажденный туман'):
            emoji = '🌫'
        elif (weather['current']['condition']['text'] == 'Местами дождь' or weather['current']['condition']['text'] == 'Местами дождь со снегом' or weather['current']['condition']['text'] == 'Местами замерзающая морось' or weather['current']['condition']['text'] == 'Слабая морось' or weather['current']['condition']['text'] == 'Замерзающая морось' or weather['current']['condition']['text'] == 'Сильная замерзающая морось' or weather['current']['condition']['text'] == 'Местами небольшой дождь' or weather['current']['condition']['text'] == 'Небольшой дождь' or weather['current']['condition']['text'] == 'Временами умеренный дождь' or weather['current']['condition']['text'] == 'Умеренный дождь' or weather['current']['condition']['text'] == 'Временами сильный дождь' or weather['current']['condition']['text'] == 'Сильный дождь' or weather['current']['condition']['text'] == 'Слабый переохлажденный дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный переохлажденный дождь' or weather['current']['condition']['text'] == 'Небольшой дождь со снегом' or weather['current']['condition']['text'] == 'Умеренный или сильный дождь со снегом' or weather['current']['condition']['text'] == 'Небольшой ливневый дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный ливневый дождь' or weather['current']['condition']['text'] == 'Сильные ливни' or weather['current']['condition']['text'] == 'Небольшой ливневый дождь со снегом' or weather['current']['condition']['text'] == 'Умеренные или сильные ливневые дожди со снегом' or weather['current']['condition']['text'] == 'Умеренный или сильный снег' or weather['current']['condition']['text'] == 'Небольшой ледяной дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный ледяной дождь'):
            emoji = '🌧'
        elif (weather['current']['condition']['text'] == 'Местами снег' or weather['current']['condition']['text'] == 'Поземок' or weather['current']['condition']['text'] == 'Метель' or weather['current']['condition']['text'] == 'Местами небольшой снег' or weather['current']['condition']['text'] == 'Небольшой снег' or weather['current']['condition']['text'] == 'Местами умеренный снег' or weather['current']['condition']['text'] == 'Умеренный снег' or weather['current']['condition']['text'] == 'Местами сильный снег' or weather['current']['condition']['text'] == 'Сильный снег' or weather['current']['condition']['text'] == 'Небольшой снег' or weather['current']['condition']['text'] == 'В отдельных районах местами небольшой снег с грозой' or weather['current']['condition']['text'] == 'В отдельных районах умеренный или сильный снег с грозой'):
            emoji = '🌨'
        elif (weather['current']['condition']['text'] == 'Местами грозы'):
            emoji = '🌩'
        else:
            emoji = '⛈'
        if (weather['current']['wind_dir'] == 'SW'
          or weather['current']['wind_dir'] == 'SSW'
          or weather['current']['wind_dir'] == 'WSW'):
            dir = 'ЮЗ'
        elif (weather['current']['wind_dir'] == 'NNE'
            or weather['current']['wind_dir'] == 'NE'
            or weather['current']['wind_dir'] == 'ENE'):
            dir = 'СВ'
        elif (weather['current']['wind_dir'] == 'ESE'
            or weather['current']['wind_dir'] == 'SE'
            or weather['current']['wind_dir'] == 'SSE'):
            dir = 'ЮВ'
        else:
            dir = 'СЗ'
        word = morph.parse(weather['location']['name'])[0]
        loct = word.inflect({'loct'})
        await bot.send_message(chat_id=message.from_user.id, text=
      f"Погода в <b><i>{escape(loct.word.title() if loct else weather['location']['name'])}</i></b>.\n{emoji} {weather['current']['condition']['text']}:\n"
      f"🌡 Температура {round(weather['current']['temp_c'])}°C,\n"
      f"💨 Скорость ветра {round(weather['current']['wind_kph'] * 1000 / 3600)} м/c,\n"
      f"💧 Влажность {weather['current']['humidity']}%.\n"
      f"🧭 Направление ветра {dir}", parse_mode="HTML")
    if (current):
        try:
            city = message.text
            weather = await weather_for(user_id, city)
            if weather is None:
                return
            if (weather['current']['condition']['text'] == 'Ясно'):
                emoji = '🌕'
            elif (weather['current']['condition']['text'] == 'Солнечно'):
                emoji = '☀️'
            elif (weather['current']['condition']['text'] == 'Переменная облачность'):
                emoji = '⛅️'
            elif (weather['current']['condition']['text'] == 'Облачно'):
                emoji = '🌥'
            elif (weather['current']['condition']['text'] == 'Пасмурно'):
                emoji = '☁️'
            elif (weather['current']['condition']['text'] == 'Дымка' or weather['current']['condition']['text'] == 'Туман' or weather['current']['condition']['text'] == 'Переохлажденный туман'):
                emoji = '🌫'
            elif (weather['current']['condition']['text'] == 'Местами дождь' or weather['current']['condition']['text'] == 'Местами дождь со снегом' or weather['current']['condition']['text'] == 'Местами замерзающая морось' or weather['current']['condition']['text'] == 'Слабая морось' or weather['current']['condition']['text'] == 'Замерзающая морось' or weather['current']['condition']['text'] == 'Сильная замерзающая морось' or weather['current']['condition']['text'] == 'Местами небольшой дождь' or weather['current']['condition']['text'] == 'Небольшой дождь' or weather['current']['condition']['text'] == 'Временами умеренный дождь' or weather['current']['condition']['text'] == 'Умеренный дождь' or weather['current']['condition']['text'] == 'Временами сильный дождь' or weather['current']['condition']['text'] == 'Сильный дождь' or weather['current']['condition']['text'] == 'Слабый переохлажденный дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный переохлажденный дождь' or weather['current']['condition']['text'] == 'Небольшой дождь со снегом' or weather['current']['condition']['text'] == 'Умеренный или сильный дождь со снегом' or weather['current']['condition']['text'] == 'Небольшой ливневый дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный ливневый дождь' or weather['current']['condition']['text'] == 'Сильные ливни' or weather['current']['condition']['text'] == 'Небольшой ливневый дождь со снегом' or weather['current']['condition']['text'] == 'Умеренные или сильные ливневые дожди со снегом' or weather['current']['condition']['text'] == 'Умеренный или сильный снег' or weather['current']['condition']['text'] == 'Небольшой ледяной дождь' or weather['current']['condition']['text'] == 'Умеренный или сильный ледяной дождь'):
                emoji = '🌧'
            elif (weather['current']['condition']['text'] == 'Местами снег' or weather['current']['condition']['text'] == 'Поземок' or weather['current']['condition']['text'] == 'Метель' or weather['current']['condition']['text'] == 'Местами небольшой снег' or weather['current']['condition']['text'] == 'Небольшой снег' or weather['current']['condition']['text'] == 'Местами умеренный снег' or weather['current']['condition']['text'] == 'Умеренный снег' or weather['current']['condition']['text'] == 'Местами сильный снег' or weather['current']['condition']['text'] == 'Сильный снег' or weather['current']['condition']['text'] == 'Небольшой снег' or weather['current']['condition']['text'] == 'В отдельных районах местами небольшой снег с грозой' or weather['current']['condition']['text'] == 'В отдельных районах умеренный или сильный снег с грозой'):
                emoji = '🌨'
            elif (weather['current']['condition']['text'] == 'Местами грозы'):
                emoji = '🌩'
            else:
                emoji = '⛈'
            if (weather['current']['wind_dir'] == 'SW'
          or weather['current']['wind_dir'] == 'SSW'
          or weather['current']['wind_dir'] == 'WSW'):
                dir = 'ЮЗ'
            elif (weather['current']['wind_dir'] == 'NNE'
            or weather['current']['wind_dir'] == 'NE'
            or weather['current']['wind_dir'] == 'ENE'):
                dir = 'СВ'
            elif (weather['current']['wind_dir'] == 'ESE'
            or
            weather['current']['wind_dir'] == 'SE'
            or weather['current']['wind_dir'] == 'SSE'):
                dir = 'ЮВ'
            else:
                dir = 'СЗ'
            word = morph.parse(weather['location']['name'])[0]
            loct = word.inflect({'loct'})
            if (notifications == "process" or notifications == ""):
                await bot.send_message(chat_id=message.from_user.id, text=
          f"Погода в <b><i>{escape(loct.word.title() if loct else weather['location']['name'])}</i></b>.\n{emoji} {weather['current']['condition']['text']}:\n"
          f"🌡 Температура {round(weather['current']['temp_c'])}°C,\n"
          f"💨 Скорость ветра {round(weather['current']['wind_kph'] * 1000 / 3600)} м/c,\n"
          f"💧 Влажность {weather['current']['humidity']}%.\n"
          f"🧭 Направление ветра {dir}", reply_markup=kb, parse_mode="HTML")
            else:
                await bot.send_message(chat_id=message.from_user.id, text=
          f"Погода в <b><i>{escape(loct.word.title() if loct else weather['location']['name'])}</i></b>.\n{emoji} {weather['current']['condition']['text']}:\n"
          f"🌡 Температура {round(weather['current']['temp_c'])}°C,\n"
          f"💨 Скорость ветра {round(weather['current']['wind_kph'] * 1000 / 3600)} м/c,\n"
          f"💧 Влажность {weather['current']['humidity']}%.\n"
          f"🧭 Направление ветра {dir}", reply_markup=kb1, parse_mode="HTML")
            coll.update_one({"chat_id": message.from_user.id}, {"$set": {"ct": False}})
        except KeyError:
            await bot.send_message(chat_id=message.from_user.id, text="<i>✖️ Город не найден. Повторите попытку.</i>", parse_mode="HTML")
    elif (notifications == "process"):
        save_city = message.text
        weather = await weather_for(user_id, save_city)
        if weather is None:
            return
        for i in range(100):
            schedule = f'weather{i}'
            for ct in coll.find({"schedule": schedule}):
                schedule = f'weather{i}'
            if (ct['schedule'] != schedule):
                scheduler.add_job(save_weather, 'cron', hour=5, id=f"{schedule}")
                await bot.send_message(chat_id=message.from_user.id, text="✅ Уведомление о погоде включено.\n🕗 Время уведомления 8:00 по МСК.", reply_markup=kb1)
                coll.update_one({"chat_id": message.from_user.id}, {"$set": {"city": save_city}})
                coll.update_one({"chat_id": message.from_user.id}, {"$set": {"schedule": schedule}})
                break
    elif (ct['forecast']):
        try:
            city = message.text
            weather = await weather_for(user_id, city, ct["number"])
            if weather is None:
                return
            word = morph.parse(weather['location']['name'])[0]
            loct = word.inflect({'loct'})
            if (ct['number'] == 1):
                declination = 'день'
            else:
                declination = 'дня'
            await bot.send_message(chat_id=message.from_user.id, text=f"Погода в <b><i>{escape(loct.word.title() if loct else weather['location']['name'])}</i></b> на <b><i>{ct['number']} {declination}</i></b>:", parse_mode="HTML")
            for i in weather['forecast']['forecastday']:
                if (i['day']['condition']['text'] == 'Ясно'):
                    emoji = '🌕'
                elif (i['day']['condition']['text'] == 'Солнечно'):
                    emoji = '☀️'
                elif (i['day']['condition']['text'] == 'Переменная облачность'):
                    emoji = '⛅️'
                elif (i['day']['condition']['text'] == 'Облачно'):
                    emoji = '🌥'
                elif (i['day']['condition']['text'] == 'Пасмурно'):
                    emoji = '☁️'
                elif (i['day']['condition']['text'] == 'Дымка' or weather['current']['condition']['text'] == 'Туман' or weather['current']['condition']['text'] == 'Переохлажденный туман'):
                    emoji = '🌫'
                elif (i['day']['condition']['text'] == 'Местами дождь' or i['day']['condition']['text'] == 'Местами дождь со снегом' or i['day']['condition']['text'] == 'Местами замерзающая морось' or i['day']['condition']['text'] == 'Слабая морось' or i['day']['condition']['text'] == 'Замерзающая морось' or i['day']['condition']['text'] == 'Сильная замерзающая морось' or i['day']['condition']['text'] == 'Местами небольшой дождь' or i['day']['condition']['text'] == 'Небольшой дождь' or i['day']['condition']['text'] == 'Временами умеренный дождь' or i['day']['condition']['text'] == 'Умеренный дождь' or i['day']['condition']['text'] == 'Временами сильный дождь' or i['day']['condition']['text'] == 'Сильный дождь' or i['day']['condition']['text'] == 'Слабый переохлажденный дождь' or i['day']['condition']['text'] == 'Умеренный или сильный переохлажденный дождь' or i['day']['condition']['text'] == 'Небольшой дождь со снегом' or i['day']['condition']['text'] == 'Умеренный или сильный дождь со снегом' or i['day']['condition']['text'] == 'Небольшой ливневый дождь' or i['day']['condition']['text'] == 'Умеренный или сильный ливневый дождь' or i['day']['condition']['text'] == 'Сильные ливни' or i['day']['condition']['text'] == 'Небольшой ливневый дождь со снегом' or i['day']['condition']['text'] == 'Умеренные или сильные ливневые дожди со снегом' or i['day']['condition']['text'] == 'Умеренный или сильный снег' or i['day']['condition']['text'] == 'Небольшой ледяной дождь' or i['day']['condition']['text'] == 'Умеренный или сильный ледяной дождь'):
                    emoji = '🌧'
                elif (i['day']['condition']['text'] == 'Местами снег' or i['day']['condition']['text'] == 'Поземок' or i['day']['condition']['text'] == 'Метель' or i['day']['condition']['text'] == 'Местами небольшой снег' or i['day']['condition']['text'] == 'Небольшой снег' or i['day']['condition']['text'] == 'Местами умеренный снег' or i['day']['condition']['text'] == 'Умеренный снег' or i['day']['condition']['text'] == 'Местами сильный снег' or i['day']['condition']['text'] == 'Сильный снег' or i['day']['condition']['text'] == 'Небольшой снег' or i['day']['condition']['text'] == 'В отдельных районах местами небольшой снег с грозой' or i['day']['condition']['text'] == 'В отдельных районах умеренный или сильный снег с грозой'):
                    emoji = '🌨'
                elif (i['day']['condition']['text'] == 'Местами грозы'):
                    emoji = '🌩'
                else:
                    emoji = '⛈'
                await bot.send_message(chat_id=message.from_user.id, text=f"<b><i>{i['date']}</i></b>.\n{emoji} {i['day']['condition']['text']}:\n"
                    f"🌡 Средняя температура {round(i['day']['avgtemp_c'])}°C,\n"
                    f"💨 Максимальная скорость ветра {round(i['day']['maxwind_kph'] * 1000 / 3600)} м/c,\n"
                    f"💧 Средняя влажность {round(i['day']['avghumidity'])}%.", parse_mode="HTML")
            coll.update_one({"chat_id": message.from_user.id}, {"$set": {"forecast": False}})
        except KeyError:
            await bot.send_message(chat_id=message.from_user.id, text="<i>✖️ Город не найден. Повторите попытку.</i>", parse_mode="HTML")
    else:
        if (notifications == ""):
            await bot.send_message(chat_id=message.from_user.id, text="<i>Выберите нужную функцию.</i>", reply_markup=kb, parse_mode="HTML")
        else:
            await bot.send_message(chat_id=message.from_user.id, text="<i>Выберите нужную функцию.</i>", reply_markup=kb1, parse_mode="HTML")


def build_dispatcher(config, client):
    global settings, bot, coll, scheduler, morph
    settings = config
    try:
        bot = Bot(token=config.telegram_bot_token)
    except ValidationError:
        raise SystemExit("Invalid TELEGRAM_BOT_TOKEN") from None
    dp = Dispatcher(bot)
    coll = client.test.users
    scheduler = AsyncIOScheduler(timezone="UTC")
    morph = pymorphy3.MorphAnalyzer()
    dp.register_message_handler(start_command, commands=["start"])
    dp.register_message_handler(current_weather, Text(equals="Текущая погода"))
    dp.register_message_handler(choose_days, Text(equals="Прогноз погоды"))
    dp.register_message_handler(subscribe, Text(equals="🔔 Включить уведомление"))
    dp.register_message_handler(unsubscribe, Text(equals="🔕 Выключить уведомление"))
    dp.register_message_handler(buy, Text(equals="💵 Поддержать автора"))
    dp.register_callback_query_handler(one_day, text='1')
    dp.register_callback_query_handler(two_days, text='2')
    dp.register_callback_query_handler(three_days, text='3')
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
