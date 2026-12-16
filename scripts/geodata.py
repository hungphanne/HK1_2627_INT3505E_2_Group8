"""Prepare OSM snapshots and import the catalog into an isolated Geo demo."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import unicodedata
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/data-design/danang_snapshot.json"
CATEGORIES = {
    "food": {"restaurant", "cafe", "fast_food", "food_court", "bar", "pub", "nightclub", "bakery"},
    "transport": {"station", "halt", "tram_stop", "bus_station", "ferry_terminal", "bus_stop"},
    "entertainment": {"park", "garden", "museum", "attraction", "gallery", "zoo", "theme_park", "theatre", "cinema"},
}
TYPE_TAGS = ("amenity", "tourism", "leisure", "railway", "public_transport", "highway", "shop")


def clean(value):
    return " ".join(unicodedata.normalize("NFC", value or "").split())


def records(path, hotels):
    from shapely.geometry import shape
    from shapely.validation import make_valid

    rows = []
    for feature in json.loads(path.read_text(encoding="utf-8"))["features"]:
        tags = feature["properties"]
        name = clean(tags.get("name"))
        if not name or (hotels and tags.get("tourism") != "hotel"):
            continue
        kind, category = "hotel", None
        if not hotels:
            category, kind = next(((cat, tags[k]) for k in TYPE_TAGS if k in tags
                                   for cat, allowed in CATEGORIES.items() if tags[k] in allowed), (None, None))
            if category is None:
                continue
        obj_type, obj_id = tags["@type"], tags["@id"]
        geom = make_valid(shape(feature["geometry"]))
        if geom.is_empty:
            continue
        point = geom.interpolate(0.5, normalized=True) if geom.geom_type == "LineString" else geom.representative_point()
        lon, lat = round(point.x, 6), round(point.y, 6)
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            continue
        address = clean(tags.get("addr:full")) or clean(" ".join(
            tags.get(k, "") for k in ("addr:housenumber", "addr:street", "addr:place")))
        row = dict(name=name, latitude=lat, longitude=lon, osm_type=obj_type, osm_id=obj_id,
                   osm_version=tags.get("@version"), osm_timestamp=tags.get("@timestamp"),
                   geometry=geom.geom_type, kind=kind,
                   tags={k: v for k, v in tags.items() if k in (*TYPE_TAGS, "name") or k.startswith("addr:")})
        if address:
            row["address"] = address
        if category:
            row.update(category=category, provider_id=f"osm-snapshot-{kind}-{obj_type}-{obj_id}")
        rows.append(row)
    # Prefer a mapped area, then a named point. Preserve the IDs of merged representations.
    priority = {"Polygon": 0, "MultiPolygon": 0, "Point": 1}
    by_id, by_name, selected = {}, {}, []
    for row in sorted(rows, key=lambda r: (priority.get(r["geometry"], 2), not r.get("address"),
                                          r["osm_type"], r["osm_id"], r["latitude"], r["longitude"])):
        identity = (row["osm_type"], row["osm_id"])
        key = (row["name"].casefold(), row["kind"])
        match = by_id.get(identity)
        if match is None:
            match = next((r for r in by_name.get(key, []) if
                          ((r["latitude"] - row["latitude"]) ** 2 +
                           (r["longitude"] - row["longitude"]) ** 2) <= 0.00027 ** 2), None)
        if match is None:
            match = row
            selected.append(row)
            by_name.setdefault(key, []).append(row)
        elif identity != (match["osm_type"], match["osm_id"]):
            alias = dict(osm_type=identity[0], osm_id=identity[1])
            aliases = match.setdefault("aliases", [])
            if alias not in aliases:
                aliases.append(alias)
        by_id[identity] = match
    return selected


def prepare(args):
    places = records(args.pois, False)
    hotels = []
    for hotel in records(args.hotels, True):
        if not hotel.get("address") or len(hotel["name"]) > 180:
            continue
        lat, lon = hotel["latitude"], hotel["longitude"]
        if not (16.015 <= lat <= 16.105 and 108.18 <= lon <= 108.26):
            continue
        # Select central hotels with nearby coverage across all demo categories.
        if {p["category"] for p in places if (p["latitude"] - lat)**2 +
                (p["longitude"] - lon)**2 < 0.008**2} != set(CATEGORIES):
            continue
        identity = f"https://www.openstreetmap.org/{hotel['osm_type']}/{hotel['osm_id']}"
        hotel["id"] = str(uuid5(NAMESPACE_URL, identity))
        hotel["city"] = "Đà Nẵng"
        hotel["rooms"] = [
            dict(id=str(uuid5(NAMESPACE_URL, f"{identity}/demo-room/{code}")),
                 name=name, capacity=capacity, price_per_night_vnd=price)
            for code, name, capacity, price in [
                ("standard", "Standard", 2, 850000), ("family", "Family", 4, 1450000)]
        ]
        hotels.append(hotel)
    if not hotels or not places:
        raise SystemExit("Snapshot is empty")
    payload = dict(metadata=dict(snapshot_utc=args.snapshot, license="ODbL",
                                 attribution="© OpenStreetMap contributors",
                                 source="https://download.geofabrik.de/asia/vietnam.html",
                                 hashes={p.name: hashlib.file_digest(p.open("rb"), "sha256").hexdigest()
                                         for p in (args.hotels, args.pois)}),
                   hotels=hotels, places=places)
    DATA.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"hotels={len(hotels)} rooms={2 * len(hotels)} places={len(places)}")


def sql_value(value):
    return "'" + str(value).replace("'", "''") + "'"


def import_catalog(args):
    hotels = json.loads(DATA.read_text(encoding="utf-8"))["hotels"]
    sql = ["BEGIN", "SET LOCAL standard_conforming_strings = on"]
    for hotel in hotels:
        values = [hotel[k] for k in ("id", "name", "city", "address", "latitude", "longitude")]
        sql.append("INSERT INTO hotel.hotels(id,name,city,address,latitude,longitude) VALUES ("
                   + ",".join(map(sql_value, values)) + ") ON CONFLICT (id) DO NOTHING")
        for room in hotel["rooms"]:
            values = [room["id"], hotel["id"], room["name"], room["capacity"], room["price_per_night_vnd"]]
            sql.append("INSERT INTO hotel.rooms(id,hotel_id,name,capacity,price_per_night_vnd) VALUES ("
                       + ",".join(map(sql_value, values)) + ") ON CONFLICT (id) DO NOTHING")
    sql.append("ROLLBACK" if args.dry_run else "COMMIT")
    if not args.project.startswith("hotelgenie-geo-") or args.project == "hotelgenie-geo-":
        raise SystemExit("Use an isolated hotelgenie-geo-* project")
    result = subprocess.run(
        ["docker", "compose", "--env-file", args.env_file, "-p", args.project,
         "exec", "-T", "postgres", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
         "-U", "postgres", "-d", "hotelgenie"],
        input=(";\n".join(sql) + ";\n").encode("utf-8"), capture_output=True, check=False, cwd=ROOT)
    if result.returncode:
        raise SystemExit(result.stderr.decode("utf-8", errors="replace"))
    print(f"{'dry-run rollback' if args.dry_run else 'commit'}: inserted/would insert "
          f"{result.stdout.count(b'INSERT 0 1')} rows, existing {result.stdout.count(b'INSERT 0 0')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("hotels", type=Path)
    prep.add_argument("pois", type=Path)
    prep.add_argument("--snapshot", required=True)
    prep.set_defaults(run=prepare)
    importer = commands.add_parser("import")
    importer.add_argument("--project", required=True)
    importer.add_argument("--env-file", required=True)
    importer.add_argument("--dry-run", action="store_true")
    importer.set_defaults(run=import_catalog)
    options = parser.parse_args()
    options.run(options)
