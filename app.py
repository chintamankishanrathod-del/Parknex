from flask import Flask, render_template, request, jsonify
import requests
import math
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

HEADERS = {
    "User-Agent": "PARKNEX-ParkingFinder/1.0 (educational project)"
}

OVERPASS_SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter"
]


def distance_km(lat1, lon1, lat2, lon2):
    earth_radius = 6371

    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )

    return 2 * earth_radius * math.asin(math.sqrt(a))


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/geocode")
def geocode():
    query = request.args.get("q", "").strip()

    if not query:
        return jsonify({"error": "Enter an area or address."}), 400

    if "nagpur" not in query.lower():
        query = query + ", Nagpur, Maharashtra, India"

    # First source: Nominatim
    try:
        response = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "q": query,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "in"
            },
            headers=HEADERS,
            timeout=12
        )

        response.raise_for_status()
        results = response.json()

        if results:
            place = results[0]
            return jsonify({
                "lat": float(place["lat"]),
                "lon": float(place["lon"]),
                "name": place.get("display_name", query)
            })

    except requests.RequestException as error:
        app.logger.warning("Nominatim error: %s", error)

    # Backup source: Photon
    try:
        response = requests.get(
            "https://photon.komoot.io/api/",
            params={
                "q": query,
                "limit": 1,
                "lat": 21.1458,
                "lon": 79.0882
            },
            headers=HEADERS,
            timeout=12
        )

        response.raise_for_status()
        features = response.json().get("features", [])

        if features:
            feature = features[0]
            coordinates = feature["geometry"]["coordinates"]

            return jsonify({
                "lat": float(coordinates[1]),
                "lon": float(coordinates[0]),
                "name": feature["properties"].get("name", query)
            })

    except (requests.RequestException, KeyError, ValueError) as error:
        app.logger.warning("Photon error: %s", error)

    return jsonify({
        "error": "Location not found. Try a nearby landmark or full address."
    }), 404


@app.route("/api/parking")
def parking():
    try:
        lat = float(request.args.get("lat"))
        lon = float(request.args.get("lon"))
        radius = int(request.args.get("radius", 2000))

        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Invalid coordinates")

        radius = max(500, min(radius, 5000))

    except (TypeError, ValueError):
        return jsonify({"error": "Invalid location or radius"}), 400

    query = f"""
    [out:json][timeout:25];
    (
      node(around:{radius},{lat},{lon})["amenity"="parking"];
      way(around:{radius},{lat},{lon})["amenity"="parking"];
      relation(around:{radius},{lat},{lon})["amenity"="parking"];
    );
    out center tags;
    """

    for server in OVERPASS_SERVERS:
        try:
            response = requests.post(
                server,
                data={"data": query},
                headers=HEADERS,
                timeout=35
            )

            response.raise_for_status()
            elements = response.json().get("elements", [])

            spots = []

            for item in elements:
                tags = item.get("tags", {})

                if item["type"] == "node":
                    p_lat = item.get("lat")
                    p_lon = item.get("lon")
                else:
                    center = item.get("center", {})
                    p_lat = center.get("lat")
                    p_lon = center.get("lon")

                if p_lat is None or p_lon is None:
                    continue

                p_lat = float(p_lat)
                p_lon = float(p_lon)

                dist = distance_km(lat, lon, p_lat, p_lon)

                spots.append({
                    "name": tags.get("name", "Mapped Parking"),
                    "lat": p_lat,
                    "lon": p_lon,
                    "distance": round(dist, 2),
                    "access": tags.get("access", "Not specified"),
                    "parking_type": tags.get("parking", "Not specified"),
                    "fee": tags.get("fee", "Not specified")
                })

            spots.sort(key=lambda item: item["distance"])

            return jsonify({
                "parking": spots[:50],
                "count": len(spots),
                "source": "OpenStreetMap",
                "fallback": len(spots) == 0
            })

        except (requests.RequestException, ValueError, KeyError) as error:
            app.logger.warning("Parking server %s failed: %s", server, error)

    # Return a usable response even if parking data servers fail
    return jsonify({
        "parking": [],
        "count": 0,
        "source": None,
        "fallback": True,
        "message": "Parking data is temporarily unavailable."
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)