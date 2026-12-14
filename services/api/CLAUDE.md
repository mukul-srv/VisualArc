# services/api (Python, uv, FastAPI)

Turns restricted DXF floor plans into a canonical building model with provenance, then 3D GLB. Engine in `src/api/engine/`: adapters, canonical, geometry2d, geometry3d, exporters.

## Commands
- Postgres (repo root): `docker compose up -d`; schema: `uv run alembic upgrade head`; legacy import: `uv run api import-projects`
- Tests: `uv run pytest -q` (API tests need compose Postgres; they use a throwaway DB)
- Dev server: `uv run uvicorn api.main:app --reload`

## Always
- Every `/api/v1` router except `/api/v1/auth/*` depends on `current_user` (401 without a session). `/health` is public. Ownership is enforced through the single helper `api/access.py` (`owned`/`can_access`, `need` = viewer/editor/owner, default owner): no access, NULL-owner and soft-deleted rows all give 404. Sharing (`sharing.py`, owner only): grants by email, pending invites (claimed only on OAuth login with a verified email, never on password register), cap `MAX_COLLABORATORS`, one revocable `?share=<token>` read-only link; read-only endpoints use the `Principal` dependency. Projects keep immutable `project_versions`; `uv run api import-projects --owner <email>` assigns legacy projects.
- Untrusted files: IFC and PDF are parsed only through `engine/isolate.isolated` (child process, `parser_timeout_s` / `parser_memory_bytes`; the result comes back as JSON/PNG, never pickle); zip/XML uploads are refused.
- Logs (`logs.py`): JSON lines to `LOG_FILE` (default `<data>/logs/api.log`, rotated at `LOG_MAX_BYTES`), `X-Request-ID` per request, errors on 5xx and job failures.
- Data dir: `API_DATA_DIR`, else `<repo>/var/data`; in a linked git worktree the main checkout's `var/data` (`storage.default_dir`), so worktrees share one (an old per-worktree `var/data` is no longer used unless `API_DATA_DIR` points to it).
- Tests: `conftest.py` logs in every `TestClient` automatically; mark auth tests `@pytest.mark.anon`.

## Rules
- All parsing and geometry rules live here; the viewer never duplicates them.
- Geometry rules: `.claude/rules/geometry.md` (auto-loads for engine code).
- Feature reference by area (auto-loads when you touch its files; Read it manually otherwise):

| Area | File |
|---|---|
| Jobs, edits, draft, light bake | `.claude/rules/api-jobs.md` |
| Uploads, IFC/DWG/PDF, trace, conventions, perception, curved walls | `.claude/rules/api-imports.md` |
| Projects, floors, comments, building, materials, lighting, exports, sharing | `.claude/rules/api-projects.md` |
| Auth, email verification, env vars, known limits | `.claude/rules/api-auth.md` |
