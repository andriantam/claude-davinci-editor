"""Writes Fusion compositions as text: titles, panels, lines and camera moves that stay editable in DaVinci Resolve.

Only builds strings. Nothing here talks to Resolve, so all of it can be tested without it.

Positions are shares of the frame from the top left, like the skills' own files. Sizes are pixels on the canvas.
Times are frames from the start of the clip the composition sits on. Any number may be a list of keys instead:
[(frame, value), ...], [(frame, value, "out"), ...] for a named curve into that key, or what fit() returns.
"""

from __future__ import annotations

import re
from typing import Any

#         how a move arrives at a key, as the two Bezier handles in shares of the time and of the change
CURVES = {"out": ((0.10, 0.78), (0.34, 1.0)), "in": ((0.66, 0.0), (0.90, 0.22)), "inout": ((0.45, 0.0), (0.55, 1.0)),
          "back": ((0.20, 1.45), (0.55, 1.12)), "soft": ((0.33, 0.0), (0.67, 1.0))}


def num(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def quote(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def rgb(color: str) -> tuple[float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))      # type: ignore[return-value]


def fit(points: list[tuple[float, float]], tolerance: float) -> list[tuple]:
    """Turn a value measured on every frame into a few keys with smooth handles, the way an editor would set them.

    Every frame stays within tolerance. Handles sit a third of the way along, so time stays even.
    """
    def solve(a: int, b: int) -> tuple[float, float, float, int]:
        (fa, va), (fb, vb) = points[a], points[b]
        aa = ab = bb = ar = br = 0.0
        rows = []
        for i in range(a + 1, b):
            u = (points[i][0] - fa) / (fb - fa)
            p, q = 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u)
            rest = points[i][1] - va * (1 - u) ** 3 - vb * u ** 3
            rows.append((p, q, rest, i))
            aa, ab, bb, ar, br = aa + p * p, ab + p * q, bb + q * q, ar + p * rest, br + q * rest
        d = aa * bb - ab * ab
        x, y = ((ar * bb - br * ab) / d, (br * aa - ar * ab) / d) if len(rows) > 1 and abs(d) > 1e-12 else (va + (vb - va) / 3, vb - (vb - va) / 3)
        worst, where = max(((abs(p * x + q * y - rest), i) for p, q, rest, i in rows), default=(0.0, a))
        return x, y, worst, where

    if len(points) < 2 or max(v for _, v in points) - min(v for _, v in points) <= tolerance:
        return [points[0]]
    ends, hands, stack = {0, len(points) - 1}, {}, [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        x, y, worst, where = solve(a, b)
        if worst > tolerance and b - a > 1:
            ends.add(where)
            stack += [(a, where), (where, b)]
        else:
            hands[a, b] = (x, y)
    order, keys = sorted(ends), []
    for n, i in enumerate(order):
        f, v = points[i]
        hand = {}
        if n:
            before = points[order[n - 1]]
            hand["l"] = (f - (f - before[0]) / 3, hands[order[n - 1], i][1])
        if n + 1 < len(order):
            after = points[order[n + 1]]
            hand["r"] = (f + (after[0] - f) / 3, hands[i, order[n + 1]][0])
        keys.append((f, v, hand))
    return keys


def remap(keys: Any, change) -> Any:
    """The same keys with every value, and every handle, passed through change()."""
    if not isinstance(keys, list):
        return change(keys)
    return [(k[0], change(k[1]), *({s: (f, change(v)) for s, (f, v) in c.items()} if isinstance(c, dict) else c for c in k[2:])) for k in keys]


def handles(keys: list[tuple]) -> list[tuple[float, float, tuple | None, tuple | None, bool]]:
    """(frame, value, left handle, right handle, is a straight line) for every key. Handles are places, not distances."""
    keys, rows = sorted(keys, key=lambda k: k[0]), []
    for i, key in enumerate(keys):
        before, after = keys[i - 1] if i else None, keys[i + 1] if i + 1 < len(keys) else None
        own, left, right = key[2] if len(key) > 2 else None, None, None
        curve_out = after[2] if after and len(after) > 2 else None
        if before:
            (_, _), (tx, ty) = CURVES.get(own if isinstance(own, str) else None, ((1 / 3, 1 / 3), (2 / 3, 2 / 3)))
            left = own.get("l") if isinstance(own, dict) and "l" in own else (before[0] + (key[0] - before[0]) * tx, before[1] + (key[1] - before[1]) * ty)
        if after:
            (tx, ty), _ = CURVES.get(curve_out if isinstance(curve_out, str) else None, ((1 / 3, 1 / 3), (2 / 3, 2 / 3)))
            right = own.get("r") if isinstance(own, dict) and "r" in own else (key[0] + (after[0] - key[0]) * tx, key[1] + (after[1] - key[1]) * ty)
        rows.append((key[0], key[1], left, right, not own and not curve_out))
    return rows


def figure(before: str = "", after: str = "", decimals: int = 0, commas: bool = False) -> str:
    """The expression behind a running figure: words before, the number, words after."""
    number = f'string.format("%.{decimals}f", Figure * Grow)'
    if commas and not decimals:
        number = f'{number}:reverse():gsub("(%d%d%d)", "%1,"):reverse():gsub("^,", "")'
    return f":local s = {number}; return Text({quote(before)} .. s .. {quote(after)})"


class Comp:
    """One composition. Each drawing call lays something over what is already there."""

    def __init__(self, width: int, height: int, frames: int, label: str = "Title"):
        self.w, self.h, self.frames, self.label = width, height, max(1, int(frames)), label
        self.tools: list[str] = []
        self.shown: list[str] = []          # controls the editor sees in the Inspector
        self.top: str | None = None
        self.names: set[str] = set()
        self.group = 1

    # ---- pieces
    def name(self, wanted: str) -> str:
        base = re.sub(r"\W", "", wanted) or "Tool"
        base = base if base[0].isalpha() else "T" + base
        name, n = base, 2
        while name in self.names:
            name, n = f"{base}{n}", n + 1
        self.names.add(name)
        return name

    def spline(self, name: str, keys: list[tuple]) -> str:
        name, rows = self.name(name), []
        for frame, value, left, right, straight in handles(keys):
            parts = [num(value)]
            parts += [f"LH = {{ {num(left[0])}, {num(left[1])} }}"] if left else []
            parts += [f"RH = {{ {num(right[0])}, {num(right[1])} }}"] if right else []
            parts += ["Flags = { Linear = true }"] if straight else []
            rows.append(f"[{num(frame)}] = {{ {', '.join(parts)} }}")
        self.tools.append(f"{name} = BezierSpline {{ SplineColor = {{ Red = 25, Green = 181, Blue = 232 }}, NameSet = true, KeyFrames = {{ {', '.join(rows)} }} }}")
        return name

    def value(self, owner: str, control: str, value: Any) -> str:
        """One control: a fixed value, keys, or {"expression": "..."}."""
        if isinstance(value, dict) and "expression" in value:
            return f"{control} = Input {{ Expression = {quote(value['expression'])} }}"
        if isinstance(value, dict) and "source" in value:
            return f"{control} = Input {{ SourceOp = {quote(value['source'])}, Source = {quote(value.get('output', 'Value'))} }}"
        if isinstance(value, dict) and "raw" in value:
            return f"{control} = Input {{ Value = {value['raw']} }}"
        if isinstance(value, str):
            return f"{control} = Input {{ Value = {quote(value)} }}"
        if isinstance(value, list):
            if len(value) == 1:
                return self.value(owner, control, value[0][1])
            return f'{control} = Input {{ SourceOp = "{self.spline(owner + control, value)}", Source = "Value" }}'
        return f"{control} = Input {{ Value = {num(value)} }}"

    def point(self, owner: str, control: str, x: Any, y: Any) -> str:
        """A position. Fusion counts height from the bottom, so y is turned over here and nowhere else."""
        up = remap(y, lambda v: 1 - v)
        if isinstance(x, list) or isinstance(y, list):
            path = self.name(owner + control + "Path")
            inputs = [self.value(path, "X", x), self.value(path, "Y", up)]
            self.tools.append(f"{path} = XYPath {{ ShowKeyPoints = false, DrawMode = \"ModifyOnly\", NameSet = true, Inputs = {{ {', '.join(inputs)} }} }}")
            return f'{control} = Input {{ SourceOp = "{path}", Source = "Value" }}'
        return f"{control} = Input {{ Value = {{ {num(x)}, {num(up)} }} }}"

    def add(self, kind: str, name: str, inputs: list[str], extra: str = "") -> str:
        n = len(self.tools)
        self.tools.append(f"{name} = {kind} {{ NameSet = true,{extra} Inputs = {{ {', '.join(inputs)} }}, ViewInfo = OperatorInfo {{ Pos = {{ {n * 55}, {(n % 5) * 33} }} }} }}")
        return name

    def show(self, tool: str, source: str, label: str | None = None, group: int | None = None, default: float | None = None) -> None:
        parts = [f'SourceOp = "{tool}"', f'Source = "{source}"']
        parts += [f"Name = {quote(label)}"] if label else []
        parts += [f"ControlGroup = {group}"] if group else []
        parts += [f"Default = {num(default)}"] if default is not None else []
        self.shown.append(f"InstanceInput {{ {', '.join(parts)} }}")

    def over(self, tool: str, name: str = "Merge", opacity: Any = 1.0) -> str:
        if self.top is None and opacity == 1.0:
            self.top = tool
            return tool
        if self.top is None:
            self.top = self.empty()
        merge = self.name(name)
        self.add("Merge", merge, [f'Background = Input {{ SourceOp = "{self.top}", Source = "Output" }}',
                                  f'Foreground = Input {{ SourceOp = "{tool}", Source = "Output" }}',
                                  *([] if opacity == 1.0 else [self.value(merge, "Blend", opacity)]), "PerformDepthMerge = Input { Value = 0 }"])
        self.top = merge
        return merge

    def frame(self) -> list[str]:
        return [f"GlobalOut = Input {{ Value = {self.frames - 1} }}", f"Width = Input {{ Value = {self.w} }}", f"Height = Input {{ Value = {self.h} }}"]

    def empty(self) -> str:
        return self.add("Background", self.name("Canvas"), [*self.frame(), "TopLeftAlpha = Input { Value = 0 }"])

    # ---- things you see
    def text(self, text: Any, x: Any, y: Any, size: Any, font: tuple[str, str], color: str = "#FFFFFF", *, color2: str | None = None,
             align: str = "c", tracking: float = 1.0, letters: dict[str, Any] | None = None, shadow: float = 0.0, depth: float = 0.0,
             opacity: Any = 1.0, angle: Any = 0.0, label: str | None = "Text", spread: float = 1.0) -> str:
        """Real type. `size` is in Fusion's own units (see lettering.py). `letters` makes them arrive one by one."""
        name = self.name(label or "Text")
        at = {"l": -1, "c": 0, "r": 1}[align]
        words = f"{{ Value = StyledText {{ Value = {quote(text)} }} }}" if not isinstance(text, dict) else None
        rows = [*self.frame(), self.point(name, "Center", x, y), self.value(name, "Size", size), self.value(name, "Font", font[0]),
                self.value(name, "Style", font[1]), self.value(name, "CharacterSpacing", tracking), "VerticalTopCenterBottom = Input { Value = 0 }",
                "VerticalJustificationNew = Input { Value = 3 }", f"HorizontalLeftCenterRight = Input {{ Value = {at} }}",
                "HorizontalJustificationNew = Input { Value = 3 }", *[f"{c}1 = Input {{ Value = {num(v)} }}" for c, v in zip(("Red", "Green", "Blue"), rgb(color))]]
        if color2 and color2.lower() != color.lower():
            a, b = rgb(color2), rgb(color)
            rows += ["Type1 = Input { Value = 2 }", "ShadingMappingAngle1 = Input { Value = 90 }",
                     f"ShadingGradient1 = Input {{ Value = Gradient {{ Colors = {{ [0] = {{ {', '.join(map(num, a))}, 1 }}, [1] = {{ {', '.join(map(num, b))}, 1 }} }} }} }}"]
        if angle != 0.0:
            rows.append(self.value(name, "AngleZ", angle))
        if depth:                             # a darker copy just behind: the side of thick letters
            rows += ["Enabled2 = Input { Value = 1 }", 'Name2 = Input { Value = "Depth" }', "ElementShape2 = Input { Value = 0 }", "Position2 = Input { Value = 1 }",
                     *[f"{c}2 = Input {{ Value = {num(v * .38)} }}" for c, v in zip(("Red", "Green", "Blue"), rgb(color2 or color))],
                     f"Offset2 = Input {{ Value = {{ {num(depth * .7 / self.w * spread)}, {num(-depth / self.w * spread)} }} }}", "PriorityBack2 = Input { Value = 1 }"]
        if shadow:
            rows += ["Enabled3 = Input { Value = 1 }", 'Name3 = Input { Value = "Shadow" }', "ElementShape3 = Input { Value = 0 }", "Position3 = Input { Value = 1 }",
                     *[f"{c}3 = Input {{ Value = 0 }}" for c in ("Red", "Green", "Blue")], f"Opacity3 = Input {{ Value = {num(shadow)} }}",
                     "SoftnessX3 = Input { Value = 4 }", "SoftnessY3 = Input { Value = 4 }",
                     f"Offset3 = Input {{ Value = {{ {num(5 / self.w)}, {num(-6 / self.w)} }} }}", "PriorityBack3 = Input { Value = 2 }"]
        if letters and words:
            follow = self.name(name + "Letters")
            inputs = [f"Delay = Input {{ Value = {num(letters.get('delay', 2))} }}", f"Text = Input {words}"]
            for control, keys in letters.get("keys", {}).items():
                if control == "Offset":
                    for n in (1, 2, 3):
                        inputs.append(self.point(follow, f"Offset{n}", [(f, v[0], *c) for f, v, *c in keys], [(f, 1 - v[1], *c) for f, v, *c in keys]))
                else:
                    curve = self.spline(follow + control, keys)
                    for n, share in ((1, 1), (2, 1), (3, shadow)):
                        if n == 1 or (n == 2 and depth) or (n == 3 and shadow):
                            own = curve if share == 1 else self.spline(follow + control + "Shadow", remap(keys, lambda v: v * share))
                            inputs.append(f'{control}{n} = Input {{ SourceOp = "{own}", Source = "Value" }}')
            self.tools.append(f"{follow} = StyledTextFollower {{ NameSet = true, Inputs = {{ {', '.join(inputs)} }} }}")
            rows.append(f'StyledText = Input {{ SourceOp = "{follow}", Source = "StyledText" }}')
            source = (follow, "Text")
        elif words:
            rows.append(f"StyledText = Input {words}")
            source = (name, "StyledText")
        else:
            rows.append(self.value(name, "StyledText", text))
            source = None
        self.add("TextPlus", name, rows)
        if label:
            if source:
                self.show(*source, label)
            self.group += 1
            self.show(name, "Font", f"{label} Font", self.group)
            self.show(name, "Style", None, self.group)
            if not isinstance(size, list):
                self.show(name, "Size", f"{label} Size", default=size)
            if not (isinstance(x, list) or isinstance(y, list)):
                self.show(name, "Center", f"{label} Position")
            self.group += 1
            for c in ("Red", "Green", "Blue"):
                self.show(name, c + "1", f"{label} Color" if c == "Red" else None, self.group)
        self.over(name, opacity=opacity)
        return name

    def count(self, end: float, grow: Any, x: Any, y: Any, size: Any, font: tuple[str, str], *, pattern: str, label: str = "Number", **look: Any) -> str:
        """A figure that runs. The editor changes "Number"; `grow` (0 to 1) carries the running. See figure() for `pattern`."""
        name = self.text({"expression": pattern}, x, y, size, font, label=label, **look)
        control = ('UserControls = ordered() { Figure = { LINKS_Name = "Number", LINKID_DataType = "Number", INPID_InputControl = "ScrewControl", INP_Default = 0, '
                   'INP_MinScale = 0, INP_MaxScale = 1000, INP_MinAllowed = -1000000000, INP_MaxAllowed = 1000000000, ICS_ControlPage = "Text" }, '
                   'Grow = { LINKS_Name = "Running", LINKID_DataType = "Number", INPID_InputControl = "SliderControl", INP_Default = 1, ICS_ControlPage = "Text" } }, ')
        i = next(i for i, t in enumerate(self.tools) if t.startswith(f"{name} = TextPlus"))
        more = f"{self.value(name, 'Figure', end)}, {self.value(name, 'Grow', grow)}, "
        head, body = self.tools[i].split("Inputs = { ", 1)
        self.tools[i] = f"{head}{control}Inputs = {{ {more}{body}"
        at = next((n for n, s in enumerate(self.shown) if f'SourceOp = "{name}"' in s), len(self.shown))
        self.show(name, "Figure", label)
        self.shown.insert(at, self.shown.pop())
        return name

    def fill(self, mask: str, color: str, alpha: Any = 1.0, name: str = "Fill", label: str | None = None) -> str:
        """Colour shown through a mask."""
        r, g, b = rgb(color)
        name = self.name(name)
        self.add("Background", name, [*self.frame(), f'EffectMask = Input {{ SourceOp = "{mask}", Source = "Mask" }}',
                                      *[f"TopLeft{c} = Input {{ Value = {num(v)} }}" for c, v in (("Red", r), ("Green", g), ("Blue", b))]])
        if label:
            self.group += 1
            for c in ("Red", "Green", "Blue"):
                self.show(name, "TopLeft" + c, label if c == "Red" else None, self.group)
        self.over(name, opacity=alpha)
        return name

    def mask_size(self) -> list[str]:
        return [f"MaskWidth = Input {{ Value = {self.w} }}", f"MaskHeight = Input {{ Value = {self.h} }}", "PixelAspect = Input { Value = { 1, 1 } }",
                'ClippingMode = Input { Value = FuID { "None" } }']

    def panel(self, x: Any, y: Any, w: Any, h: Any, color: str, *, radius: float = 0.0, alpha: Any = 1.0, soft: float = 0.0, label: str | None = None) -> str:
        """A rectangle from its middle. x, y, w, h are shares of the frame; radius and soft are pixels."""
        mask = self.name("Shape")
        side = min((w[-1][1] if isinstance(w, list) else w) * self.w, (h[-1][1] if isinstance(h, list) else h) * self.h)
        self.add("RectangleMask", mask, [*self.mask_size(), self.point(mask, "Center", x, y), self.value(mask, "Width", w), self.value(mask, "Height", h),
                                         f"CornerRadius = Input {{ Value = {num(min(1.0, 2 * radius / max(side, 1)))} }}",
                                         *([f"SoftEdge = Input {{ Value = {num(soft / self.w)} }}"] if soft else [])])
        return self.fill(mask, color, alpha, "Panel", label)

    def ring(self, x: Any, y: Any, w: Any, h: Any, color: str, *, border: float = 0.0, alpha: Any = 1.0, start: float = 0.0, length: float = 1.0) -> str:
        """An ellipse: filled, or only its line when border (pixels) is given."""
        mask = self.name("Ring")
        flat = self.h / self.w                # Fusion counts an ellipse's height in shares of the frame's width
        h = remap(h, lambda v: v * flat)
        self.add("EllipseMask", mask, [*self.mask_size(), self.point(mask, "Center", x, y), self.value(mask, "Width", w), self.value(mask, "Height", h),
                                       *([f"BorderWidth = Input {{ Value = {num(border / self.w)} }}", "Solid = Input { Value = 0 }",
                                          f"WritePosition = Input {{ Value = {num(start)} }}", f"WriteLength = Input {{ Value = {num(length)} }}"] if border else [])])
        return self.fill(mask, color, alpha, "RingFill")

    def line(self, points: list[tuple[float, float]], width: float, color: str, *, drawn: Any = 1.0, alpha: Any = 1.0, closed: bool = False,
             x: Any = .5, y: Any = .5, size: Any = 1.0) -> str:
        """A line through points (shares of the frame), or a filled shape when closed. `drawn` 0 to 1 writes it on."""
        mask, last = self.name("Path"), len(points) - 1
        rows = []
        q = [(px - .5, .5 - py) for px, py in points]
        for i, (px, py) in enumerate(q):
            row = f"Linear = true, X = {num(px)}, Y = {num(py)}"
            before = q[i - 1] if i or closed else None
            after = q[(i + 1) % len(q)] if i < last or closed else None
            row += f", LX = {num((before[0] - px) / 3)}, LY = {num((before[1] - py) / 3)}" if before else ""
            row += f", RX = {num((after[0] - px) / 3)}, RY = {num((after[1] - py) / 3)}" if after else ""
            rows.append(f"{{ {row} }}")
        shape = f"Polyline = Input {{ Value = Polyline {{ {'Closed = true, ' if closed else ''}Points = {{ {', '.join(rows)} }} }} }}"
        self.add("PolylineMask", mask, [*self.mask_size(), shape, self.point(mask, "Center", x, y), self.value(mask, "Size", size),
                                        *([] if closed else [f"BorderWidth = Input {{ Value = {num(width / self.w)} }}", "Solid = Input { Value = 0 }",
                                                             self.value(mask, "WriteLength", drawn), "CapStyle = Input { Value = 2 }", "JoinStyle = Input { Value = 1 }"])],
                 ' DrawMode = "ModifyOnly", DrawMode2 = "InsertAndModify",')
        return self.fill(mask, color, alpha, "Line")

    # ---- whole-picture steps
    def clip(self) -> str:
        """The timeline clip this composition sits on."""
        self.top = "MediaIn1"
        self.names.add("MediaIn1")
        self.tools.append('MediaIn1 = Loader { ExtentSet = true, CustomData = { MediaProps = { MEDIA_IS_SOURCE_RES = true } }, Inputs = { ["Gamut.SLogVersion"] = Input { Value = FuID { "SLog2" } } } }')
        return self.top

    def step(self, kind: str, name: str, inputs: list[str]) -> str:
        name = self.name(name)
        self.add(kind, name, [f'Input = Input {{ SourceOp = "{self.top}", Source = "Output" }}', *inputs])
        self.top = name
        return name

    def crop(self, x: int, y: int, w: int, h: int, source: tuple[int, int], out: tuple[int, int]) -> None:
        """Cut a window out of the clip (pixels from the top left) and bring it to `out`."""
        if (x, y, w, h) != (0, 0, *source):
            self.step("Crop", "Window", [f"XOffset = Input {{ Value = {x} }}", f"YOffset = Input {{ Value = {source[1] - y - h} }}", f"XSize = Input {{ Value = {w} }}", f"YSize = Input {{ Value = {h} }}"])
        if (w, h) != out:
            self.step("BetterResize", "Fit", [f"Width = Input {{ Value = {out[0]} }}", f"Height = Input {{ Value = {out[1]} }}", "HiQOnly = Input { Value = 0 }"])

    def move(self, name: str, x: Any, y: Any, size: Any = 1.0, angle: Any = 0.0, pivot: tuple[float, float] = (.5, .5), *, blur: bool = False, mirror: bool = False) -> str:
        """Place, scale and turn the picture so far. Angle is clockwise in degrees."""
        wanted = name
        turn = remap(angle, lambda v: -v)
        rows = [self.point(wanted, "Center", x, y), self.point(wanted, "Pivot", *pivot), self.value(wanted, "Size", size), self.value(wanted, "Angle", turn)]
        rows += ["Edges = Input { Value = 3 }"] if mirror else []
        rows += ["MotionBlur = Input { Value = 1 }", "Quality = Input { Value = 6 }", "ShutterAngle = Input { Value = 220 }"] if blur else []
        return self.step("Transform", wanted, rows)

    def fade(self, keys: Any, name: str = "Fade") -> str:
        return self.step("BrightnessContrast", name, ["Alpha = Input { Value = 1 }", self.value(name, "Gain", keys)])

    def stretch(self, start: int, end: int) -> None:
        """Keep the arrival and the exit as they are when the clip is made longer or shorter."""
        if self.frames - 1 > end > start >= 0:
            name = self.name("Stretch")
            self.tools.append(f'{name} = KeyStretcher {{ NameSet = true, Inputs = {{ Keyframes = Input {{ SourceOp = "{self.top}", Source = "Output" }}, SourceEnd = Input {{ Value = {self.frames - 1} }}, StretchStart = Input {{ Value = {start} }}, StretchEnd = Input {{ Value = {end} }} }} }}')
            self.top = name
            self.stretched = True

    def write(self) -> str:
        """The whole file. Titles are wrapped, so the Inspector shows only the controls that matter."""
        last = self.top or self.empty()
        source = "Result" if last.startswith("Stretch") else "Output"
        if self.shown:
            seen = [f"{'MainInput' if i == 0 else 'Input'}{i + 1} = {x}" for i, x in enumerate(self.shown)]
            outer = self.name(self.label)
            body = (f"{outer} = MacroOperator {{ CtrlWZoom = false, NameSet = true, Inputs = ordered() {{ {', '.join(seen)} }}, "
                    f'Outputs = {{ MainOutput1 = InstanceOutput {{ SourceOp = "{last}", Source = "{source}" }} }}, ViewInfo = GroupInfo {{ Pos = {{ 0, 0 }} }}, '
                    f"Tools = ordered() {{ {', '.join(self.tools)} }} }}")
        else:
            body = ", ".join(self.tools)
        end = f'MediaOut1 = Saver {{ Inputs = {{ Index = Input {{ Value = "0" }}, Input = Input {{ SourceOp = "{last}", Source = "{source}" }} }} }}'
        return f"Composition {{ RenderRange = {{ 0, {self.frames - 1} }}, GlobalRange = {{ 0, {self.frames - 1} }}, HiQ = true, Tools = ordered() {{ {body}, {end} }} }}\n"
