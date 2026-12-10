"""Cycles irradiance bake of one furnished floor, run inside Blender (api.bakes starts it):

    <python-with-bpy> blender_bake.py -- <work dir> <resolution> <samples> <cpu|cuda>
    blender -b ... -P blender_bake.py -- <same>

Reads <work>/input.glb (the browser's furnished scene, one mesh node per element with extras.bake and
identity transforms, glass left out) and <work>/canonical.json (room outlines for the evening lamps).
Writes <work>/out: model.glb (the same meshes with a second UV set, no materials, Draco), day.webp,
eve.webp and bake.json. Prints "STAGE <name>" lines for the job's progress.
"""

import json
import math
import pathlib
import sys
import time

import bpy
import numpy as np
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

sys.path.append(str(pathlib.Path(__file__).parent))  # `blender -P` does not add the script's folder
from bake_lamps import grid_spots, lamp_height

WORK = pathlib.Path(sys.argv[sys.argv.index("--") + 1])
RES, SAMPLES = (int(v) for v in sys.argv[sys.argv.index("--") + 2:][:2])
DEVICE = sys.argv[sys.argv.index("--") + 4]
OUT = WORK / "out"


def stage(name):
    print(f"STAGE {name}", flush=True)


def select(objects):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def load():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.use_scripts_auto_execute = False
    bpy.ops.import_scene.gltf(filepath=str(WORK / "input.glb"))
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and "bake" in o]
    assert meshes, "no meshes to bake"
    for o in meshes:
        if o.data.users > 1:
            o.data = o.data.copy()  # every element needs its own atlas space
        if not o.data.uv_layers:
            o.data.uv_layers.new(name="UVMap")
        o.data.uv_layers[0].name = "UVMap"  # join merges layers by name
        for extra in [layer.name for layer in o.data.uv_layers][1:]:
            o.data.uv_layers.remove(o.data.uv_layers[extra])
    return meshes


def joined_copy(meshes):
    """One object to unwrap and bake (Cycles is far slower over hundreds of objects). A face attribute
    remembers which element each face came from, so the new UVs can be copied back."""
    copies = []
    for i, o in enumerate(meshes):
        c = o.copy()
        c.data = o.data.copy()
        bpy.context.scene.collection.objects.link(c)
        owner = c.data.attributes.new("owner", "INT", "FACE")
        owner.data.foreach_set("value", np.full(len(c.data.polygons), i, np.int32))
        copies.append(c)
    select(copies)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def unwrap(ob):
    lm = ob.data.uv_layers.new(name="lightmap")
    ob.data.uv_layers.active = lm
    ob.data.uv_layers["UVMap"].active_render = True
    select([ob])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.1519, island_margin=0.0, area_weight=0)
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(margin_method="FRACTION", margin=0.0012, rotate=True, shape_method="AABB")
    bpy.ops.object.mode_set(mode="OBJECT")


def copy_uvs_back(ob, meshes):
    me = ob.data
    uv = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers["lightmap"].uv.foreach_get("vector", uv)
    uv = uv.reshape(-1, 2)
    owner = np.empty(len(me.polygons), np.int32)
    me.attributes["owner"].data.foreach_get("value", owner)
    sides = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", sides)
    per_loop = np.repeat(owner, sides)
    for i, o in enumerate(meshes):
        mine = uv[per_loop == i]  # join keeps each source's faces in their own order
        assert len(mine) == len(o.data.loops), "an element lost faces in the join"
        o.data.uv_layers.new(name="lightmap").uv.foreach_set("vector", mine.ravel())


def room_polygons(lo, hi):
    floor = json.loads((WORK / "canonical.json").read_text(encoding="utf-8"))["buildings"][0]["floors"][0]
    polys = [[(x / 1000, y / 1000) for x, y in r["polygon"]] for r in floor.get("rooms") or [] if len(r["polygon"]) >= 3]
    elevation = (floor.get("elevation") or {}).get("value", 0) / 1000
    ceiling = (floor.get("ceiling_height") or {}).get("value")
    return polys or [[(lo.x, lo.y), (hi.x, lo.y), (hi.x, hi.y), (lo.x, hi.y)]], lamp_height(ceiling, elevation)


def inside_point(p):
    """Area centroid, or the centre of the largest triangle when the centroid is outside (L-shaped room)."""
    edges = list(zip(p, p[1:] + p[:1]))
    a2 = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in edges)
    if abs(a2) > 1e-9:
        cx = sum((x0 + x1) * (x0 * y1 - x1 * y0) for (x0, y0), (x1, y1) in edges) / (3 * a2)
        cy = sum((y0 + y1) * (x0 * y1 - x1 * y0) for (x0, y0), (x1, y1) in edges) / (3 * a2)
        if sum((y0 > cy) != (y1 > cy) and cx < (x1 - x0) * (cy - y0) / (y1 - y0) + x0
               for (x0, y0), (x1, y1) in edges) % 2:
            return cx, cy, abs(a2) / 2
    tris = tessellate_polygon([[Vector((x, y, 0)) for x, y in p]])
    big = max(tris, key=lambda t: abs((Vector(p[t[1]]) - Vector(p[t[0]])).cross(Vector(p[t[2]]) - Vector(p[t[0]]))))
    return (*(sum(p[i][k] for i in big) / 3 for k in (0, 1)), abs(a2) / 2)


def lights(ob):
    sc = bpy.context.scene
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    lo = Vector(min(p[i] for p in pts) for i in range(3))
    hi = Vector(max(p[i] for p in pts) for i in range(3))
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.color, sun.angle = 3, (1, 0.93, 0.82), math.radians(9)  # soft-edged, as in the /demo bake
    s = bpy.data.objects.new("sun", sun)
    s.rotation_euler = (math.radians(42), 0, math.radians(-55))
    sc.collection.objects.link(s)
    day, eve = [s], []
    polys, top = room_polygons(lo, hi)
    z = min(hi.z, top) - 0.15
    for p in polys:
        x, y, area = inside_point(p)
        spots = grid_spots(p) or [(x, y)]
        # per spot: the evening lamp, and the /demo bake's soft daytime fill (1 W/m2) that keeps floors light
        for group, size, color, watts in ((eve, 0.4, (1, 0.62, 0.34), min(6 * area / len(spots), 160)),
                                          (day, 1.5, (1, 0.83, 0.64), area / len(spots))):
            for spot in spots:
                lamp = bpy.data.lights.new("room", "AREA")
                lamp.shape, lamp.size, lamp.color, lamp.energy = "DISK", size, color, watts
                o = bpy.data.objects.new("room", lamp)
                o.location = (*spot, z)
                sc.collection.objects.link(o)
                group.append(o)
    worlds = {}
    for name, color, strength in (("day", (0.72, 0.8, 0.95), 1.0), ("eve", (0.09, 0.12, 0.26), 0.5)):
        w = bpy.data.worlds.new(name)
        w.use_nodes = True
        bg = w.node_tree.nodes["Background"]
        bg.inputs["Color"].default_value = (*color, 1)
        bg.inputs["Strength"].default_value = strength
        worlds[name] = w
    return {"day": day, "eve": eve}, worlds


def denoise(img, out):
    """OIDN through a compositor-only render (Blender 5 node-group compositor)."""
    sc = bpy.data.scenes.new("dn")
    nt = bpy.data.node_groups.new("dn", "CompositorNodeTree")
    nt.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    a = nt.nodes.new("CompositorNodeImage")
    a.image = img
    d = nt.nodes.new("CompositorNodeDenoise")
    o = nt.nodes.new("NodeGroupOutput")
    nt.links.new(a.outputs["Image"], d.inputs["Image"])
    nt.links.new(d.outputs["Image"], o.inputs[0])
    sc.compositing_node_group = nt
    cam = bpy.data.objects.new("dn", bpy.data.cameras.new("dn"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.resolution_x = sc.render.resolution_y = RES
    sc.render.resolution_percentage = 100
    sc.render.engine = "BLENDER_WORKBENCH"
    s = sc.render.image_settings
    s.file_format, s.color_mode, s.color_depth = "OPEN_EXR", "RGB", "16"
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = str(out)
    bpy.ops.render.render(write_still=True, scene=sc.name)
    return bpy.data.images.load(str(out))


def save(img, state):
    """HDR irradiance -> sRGB WebP in [0, 1] plus the scale the viewer multiplies back in."""
    px = np.empty(RES * RES * 4, np.float32)
    img.pixels.foreach_get(px)
    rgb = px.reshape(RES, RES, 4)[..., :3]
    scale = max(float(np.percentile(rgb, 99.7)), 1e-3)
    v = np.clip(rgb / scale, 0, 1)
    v = np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055)
    if v.mean() <= 0.005:
        raise RuntimeError(f"the {state} light bake is black: no light reached the model (check the room outlines and lamps)")
    out = bpy.data.images.new(f"save-{state}", RES, RES, alpha=False)
    out.pixels.foreach_set(np.dstack([v, np.ones((RES, RES))]).astype(np.float32).ravel())
    out.filepath_raw = str(OUT / f"{state}.webp")
    out.file_format = "WEBP"
    out.save(quality=88)
    return scale


def main():
    started = time.time()
    OUT.mkdir(exist_ok=True)
    stage("unwrapping")
    meshes = load()
    ob = joined_copy(meshes)
    unwrap(ob)
    copy_uvs_back(ob, meshes)
    for o in meshes:
        o.hide_render = True  # the joined copy stands in for them
    groups, worlds = lights(ob)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    if DEVICE == "cuda":  # not OptiX: its kernels fail to compile on some drivers
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "CUDA"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "CUDA"
        assert any(d.use for d in prefs.devices), "no CUDA GPU"
        sc.cycles.device = "GPU"
    else:
        sc.cycles.device = "CPU"
    sc.cycles.samples = SAMPLES
    sc.cycles.use_adaptive_sampling = False

    if not ob.data.materials:
        ob.data.materials.append(bpy.data.materials.new("plain"))
    targets = []
    for slot, m in enumerate(ob.data.materials):
        if m is None:
            m = ob.data.materials[slot] = bpy.data.materials.new("plain")
        m.use_nodes = True
        for n in m.node_tree.nodes:  # diffuse bake: metals and glass would come out black
            if n.type != "BSDF_PRINCIPLED":
                continue
            for key in ("Metallic", "Transmission Weight", "Transmission"):
                sock = n.inputs.get(key)
                if sock is None:
                    continue
                for link in list(sock.links):
                    m.node_tree.links.remove(link)
                sock.default_value = 0
        n = m.node_tree.nodes.new("ShaderNodeTexImage")
        targets.append(n)
        m.node_tree.nodes.active = n
    select([ob])

    record = {"resolution": RES, "samples": SAMPLES, "device": DEVICE, "denoised": True}
    for state, name in (("day", "baking-day"), ("eve", "baking-evening")):
        stage(name)
        for key, group in groups.items():
            for o in group:
                o.hide_render = key != state
        sc.world = worlds[state]
        img = bpy.data.images.new(f"atlas-{state}", RES, RES, alpha=False, float_buffer=True)
        for n in targets:
            n.image = img
        bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, margin=6,
                            margin_type="EXTEND", use_clear=True)
        try:  # the raw atlas is exported to disk first: the compositor reads a file-backed image
            img.filepath_raw = str(OUT / f"{state}.exr")
            img.file_format = "OPEN_EXR"
            img.save()
            img = denoise(img, OUT / f"{state}-dn.exr")
        except (AttributeError, KeyError, RuntimeError, TypeError) as e:  # older Blender: keep the noisy atlas and say so
            print(f"denoise unavailable: {e}", flush=True)
            record["denoised"] = False
        record[f"{state}_scale"] = save(img, state)
        for f in OUT.glob("*.exr"):
            f.unlink()

    stage("exporting")
    bpy.data.objects.remove(ob)
    for o in meshes:
        o.hide_render = False
    select(meshes)
    bpy.ops.export_scene.gltf(
        filepath=str(OUT / "model.glb"), export_format="GLB", use_selection=True, export_extras=True,
        export_materials="NONE", export_draco_mesh_compression_enable=True,
        export_draco_position_quantization=16, export_draco_texcoord_quantization=14,
        export_draco_normal_quantization=10)
    record["seconds"] = round(time.time() - started, 1)
    (OUT / "bake.json").write_text(json.dumps(record))
    print("RESULT", json.dumps(record), flush=True)


main()
