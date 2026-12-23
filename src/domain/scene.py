"""B. Validate a scene before any of its fields reach display controls."""

import math
from platform_core.models import Problem


def check_scene(s, scene, contact_count):
    def check(ok):
        if not ok:
            raise Problem("模型视图格式无效，请重新导出。")

    def integer(value, lo, hi):
        return type(value) is int and lo <= value <= hi

    def vector(v, n):
        return isinstance(v, list) and len(v) == n

    check(
        type(scene) is dict
        and set(scene)
        == {"layers", "cursor", "camera", "section", "active", "compare", "contact", "showContacts"}
    )
    cursor = scene["cursor"]
    check(
        vector(cursor, 3)
        and all(integer(x, 0, n - 1) for x, n in zip(cursor, s.volume.geometry.shape))
    )
    camera = scene["camera"]
    check(
        vector(camera, 3)
        and all(
            type(v) in (float, int) and lo <= v <= hi and math.isfinite(v)
            for v, (lo, hi) in zip(camera, [(0, 360), (-90, 90), (0.6, 3)])
        )
    )
    check(integer(scene["section"], -3, 3))
    check(type(scene["showContacts"]) is bool and integer(scene["contact"], 0, contact_count))
    check(not scene["showContacts"] or contact_count > 0)
    check(scene["showContacts"] or not scene["contact"])
    layers = scene["layers"]
    check(isinstance(layers, list) and 1 <= len(layers) <= 6)
    numbers = []
    for layer in layers:
        check(vector(layer, 4))
        n, color, alpha, shown = layer
        check(integer(n, 1, len(s.regions)) and n not in numbers)
        check(vector(color, 3) and all(integer(x, 0, 255) for x in color))
        check(integer(alpha, 1, 100) and type(shown) is bool)
        numbers.append(n)
    check(type(scene["active"]) is int and scene["active"] in numbers)
    check(type(scene["compare"]) is int and scene["compare"] != scene["active"])
    check(scene["compare"] in numbers if len(numbers) > 1 else scene["compare"] == 0)
    return tuple(numbers)
