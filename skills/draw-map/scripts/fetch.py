"""Real road, building, water and rail shapes (OpenStreetMap) and the driving route (OSRM). Kept in data/, fetched once."""
import json, math, subprocess, time
from pathlib import Path

ROUTER = "https://router.project-osrm.org/route/v1/driving/"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
AGENT = "draw-map/1.0"                      # a plain client name: never put a person or project here


class MapError(Exception): pass


def curl(*a, out):
    r = subprocess.run(["curl", "-sS", "-m", "90", "-A", AGENT, *a, "-o", str(out), "-w", "%{http_code}"], capture_output=True, text=True)
    return r.stdout.strip() == "200" and out.exists() and out.read_bytes()[:1] == b"{"


def route(cfg, data):
    pts = [cfg["from"]["at"], *cfg.get("via", []), cfg["to"]["at"]]; f = data / "route.json"
    if not curl(ROUTER + ";".join(f"{lon},{lat}" for lat, lon in pts) + "?overview=full&geometries=geojson&steps=true&annotations=duration,distance", out=f): f.unlink(missing_ok=True); raise MapError("the route service did not answer: try again in a minute")
    d = json.loads(f.read_text())
    if d.get("code") != "Ok": raise MapError(f"no driving route: {d.get('message', d.get('code'))}")
    for w, p in zip(d["waypoints"], pts):
        if w["distance"] > 250: print(f"note: nearest road to {p} is {w['distance']:.0f} m away. Is the point right?")
    return d["routes"][0]


def overpass(q, out):
    tmp = out.with_suffix(".txt"); tmp.write_text(q)
    try:
        for k in range(4):
            if curl("--data-urlencode", f"data@{tmp}", OVERPASS[k % 2], out=out) and '"remark": "runtime error' not in out.read_text()[-600:]: return
            time.sleep(4 * (k + 1))
    finally: tmp.unlink()
    out.unlink(missing_ok=True); raise MapError("the map data service did not answer: try again in a minute")


def shapes(r, data, wide):
    c = r["geometry"]["coordinates"]; lo, la = [p[0] for p in c], [p[1] for p in c]; margin = 2.6 + (.8 if wide else .15) * max((max(la) - min(la)) * 110.6, (max(lo) - min(lo)) * 111.3); dy = margin / 110.6; dx = margin / (111.3 * math.cos(math.radians(la[0])))
    box = f"{min(la) - dy:.5f},{min(lo) - dx:.5f},{max(la) + dy:.5f},{max(lo) + dx:.5f}"; km = max((max(la) - min(la)) * 110.6, (max(lo) - min(lo)) * 111.3 * math.cos(math.radians(la[0])))
    if km > 30: raise MapError(f"the route spans {km:.0f} km. This draws up to about 30 km: use a simpler map, or show the last part")
    step = max(1, len(c) // 60); near = ",".join(f"{p[1]:.5f},{p[0]:.5f}" for p in c[::step] + [c[-1]]); big = km > 9; small = f"(around:1100,{near})" if big else ""
    overpass(f"""[out:json][timeout:80][bbox:{box}];(
way[highway~"^(motorway|trunk|primary|secondary|tertiary|.*_link)$"];way{small}[highway~"^(residential|unclassified|living_street|service)$"];
way[railway~"^(rail|light_rail|subway|monorail)$"];way[aeroway];way[natural=water];way[waterway~"river|canal"];way[landuse~"forest|grass|industrial|recreation_ground|residential|commercial|retail"];
way[leisure~"park|golf_course"];way[natural=wood];relation[natural=water];relation[landuse=forest];relation[natural=wood];);out geom;""", data / "osm.json")
    overpass(f"[out:json][timeout:80][bbox:{box}];(way{small}[building];relation{small}[building];);out geom;", data / "buildings.json")


def fetch(cfg, data, again=False):
    data.mkdir(parents=True, exist_ok=True); w, h = cfg.get("canvas", [1080, 1920]); wide = w > h; key = json.dumps([wide, cfg["from"]["at"], cfg.get("via", []), cfg["to"]["at"]]); k = data / "key.txt"
    if not again and k.exists() and k.read_text() == key and all((data / f).exists() for f in ("route.json", "osm.json", "buildings.json")): return False
    r = route(cfg, data); shapes(r, data, wide); k.write_text(key); return True
