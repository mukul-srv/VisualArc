<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset=".github/readme/banner-eve-still.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset=".github/readme/banner-day-still.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/banner-eve.svg">
  <img src=".github/readme/banner-day.svg" width="100%" alt="Edifeye. See your home before it's built. The sample villa's floor plan draws itself, then its walls rise.">
</picture>

<br>

Edifeye reads a 2D floor plan and builds a measurable 3D home you can walk through. When it is unsure, it says so.

[Quick start](#quick-start) · [What it reads](#what-it-reads) · [Reference](#reference) · [Limits](#limits)

## How it works

<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset=".github/readme/pipeline-eve-still.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset=".github/readme/pipeline-day-still.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/pipeline-eve.svg">
  <img src=".github/readme/pipeline-day.svg" width="100%" alt="Five steps: drawing, read, model, build, walk.">
</picture>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/web/public/landing/sections/workspace-eve.webp">
  <img src="apps/web/public/landing/sections/workspace-day.webp" width="100%" alt="The workspace with the sample villa open in 3D.">
</picture>

<sub>The sample villa in the workspace. Furniture is staged for display.</sub>

## Every size has a source

<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset=".github/readme/provenance-eve-still.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset=".github/readme/provenance-day-still.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/provenance-eve.svg">
  <img src=".github/readme/provenance-day.svg" width="100%" alt="69 values in the sample villa: 12 from the plan, 12 set by you, 23 typical values, 22 worked out.">
</picture>

Click a wall, door or floor to see where its size came from. Anything Edifeye could not read is listed as an issue.

## What it reads

| Input | What to expect |
|---|---|
| **DXF** | Reads best |
| **DWG** | Converted to DXF first; check the result |
| **PDF** | Vector only; you confirm the scale |
| **IFC** | Imported as a model |
| **Picture or scan** | Walls are suggested; you confirm each one |

On 18 test drawings (8 DXF, 4 DWG, 3 PDF, 3 pictures), 15 built in full and 3 were not read. Measured 14 December 2026.

## Quick start

You need [Docker](https://www.docker.com/), Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 24.

```bash
cp -n .env.example .env
echo "REQUIRE_EMAIL_VERIFICATION=0" >> .env      # local only: sign up without an emailed code
docker compose up -d                             # PostgreSQL

cd services/api
uv sync
uv run alembic upgrade head
uv run uvicorn api.main:app --reload             # http://127.0.0.1:8000
```

In a second terminal:

```bash
cd apps/web
npm ci
npm run dev                                      # http://localhost:3000
```

Create an account, then drop in `fixtures/input/fixture_openings.dxf`. To look around without an account, open `/demo`.

## How it is built

<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset=".github/readme/system-eve-still.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset=".github/readme/system-day-still.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/system-eve.svg">
  <img src=".github/readme/system-day.svg" width="100%" alt="The web app calls the API. The API runs the engine and stores its data in PostgreSQL and a data folder.">
</picture>

| Folder | Contents |
|---|---|
| `services/api` | Engine, API and command line |
| `apps/web` | Website, workspace and 3D viewer |
| `fixtures` | Sample drawings, expected results and [licences](fixtures/LICENCES.md) |
| `scripts` | Fixture generators, benchmark and the art on this page |
| `benchmarks` | [Benchmark report](benchmarks/t21-benchmark-report.md) and raw results |

## Reference

<details>
<summary><b>Drawing convention</b></summary>
<br>

Drawings that follow this convention read best. Layer names ignore case and can be changed per project.

| Part | Layer | Drawn as |
|---|---|---|
| Walls | `A-WALL`, `A-WALL-EXTR`, `A-WALL-INTR` | Two parallel lines 50 to 600 mm apart, at any angle or curved |
| Floors | `A-FLOR` | One closed outline per room |
| Doors, windows | `A-DOOR`, `A-GLAZ` | A gap in the wall with a closed rectangle filling it |
| Columns, balconies | `A-COLS`, `A-BALC` | Closed outlines; columns can be circles |
| Stairs, ramps | `A-FLOR-STRS`, `A-FLOR-RAMP` | A rectangle with an arrow |
| Roofs | `A-ROOF` | The eaves outline |

- **Other layers:** walls can still be worked out. They are marked `inferred`, and unclear lines are left out and reported.
- **Curves:** built as short straight pieces.
- **Units:** read from the file (mm, cm, m, in, ft). If they are missing, you set them.
- **Heights:** a flat plan has none. You give the wall height (and, on the command line, the ceiling height); doors and windows get typical values, marked `defaulted`.
- **Several floors in one file:** split into floors that you confirm before building.

In the model, each value is marked `source_extracted`, `user_provided`, `defaulted` or `inferred`.

</details>

<details>
<summary><b>Command line</b></summary>
<br>

```bash
cd services/api
uv run api inspect   ../../fixtures/input/fixture_a.dxf                                             # what the file contains
uv run api interpret ../../fixtures/input/fixture_a.dxf --wall-height 3000 --ceiling-height 2700     # the model, as JSON
uv run api build     ../../fixtures/input/fixture_openings.dxf --wall-height 3000 --ceiling-height 2700 --out ../../out
```

`build` writes `<name>.canonical.json` and `<name>.report.md`, even when blocked. If nothing blocks, it also writes `<name>.glb` and `<name>.meta.json`.

| Option | Use |
|---|---|
| `--units` | `mm`, `cm`, `m`, `in` or `ft` |
| `--wall-height`, `--ceiling-height`, `--door-height`, `--window-height`, `--window-sill` | Heights in mm |
| `--max-mb` | File size limit |
| `--expected <canonical.json>` | `build` only: compare the result with an expected model |

Exit codes: `0` done, `1` blocking issues, `2` wrong usage, `3` file rejected.

To view a local build, use `--out ../../apps/web/public/models` and open `/viewer?model=<name>`.

</details>

<details>
<summary><b>API</b></summary>
<br>

Projects, uploads and jobs need a session cookie; shared projects also open by link.

| Route | Purpose |
|---|---|
| `POST /api/v1/uploads` | Send a drawing as the raw body; returns its contents, issues and what is still needed |
| `POST /api/v1/uploads/{id}/split`, `/pdf`, `/ifc` | Confirm floors, convert a PDF page, import an IFC model |
| `POST /api/v1/jobs/generations` | Start a build; returns a job id |
| `GET /api/v1/jobs/{id}` | Job progress and result |
| `GET /api/v1/generations/{id}/artifacts/{glb,meta,canonical,report}` | Download a result |
| `GET /api/v1/projects/{id}/export/{obj,ifc,csv,png}` | Export a project; `csv` is the room schedule |
| `GET /health`, `GET /health/live` | Ready, alive |

</details>

<details>
<summary><b>Tests</b></summary>
<br>

```bash
docker compose up -d                                    # the API tests need PostgreSQL
(cd services/api && uv run pytest)
(cd apps/web && npm test && npm run lint && npm run build)
```

The web tests also call `uv`. Browser tests run with `npm run e2e`.

</details>

<details>
<summary><b>Settings and sign-in</b></summary>
<br>

The settings are listed in [`.env.example`](.env.example). The API reads `.env` from the repository root.

- **Email codes:** on by default and need `SESSION_SECRET`. Without `SMTP_HOST`, codes are written to the API log.
- **GitHub and Google:** optional. Set the provider's id, secret and `SESSION_SECRET`. The callback is `http://localhost:3000/api/v1/auth/oauth/<github or google>/callback`.
- **DWG files:** need LibreDWG (`DWG2DXF_PATH`) or ODA File Converter (`ODA_CONVERTER_PATH`). The API Docker image includes LibreDWG.

</details>

<details>
<summary><b>Deploy</b></summary>
<br>

**Demo only (Vercel).** Set the root directory to `apps/web` and `NEXT_PUBLIC_DEMO_ONLY=1` before the first build. It serves the landing page and the sample villa, with no API, accounts or uploads. Vercel's Hobby plan is for non-commercial use only.

**Full app.** Set `ENV=production`; the API then refuses to start while a required secret, email or proxy setting is missing.

- Set `DATABASE_URL`, `SESSION_SECRET`, `AUTH_COOKIE_SECURE=true`, `TRUSTED_PROXY_HOPS`, `API_CORS_ORIGINS`, `WEB_BASE_URL` and the `SMTP_*` values.
- Put `API_DATA_DIR` on a persistent volume, and back it up together with the database.
- Run one uvicorn worker. Jobs and rate limits live in its memory.

</details>

## Limits

| What | Limit |
|---|---|
| **File size** | DXF 5 MiB · DWG 20 MiB · PDF 50 MiB · IFC 50 MiB · picture 15 MiB |
| **Drawing** | 600 wall lines · 120 doors and windows · 20,000 lines and shapes |
| **IFC model** | 2,000 elements |
| **Per user** | 3 jobs at once · 100 stored uploads · 200 versions per project |
| **Per user, per minute** | 60 edits · 30 uploads · 20 exports |
| **Sign-in** | 10 attempts per minute per client |

Larger drawings are refused. A model can still build with unsupported parts missing, so read its warnings.

## Status and licence

A portfolio project; the full app is not deployed. The model is not a survey, so check sizes on site before you build.

The source is public to read, but all rights are reserved: see [LICENSE](LICENSE). The sample villa is by LV Design Studio (Apache-2.0). Third-party work is listed in [fixtures/LICENCES.md](fixtures/LICENCES.md).
