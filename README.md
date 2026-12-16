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

## Local setup

Use **Python 3.11** for the current aiogram 2 bot. Run these commands from the repository root on macOS or Linux.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt -c requirements-dev.lock
python -m pip check
python -m ruff check .
python -m pytest -q
```

Tests use local doubles for Telegram, MongoDB and WeatherAPI. No credentials are required.

To run the bot, copy the template with `cp -n .env.example .env` and fill in the three values locally.

| Setting | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token for a separate test bot with no other polling instance |
| `WEATHER_API_KEY` | WeatherAPI key for current conditions and forecasts |
| `MONGODB_URI` | Connection URI for a development MongoDB instance with access to `test.users` |

Environment variables override the local file. Never commit real credentials. Run `python main.py` and send `/start` in a private chat. Stop with Ctrl+C.

### Daily notifications

Delivery starts at 08:00 Moscow time. Subscriptions saved from 08:00 onward start the next day. One job checks MongoDB every five minutes until 09:00 and on startup during that hour. Existing city subscriptions work without the old 100 job slots. Empty cities and pending requests are skipped.

Weather lookup failures can retry within the hour. MongoDB records the daily attempt before sending. A crash after that point or an uncertain Telegram response can cost one update, but restarting won't resend it. A message already in flight cannot be recalled.

Before upgrading, back up `test.users` and resolve duplicate `chat_id` values. Startup requires permission to create a sparse unique index and fails on duplicates. Stop the old worker before switching versions.

When updating dependencies, regenerate the constraints with `uv pip compile --python 3.11 --universal --no-header --no-annotate requirements-dev.txt -o requirements-dev.lock` and repeat the checks in a clean environment.

## Mini App

The planned Mini App will let you explore a forecast without leaving Telegram. Chat will remain the quickest way to check a city and receive notifications.

- **Hourly forecast** — See when temperatures drop or rain is likely to start.
- **Saved cities** — Switch between home and a travel destination without typing either name again.
- **Notification settings** — Choose when a daily forecast arrives in your local time zone.

## Architecture

**Current implementation** · The [Python bot](https://github.com/Triler1/nimbus-weather/blob/main/main.py) uses aiogram 2, HTTPX, Pydantic, WeatherAPI, APScheduler, and MongoDB. See [requirements.txt](https://github.com/Triler1/nimbus-weather/blob/main/requirements.txt) for the current dependencies.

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

- [x] Test city lookups, provider errors, and daily message formatting offline.
- [x] Replace blocking weather requests with HTTPX and validate provider responses.
- [ ] Move the bot to aiogram 3.
- [ ] Migrate saved preferences and subscriptions to PostgreSQL.
- [ ] Expose the shared forecast service through FastAPI.
- [ ] Launch the Mini App with hourly forecasts and saved cities.
- [ ] Add local-time notifications and language preferences.

## Contributing

[Report a bug or suggest a feature](https://github.com/Triler1/nimbus-weather/issues/new/choose). For a weather discrepancy, include a sample city, the date and time zone, and what you expected to see.

Please report security concerns privately using the [security policy](https://github.com/Triler1/nimbus-weather/security/policy). Keep tokens, private messages, and precise locations out of public reports.
