import unittest
from unittest.mock import patch

import requests

with patch("creds.Credentials"), patch("store.Store"):
    import webapp


CITY = {"id": 123, "name": "Praha", "latitude": 50, "longitude": 14}
FORECAST = {"daily": {"time": ["2026-12-17"], "weathercode": [0],
                      "temperature_2m_min": [-5], "temperature_2m_max": [4]}}


class WeatherTests(unittest.TestCase):
    def setUp(self):
        webapp.app.testing = True
        self.client = webapp.app.test_client()
        self.store = webapp.store
        self.store.reset_mock(side_effect=True, return_value=True)
        self.store.id_exists.return_value = True
        self.store.get_cached_request.return_value = None
        self.get = self.enterContext(patch("weatherApi.requests.get"))
        self.response = self.get.return_value
        self.response.status_code = 200

    def test_search_limits(self):
        for query in ("", "abc", " abc "):
            self.assertEqual(self.client.get("/city/search/", query_string={"q": query}).json,
                             {"results": []})
        self.assertEqual(self.client.get("/city/search/?q=" + "a"*101).status_code, 400)
        self.get.assert_not_called()
        self.response.json.return_value = {"results": [CITY]}
        self.assertEqual(self.client.get("/city/search/?q=" + "a"*100).json,
                         {"results": [{"id": 123, "text": "Praha"}]})
        self.assertEqual(self.get.call_args.kwargs["timeout"], (3, 8))
        self.assertEqual(self.store.cache_request.call_args.args[-1], 86400)

    def test_invalid_city_ids(self):
        for key in ("0", "-2", "abc", "1.5", "12345678901"):
            for path in (f"/icon/{key}/", f"/u/city/{key}/add/", f"/u/city/{key}/del/"):
                self.assertEqual(self.client.get(path).status_code, 400)
        self.get.assert_not_called()
        self.store.add_user_city.assert_not_called()
        self.store.del_user_city.assert_not_called()

    def test_unknown_user(self):
        self.store.id_exists.return_value = False
        for action in ("add", "del"):
            response = self.client.get(f"/u/city/123/{action}/")
            self.assertEqual((response.status_code, response.location), (302, "/"))
        self.get.assert_not_called()

    def test_missing_city(self):
        for status in (400, 404):
            self.response.status_code = status
            self.assertEqual(self.client.get("/u/city/123/add/").status_code, 404)
        self.store.add_user_city.assert_not_called()
        self.store.cache_request.assert_not_called()

    def test_upstream_errors(self):
        for error, status in [(requests.Timeout(), 504), (requests.ConnectionError(), 502)]:
            self.get.side_effect = error
            self.assertEqual(self.client.get("/city/search/?q=Praha").status_code, status)
        self.get.side_effect = None
        self.response.json.side_effect = ValueError()
        self.assertEqual(self.client.get("/city/search/?q=Praha").status_code, 502)
        self.response.raise_for_status.side_effect = requests.HTTPError()
        self.assertEqual(self.client.get("/icon/123/").status_code, 502)
        self.store.cache_request.assert_not_called()

    def test_invalid_data(self):
        for path, data in [("/city/search/?q=Praha", {"results": None}),
                           ("/u/city/123/add/", {**CITY, "latitude": None}),
                           ("/u/city/123/add/", {**CITY, "id": 999}),
                           ("/u/forecast/", {"daily": {"time": []}})]:
            self.store.get_user_cities.return_value = {"123": CITY}
            self.response.json.return_value = data
            self.assertEqual(self.client.get(path).status_code, 502)
        self.store.cache_request.assert_not_called()
        self.store.add_user_city.assert_not_called()

    def test_city_and_icon(self):
        self.response.json.return_value = CITY
        self.assertEqual(self.client.get("/u/city/123/add/").status_code, 302)
        self.store.add_user_city.assert_called_once_with("u", CITY)
        self.assertEqual(self.store.cache_request.call_args.args[-1], 2592000)
        self.store.get_cached_request.side_effect = [CITY, None]
        self.response.json.return_value = FORECAST
        response = self.client.get("/icon/123/")
        self.assertEqual((response.status_code, response.mimetype), (200, "image/svg+xml"))
        self.assertEqual(self.store.cache_request.call_args.args[-1], 14400)
