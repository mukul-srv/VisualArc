"""Build the staged-furniture GLBs (build time only, never shipped).

Needs `bpy` (Blender as a Python module) and the local, gitignored `.maverloom/` tools and source cache: it cannot run in CI or a fresh clone.
Run with Blender's Python module (bpy), e.g. from the repo root:
  .maverloom/tools/venv/Scripts/python.exe apps/web/scripts/build-furniture.py

Poly Haven only (all assets are CC0, https://polyhaven.com/license). Sources are fetched through the public API
into .maverloom/furniture-src/<id>/ (cached; gitignored). Each model is joined, decimated to a triangle cap,
moved to the origin at floor centre-bottom with its front toward glTF +z (Blender -y), written as Draco GLB
with JPEG textures (no normal maps; 512 px, shrinking to 384/256/128 px until a file is under 200 KB; sofa_03 re-tinted 85% toward oat), and listed in public/furniture/index.json. Metres, y up.
"""
import json, math, pathlib, sys, urllib.parse, urllib.request
import bpy
from mathutils import Matrix, Vector

ROOT = pathlib.Path(__file__).resolve().parents[3]
SRC = ROOT / '.maverloom' / 'furniture-src'
OUT = ROOT / 'apps' / 'web' / 'public' / 'furniture'
LOCAL = ROOT / '.maverloom' / 'looktest' / 'hero' / 'src' / 'assets'
API = 'https://api.polyhaven.com'
HOSTS = {'api.polyhaven.com', 'dl.polyhaven.org'}  # Poly Haven API and CDN only, over https
UA = {'User-Agent': 'furniture-build/1'}
FILE_CAP, TOTAL_CAP = 200_000, 3_000_000

# (kinds, id, triangle cap, rotation about the vertical axis in degrees to face +z). The first kind names the file.
CATALOGUE = [
    (['sofa'], 'sofa_03', 6000, 0),
    (['armchair'], 'modern_arm_chair_01', 6000, 0), (['armchair'], 'mid_century_lounge_chair', 6000, 0),
    (['coffee-table'], 'modern_coffee_table_01', 3000, 0), (['coffee-table'], 'modern_coffee_table_02', 3000, 0),
    (['coffee-table'], 'coffee_table_round_01', 3000, 0),
    (['tv-unit', 'sideboard'], 'modern_wooden_cabinet', 4000, 0),
    (['console'], 'ClassicConsole_01', 4000, 0),
    (['plant'], 'potted_plant_01', 4500, 0), (['plant'], 'potted_plant_02', 4500, 0), 
    (['dining-table'], 'dining_table', 4000, 0), (['dining-table'], 'wooden_table_02', 3000, 0),
    (['chair'], 'dining_chair_02', 5000, 0), (['chair'], 'painted_wooden_chair_01', 4000, 0),
    (['bookcase'], 'wooden_bookshelf_worn', 5000, 0), (['bookcase'], 'steel_frame_shelves_01', 4000, 0),
    (['bedside'], 'painted_wooden_nightstand', 3000, 0), (['bedside'], 'ClassicNightstand_01', 3000, 0), (['bedside', 'side-table'], 'side_table_01', 3000, 0),
    (['prop-vase'], 'potted_plant_04', 3000, 0), (['prop-vase'], 'ceramic_vase_01', 1500, 0), (['prop-vase'], 'ceramic_vase_02', 1500, 0), (['prop-vase'], 'ceramic_vase_03', 1500, 0),
    (['prop-vase'], 'ceramic_vase_04', 1500, 0), (['prop-vase'], 'brass_vase_01', 1500, 0),
    (['prop-books'], 'book_encyclopedia_set_01', 2500, 0),
]


def _get(url):
    """HTTPS only, allow-listed hosts only (no file:// or other schemes)."""
    u = urllib.parse.urlparse(url)
    if u.scheme != 'https' or u.hostname not in HOSTS: sys.exit(f'refusing {url}')
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA)).read()  # nosemgrep: dynamic-urllib-use-detected (scheme and host checked above)


def fetch(asset):
    """Local copy, else the 1k glTF from Poly Haven. Returns the .gltf path."""
    for d in (LOCAL / asset, SRC / asset):
        g = d / f'{asset}.gltf'
        if g.exists():
            return g
        alt = d / f'{asset}_1k.gltf'
        if alt.exists():
            return alt
    files = json.loads(_get(f'{API}/files/{asset}'))
    gl = files['gltf']['1k']['gltf']
    dst = (SRC / asset).resolve()
    (dst / 'textures').mkdir(parents=True, exist_ok=True)
    for rel, f in [(f'{asset}_1k.gltf', gl)] + list(gl['include'].items()):
        url = urllib.parse.urlparse(f['url'])
        if url.scheme != 'https' or url.hostname not in HOSTS: sys.exit(f'{asset}: refusing {f["url"]}')
        target = (dst / rel).resolve()
        if not target.is_relative_to(dst): sys.exit(f'{asset}: refusing path {rel}')  # no .. or absolute keys
        target.write_bytes(_get(f['url']))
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


TINT = {'sofa_03': (0.804, 0.749, 0.651)}  # the approved demo re-tints this sofa's leather toward oat fabric (85%)


def tint(asset):
    import numpy as np
    for im in bpy.data.images:
        if 'diff' not in im.name.lower(): continue
        a = np.empty(len(im.pixels), dtype=np.float32)
        im.pixels.foreach_get(a)
        a = a.reshape(-1, 4)
        luma = a[:, :3] @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        base = (np.array(TINT[asset], dtype=np.float32) ** 2.2)[None, :] * (luma / max(float(luma.mean()), 1e-4))[:, None]  # pixels are linear
        a[:, :3] = np.clip(0.85 * base + 0.15 * a[:, :3], 0, 1)
        im.pixels.foreach_set(a.reshape(-1))
        im.filepath_raw = str(SRC / f'{asset}_tinted.png')  # the exporter reads the file, so write the edited pixels out
        im.file_format = 'PNG'
        im.save()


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


def ledger(index):
    by = {}
    for e in index: by.setdefault(e['source'], []).append(e)
    rows = ''.join(f"| {a} | https://polyhaven.com/a/{a} | CC0 | {', '.join(e['kind'] for e in es)} | {es[0]['file']} | {es[0]['tris']} |\n" for a, es in by.items())
    (OUT.parent / 'licences' / 'FURNITURE.md').write_text(
        '# Staged furniture models\n\n'
        'All models are from Poly Haven (https://polyhaven.com), licence CC0 1.0 (https://polyhaven.com/license: every asset on the site is CC0; '
        'the API record carries no per-asset licence field, so the site licence page is the evidence, checked 2026-12-06). '
        'Built by `apps/web/scripts/build-furniture.py` (build time only, Blender bpy). Furniture is staging inferred by rule, never source geometry.\n\n'
        'Changes for every file: glTF 1k source, parts joined, decimated to the triangle count shown, normal maps dropped, textures shrunk to <=512 px JPEG (384/256/128 px when a file would not be under 200 KB), sofa_03 base colour re-tinted 85% toward oat (#cdbfa6), '
        'moved to floor centre-bottom with the front toward +z, Draco compressed. `steel_frame_shelves_01` additionally scaled by 0.1 (source ships at 10x).\n\n'
        '| id | URL | licence | used as | file | tris |\n|---|---|---|---|---|---|\n' + rows)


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
        if asset in TINT: tint(asset)
        for size, q in ((512, 60), (384, 55), (256, 50), (128, 45)):
            slim_materials(size)
            export(o, OUT / name, q)
            if (OUT / name).stat().st_size < FILE_CAP: break
        sz = (OUT / name).stat().st_size
        assert sz < FILE_CAP, (name, sz)
        total += sz
        for k in kinds:
            index.append({'kind': k, 'file': name, 'w': round(w, 3), 'd': round(d, 3), 'h': round(h, 3), 'tris': min(n, cap), 'source': asset})
        print(f'{name:22} {asset:28} {sz/1024:6.0f} KB  {w:.2f}x{d:.2f}x{h:.2f}  {min(n, cap)} tris')
    assert total <= TOTAL_CAP, total
    (OUT / 'index.json').write_text(json.dumps(index, indent=1) + '\n')
    ledger(index)
    print(f'total {total/1024:.0f} KB, {len(index)} entries')


main()
