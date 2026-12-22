"""Prepare the float32 buffers shared with Bob's OptiX renderer.

Scene defaults, framing and studio lighting follow Bob src/lang.rt and
src/render.rt at f79d5310. See ../../LICENSE.
"""

import math

import numpy as np


def _unit(v):
    length = np.linalg.norm(v)
    if not np.isfinite(length) or length < 1e-15:
        raise ValueError("Expected a nonzero, finite direction")
    return np.asarray(v) / length


def _sat(x):
    return min(max(x, 0.0), 1.0)


def _normals(vertices, normals, ids, materials):
    """Append opposite-face normals, indexed by each triangle's barycentrics."""
    out = np.zeros((len(vertices) * 2, 3), dtype=np.float32)
    out[: len(vertices)] = normals
    rounded = np.flatnonzero(materials[ids, 1, 3] > 0)
    if not rounded.size:
        return out

    triangles = vertices.reshape(-1, 3, 3)[rounded]
    # Bob splits vertices for GLB. Rejoin exact position matches inside each
    # part, normalizing signed zero before comparing the raw float32 triples.
    triangles[triangles == 0] = 0
    positions = triangles.reshape(-1, 3).view("V12").ravel()
    indices = np.unique(positions, return_inverse=True)[1].astype(np.uint64).reshape(-1, 3)
    a = indices[:, [1, 2, 0]]
    b = indices[:, [2, 0, 1]]
    edges = ((np.minimum(a, b) << 32) | np.maximum(a, b)).ravel()
    order = np.argsort(edges)
    sorted_edges = edges[order]
    same = sorted_edges[1:] == sorted_edges[:-1]
    pair = np.flatnonzero(same & ~np.r_[False, same[:-1]] & ~np.r_[same[1:], False])
    left, right = order[pair], order[pair + 1]
    f = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    f /= np.maximum(np.linalg.norm(f, axis=1, keepdims=True), 1e-30)
    i, j = left // 3, right // 3
    hard = (ids[rounded[i]] == ids[rounded[j]]) & (
        np.einsum("ij,ij->i", f[i], f[j]) < math.cos(math.radians(35))
    )
    opposite = out[len(vertices) :].reshape(-1, 3, 3)
    opposite[rounded[i[hard]], left[hard] % 3] = f[j[hard]]
    opposite[rounded[j[hard]], right[hard] % 3] = f[i[hard]]
    return out


def _materials(items, default_round):
    result = np.zeros((len(items), 4, 4), dtype=np.float32)
    for m, rows in zip(items, result):
        pbr = m.get("pbrMetallicRoughness", {})
        ext = m.get("extensions", {})
        color = pbr.get("baseColorFactor", (0.8, 0.8, 0.8, 1))
        glow = np.asarray(m.get("emissiveFactor", (0, 0, 0)))
        glow = glow * ext.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1)
        transmission = ext.get("KHR_materials_transmission", {}).get("transmissionFactor", 0)
        ior = ext.get("KHR_materials_ior", {}).get("ior", 1.45)
        coat = ext.get("KHR_materials_clearcoat", {})
        sheen = ext.get("KHR_materials_sheen", {}).get("sheenColorFactor", (0, 0, 0))
        radius = m.get("round", 0)
        rows[0] = *color[:3], _sat(pbr.get("metallicFactor", 0))
        rows[1] = (
            max(0.02, _sat(pbr.get("roughnessFactor", 0.5))),
            _sat(transmission),
            max(1.0001, ior),
            radius if radius > 0 else max(0, default_round),
        )
        rows[2] = *glow, _sat(color[3] if len(color) > 3 else 1)
        rows[3] = (
            _sat(coat.get("clearcoatFactor", 0)),
            _sat(coat.get("clearcoatRoughnessFactor", 0.05)),
            _sat(max(sheen) / max(1e-9, max(color[:3]))),
            0,
        )
    return result


def _camera(scene, camera, settings, center, radius, aspect):
    fov = float(camera.get("fov", 40))
    if not 0 < fov < 180:
        raise ValueError("Camera field of view must be between 0 and 180 degrees")
    slope = math.tan(math.radians(fov / 2))
    if camera:
        eye = np.asarray(camera.get("at", (4.0, -6.0, 4.0)))
        target = np.asarray(camera.get("look", (0.0, 0.0, 0.0)))
    else:
        directions = {
            "front": (0, -1, 0),
            "back": (0, 1, 0),
            "right": (1, 0, 0),
            "left": (-1, 0, 0),
            "top": (0, -0.001, 1),
        }
        direction = _unit(directions.get(settings.get("view"), (1, -1.35, 0.95)))
        fit = math.atan(slope * min(1, aspect))
        target = center
        eye = center + direction * (radius * 1.08 / math.sin(fit))
    forward = _unit(target - eye)
    right = np.cross(forward, (0, 0, 1))
    right = _unit(right) if np.linalg.norm(right) > 1e-6 else np.array([1.0, 0.0, 0.0])
    focus = camera.get("focus", 0)
    scene[0] = *eye, slope
    scene[1] = *forward, max(0, camera.get("aperture", 0))
    scene[2] = *right, focus if focus > 0 else np.linalg.norm(target - eye)
    scene[3] = *_unit(np.cross(right, forward)), radius * 1.1 if camera.get("ortho") else 0


def _studio(center, r):
    rig = [
        ((-2.2, -2.6, 2.8), 110, 2.0, (1, 0.97, 0.92)),
        ((3.0, -1.6, 1.2), 5, 2.0, (0.88, 0.93, 1.0)),
        ((0.6, 3.0, 2.4), 40, 1.6, (1.0, 1.0, 1.0)),
    ]
    return [
        {
            "kind": "area",
            "at": center + r * np.asarray(offset),
            "look": center,
            "power": power * r * r,
            "size": size * r,
            "color": color,
        }
        for offset, power, size, color in rig
    ]


def _lights(items):
    result = np.empty((len(items), 4, 4), dtype=np.float32)
    for spec, rows in zip(items, result):
        name = spec.get("kind", "point")
        kind = {"area": 1, "spot": 2, "sun": 3, "directional": 3}.get(name, 0)
        pos = np.asarray(spec.get("at", (3.0, -3.0, 5.0)))
        direction = (
            np.asarray(spec["look"]) - pos if "look" in spec else spec.get("dir", (-0.3, 0.4, -1.0))
        )
        power = spec.get("strength", spec.get("power", 3 if name == "sun" else 800))
        radius = max(0, spec.get("radius", 0.5 if name == "sun" else 0.1))
        angle = math.radians(spec.get("angle", 45) / 2)
        inner = angle * (1 - _sat(spec.get("blend", 0.15)))
        sun_cos = math.cos(math.radians(min(180, radius) / 2)) if kind == 3 else 1
        rows[0] = *pos, kind
        size = bool(spec.get("camera", False)) if kind == 3 else max(1e-6, spec.get("size", 1))
        rows[1] = *_unit(direction), size
        rows[2] = *spec.get("color", (1, 1, 1)), max(0, power)
        rows[3] = radius, math.cos(angle), math.cos(inner), sun_cos
    return result


def prepare(data, width, height):
    """Return packed normals, materials, lights, scene and new warnings."""
    vertices = np.ascontiguousarray(data["vertices"], np.float32)
    ids = np.asarray(data["ids"]).reshape(-1)
    if not len(ids) or vertices.shape != (3 * len(ids), 3) or not np.isfinite(vertices).all():
        raise ValueError("Bob scene needs finite triangle positions and one material ID per face")
    if ids.min() < 0 or ids.max() >= len(data["materials"]):
        raise ValueError("Invalid triangle material ID")
    lo, hi = vertices.min(axis=0).astype(float), vertices.max(axis=0).astype(float)
    center = 0.5 * (lo + hi)
    radius = max(0.001, np.linalg.norm(hi - lo) / 2)
    settings = data.get("render", {})
    world = data.get("world", {})
    ground = data.get("ground", {})
    items = list(data.get("lights", []))
    scene = np.zeros((12, 4), dtype=np.float32)
    _camera(scene, data.get("camera", {}), settings, center, radius, width / height)
    sun = world.get("sun_strength", 3 if "sun" in world or world.get("physical", 0) > 0 else 0)
    strength = world.get("strength", 1.0)
    own = bool(items)
    sunny = any(i.get("kind") in ("sun", "directional") for i in items)
    if not world and (settings.get("studio") or not sunny):
        # Bob's grey studio, brighter with lamps of the script's own.
        low = (0.6,) * 3 if own else (0.43, 0.43, 0.44)
        world = {"top": (0.25 if own else 0.03,) * 3, "horizon": low, "bottom": low}
    if settings.get("studio") or (not own and not data.get("world")):
        items.extend(_studio(center, max(radius, 0.1)))
    if sun > 0:
        items.append(
            {
                "kind": "sun",
                "dir": -_unit(world.get("sun", (0.4, -0.5, 0.75))),
                "color": world.get("sun_color", (1.0, 0.95, 0.88)),
                "power": sun,
                "radius": world.get("sun_size", 2),
                "camera": True,
            }
        )
    scene[4] = *world.get("top", world.get("color", (0.35, 0.5, 0.85))), strength
    scene[5] = (
        *world.get("horizon", world.get("color", (0.85, 0.88, 0.95))),
        bool(settings.get("ground", True)),
    )
    scene[6] = *world.get("bottom", world.get("color", (0.25, 0.23, 0.22))), lo[2]
    scene[7] = (
        *ground.get("color", (0.6, 0.6, 0.62))[:3],
        max(0.02, _sat(ground.get("roughness", 0.6))),
    )
    scene[8] = 1e-5, max(0, settings.get("clamp", 10)), _sat(ground.get("metallic", 0)), 0

    warnings = []
    if world.get("hdri") or world.get("physical", 0) > 0:
        warnings.append("GPU uses a gradient sky in place of HDRI or physical sky lighting.")
    if world.get("fog", 0) > 0 or np.any(world.get("glow", 0)):
        warnings.append("GPU omits atmospheric fog and horizon glow.")
    auto_bloom = settings.get("bloom", -1) < 0 and sun <= 0 and max(scene[5, :3]) * strength < 0.2
    if settings.get("bloom", -1) > 0 or auto_bloom or settings.get("lens", 0) > 0:
        warnings.append("GPU omits bloom and simulated lens imperfections.")
    materials = _materials(data["materials"], settings.get("round", 0))
    scene[9, 0] = np.any(materials[:, 1, 1] > 0) or np.any(materials[:, 2, 3] < 1)
    normals = _normals(vertices, data["normals"], ids, materials)
    lights = _lights(items)
    if not all(np.isfinite(x).all() for x in (normals, materials, lights, scene)):
        raise ValueError("Nonfinite scene data is not supported")
    return normals, materials, lights, scene, warnings
