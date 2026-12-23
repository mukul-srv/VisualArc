---
paths:
  - "services/api/src/api/engine/**"
  - "fixtures/**"
---
# Geometry engine rules
- Canonical units: millimetres.
- Plan X/Y → GLB X/-Z, Y-up (ADR-001).
- DXF convention: paired parallel lines on `A-WALL`, at any angle (`diagonal_walls`) or curved (cut into chords, see `.claude/rules/api-imports.md`); closed LWPOLYLINE on `A-FLOR`. Document 08 §3a describes the initial, orthogonal-only version.
- Beyond that convention, walls may be inferred from any layer (`engine/perceive/`): always marked `inferred`, unclear lines left out and reported.
- Thresholds and tolerances live in `engine/settings.py` (ADR-003). No magic numbers.
- Preserve provenance: `source_extracted`, `user_provided`, `defaulted`, `inferred`.
- Keep the engine independently testable from the viewer.
- Numerical resource limits come from benchmarks, not assumptions.
