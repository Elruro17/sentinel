from datetime import datetime, timezone, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo
import httpx
from bs4 import BeautifulSoup

IGC_URL = "https://sismosgeociencias.up.ac.pa/"
USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

def parse_igc(html):
    table = BeautifulSoup(html, "html.parser").find("table")
    if table is None:
        raise ValueError("IGC table missing; source format may have changed")
    events = []
    for row in table.find_all("tr"):
        cells = [c.get_text(strip=True) for c in row.find_all("td")]
        if not cells:
            continue
        if len(cells) < 8:
            raise ValueError("Incomplete IGC row")
        status, date, time, lat, lon, depth, mag, place = cells[:8]
        stamp = datetime.strptime(f"{date} {time}", "%Y-%m-%d %I:%M:%S%p").replace(tzinfo=ZoneInfo("America/Panama")).astimezone(timezone.utc)
        # IGC does not publish stable IDs. Origin time is the identity so revisions update coordinates.
        identity = sha256(stamp.isoformat().encode()).hexdigest()[:24]
        events.append(dict(id=f"igc:{identity}", timestamp=stamp.isoformat(), latitude=float(lat), longitude=float(lon), depth=float(depth.removesuffix("km")), magnitude=float(mag), source_id="igc", status="reviewed" if status == "REVISADO" else "preliminary", place=place, url=IGC_URL))
    if not events:
        raise ValueError("IGC table contains no events")
    return events

def parse_usgs(data):
    events = []
    for f in data["features"]:
        p = f["properties"]
        lon, lat, depth = f["geometry"]["coordinates"]
        if p.get("mag") is None:
            continue
        events.append(dict(id=f"usgs:{f['id']}", timestamp=datetime.fromtimestamp(p["time"]/1000, timezone.utc).isoformat(), latitude=lat, longitude=lon, depth=depth, magnitude=p["mag"], magnitude_type=p.get("magType"), horizontal_error_km=p.get("horizontalError"), depth_error_km=p.get("depthError"), magnitude_error=p.get("magError"), source_id="usgs", status=p.get("status", "automatic"), place=p.get("place") or "", url=p.get("url") or USGS_URL))
    return events

def fetch_events(source):
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "Sentinel/0.1 seismic observation dashboard"}) as client:
        if source == "igc":
            response = client.get(IGC_URL)
            response.raise_for_status()
            return parse_igc(response.text)
        response = client.get(USGS_URL, params=dict(format="geojson", starttime=(datetime.now(timezone.utc)-timedelta(days=30)).date().isoformat(), minlatitude=5, maxlatitude=12, minlongitude=-85, maxlongitude=-76, orderby="time", limit=2000))
        response.raise_for_status()
        return parse_usgs(response.json())
