"""Async WeatherAPI boundary. No Telegram or database dependencies."""

import asyncio
from datetime import date

import httpx
from pydantic import BaseModel, Field, ValidationError


class WeatherError(Exception):
    """A provider failure safe to report without logging the request URL."""


class UnknownCity(WeatherError):
    pass


class AccessDenied(WeatherError):
    pass


class QuotaExceeded(WeatherError):
    pass


class InvalidResponse(WeatherError):
    pass


class Location(BaseModel):
    name: str = Field(min_length=1)


class Condition(BaseModel):
    text: str = Field(min_length=1)
    code: int


class Current(BaseModel):
    temp_c: float = Field(allow_inf_nan=False)
    humidity: float = Field(ge=0, le=100)
    wind_kph: float = Field(ge=0, allow_inf_nan=False)
    wind_dir: str
    condition: Condition
    is_day: int = Field(ge=0, le=1)


class CurrentReport(BaseModel):
    location: Location
    current: Current


class Daily(BaseModel):
    avgtemp_c: float = Field(allow_inf_nan=False)
    avghumidity: float = Field(ge=0, le=100)
    maxwind_kph: float = Field(ge=0, allow_inf_nan=False)
    condition: Condition


class ForecastDay(BaseModel):
    date: date
    day: Daily


class Forecast(BaseModel):
    forecastday: list[ForecastDay] = Field(min_length=1, max_length=3)


class ForecastReport(BaseModel):
    location: Location
    forecast: Forecast


class WeatherService:
    def __init__(self, key: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self._client = httpx.AsyncClient(
            base_url="https://api.weatherapi.com/v1/",
            params={"key": key, "lang": "ru"},
            timeout=httpx.Timeout(8, connect=3, pool=3),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            follow_redirects=False,
            transport=transport,
        )

    async def aclose(self):
        await self._client.aclose()

    async def current(self, city: str) -> CurrentReport:
        return await self._get(city, None, CurrentReport)

    async def forecast(self, city: str, days: int) -> ForecastReport:
        if days not in (1, 2, 3):
            raise ValueError("Forecast length must be 1, 2 or 3")
        report = await self._get(city, days, ForecastReport)
        if len(report.forecast.forecastday) != days:
            raise InvalidResponse
        return report

    async def _get(self, city, days, model):
        if not city.strip():
            raise UnknownCity
        params = {"q": city.strip()}
        endpoint = "current.json"
        if days is not None:
            endpoint = "forecast.json"
            params["days"] = days
        try:
            async with asyncio.timeout(12):
                response = await self._client.get(endpoint, params=params)
        except (TimeoutError, httpx.HTTPError, httpx.InvalidURL):
            # Do not chain exceptions containing the query string (API key).
            pass
        else:
            return _parse(response, model)
        raise WeatherError


def _parse(response, model):
    status = response.status_code
    if status == 429:
        raise QuotaExceeded
    if status >= 500 or response.is_redirect:
        raise WeatherError
    try:
        data = response.json()
    except ValueError:
        data = None
    error = data.get("error") if isinstance(data, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    if code == 2007:
        raise QuotaExceeded
    if status in (401, 403):
        raise AccessDenied
    if code == 1006:
        raise UnknownCity
    if status != 200 or error is not None:
        raise WeatherError
    try:
        return model.model_validate(data)
    except ValidationError:
        pass
    raise InvalidResponse
