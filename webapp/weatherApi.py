#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import logging
from math import isfinite

import requests
import json

from store import Store

__author__ = 'mejty'


class WeatherError(Exception):
    """Open-Meteo did not return usable data."""


class WeatherTimeout(WeatherError):
    pass


class CityNotFound(WeatherError):
    pass


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _valid_place(place):
    return (isinstance(place, dict) and type(place.get("id")) is int
            and place["id"] > 0 and isinstance(place.get("name"), str)
            and bool(place["name"]))


class WeatherApi(object):

    SEARCH_TTL = 24 * 60 * 60
    CITY_TTL = 30 * 24 * 60 * 60
    FORECAST_TTL = 4 * 60 * 60

    WMO_TO_ACCUWEATHER_ICON = {
    0: 1,   # Clear sky -> Sunny
    1: 2,   # Mainly clear -> Mostly Sunny
    2: 4,   # Partly cloudy -> Intermittent Clouds
    3: 7,   # Overcast -> Cloudy
    45: 11, # Fog -> Fog
    48: 11, # Depositing rime fog -> Fog
    51: 12, # Drizzle, light -> Showers
    53: 12, # Drizzle, moderate -> Showers
    55: 12, # Drizzle, dense -> Showers
    56: 25, # Freezing Drizzle, light -> Sleet
    57: 25, # Freezing Drizzle, dense -> Sleet
    61: 18, # Rain, slight -> Rain
    63: 18, # Rain, moderate -> Rain
    65: 18, # Rain, heavy -> Rain
    66: 26, # Freezing Rain, light -> Freezing Rain
    67: 26, # Freezing Rain, heavy -> Freezing Rain
    71: 22, # Snow fall, slight -> Snow
    73: 22, # Snow fall, moderate -> Snow
    75: 22, # Snow fall, heavy -> Snow
    77: 19, # Snow grains -> Flurries
    80: 12, # Rain showers, slight -> Showers
    81: 12, # Rain showers, moderate -> Showers
    82: 12, # Rain showers, violent -> Showers
    85: 23, # Snow showers, slight -> Mostly Cloudy w/ Snow
    86: 23, # Snow showers, heavy -> Mostly Cloudy w/ Snow
    95: 15, # Thunderstorm -> T-Storms
    96: 15, # Thunderstorm with hail, slight -> T-Storms
    99: 15, # Thunderstorm with hail, heavy -> T-Storms
    }

    def __init__(self, store):
        self._store = store
        self.url = "https://api.open-meteo.com/v1/forecast"
        self.geocoding_url = "https://geocoding-api.open-meteo.com/v1/search"
        self.geocoding_get_url = "https://geocoding-api.open-meteo.com/v1/get"
        self.logger = logging.getLogger(__name__)

    def _validate(self, url, data, params):
        if not isinstance(data, dict) or data.get("error"):
            raise WeatherError()
        if url == self.geocoding_url:
            results = data.get("results", [])
            if not isinstance(results, list) or not all(map(_valid_place, results)):
                raise WeatherError()
        elif url == self.geocoding_get_url:
            if not data:
                raise CityNotFound()
            if (not _valid_place(data) or str(data["id"]) != str(params["id"])
                    or not _number(data.get("latitude")) or abs(data["latitude"]) > 90
                    or not _number(data.get("longitude")) or abs(data["longitude"]) > 180):
                raise WeatherError()
        else:
            daily = data.get("daily")
            fields = ("time", "weathercode", "temperature_2m_min", "temperature_2m_max")
            if not isinstance(daily, dict) or not all(
                isinstance(daily.get(key), list) and daily[key] for key in fields
            ):
                raise WeatherError()
            if (not isinstance(daily["time"][0], str)
                    or type(daily["weathercode"][0]) is not int
                    or not all(_number(daily[key][0]) for key in fields[2:])):
                raise WeatherError()

    def _make_request(self, url, ex, **kwargs):
        arguments = json.dumps(kwargs, sort_keys=True)
        cached = self._store.get_cached_request(url, arguments)
        if cached is not None:
            try:
                self._validate(url, cached, kwargs)
            except WeatherError:
                self.logger.warning("Ignoring invalid cached weather response")
            else:
                return cached
        try:
            response = requests.get(url, params=kwargs, timeout=(3, 8))
            if url == self.geocoding_get_url and response.status_code in (400, 404):
                raise CityNotFound()
            response.raise_for_status()
            result = response.json()
        except requests.Timeout as exc:
            raise WeatherTimeout() from exc
        except (requests.RequestException, ValueError) as exc:
            raise WeatherError() from exc
        self._validate(url, result, kwargs)
        self._store.cache_request(url, arguments, result, ex)
        return result

    def search_city(self, query, language_code="cs"):
        return self._make_request(self.geocoding_url, ex=self.SEARCH_TTL, name=query, language=language_code)

    def get_city_by_id(self, city_id, language_code="cs"):
        return self._make_request(self.geocoding_get_url, ex=self.CITY_TTL, id=city_id, language=language_code)

    def get_day_forecast(self, latitude, longitude):
        result = self._make_request(self.url, ex=self.FORECAST_TTL, latitude=latitude, longitude=longitude, daily="weathercode,temperature_2m_max,temperature_2m_min", forecast_days="1", timezone="auto")
        code = result["daily"]["weathercode"][0]
        result["daily"]["weathercode"] = [self.WMO_TO_ACCUWEATHER_ICON.get(code, 1)]
        return result


if __name__=="__main__":
    api = WeatherApi(Store())
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger().addHandler(logging.StreamHandler())
    data = api.search_city("Chomutov")
    print(data)
    forecast = api.get_day_forecast(data["results"][0]["latitude"], data["results"][0]["longitude"])
    print(forecast)
