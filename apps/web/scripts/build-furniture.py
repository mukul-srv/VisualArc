"""Build the staged-furniture GLBs (build time only, never shipped).

Run with Blender's Python module (bpy), e.g. from the repo root:
  .maverloom/tools/venv/Scripts/python.exe apps/web/scripts/build-furniture.py

Poly Haven only (all assets are CC0, https://polyhaven.com/license). Sources are fetched through the public API
into .maverloom/furniture-src/<id>/ (cached; gitignored). Each model is joined, decimated to a triangle cap,
moved to the origin at floor centre-bottom with its front toward glTF +z (Blender -y), written as Draco GLB
with JPEG textures (no normal maps), and listed in public/furniture/index.json. Metres, y up.
"""
import json, math, pathlib, sys, urllib.request
import bpy
from mathutils import Matrix, Vector

ROOT = pathlib.Path(__file__).resolve().parents[3]
SRC = ROOT / '.maverloom' / 'furniture-src'
OUT = ROOT / 'apps' / 'web' / 'public' / 'furniture'
LOCAL = ROOT / '.maverloom' / 'looktest' / 'hero' / 'src' / 'assets'
API = 'https://api.polyhaven.com'
UA = {'User-Agent': 'furniture-build/1'}
FILE_CAP, TOTAL_CAP = 250_000, 3_000_000

# (kinds, id, triangle cap, rotation about the vertical axis in degrees to face +z). The first kind names the file.
CATALOGUE = [
    (['sofa'], 'sofa_03', 6000, 0), (['sofa'], 'sofa_02', 7000, 0),
    (['armchair'], 'modern_arm_chair_01', 6000, 0), (['armchair'], 'mid_century_lounge_chair', 6000, 0),
    (['coffee-table'], 'modern_coffee_table_01', 3000, 0), (['coffee-table'], 'modern_coffee_table_02', 3000, 0),
    (['coffee-table'], 'coffee_table_round_01', 3000, 0),
    (['tv-unit', 'sideboard'], 'modern_wooden_cabinet', 4000, 0),
    (['console'], 'ClassicConsole_01', 4000, 0),
    (['plant'], 'potted_plant_01', 4500, 0), (['plant'], 'potted_plant_02', 4500, 0), 
    (['dining-table'], 'dining_table', 4000, 0), (['dining-table'], 'wooden_table_02', 3000, 0),
    (['chair'], 'dining_chair_02', 5000, 0), (['chair'], 'painted_wooden_chair_01', 4000, 0), (['chair'], 'bar_chair_round_01', 4000, 0),
    (['bookcase'], 'wooden_bookshelf_worn', 5000, 0), (['bookcase'], 'steel_frame_shelves_01', 4000, 0),
    (['bedside'], 'painted_wooden_nightstand', 3000, 0), (['bedside'], 'ClassicNightstand_01', 3000, 0), (['bedside'], 'side_table_01', 3000, 0),
    (['wardrobe'], 'vintage_cabinet_01', 6000, 0), (['wardrobe'], 'painted_wooden_cabinet_02', 5000, 0),
    (['prop-vase'], 'potted_plant_04', 3000, 0), (['prop-vase'], 'ceramic_vase_01', 1500, 0), (['prop-vase'], 'ceramic_vase_02', 1500, 0), (['prop-vase'], 'ceramic_vase_03', 1500, 0),
    (['prop-vase'], 'ceramic_vase_04', 1500, 0), (['prop-vase'], 'brass_vase_01', 1500, 0),
    (['prop-books'], 'book_encyclopedia_set_01', 2500, 0),
]


def fetch(asset):
    """Local copy, else the 1k glTF from Poly Haven. Returns the .gltf path."""
    for d in (LOCAL / asset, SRC / asset):
        g = d / f'{asset}.gltf'
        if g.exists():
            return g
        alt = d / f'{asset}_1k.gltf'
        if alt.exists():
            return alt
    files = json.load(urllib.request.urlopen(urllib.request.Request(f'{API}/files/{asset}', headers=UA)))
    gl = files['gltf']['1k']['gltf']
    dst = SRC / asset
    (dst / 'textures').mkdir(parents=True, exist_ok=True)
    for rel, f in [(f'{asset}_1k.gltf', gl)] + list(gl['include'].items()):
        (dst / rel).write_bytes(urllib.request.urlopen(urllib.request.Request(f['url'], headers=UA)).read())
    return dst / f'{asset}_1k.gltf'


def tris(o):
    me = o.data
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def load(path):
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    for im in list(bpy.data.images): bpy.data.images.remove(im)
    bpy.ops.import_scene.gltf(filepath=str(path))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    bpy.context.view_layer.update()
    for o in meshes:
        mw = o.matrix_world.copy()
        if o.data.users > 1: o.data = o.data.copy()
        o.parent = None
        o.data.transform(mw)
        o.matrix_world = Matrix.Identity(4)
    for o in list(bpy.context.scene.objects):
        if o.type != 'MESH': bpy.data.objects.remove(o)
    bpy.ops.object.select_all(action='DESELECT')
    for o in meshes: o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1: bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def normalise(o, rot):
    o.data.transform(Matrix.Rotation(math.radians(rot), 4, 'Z'))
    pts = [Vector(v) for v in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    o.data.transform(Matrix.Translation((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z)))
    w, d, h = hi.x - lo.x, hi.y - lo.y, hi.z - lo.z
    if h > 8:  # steel_frame_shelves_01 ships at 10x (21 m tall): scale to a real shelf
        o.data.transform(Matrix.Scale(0.1, 4))
        w, d, h = w / 10, d / 10, h / 10
    return w, d, h  # width, depth, height in metres


def slim_materials(size):
    """Drop normal maps (a decimated shape would not match them anyway) and shrink the remaining textures."""
    for m in bpy.data.materials:
        if not m.use_nodes: continue
        for n in [n for n in m.node_tree.nodes if n.type == 'NORMAL_MAP']: m.node_tree.nodes.remove(n)
    for im in bpy.data.images:
        if max(im.size) > size:
            k = size / max(im.size)
            im.scale(max(1, int(im.size[0] * k)), max(1, int(im.size[1] * k)))


def export(o, path, q):
    bpy.ops.object.select_all(action='DESELECT')
    o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLB', use_selection=True, export_apply=True,
                              export_image_format='JPEG', export_jpeg_quality=q,
                              export_unused_images=False, export_cameras=False, export_lights=False,
                              export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=7,
                              export_draco_position_quantization=12, export_draco_normal_quantization=8,
                              export_draco_texcoord_quantization=12)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob('*.glb'): f.unlink()
    counts, index, total = {}, [], 0
    for kinds, asset, cap, rot in CATALOGUE:
        k0 = kinds[0]
        counts[k0] = counts.get(k0, 0) + 1
        name = f'{k0}-{counts[k0]}.glb'
        o = load(fetch(asset))
        n = tris(o)
        if n > cap:
            mod = o.modifiers.new('d', 'DECIMATE'); mod.ratio = cap / n; mod.use_collapse_triangulate = True
            bpy.ops.object.modifier_apply(modifier=mod.name)
        w, d, h = normalise(o, rot)
        for size, q in ((512, 60), (384, 55), (256, 50), (128, 45)):
            slim_materials(size)
            export(o, OUT / name, q)
            if (OUT / name).stat().st_size <= FILE_CAP: break
        sz = (OUT / name).stat().st_size
        assert sz <= FILE_CAP, (name, sz)
        total += sz
        for k in kinds:
            index.append({'kind': k, 'file': name, 'w': round(w, 3), 'd': round(d, 3), 'h': round(h, 3), 'tris': min(n, cap), 'source': asset})
        print(f'{name:22} {asset:28} {sz/1024:6.0f} KB  {w:.2f}x{d:.2f}x{h:.2f}  {min(n, cap)} tris')
    assert total <= TOTAL_CAP, total
    (OUT / 'index.json').write_text(json.dumps(index, indent=1) + '\n')
    print(f'total {total/1024:.0f} KB, {len(index)} entries')


main()
