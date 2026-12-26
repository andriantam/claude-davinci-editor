"""Draw map: turns, timing, camera and honesty checks, on a small made-up town. Needs numpy, OpenCV and Pillow. No network, no Blender."""
import contextlib, io, json, math, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "draw-map" / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import numpy as np
    import fetch, map as drawmap, overlay, prep
except ImportError as e: raise unittest.SkipTest(f"draw map needs {e.name}")

LAT, LON = 3.15, 101.6
K = 111319.5 * math.cos(math.radians(LAT))


def ll(x, y): return [LON + x / K, LAT + y / 110574]


def town(d, corners, kinds, buildings=(), **extra):
    """Straight roads through the corners (metres), one step for each."""
    d = Path(d); (d / "data").mkdir(); geo, steps = [], []
    for i, (a, b) in enumerate(zip(corners, corners[1:])):
        L = math.dist(a, b); geo += [ll(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in np.arange(0, 1, 10 / L)]
        steps.append(dict(distance=L, duration=L / 12, name=f"Road {i}", maneuver=dict(type=kinds[i][0], modifier=kinds[i][1])))
    geo.append(ll(*corners[-1])); steps.append(dict(distance=0, duration=0, name="", maneuver=dict(type="arrive"))); L = sum(s["distance"] for s in steps)
    (d / "data/route.json").write_text(json.dumps(dict(code="Ok", routes=[dict(distance=L, duration=L / 12, geometry=dict(coordinates=geo), legs=[dict(steps=steps)])])))
    p = lambda *q: [dict(lon=x, lat=y) for x, y in (ll(*c) for c in q)]
    (d / "data/osm.json").write_text(json.dumps(dict(elements=[dict(type="way", tags=dict(highway="primary", bridge="yes", layer="1"), geometry=p(corners[0], corners[1]))])))
    (d / "data/buildings.json").write_text(json.dumps(dict(elements=[dict(type="way", tags={"height": str(h)}, geometry=p((x, y), (x + 40, y), (x + 40, y + 40), (x, y + 40), (x, y))) for x, y, h in buildings])))
    c = {"from": dict(name="A", at=ll(*corners[0])[::-1]), "to": dict(name="B", at=ll(*corners[-1])[::-1]), "show": dict(km=round(L / 1000, 1), min=9), "source": "test"} | extra
    return c, prep.Plan(c, d / "data")


TURNS = [(0, 0), (0, 1500), (1500, 1500), (1500, 3000)]
KINDS = [("depart", ""), ("turn", "right"), ("turn", "left")]


class DrawMap(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup); self.d = self.t.name

    def test_turns_follow_the_road(self):
        c, p = town(self.d, TURNS, KINDS); self.assertEqual([t["big"] for t in p.turns], ["Turn right", "Turn left"]); self.assertAlmostEqual(p.turns[0]["at"], 1500, delta=15); self.assertEqual(p.turns[0]["small"], "Road 1"); self.assertLess(p.moved, 6)

    def test_two_halves_make_one_u_turn(self):
        c, p = town(self.d, [(0, 0), (0, 900), (-20, 900), (-20, -900)], [("depart", ""), ("turn", "left"), ("turn", "left")]); self.assertEqual([t["big"] for t in p.turns], ["Make a U-turn"])

    def test_turns_can_be_reworded_and_dropped(self):
        c, p = town(self.d, TURNS, KINDS, turns={"0": {"small": "By the park"}, "1": False}); self.assertEqual([t["small"] for t in p.turns], ["By the park"])
        with self.assertRaises(ValueError): prep.Plan(c | {"turns": {"7": False}}, Path(self.d) / "data")

    def test_car_never_reverses_and_arrives(self):
        c, p = town(self.d, TURNS, KINDS); self.assertGreaterEqual(np.diff(p.d).min(), -1e-9); self.assertAlmostEqual(p.d[-1] * 100, 4500, delta=1); self.assertAlmostEqual(p.share[-1], 1, 3)

    def test_car_stays_clear_of_the_panels(self):
        c, p = town(self.d, TURNS, KINDS); k = (p.t > p.go) & (p.t < p.end); x, y = p.car_xy[k].T; self.assertGreater(x.min(), .12); self.assertLess(x.max(), .88); self.assertGreater(y.min(), .27); self.assertLess(y.max(), .67)

    def test_close_shows_the_whole_route(self):
        for canvas in ([1080, 1920], [1920, 1080]):
            with self.subTest(canvas=canvas), tempfile.TemporaryDirectory() as d:
                c, p = town(d, TURNS, KINDS, canvas=canvas); s = p.screen(p.rt[::50], p.eye[-1], p.fw[-1]); self.assertGreater(s.min(), .1); self.assertLess(s.max(), .95)

    def test_nothing_hides_the_route(self):
        c, p = town(self.d, TURNS, KINDS, buildings=[(-20, 700, 90), (30, 700, 90), (700, 300, 90)]); p.write(); h = [b["h"] for b in json.loads((Path(self.d) / "data/map.json").read_text())["b"]]; self.assertEqual(len(h), 2); self.assertLess(min(h), .35); self.assertAlmostEqual(max(h), .9)

    def test_route_climbs_its_bridge(self):
        c, p = town(self.d, TURNS, KINDS); p.write(); z = json.loads((Path(self.d) / "data/path.json").read_text())["rz"]; self.assertGreater(z[len(z) // 6], .06); self.assertLess(z[-1], .001)

    def test_wrong_distance_is_refused(self):
        c, p = town(self.d, TURNS, KINDS)
        with contextlib.redirect_stdout(io.StringIO()): self.assertTrue(drawmap.report(c, p)); self.assertFalse(drawmap.report(c | {"show": dict(km=3, min=5)}, p))

    def test_figures_need_a_source(self):
        c, p = town(self.d, TURNS, KINDS); f = Path(self.d) / "map.json"
        for gone in ("show", "source", "to"):
            f.write_text(json.dumps({k: v for k, v in c.items() if k != gone}))
            with self.subTest(gone=gone), self.assertRaises(fetch.MapError): drawmap.load(f)

    def test_old_film_is_noticed(self):
        c, p = town(self.d, TURNS, KINDS); self.assertNotEqual(drawmap.stamp(c, p), drawmap.stamp(c | {"show": dict(km=4.6, min=9)}, p))

    def test_credit_is_always_there(self): self.assertIn("OpenStreetMap", overlay.CREDIT); self.assertIn("OpenStreetMap", (SCRIPTS / "overlay.py").read_text())


if __name__ == "__main__": unittest.main()
