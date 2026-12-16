<p align="center">
  <img src="assets/nimbus.jpg" width="100%" alt="Nimbus — Your personal weather companion. Telegram Mini App concept showing an hourly forecast for London.">
</p>

<p align="center"><em>Mini App design concept · The current interface runs in Telegram chat.</em></p>

# Nimbus

**Check the weather for a city, look ahead up to three days, or get a daily update in Telegram.** Nimbus currently speaks Russian. The next version will add an interactive Mini App alongside the chat bot.

[Using the bot](#using-the-bot) · [Mini App](#mini-app) · [Architecture](#architecture) · [Roadmap](#roadmap) · [Contributing](#contributing)

## Using the bot

Send `/start` to open the menu. For a quick check, tap **Текущая погода**, then send a city name such as `Казань`.

| What you need | Telegram button | What happens next |
| --- | --- | --- |
| 🌤️ Current conditions | Текущая погода | Enter a city to see the current temperature and weather conditions. |
| 📅 Short forecast | Прогноз погоды | Choose 1, 2, or 3 days and enter a city to see daily conditions, average temperature, and humidity. |
| 🔔 Daily update | Включить уведомление | Choose the city you want to hear about each morning. |
| 🔕 Pause updates | Выключить уведомление | Stop the daily message. You can still check the weather on demand. |

## Mini App

The planned Mini App will let you explore a forecast without leaving Telegram. Chat will remain the quickest way to check a city and receive notifications.

- **Hourly forecast** — See when temperatures drop or rain is likely to start.
- **Saved cities** — Switch between home and a travel destination without typing either name again.
- **Notification settings** — Choose when a daily forecast arrives in your local time zone.

## Architecture

**Current implementation** · The [Python bot](https://github.com/Triler1/nimbus-weather/blob/main/main.py) uses aiogram 2, WeatherAPI, APScheduler, and MongoDB. See [requirements.txt](https://github.com/Triler1/nimbus-weather/blob/main/requirements.txt) for the current dependencies.

**Target architecture** · Both interfaces will share the same forecast and subscription logic. The backend will handle weather provider credentials and validate Telegram Mini App sign-in data.

```mermaid
flowchart TD
    Chat["Telegram chat"] --> Bot["aiogram 3"]
    Mini["Mini App · React + TypeScript"] --> API["FastAPI"]
    Bot --> Core["Weather and subscription services"]
    API --> Core
    Core --> Weather["WeatherAPI"]
    Core --> DB[("PostgreSQL")]
    Core -.-> Cache[("Redis · optional cache")]
    Scheduler["APScheduler"] --> Core
    Scheduler --> Bot
```

| Layer | Planned tools |
| --- | --- |
| Mini App | TypeScript, React, Vite, Tailwind CSS, TanStack Query |
| Forecast charts and animation | Recharts, Motion |
| Bot and API | Python, aiogram 3, FastAPI, HTTPX, Pydantic |
| Data and migrations | PostgreSQL, SQLAlchemy, Alembic |
| Testing and linting | pytest, Vitest, Ruff |
| Deployment | Docker Compose, Caddy, GitHub Actions |

## Roadmap

- [ ] Cover city lookups, weather service failures, and daily updates with automated tests.
- [ ] Move to aiogram 3 and replace blocking HTTP calls with HTTPX.
- [ ] Migrate saved preferences and subscriptions to PostgreSQL.
- [ ] Expose the shared forecast service through FastAPI.
- [ ] Launch the Mini App with hourly forecasts and saved cities.
- [ ] Add local-time notifications and language preferences.

## Contributing

[Report a bug or suggest a feature](https://github.com/Triler1/nimbus-weather/issues/new/choose). For a weather discrepancy, include a sample city, the date and time zone, and what you expected to see.

Please report security concerns privately using the [security policy](https://github.com/Triler1/nimbus-weather/security/policy). Keep tokens, private messages, and precise locations out of public reports.
