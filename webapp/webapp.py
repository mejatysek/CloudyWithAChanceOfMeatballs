import re
from string import Template
from decimal import Decimal

from flask import Flask, render_template, redirect, request, jsonify, Response, url_for

from creds import Credentials
from store import Store
from weatherApi import CityNotFound, WeatherApi, WeatherError, WeatherTimeout

app = Flask(__name__)

credentials = Credentials()
store = Store(username=credentials.redis_username, password=credentials.redis_password)
weatherApi = WeatherApi(store)


@app.errorhandler(WeatherError)
def weather_error(error):
    if isinstance(error, CityNotFound):
        return jsonify(error="City not found"), 404
    if isinstance(error, WeatherTimeout):
        return jsonify(error="Weather service timed out"), 504
    return jsonify(error="Weather service unavailable"), 502


@app.before_request
def validate_city_id():
    if request.view_args and "location_key" in request.view_args:
        if not re.fullmatch(r"[1-9][0-9]{0,9}", request.view_args["location_key"]):
            return jsonify(error="Invalid city ID"), 400


@app.route('/')
def index():
    user_id = request.args.get('userid', '', type=str)
    if store.id_exists(user_id):
        return redirect(url_for('main', user_id=user_id), code=302)
    else:
        return render_template('index.html', user_id=user_id)


@app.route('/id/')
def gen_id():
    new_id = store.get_new_id()
    return redirect(url_for('main', user_id=new_id), code=302)


@app.route('/<user_id>/')
def main(user_id):
    if store.id_exists(user_id):
        cities = store.get_user_cities(user_id)
        forecasts = []
        for k, v in cities.items():
            forecasts.append({"id": k, "lat": v['latitude'], "long": v['longitude'], "name": v['name'], "icon": "/icon/{k}/".format(k=k)})
        return render_template(
            "forecast.html",
            map_key=credentials.maps_key,
            user_id=user_id, cities=cities,
            forecasts=forecasts,
            show_id=store.show_user_message(user_id))
    else:
        return redirect("/", code=302)


@app.route('/city/search/')
def search_city():
    query = request.args.get('q', '').strip()
    if len(query) < 4:
        return jsonify(results=[])
    if len(query) > 100:
        return jsonify(error="Search query exceeds 100 characters"), 400
    places = weatherApi.search_city(query).get("results", [])
    return jsonify(results=[
        {"id": place["id"], "text": f"{place['name']}({place['country_code']})"
         if place.get("country_code") else place["name"]}
        for place in places
    ])


@app.route('/<user_id>/city/<location_key>/add/')
def add_city(user_id, location_key):
    if store.id_exists(user_id):
        city = weatherApi.get_city_by_id(location_key)
        store.add_user_city(user_id, city)
        return redirect(url_for('main', user_id=user_id))
    else:
        return redirect("/", code=302)


@app.route('/<user_id>/city/<location_key>/del/')
def del_city(user_id, location_key):
    if store.id_exists(user_id):
        store.del_user_city(user_id, location_key)
        return redirect(url_for('main', user_id=user_id))
    else:
        return redirect("/", code=302)


@app.route('/icon/<location_key>/')
def forecast_icon(location_key):
    city = weatherApi.get_city_by_id(location_key)

    forecast = weatherApi.get_day_forecast(city["latitude"], city["longitude"])
    icon_num =  forecast['daily']['weathercode'][0]
    with app.open_resource(f"static/icons/{icon_num}.svg", mode="r") as icon:
        icon_data = Template(icon.read())
        result = icon_data.substitute(min='{0: >2}'.format(str(round(Decimal(forecast['daily']['temperature_2m_min'][0])))),
                                      max=str(round(Decimal(forecast['daily']['temperature_2m_max'][0]))))
        return Response(response=result, status=200, mimetype="image/svg+xml")


@app.route('/<user_id>/forecast/')
def api_forecast(user_id):
    if store.id_exists(user_id):
        cities = store.get_user_cities(user_id)
        result = []
        for k, v in cities.items():
            forecast = weatherApi.get_day_forecast(v["latitude"], v["longitude"])
            forecast_icon_url = "/icon/{k}/".format(k=k)
            daily_forecast = {
                "Date": forecast["daily"]["time"][0],
                "Temperature": {
                    "Minimum": {"Value": forecast["daily"]["temperature_2m_min"][0]},
                    "Maximum": {"Value": forecast["daily"]["temperature_2m_max"][0]},
                },
                "Day": {"Icon": forecast["daily"]["weathercode"][0]}
            }
            cloudy_data = {'Name': v['name'], 'GeoPosition': {'Latitude': v['latitude'], 'Longitude': v['longitude']}, 'ForecastIconUrl': forecast_icon_url}
            result.append({"DailyForecasts": [daily_forecast], "Cloudy": cloudy_data})
        return jsonify(result)
    else:
        return Response("Bad id", status=404)


if __name__ == '__main__':
    app.run()
