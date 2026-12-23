---
paths:
  - "services/api/src/api/projects.py"
  - "services/api/src/api/building.py"
  - "services/api/src/api/exports.py"
  - "services/api/src/api/generations.py"
  - "services/api/src/api/sharing.py"
  - "services/api/src/api/engine/exporters/**"
---
# API: Projects, building, exports and sharing
- Versions (`_version` in `projects.py`): floor changes always append a version. Other saves of the same kind by the same user within `COALESCE_MINUTES` overwrite the newest version in place, so a version number's content can change. "New version" below means this.
- Floors after generation (`projects.py`): `PATCH/DELETE /projects/{pid}/floors/{fid}` rename/remove (editor+, each a new version); `POST /projects/from-generation` turns a standalone model into a project. New floor ids are max index + 1.
- Comments (`projects.py`, migration 0009): session only (never a share link), any member incl. viewers may post, anchored to project/floor/element (floor name and generation id recorded; a changed floor is reported, not re-anchored). Off per project (`comment-settings`, owner, blocks everyone, reading stays) or per viewer (`can_comment` on grants AND invites: carry it on every path that creates a grant).
- Building (`building.py`): `GET /projects/{pid}/building` (viewer) = floors by elevation with plan offsets, stair pairings, issues, stats; `PUT /floors/{fid}/offset`, `PUT /building/pairings` (confirm/re-pair), `POST /building/pairings/unpair` (editor+, each a version). Offsets and `pairings` live in the manifest (snapshotted); `auto` pairs are recomputed on read. Alignment and stair issues are warnings, nothing is auto-shifted.
- Viewpoints (`building.py`): `POST/DELETE /projects/{pid}/viewpoints[/{id}]` (editor+) keep the manifest `viewpoints` list; each change is a new version, no migration; read-only on shares; export and import ignore them.
- Materials: `PUT /projects/{pid}/materials` (editor+, new version) replaces the manifest map `"<floor id>/<element id>" -> library id` (ids = `MATERIAL_IDS`, must match `apps/web/public/materials/index.json`); returned by project and building GET; GLB meshes carry box-projected metre UVs (`exporters/glb.box_uv`).
- Lighting: `PUT /projects/{pid}/lighting` (editor+, new version, whole-setting replace, last write wins) saves `{location, north_deg, lights[]}` in the manifest (snapshotted, restored, a removed floor drops its lights); returned by project and building GET. At most 10 lights; quality is viewer-local and the sun follows the current local date and time.
- Exports (`exports.py`, `engine/exporters/{obj,ifc,schedule,poster}.py`): `GET /projects/{pid}/export/{obj,ifc,csv,png}` (all floors, plan offsets applied) and `GET /generations/{gid}/export/{...}`, built on demand from stored canonical models, viewer role or share link. OBJ reuses `build_scene`. IFC4 in mm via IfcOpenShell (LGPL, library only): typed elements per storey, `Edifeye_Provenance` psets; no solid or no IFC type -> IfcBuildingElementProxy + issue (also in the `Edifeye_Export` pset).
- `csv` = room schedule (cells that a spreadsheet would run as a formula get a leading `'`; the floor names are part of its cache key). `png` = 1200x630 picture of the floor with the most walls, roof off, drawn with numpy + Pillow; the `/viewer` share page names it as its link preview with the link's own token, so a revoked link has no picture.
- Share links show only the latest project version and its generations; owner and grantees see history.
