#!/usr/bin/env python3
"""E2E stand-in for Blender (CI has none): the playwright config points BAKE_BLENDER here.

Takes blender_bake.py's arguments and writes the files it writes: model.glb is the uploaded scene with a
second UV set and no materials, day.webp and eve.webp are flat colours. It computes no light.
"""

import base64
import json
import pathlib
import struct
import sys

work = pathlib.Path(sys.argv[sys.argv.index("--") + 1])
data = (work / "input.glb").read_bytes()  # NOSONAR: test stub; the path is the e2e harness's own argument
json_len = struct.unpack_from("<I", data, 12)[0]
doc = json.loads(data[20:20 + json_len])
binary = data[28 + json_len:]

prims = [p for m in doc["meshes"] for p in m["primitives"]]
counts = [doc["accessors"][p["attributes"]["POSITION"]]["count"] for p in prims]
doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": 8 * max(counts)})
binary += bytes(8 * max(counts))  # every UV at (0, 0): the atlas is one flat colour anyway
for p, count in zip(prims, counts):
    p["attributes"]["TEXCOORD_1"] = len(doc["accessors"])
    doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126, "count": count, "type": "VEC2"})
    p.pop("material", None)
for key in ("materials", "textures", "images", "samplers", "extensionsUsed", "extensionsRequired"):
    doc.pop(key, None)
doc["buffers"] = [{"byteLength": len(binary)}]

head = json.dumps(doc).encode()
head += b" " * (-len(head) % 4)
out = work / "out"
out.mkdir()  # NOSONAR: test stub, same argument
(out / "model.glb").write_bytes(
    b"glTF" + struct.pack("<IIII", 2, 28 + len(head) + len(binary), len(head), 0x4E4F534A) + head
    + struct.pack("<II", len(binary), 0x004E4942) + binary)
for state, webp in (("day", "UklGRh4AAABXRUJQVlA4TBEAAAAvA8AAAAfQ8Jr3uv+BiOh/AAA="),  # 4x4 warm white
                    ("eve", "UklGRh4AAABXRUJQVlA4TBEAAAAvA8AAAAdQo+J1pP+BiOh/AAA=")):  # 4x4 brown
    print(f"STAGE baking-{'day' if state == 'day' else 'evening'}", flush=True)
    (out / f"{state}.webp").write_bytes(base64.b64decode(webp))
(out / "bake.json").write_text(json.dumps({"day_scale": 1.0, "eve_scale": 1.0}))
