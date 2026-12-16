"""Telegram HTML for validated weather reports."""

from html import escape

from weather import Condition, CurrentReport, ForecastReport

WIND = dict(
    zip(
        ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"],
        ["С", "ССВ", "СВ", "ВСВ", "В", "ВЮВ", "ЮВ", "ЮЮВ", "Ю", "ЮЮЗ", "ЮЗ", "ЗЮЗ", "З", "ЗСЗ", "СЗ", "ССЗ"],
        strict=True,
    )
)

ICONS = {
    1003: "⛅",
    1006: "🌥",
    1009: "☁️",
    **dict.fromkeys((1030, 1135, 1147), "🌫️"),
    **dict.fromkeys((1087, 1273, 1276, 1279, 1282), "⛈️"),
    **dict.fromkeys(
        (
            1063,
            1072,
            1150,
            1153,
            1168,
            1171,
            1180,
            1183,
            1186,
            1189,
            1192,
            1195,
            1198,
            1201,
            1240,
            1243,
            1246,
        ),
        "🌧️",
    ),
    **dict.fromkeys(
        (
            1066,
            1069,
            1114,
            1117,
            1204,
            1207,
            1210,
            1213,
            1216,
            1219,
            1222,
            1225,
            1237,
            1249,
            1252,
            1255,
            1258,
            1261,
            1264,
        ),
        "🌨️",
    ),
}


def describe(condition: Condition, is_day=True) -> str:
    if condition.code == 1000:
        icon = "☀️" if is_day else "🌙"
    else:
        icon = ICONS.get(condition.code, "🌡️")
    return f"{icon} {escape(condition.text)}"


def current_text(report: CurrentReport) -> str:
    now = report.current
    return (
        f"<b>{escape(report.location.name)}</b> · Сейчас\n"
        f"{describe(now.condition, now.is_day)}\n"
        f"🌡 Температура {round(now.temp_c)}°C\n"
        f"💨 Скорость ветра {round(now.wind_kph / 3.6)} м/с\n"
        f"💧 Влажность {round(now.humidity)}%\n"
        f"🧭 Направление ветра {WIND.get(now.wind_dir, '—')}"
    )


def forecast_text(report: ForecastReport) -> str:
    days = report.forecast.forecastday
    title = "1 день" if len(days) == 1 else f"{len(days)} дня"
    parts = [f"<b>{escape(report.location.name)}</b> · Прогноз на {title}"]
    for item in days:
        day = item.day
        parts.append(
            f"<b>{item.date:%d.%m.%Y}</b>\n"
            f"{describe(day.condition)}\n"
            f"🌡 Средняя температура {round(day.avgtemp_c)}°C\n"
            f"💨 Максимальная скорость ветра {round(day.maxwind_kph / 3.6)} м/с\n"
            f"💧 Средняя влажность {round(day.avghumidity)}%"
        )
    return "\n\n".join(parts)
