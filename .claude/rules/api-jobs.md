---
paths:
  - "services/api/src/api/jobs.py"
  - "services/api/src/api/draft.py"
  - "services/api/src/api/pipeline.py"
  - "services/api/src/api/plan_overlay.py"
  - "services/api/src/api/bakes.py"
  - "services/api/src/api/blender_bake.py"
  - "services/api/src/api/bake_lamps.py"
  - "services/api/src/api/engine/edits.py"
---
# API: Jobs, edits, draft and light bake
- Edits: `PUT /jobs/projects/{pid}/floors/{fid}/edits` (editor+, job kind `edits`) stores the floor's ordered `edits` (`engine/edits.py`: ops carry a target snapshot, not an id) in the manifest, replays only that floor via `read_dxf(edits=)` and makes one version; `edit_target_missing` is a warning, a blocking result changes nothing, and a save that would not build an added or moved wall, or would lose a wall no edit removes, blocks too (`unbuilt_walls`; reading a drawing may build in part); `_replay` keeps edits through parameter changes.
- Draft: job kind `draft` (`POST /jobs/uploads/{id}/draft`, upload owner) runs `read_project` per floor and stores nothing; result per floor = issues, stats, plan overlay (`plan_overlay.overlay_of`); accept = the normal generate/split calls.
- Jobs (`jobs.py`): `POST /api/v1/jobs/generations` and `/jobs/projects/{pid}/floors` return 202 `{job_id}`; one in-process worker thread runs them, `GET /jobs/{id}` is polled (stage queued/parsing/building-model/exporting/done, progress, error, result). Same access rules as the sync endpoints; `recover_jobs()` at startup fails jobs a dead process left running. Tests stub `jobs.submit` and call `jobs.execute`.
- Light bake (`bakes.py`, `blender_bake.py`): off unless `BAKE_BLENDER` (Blender, or a Python with bpy; never a dependency). `POST /jobs/generations/{gid}/bake?key=<sha256>` (editor+, raw GLB of the browser's furnished scene, checked by `check_glb`) runs a `bake` job on its own one-at-a-time worker; `GET /generations/{gid}/bakes/{key}[/glb|day|eve]` (viewer/share link). Files in `<data>/bakes/<gid>/<key>/`, removed on project/model delete, newest 6 per generation kept. The key is the web's scene hash (`lib/bake.ts`; bump `BAKE_VERSION` there when the bake itself changes). Env: `BAKE_BLENDER`, `BAKE_RESOLUTION` (1024), `BAKE_SAMPLES` (128), `BAKE_DEVICE` (cpu|cuda), `BAKE_TIMEOUT_S` (1800), `BAKE_MAX_BYTES` (32 MiB). Tests stub `jobs.submit_bake` and the Blender script.
