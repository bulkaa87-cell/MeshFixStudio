# T52: fan of long faces at the wing root (meshfix)

Branch `wip/t52-wing-fan`. Worktree `X:\claude_slop\meshfix-t52` with its
own `.venv`. Work files (not in git): `X:\claude_slop\meshfix-t52\work\`.

## Cause

Model: `450_fuselage_current VARIANT G head V2 gears.stl` (355k faces).
At both wing roots, two bodies have the same curved face on top of each
other (gap 0.001 to 0.003 mm). The contact overlay (planar.rs,
`overlay_contacts`) makes one sheet from each small cluster of this
contact, but it does not use all clusters (no pair, or the guard). At the
border of a used cluster, one sheet meets two sheets: about 1200 new
non-manifold edges at each root. The labels of the winding union then
remove an area of about 55 x 40 mm of the wing skin. The hole fill
(`fill_holes_checked`, minimum area) closes it with a fan of long, flat
faces across the curved skin: up to 1.2 mm off the surface.

## Fix

`stages::merge_bodies_winding`: after the pass, the faces off the input
surface (more than 1e-4 of the box diagonal) are found with an AABB tree.
If there are some, a second pass runs. In it, the contact guard (planar.rs)
also removes the clusters that give a new non-manifold edge between two
sheets on top of each other (`has_double_sheet`), but only in the zones of
the faces off the surface; the zones grow with the removed clusters. The
second result is used when it has less area off the surface and not more
open or non-manifold edges.

The same test everywhere (`MESHFIX_CONTACT_NM_GUARD=all`) makes delta and
plane7 worse (folded faces +19 % / +10 %, degenerate 0 -> 5 on delta).
`MESHFIX_CONTACT_NM_GUARD=off`: no second pass (old behavior).

## Numbers (work/bench.py, base = main 8d2628e)

| model | result->input max | faces off > 0.05 mm | folded | time |
|---|---|---|---|---|
| fuselage base | 1.195 mm | 295 faces | 1466 | 25 s |
| fuselage fix | 0.061 mm | 0 | 1470 | 54 s |
| delta base | 0.99 mm | | 13236 | 32 s |
| delta fix | 0.92 mm | | 13320 | 56 s |
| plane7 base/fix | 0.006 mm | 0 | 6228 / 6239 | 13 / 21 s |

All counts 0/0/0/0 (fuselage: 1 degenerate in both). Fuselage: 6 new
tiny parts (0.1 to 1.3 mm3, flat on the wing skin), 48 -> 54 parts.

## How to test

    cd X:\claude_slop\meshfix-t52
    .venv\Scripts\python.exe work\repro.py work\after_fix.vtp
    .venv\Scripts\python.exe work\far.py work\before.vtp work\after_fix.vtp 0.05
    .venv\Scripts\python.exe work\bench.py LABEL

Pictures: work\t52_left_bug.png, t52_left_fixed.png, t52_right_*.png.

## State

- done: cause, fix, bench, tests (cargo test 66/66, tests/test_core.py and
  tests/test_app.py: 0 problems; STEP part skipped: no OCP in this venv).
- Tests in crates/meshfix/src/tests.rs: double_sheet_test_of_an_edge,
  off_surface_faces_of_a_moved_vertex, contact_zone_drops_clusters_at_a_double_sheet,
  contact_border_repair_stays_on_the_surface. A small synthetic mesh that
  shows the fan was not found (work/synth.py: two slabs with one curved
  top, noise and other subdivisions: no fan); the zone test checks the
  mechanism.
- open: the second pass doubles the merge_bodies time on models with faces
  off the surface (fuselage 25 -> 54 s, delta 32 -> 56 s). Not released,
  not merged into main.
