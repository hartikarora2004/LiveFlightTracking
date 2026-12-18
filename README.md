# India Live Flight Tracker

A live map of planes over India and its international airports.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/hartikarora2004/LiveFlightTracking)

Free hosting steps and limits: see [DEPLOY.md](DEPLOY.md).

## Run it

Needs Python 3 (nothing else to install).

```
python server.py
```

Then open http://localhost:8000 in your browser. The first full scan of India takes about 20 seconds.

## Features

- Live planes over India, coloured by altitude, pointing in their direction of travel
- 37 international airports. Click one to fly into a tilted 3D view with terminal buildings,
  runways, taxiways, aprons and numbered gates.
- Zoomed in, planes become real-size 3D models lifted to their actual altitude; planes on the
  ground show as taxiing or parked (with the gate number when they stop at a known gate).
- Click a plane for:
  - route (from → to), airline, distance flown / left, estimated arrival time
  - aircraft type, manufacturer, registration, owner, country, photo
  - live altitude, speed, heading, climb/descent, squawk, flight phase
- Each airport has an **Arrivals / Departures / On ground** board:
  - Arrivals: flights heading there (with ETA) and landings in the last 3 hours
  - Departures: planes boarding or taxiing to the runway, and flights that just took off
  - On ground: taxiing, boarding, parked at a gate, or parked with the transponder switched off
- Planes on the ground are coloured by status: yellow taxiing, blue boarding, green parked, dark grey signal off.
- Where no receiver can hear planes on the ground (most airports except Delhi, Kolkata, Chennai),
  landings are worked out from the last signal on final approach. Parked planes stay on the map at their
  last known spot for up to 8 hours. This is saved in `activity_cache.json`, so a restart keeps it.
- "3D view" flies a camera to the plane and follows it; "Show whole route" zooms out to the full journey
- Search by flight number, registration or aircraft type (e.g. `IGO`, `VT-`, `B788`)

## Data sources (all free, no keys)

| What | Source |
|---|---|
| Live positions | adsb.fi open data (adsb.lol as backup) |
| Routes & aircraft details | adsbdb.com (hexdb.io as backup) |
| Aircraft photos | planespotters.net |
| 3D map, buildings, gates | OpenFreeMap (OpenStreetMap data) |
| Extra parking stands | OpenStreetMap via Overpass (cached in `stands_cache.json`) |

## How it works

- `server.py` scans 16 regions covering India, one every ~1.2 s, using the free
  adsb.fi open data API (with adsb.lol as a backup), and keeps the latest position of each plane.
- `index.html` asks the server for planes every 5 seconds and moves each plane smoothly
  in between based on its speed and heading.
- Map: OpenStreetMap tiles via Leaflet.

## Limits

- Data comes from volunteer receivers, so planes far from any receiver may be missing.
- adsb.fi data is for personal, non-commercial use and must be credited.
- Routes come from a crowd-maintained database and can be out of date; the app warns you
  when a route doesn't match where the plane actually is.
- Planes on the ground only appear where a receiver is close to the airport
  (e.g. Delhi, Kolkata, Chennai currently; Bengaluru often has none).
- Buildings are simple 3D blocks from OpenStreetMap, not detailed models.
