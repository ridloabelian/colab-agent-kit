#!/usr/bin/env python3
"""Fetch OpenStreetMap buildings and optionally build an FPV night city scene inside Blender."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


def parse_overpass_elements(raw: dict[str, Any], bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    nodes: dict[int, tuple[float, float]] = {}
    buildings: list[dict[str, Any]] = []
    explicit_h = 0
    levels_h = 0
    estimated_h = 0

    for el in raw.get("elements", []):
        if el.get("type") == "node":
            nodes[el["id"]] = (float(el["lat"]), float(el["lon"]))

    for el in raw.get("elements", []):
        if el.get("type") != "way":
            continue
        coords = [nodes[nid] for nid in el.get("nodes", []) if nid in nodes]
        if len(coords) < 3:
            continue
        tags = el.get("tags", {})
        height_m, source = estimate_height_m(tags, el["id"])
        if source == "height":
            explicit_h += 1
        elif source == "levels":
            levels_h += 1
        else:
            estimated_h += 1
        buildings.append(
            {
                "id": el["id"],
                "height_m": round(height_m, 2),
                "height_source": source,
                "name": tags.get("name", ""),
                "coords": coords,
            }
        )

    return {
        "bbox": list(bbox),
        "stats": {
            "total_buildings": len(buildings),
            "explicit_height_count": explicit_h,
            "levels_count": levels_h,
            "estimated_count": estimated_h,
        },
        "buildings": buildings,
    }


def fetch_osm_buildings(bbox: tuple[float, float, float, float], timeout: int = 60) -> dict[str, Any]:
    lat_min, lon_min, lat_max, lon_max = bbox
    query = (
        f"[out:json][timeout:{timeout}];\n"
        f"(\n"
        f'  way["building"]({lat_min},{lon_min},{lat_max},{lon_max});\n'
        f");\n"
        f"out body;\n"
        f">;\n"
        f"out skel qt;\n"
    )
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    req = urllib.request.Request(
        OVERPASS_URL,
        data=data,
        headers={"User-Agent": "colab-agent-kit/1.0 (+https://github.com/ridloabelian/colab-agent-kit)"},
    )
    with urllib.request.urlopen(req, timeout=timeout + 10) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    return parse_overpass_elements(raw, bbox)


def estimate_height_m(tags: dict[str, str], way_id: int) -> tuple[float, str]:
    raw_h = tags.get("height", "").strip().lower().replace("m", "").strip()
    if raw_h:
        try:
            val = float(raw_h.split(";")[0])
            if val > 1.0:
                return val, "height"
        except ValueError:
            pass

    raw_lvl = tags.get("building:levels", "").strip()
    if raw_lvl:
        try:
            lvls = float(raw_lvl.split(";")[0])
            if lvls > 0:
                return max(4.0, lvls * 3.3), "levels"
        except ValueError:
            pass

    # Deterministic fallback height between 12m and 48m when OSM lacks tags.
    digest = int(hashlib.sha256(str(way_id).encode("utf-8")).hexdigest()[:4], 16)
    return 12.0 + (digest % 37), "estimated"


def build_blender_scene(osm_data: dict[str, Any], blend_out: Path, frames: int = 144) -> None:
    import bpy
    import bmesh
    from mathutils import Euler, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.fps = 24
    scene.frame_start = 1
    scene.frame_end = frames
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = 0.5

    # Night world lighting
    world = bpy.data.worlds.new("NightWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.015, 0.025, 0.055, 1.0)
        bg.inputs[1].default_value = 0.8

    lat_min, lon_min, lat_max, lon_max = osm_data["bbox"]
    lat0 = 0.5 * (lat_min + lat_max)
    lon0 = 0.5 * (lon_min + lon_max)
    m_per_lat = 111_132.0
    m_per_lon = 111_320.0 * math.cos(math.radians(lat0))

    def to_xy(lat: float, lon: float) -> tuple[float, float]:
        return (lon - lon0) * m_per_lon, (lat - lat0) * m_per_lat

    # Ground plane
    bpy.ops.mesh.primitive_plane_add(size=4000, location=(0, 0, 0))
    ground = bpy.context.active_object
    ground.name = "CityGround"
    gmat = bpy.data.materials.new("AsphaltMat")
    gmat.use_nodes = True
    bsdf = gmat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.03, 0.035, 0.045, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.45
    ground.data.materials.append(gmat)

    # Procedural city block material with emissive window grid
    bmat = bpy.data.materials.new("NightBuildingMat")
    bmat.use_nodes = True
    nt = bmat.node_tree
    bsdf_b = nt.nodes.get("Principled BSDF")
    if bsdf_b:
        bsdf_b.inputs["Base Color"].default_value = (0.08, 0.09, 0.12, 1.0)
        bsdf_b.inputs["Roughness"].default_value = 0.55
        if "Emission Color" in bsdf_b.inputs:
            bsdf_b.inputs["Emission Color"].default_value = (1.0, 0.72, 0.38, 1.0)
            bsdf_b.inputs["Emission Strength"].default_value = 0.35

    collection = bpy.data.collections.new("OSM_Buildings")
    scene.collection.children.link(collection)

    max_h = 60.0
    for idx, bld in enumerate(osm_data["buildings"]):
        pts = [to_xy(lat, lon) for lat, lon in bld["coords"][:-1]]
        if len(pts) < 3:
            continue
        h = float(bld["height_m"])
        max_h = max(max_h, h)

        mesh = bpy.data.meshes.new(f"Building_{idx}")
        bm = bmesh.new()
        verts_bot = [bm.verts.new((x, y, 0.0)) for x, y in pts]
        try:
            face = bm.faces.new(verts_bot)
        except ValueError:
            bm.free()
            continue
        res = bmesh.ops.extrude_face_region(bm, geom=[face])
        extruded_verts = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=extruded_verts, vec=Vector((0.0, 0.0, h)))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()

        obj = bpy.data.objects.new(f"Building_{idx}", mesh)
        obj.data.materials.append(bmat)
        collection.objects.link(obj)

    # Create 4 dynamic FPV camera rigs (16mm ultra-wide, 20-28 deg banking)
    rigs = {
        "FPV_StreetNeon": [
            (1, (-260, -180, 32), (0, -20, 12), 24.0),
            (frames // 2, (-40, -10, 24), (80, 40, 28), -26.0),
            (frames, (240, 140, 85), (360, 220, 40), 20.0),
        ],
        "FPV_DiveGap": [
            (1, (-120, 220, max_h * 1.4), (0, 0, 18), -22.0),
            (frames // 2, (0, 20, max_h * 0.45), (120, -80, 14), 28.0),
            (frames, (180, -190, 22), (280, -260, 20), -18.0),
        ],
        "FPV_HarborSkim": [
            (1, (-320, -260, 14), (0, 0, 24), 16.0),
            (frames // 2, (0, -140, 18), (60, 60, 36), 25.0),
            (frames, (300, -40, 110), (140, 120, 45), -22.0),
        ],
        "FPV_PeakClimb": [
            (1, (80, -240, 28), (0, 0, 45), -24.0),
            (frames // 2, (20, 0, max_h * 0.9), (-40, 120, max_h * 0.8), 26.0),
            (frames, (-160, 240, max_h * 1.7), (0, 0, 20), 0.0),
        ],
    }

    for cam_name, keys in rigs.items():
        cam_data = bpy.data.cameras.new(cam_name)
        cam_data.lens = 16.0
        cam_data.clip_end = 5000.0
        cam_obj = bpy.data.objects.new(cam_name, cam_data)
        scene.collection.objects.link(cam_obj)
        for frame_no, loc, target, bank_deg in keys:
            cam_obj.location = Vector(loc)
            direction = Vector(target) - Vector(loc)
            rot = direction.to_track_quat("-Z", "Y").to_euler()
            rot.rotate_axis("Z", math.radians(bank_deg))
            cam_obj.rotation_euler = Euler(rot, "XYZ")
            cam_obj.keyframe_insert(data_path="location", frame=frame_no)
            cam_obj.keyframe_insert(data_path="rotation_euler", frame=frame_no)

    scene.camera = bpy.data.objects["FPV_StreetNeon"]
    blend_out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))
    print(f"[blender] Saved FPV scene with {len(osm_data['buildings'])} buildings -> {blend_out}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    if argv is None:
        raw = sys.argv[1:]
        if "--" in raw:
            raw = raw[raw.index("--") + 1 :]
    else:
        raw = argv
    parser = argparse.ArgumentParser(description="Fetch OSM buildings and construct a Blender FPV city scene.")
    parser.add_argument("--bbox", help="lat_min,lon_min,lat_max,lon_max (e.g. 22.278,114.155,22.295,114.185)")
    parser.add_argument("--osm-json", "--out", dest="osm_json", default="osm_buildings.json", help="Path to write or read OSM JSON cache.")
    parser.add_argument("--fetch-only", action="store_true", help="Fetch OSM data & print coverage stats without invoking Blender.")
    parser.add_argument("--blend-out", default="city_scene.blend", help="Output .blend path when running inside Blender.")
    parser.add_argument("--frames", type=int, default=144, help="Frame count per FPV shot (default: 144).")
    return parser.parse_args(raw)


def main() -> int:
    args = parse_args()
    osm_path = Path(args.osm_json)

    if args.bbox:
        parts = [float(x.strip()) for x in args.bbox.split(",")]
        if len(parts) != 4:
            print("Error: --bbox must be 4 comma-separated floats: lat_min,lon_min,lat_max,lon_max", file=sys.stderr)
            return 2
        osm_data = fetch_osm_buildings((parts[0], parts[1], parts[2], parts[3]))
        osm_path.parent.mkdir(parents=True, exist_ok=True)
        osm_path.write_text(json.dumps(osm_data, indent=2), encoding="utf-8")
    else:
        if not osm_path.is_file():
            print(f"Error: provide --bbox or an existing --osm-json file ({osm_path}).", file=sys.stderr)
            return 2
        osm_data = json.loads(osm_path.read_text(encoding="utf-8"))

    st = osm_data["stats"]
    total = max(1, st["total_buildings"])
    print(
        f"[osm] Buildings={st['total_buildings']} | "
        f"explicit_height={st['explicit_height_count']} ({st['explicit_height_count']*100/total:.1f}%) | "
        f"levels={st['levels_count']} ({st['levels_count']*100/total:.1f}%) | "
        f"estimated={st['estimated_count']} ({st['estimated_count']*100/total:.1f}%)"
    )

    if args.fetch_only:
        return 0

    try:
        import bpy  # noqa: F401
    except ImportError:
        print("Error: 'bpy' not available. Re-run inside Blender (blender --background --python build_city_scene.py -- ...).", file=sys.stderr)
        return 2

    build_blender_scene(osm_data, Path(args.blend_out), frames=args.frames)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
