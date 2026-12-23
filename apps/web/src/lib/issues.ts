import type { Issue } from "./api";
import { refs } from "./selection";

// Presentation only: issues are grouped, ordered and explained for reading. Nothing is dropped or
// changed; every group keeps all its issues and the counts are the issue counts.
export type Level = "error" | "warning" | "info";
export const LEVEL_LABEL: Record<Level, string> = { error: "Error", warning: "Warning", info: "Info" };

// What the user can do about an issue in the upload flow; the UI maps each to a form field (focusSelector).
export type FixAction =
  | { kind: "layer"; label: string }
  | { kind: "param"; label: string; field: "wallHeight" | "ceilingHeight" }
  | { kind: "units"; label: string }
  | { kind: "scale"; label: string }
  | { kind: "split"; label: string };

type Entry = { title: string; help: string; info?: true };

const MAP_LAYER: FixAction = { kind: "layer", label: "Map layers" };
const SET_UNITS: FixAction = { kind: "units", label: "Choose units" };
const ACTIONS: Record<string, FixAction> = {
  unmapped_layer: MAP_LAYER,
  no_walls: MAP_LAYER,
  no_plan_geometry: MAP_LAYER,
  units_missing: SET_UNITS,
  units_conflict: SET_UNITS,
  units_implausible: SET_UNITS,
  scale_unconfirmed: { kind: "scale", label: "Set scale" },
  dimension_scale_mismatch: SET_UNITS,
  block_symbol_ambiguous: MAP_LAYER,
  wall_height_missing: { kind: "param", label: "Set wall height", field: "wallHeight" },
  ceiling_height_missing: { kind: "param", label: "Set ceiling height", field: "ceilingHeight" },
  floor_split_unconfirmed: { kind: "split", label: "Confirm floors" },
};
export const actionOf = (code: string): FixAction | undefined => ACTIONS[code];

/** CSS selector of the control a fix action points at (UploadForm / ConventionsPanel). */
export function focusSelector(a: FixAction): string {
  switch (a.kind) {
    case "layer": return 'section[aria-label="Layer conventions"] select';
    case "param": return `#f-${a.field}`;
    case "units": return "#f-units";
    case "scale": return '[aria-label="Change scale"]';
    case "split": return 'input[aria-label^="Name "]:not(:disabled)';
  }
}

// What each engine code means in plain language and what to do about it. `info` = a value the
// engine assumed or a note about the input, not a defect (still counted and listed).
const CATALOG: Record<string, Entry> = {
  ambiguous_pairing: { title: "Unclear wall lines left out", help: "A line pairs with more than one parallel line, so no wall was made from it. Add the wall in the plan editor, or draw it once as a clean pair." },
  layers_auto_mapped: { title: "Walls found without layer names", help: "Nothing was on a wall layer, so walls were worked out from parallel lines. Map your layers under Layer conventions to override." },
  layers_auto_map_skipped: { title: "Walls could not be worked out", help: "Nothing was on a wall layer and the walls could not be inferred (the note says why). Check the drawing units or map your wall layer." },
  noise_segments_skipped: { title: "Lines not read as walls", help: "Lettering, stair treads, frames and other lines that cannot be wall faces were left out of the walls.", info: true },
  traced_lines_straightened: { title: "Traced lines straightened", help: "The drawing looks traced from a picture, so wobbly pieces were joined into straight wall lines. Check the walls against the drawing.", info: true },
  window_from_inner_lines: { title: "Windows found inside walls", help: "A line drawn inside a wall was read as a window. Delete or change it in the plan editor if it is something else.", info: true },
  window_lines_not_read: { title: "Some windows not read", help: "Lines inside a wall looked like windows but did not fit an opening. Add those windows in the plan editor if they are there." },
  wall_ends_joined: { title: "Wall ends joined", help: "Wall ends that almost met another wall were joined to it. Worked out by us, not drawn.", info: true },
  room_closed_virtually: { title: "Rooms closed across doorways", help: "Where a wall stops a doorway short of another wall, the room outline was closed there. Nothing solid was added.", info: true },
  balcony_detached: { title: "Balcony not attached to a wall", help: "A balcony outline touches no wall. It was built as drawn; check the outline and its layer." },
  balcony_overlaps_room: { title: "Balcony overlaps a room", help: "A balcony outline lies over a room, so it is not outside the walls. It was built as drawn; check the layer." },
  ceiling_above_walls: { title: "Ceiling is higher than the walls", help: "Assumed walls were raised to the ceiling so the model stays whole. If you gave the wall height, it was kept and there is a gap above the walls: raise the wall height or lower the ceiling." },
  ceiling_height_defaulted: { title: "Ceiling height assumed", help: "The drawing gives none, so the preset value was used. Enter your own to replace it.", info: true },
  ceiling_height_missing: { title: "Ceiling height needed", help: "Enter the ceiling height in the form before generating." },
  ceiling_not_built: { title: "No ceiling built", help: "A ceiling height was given but there is no floor boundary to build it from." },
  corner_square_inferred: { title: "Corner filled in", help: "The face lines stop at the corner's centre, so the outer square was filled from the two wall thicknesses. Worked out by us, not drawn.", info: true },
  content_not_reconstructed: { title: "Content not modelled", help: "Parts of the drawing (for example roofs, title blocks or floors you excluded) are outside what is reconstructed. Nothing was lost from the file." },
  degenerate_segment: { title: "Zero-length lines", help: "Some lines have no length and were skipped. Clean them up in the drawing." },
  door_swing_ambiguous: { title: "Door drawn opening several ways", help: "The arcs or leaves drawn at this door show more than one way to open, so the swing was not guessed. Set it on the door in the plan editor, or keep one swing per door in the drawing." },
  door_swing_not_found: { title: "Door swing not found", help: "No swing arc or open leaf that fits these doors is drawn, so swing and hinge are left unset. That is right for a sliding or garage door; else set the swing in the plan editor.", info: true },
  block_symbol_ambiguous: { title: "Block that may be a door, window or stair", help: "The block looks like a symbol but not clearly enough to use. Nothing was made from it. Map its layer to the suggested role under Layer conventions to confirm." },
  block_symbol_recognised: { title: "Door, window and stair blocks recognised", help: "Blocks were recognised by their shape and name and used (the confidence is in each note). Check them; map the layer to override.", info: true },
  dimension_scale_mismatch: { title: "Dimensions disagree with the drawing scale", help: "Measured DIMENSION values do not match the lengths between their points, so the drawing units may be wrong. Nothing was changed: choose the suggested unit to override the header." },
  block_element_inferred: { title: "Element inferred from block geometry", help: "A door, window or stair was made from a block's shape alone (its name says nothing), so confidence is medium. Confirm it, or delete it in the plan editor." },
  dimension_unit_interpreted: { title: "Dimension text read in another unit", help: "These dimensions have no unit and only match the drawing if their text is in cm, in, ft or m. They were read that way; check the dimension style units." },
  dimension_text_unreadable: { title: "Dimension text not compared", help: "These dimensions carry text that is not a plain number with a unit, so they could not be checked against the drawing." },
  picture_auto_read: { title: "Walls read from the picture", help: "These walls were found in the picture and built automatically, with low confidence. Check each one against the picture in the plan editor, and fix or remove the wrong ones." },
  edit_target_missing: { title: "Edit no longer applies", help: "An edit points at something that was changed in the drawing since it was made, so it was skipped. Redo it in the plan editor if it is still wanted." },
  edit_opening_removed: { title: "Edit removed an opening", help: "A door or window was dropped because an edit made it impossible (the reason is listed). Check it in the plan editor." },
  edit_wall_not_built: { title: "Wall cannot be built as drawn", help: "The added or moved wall clashes with the lines around it, so nothing was saved. Move it clear of other walls, or draw it exactly onto them." },
  edit_wall_lost: { title: "Edit would remove walls", help: "Saving would also lose walls that no edit removes, so nothing was saved. Remove them too if that is intended, or change the edit." },
  edit_room_lost: { title: "Edit would open up a room", help: "Saving would leave walls apart so a room no longer closes, so nothing was saved. Keep the walls joined, or remove the wall to merge rooms." },
  walls_above_ceiling: { title: "Walls taller than the ceiling", help: "The wall height is above the ceiling height, so walls would poke through the ceiling. Lower the wall height or raise the ceiling height." },
  column_height_missing: { title: "Column height missing", help: "Columns have no height because there is no ceiling height to take it from (for example no walls). Set the ceiling height in Parameters." },
  stair_rise_param_missing: { title: "Stair rise not set", help: "No stair rise setting was found. Choose a building type or set the stair rise in Parameters." },
  plans_overlaid: { title: "Two plans on top of each other", help: "The drawing holds two plans in the same place, perhaps an old and a new version, and both were built. Hide or remove one of them in the CAD file and upload it again." },
  stair_too_many_risers: { title: "Too many stair steps", help: "The stair would need more steps than allowed, so no steps were built. Check the drawing units and the stair rise in Parameters." },
  ifc_no_storeys: { title: "IFC file has no storeys", help: "The IFC file contains no building storey, so there are no floors to read. Export it again with storeys." },
  ifc_units_missing: { title: "IFC file has no length unit", help: "The IFC file does not say which length unit it uses, and it is not guessed. Export it again with units." },
  pdf_curve_approximated: { title: "Curves read as straight lines", help: "Curved paths in the PDF were read as straight segments between their anchor points, so arcs are approximate." },
  pdf_fill_ignored: { title: "Filled shapes read as outlines", help: "Shapes that are both outlined and filled were read by their outline only." },
  pdf_images_ignored: { title: "Pictures in the PDF ignored", help: "Raster images on the page are not turned into a model. Only vector lines are read.", info: true },
  pdf_page_rotated: { title: "PDF page is rotated", help: "The page is rotated; coordinates are used as drawn, unrotated. Check the result against the page." },
  dwg_converted: { title: "Converted from DWG", help: "DWG conversion is not always reliable. Check the plan against your drawing; if something is missing, save it as DXF in your CAD program and upload that.", info: true },
  pdf_scale_applied: { title: "PDF drawn at your scale", help: "The PDF was converted at the scale you confirmed, so every length in the plan depends on it. If sizes look wrong, convert it again with the right scale.", info: true },
  pdf_objects_skipped: { title: "Some PDF paths skipped", help: "Paths with fewer than two points cannot be walls or lines and were left out. Everything else was converted." },
  arc_treated_straight: { title: "Very shallow or huge curve read as straight", help: "A curve that bends less than the tolerance, or has an enormous radius, cannot be cut into useful chords, so it was read as a straight line (or, for a circle, left out). Check that wall in the plan." },
  ifc_roof_holes_ignored: { title: "Roof openings not imported", help: "The IFC roof has openings in plan. They are not carried over, so the roof is built solid. Check the roof." },
  ifc_roof_approximated: { title: "Roof is not a rectangle", help: "The IFC roof is not a rectangle in plan, so it was imported as its bounding rectangle. Check the roof outline." },
  ifc_stair_approximated: { title: "Stair is not a rectangle", help: "The IFC stair is not a rectangle in plan, so it was imported as its bounding rectangle. Check the stair." },
  ifc_roof_fallback: { title: "Roof exported as a flat roof", help: "The IFC file shows this pitched roof as a flat sheet. The model in the viewer is the same." },
  ifc_ceiling_height_missing: { title: "IFC storey has no ceiling height", help: "The storey has no room (IfcSpace) to take a ceiling height from, and none is assumed. Set the ceiling height in Parameters." },
  ifc_column_approximated: { title: "Column is not a rectangle or circle", help: "The IFC column is neither a rectangle nor a circle in plan, so it was imported as its bounding rectangle. Check it." },
  ifc_column_no_height: { title: "IFC column has no height", help: "The column has no height, so it was not imported." },
  ifc_elevation_inferred: { title: "Storey level worked out", help: "The IFC storey has no elevation, so the lowest element level is used. Check the floor height.", info: true },
  ifc_footprint_parts: { title: "Element has several separate parts", help: "The IFC element splits into separate parts in plan. Only the largest was imported." },
  ifc_geometry_unreadable: { title: "IFC geometry could not be read", help: "The shape of this IFC element could not be read, so it was not imported. Export the file again if it matters." },
  ifc_no_geometry: { title: "IFC element has no shape", help: "The element carries no geometry, so it was not imported." },
  ifc_not_in_storey: { title: "IFC element outside every storey", help: "These elements are not placed in any building storey, so they were not imported. Assign them to a storey and export again." },
  ifc_opening_invalid: { title: "IFC opening does not fit its wall", help: "A door or window does not fit its wall (the reason is listed), so it was not imported." },
  ifc_opening_no_host: { title: "IFC door or window without a wall", help: "The door or window is not in an opening of an imported wall, so it was not imported." },
  ifc_opening_not_axis_aligned: { title: "Opening in a turned wall", help: "Openings need a wall that runs along x or y. This one sits in a turned wall, so it was not imported." },
  ifc_roof_unclassified: { title: "IFC roof type not imported", help: "Only flat, gable and hip roofs are imported. This roof has another type, or is not taller than a roof sheet, so it was left out." },
  ifc_slab_no_thickness: { title: "IFC slab has no thickness", help: "The slab has no thickness, so it was not imported." },
  ifc_slab_off_elevation: { title: "Slab does not start at the storey level", help: "The slab starts away from the storey elevation. The elevation is read as the underside of the floor slab. Check the heights.", info: true },
  ifc_stair_steps_unreadable: { title: "IFC stair steps not read", help: "The stair's steps are uneven or unreadable (not a straight block stair), so it was imported as its footprint only." },
  ifc_unsupported_entity: { title: "IFC elements not imported", help: "These IFC element types are not supported yet, so they were not imported. They are listed with the storey they belong to." },
  ifc_wall_approximated: { title: "Wall is not a rectangle", help: "The IFC wall is not a rectangle in plan, so it was imported as its bounding rectangle. Check it." },
  ifc_wall_degenerate: { title: "IFC wall has no height or thickness", help: "The wall has no height above the finished floor or no thickness, so it was not imported." },
  roof_outline_repaired: { title: "Roof outline repaired", help: "The roof outline had a defect, so it was repaired before building. Check the roof shape." },
  roof_overhang_closed: { title: "Roof overhang closed a notch", help: "The overhang would close a narrow notch of the outline, so the roof was built without an overhang." },
  roof_ridge_cap_omitted: { title: "Ridge cap left out", help: "The ridge cap does not fit this roof, so it was left out. The roof itself is unchanged." },
  roof_shed_simplified: { title: "Shed roof outline simplified", help: "The roof outline has many points, so the shed roof was built on a slightly simplified outline (within a few centimetres) to keep it fast.", info: true },
  dxf_read_tolerantly: { title: "Drawing read with repairs", help: "The file has small format defects, so it was repaired while reading. Check the result against the drawing." },
  hidden_content_not_built: { title: "Hidden parts left out", help: "Some layers are off or frozen in the drawing, or some objects are marked invisible, so they were not built. If you need them, make them visible in the CAD file and upload it again." },
  wall_layers_hidden: { title: "Everything is hidden", help: "Every line of this drawing is marked invisible, so there is nothing to build. Make the lines visible in the CAD file and upload it again." },
  hidden_walls_built: { title: "Hidden walls were used", help: "The drawing shows no walls, so the hidden layers that hold them were read. If this is the wrong version of the plan, make the right layers visible in the CAD file and upload it again." },
  plan_only_in_paper_space: { title: "The plan is only on a paper layout", help: "This model was made before plans on paper layouts could be read. Generate it again." },
  plan_read_from_paper: { title: "Plan read from a paper layout", help: "The model space of this drawing has no lines, so the plan was read from the paper layout that shows the most walls. Check a length you know." },
  external_reference_missing: { title: "A linked file is missing", help: "The drawing shows another file that was not uploaded, so that part is missing. Bind the file into the drawing in the CAD program and upload it again." },
  duplicates_counted_once: { title: "Exact copies counted once", help: "Some objects are drawn twice in the same place. Each was read once; the shape is unchanged.", info: true },
  layer_states_separated: { title: "One drawing state read", help: "The wall layers hold more than one state of the drawing, such as original and new. Only the most likely one was read; the note says which. Check that it is the one you want, or map the layers under Layer conventions to choose another." },
  insert_zero_scale: { title: "Block with zero size skipped", help: "A block is placed with a scale of zero, so it has no size and was left out. Fix its scale in the CAD file if it should show." },
  polyline_width_ignored: { title: "Polyline widths ignored", help: "A polyline has vertex widths. They are not wall thickness, so the wall thickness setting is used instead." },
  trace_floor_empty: { title: "Nothing traced yet", help: "This floor was made from a picture and has no walls yet. Draw them over the picture in the plan editor." },
  opening_chord_deviates: { title: "Opening on a curved wall", help: "A door or window marker sits on a curve, and its straight width differs from the curve. Check its width." },
  opening_faceted: { title: "Curved window in panes", help: "A wide window on a curved wall is built as several flat panes that follow the curve.", info: true },
  wall_gap_healed: { title: "Small wall gaps closed", help: "Gaps up to a few millimetres between two collinear wall lines were closed by joining the lines (size listed). Larger gaps are never closed; fix the drawing if a gap was meant.", info: true },
  elevation_defaulted: { title: "Floor elevation assumed", help: "No elevation was given, so one was derived. Enter the real elevation if you know it.", info: true },
  floor_alignment_mismatch: { title: "Floors do not line up", help: "The outlines of two adjacent floors are clearly offset or differ. Nothing was moved. If a floor is shifted, set its plan offset under Building on the project page." },
  floor_data_unreadable: { title: "Floor data unreadable", help: "The stored model of a floor is missing or unreadable, so it was left out of the building checks." },
  facade_canopy_skipped: { title: "Entrance canopy left out", help: "There was no room or height for the canopy over the main entrance, so none was built. The door and step are unaffected." },
  facade_entrance_inferred: { title: "Main entrance chosen", help: "The entrance step and canopy go on the exterior ground-floor door on the longest outside wall. This is our choice, not drawn; nothing else depends on it.", info: true },
  facade_entrance_no_room: { title: "No room for an entrance step", help: "Something stands in front of the main entrance, so no step or canopy was built." },
  facade_lintel_skipped: { title: "Lintel left out", help: "There is no room between this opening and the wall top for a lintel, so none was built." },
  floor_no_outline: { title: "Floor has no outline", help: "A floor has no walls or floor outline, so its alignment could not be checked.", info: true },
  pairing_stale: { title: "Stair pairing dropped", help: "A pairing you set refers to a stair or floor that no longer exists or is no longer adjacent. Pair the stairs again." },
  stair_no_floor_above: { title: "Stair on the top floor", help: "There is no floor above this stair, so it leads nowhere. Fine for roof access; otherwise add the floor above.", info: true },
  stair_rise_mismatch: { title: "Stair rise differs from the floor gap", help: "The stair rises a different height than the distance to the next finished floor. Fix the floor elevations or the ceiling and slab parameters." },
  stair_unpaired: { title: "Stair not paired with a flight above", help: "No flight on the next floor lies over this stair. Pair it under Building on the project page, or add the stair above." },
  floor_split_unconfirmed: { title: "Floors need confirming", help: "This drawing holds several floors. Confirm which to build, with names and elevations." },
  gap_closed_by_jamb_pair: { title: "Gap closed by two short lines", help: "Two short lines close the ends of a wall gap. They were read as the sides of a door or window, not as a small wall. Check the opening in the plan editor." },
  invalid_balcony: { title: "Unusable balcony outline", help: "A balcony outline is not a closed, valid polygon, so no balcony was built from it." },
  invalid_column: { title: "Unusable column", help: "A column must be a circle or a closed outline with straight sides that does not cross itself. This one was not built." },
  invalid_floor_boundary: { title: "Floor outline not used", help: "A floor outline crosses itself and has no clear shape, so it was left out and the floor follows the walls. Fix the outline in the drawing if the floor looks wrong." },
  floor_boundary_repaired: { title: "Floor outline repaired", help: "A floor outline crossed itself at a small spot. It was repaired, and its area stays the same as drawn." },
  invalid_opening_marker: { title: "Door or window marker is not a rectangle", help: "The opening was made from the smallest rectangle around the marker. If that has no usable size, none was made. Check its size and place." },
  invalid_ramp: { title: "Unusable ramp outline", help: "A ramp outline must be a closed rectangle (4 vertices), at any angle. This one was not built." },
  invalid_roof: { title: "Unusable roof outline", help: "A roof-plan outline must be a closed, valid polygon. This one was not used." },
  invalid_stair: { title: "Unusable stair outline", help: "A stair outline must be a closed rectangle (4 vertices), at any angle. This one was not built." },
  ifc_facade_proxy: { title: "Facade parts exported as generic elements", help: "IFC has no type for the plinth, sills, lintels, reveals, step or canopy here, so each is a generic building element. Nothing was dropped.", info: true },
  layer_ignored_by_user: { title: "Layers you chose to ignore", help: "These layers were not read because you mapped them to ignore.", info: true },
  lintel_below_sill: { title: "Lintel height not above the sill", help: "The lintel height you gave is not above the window sill, so window heights were not derived from it." },
  multiple_opening_markers: { title: "Several markers in one gap", help: "Markers side by side each became an opening. Of markers on top of each other, the best fit was built and the others were left out. Check which one is right." },
  no_closed_rooms: { title: "No closed rooms", help: "The walls enclose no region, so no rooms were built. Check that wall outlines close." },
  no_walls: { title: "No walls found", help: "No paired wall lines were recognised. Check the layer names (map your layers under Layer conventions) and that walls are drawn as parallel line pairs." },
  non_orthogonal_segment: { title: "Slanted wall lines", help: "Only horizontal and vertical walls are supported, so slanted lines were not read." },
  open_floor_boundary: { title: "Floor outline not closed", help: "A floor outline is open. Close the polyline." },
  opening_detail_skipped: { title: "Opening too small for a frame", help: "These openings are too small for a frame around a door leaf or glass, so they are plain holes." },
  opening_dimension_defaulted: { title: "Door and window sizes assumed", help: "No height or sill was given for these, so preset values were used.", info: true },
  opening_exceeds_wall_height: { title: "Opening taller than its wall", help: "A door or window was higher than its wall, so its top was lowered to the top of the wall. Check the heights." },
  opening_host_mismatch: { title: "Opening between different walls", help: "The walls on either side differ in thickness or position. The opening was put in the wall that fits its marker best. Check it." },
  opening_marker_mismatch: { title: "Marker does not fill its gap", help: "The opening was made as wide as the gap in the wall lines, not as the marker. Check its size." },
  opening_marker_outside_wall: { title: "Marker not on a wall", help: "The opening was put in the one wall close beside the marker. With no wall near, or more than one, none was made. Check it, or add it in the plan editor." },
  opening_marker_without_gap: { title: "Marker over solid wall", help: "The wall lines run on under the marker, so the opening was cut into the wall there. Over a wall corner, none was made. Check it." },
  opening_spans_multiple_gaps: { title: "Marker covers several gaps", help: "One marker covers more than one wall gap, so each gap got an opening and the wall between stayed. Check them." },
  opening_symbol_ignored: { title: "Door and window symbols skipped", help: "Swings, leaves, glass lines and tags on opening layers are never geometry, so they were skipped.", info: true },
  cavity_wall_read: { title: "Cavity wall read as one wall", help: "A wall drawn as 3-4 parallel lines over the same run was read as one wall as thick as its outer faces. Check it against the drawing.", info: true },
  wall_fragments_merged: { title: "Broken wall pieces joined", help: "Short breaks in a traced wall, narrower than any door, were closed. Check them in the plan editor.", info: true },
  room_closed_over_gaps: { title: "Rooms closed over gaps", help: "The walls did not close these rooms, so they were closed over gaps such as doorways. Check each outline and fix the walls in the plan editor." },
  single_line_walls_used: { title: "Single-line walls", help: "Some walls are drawn as one line, so their thickness is not known. They were read at an assumed thickness because the double-line walls left rooms open. Check them and set the real thickness in the plan editor." },
  walls_from_hatching: { title: "Walls read from hatching", help: "The drawing marks its walls by hatching, so only the hatched strips were read as walls. Other lines were left out. Check no wall is missing.", info: true },
  orphan_door_swing: { title: "Door swing without a marker", help: "A door swing arc is not on any door marker. There may be an unmarked door." },
  ambiguous_pairing_resolved: { title: "Ambiguous wall line resolved", help: "A wall line had partners at different distances; one clearly shared the line and the others only touched it, so it was paired and the others listed as rejected. Check the walls if one looks wrong.", info: true },
  floor_boundary_inferred: { title: "Floor outline inferred", help: "The drawing has no floor outline, so one was derived from the closed wall perimeter (the inside faces of the walls). Draw a closed polyline on the floor layer to replace it.", info: true },
  floor_boundary_not_inferred: { title: "No floor outline", help: "The drawing has no floor outline and its walls do not close, so no floor, slab or walking surface was made. Close the wall outline or draw the floor as a closed polyline." },
  opening_cut_into_wall: { title: "Wall cut for an opening", help: "A door or window marker lay exactly across a solid wall, so the wall was cut at the marker and the opening made from it. Check the opening if the marker was only decoration.", info: true },
  opening_from_symbol: { title: "Opening read from its symbol", help: "A door swing, a sliding panel, window lines or only the two edges of an open passage were drawn at a wall with no marker on a door or window layer, so the opening was made from that symbol. Check its kind and width.", info: true },
  opening_symbol_unplaced: { title: "Door or window symbol not placed", help: "A door or window symbol lies on no wall that was read, fits two walls equally, or shares its place with another opening. Check that spot and add or correct the opening in the plan." },
  short_cross_pair_ignored: { title: "Wall end caps not built as a wall", help: "Two short lines further apart than they are long covered the same material as a real wall: they are its end caps, not a second wall, so nothing was built from them." },
  outline_read_as_void: { title: "Closed outline read as a space", help: "A narrow closed outline has a wall face beyond every side, so it was read as the space between walls (a closet or a shaft), not as a solid wall. Check that spot in the plan." },
  outline_beside_wall: { title: "Closed outline built beside a wall", help: "A closed outline on the wall layer lies flat against another wall and was built as a wall. It may be a second leaf or a lining, or a cupboard drawn on the wall layer: delete it if so." },
  overlapping_walls: { title: "Two walls drawn in one place", help: "A closed wall outline lies over another wall. Where one lies inside the other, only the larger was built; otherwise both were. Delete the one that is wrong." },
  unmarked_gap_bridged: { title: "Wall gap made an opening", help: "A gap in a wall had no marker but a plausible door or window width, so it was made an opening (a door when a swing arc is at it, else an open passage with no leaf or glass). Mark it on the door or window layer to say otherwise.", info: true },
  wall_end_caps_consumed: { title: "Wall end caps taken", help: "Loose short lines closing the end of a wall across its full thickness were taken as that wall's end cap.", info: true },
  overlapping_wall_lines: { title: "Overlapping wall lines merged", help: "Lines lay on top of each other on the same line, so they were merged into one (same extent, nothing moved). Check the list if a wall looks wrong." },
  partial_wall_gap: { title: "Wall gap broken on one side only", help: "One face of a wall runs on across a gap while the other is broken. With a door or window marker there, the opening was built. Otherwise check the gap." },
  railing_height_defaulted: { title: "Railing height assumed", help: "The drawing gives none, so the preset value was used. Set it under Parameters.", info: true },
  railing_height_missing: { title: "No railing height", help: "Choose a building type or set the railing height so balcony railings can be built." },
  ramp_slope_steep: { title: "Ramp steeper than the limit", help: "The ramp is drawn too short for the rise (ceiling + slab). It was built as drawn; lengthen it or check the heights." },
  roof_base_unknown: { title: "Roof has no base height", help: "The roof sits on the wall tops, and there is no wall height, so it was recorded but not built." },
  roof_not_top_floor: { title: "Roof outline on a lower floor", help: "Only the top floor of a project gets a roof, so a roof-plan outline on another floor was not built." },
  floor_not_rebuilt: { title: "A floor needs another look", help: "It depends on a floor that changed, but could not be built again. Add it again from its drawing." },
  roof_on_lower_floor: { title: "A lower floor still has a roof", help: "The previous top floor could not be regenerated without its roof. Re-generate it from the project." },
  roof_outlines_overlap: { title: "Roof outlines overlap", help: "Two roof-plan outlines overlap. Both were built as drawn; check the drawing." },
  roof_pitch_defaulted: { title: "Roof pitch assumed", help: "No pitch was given, so the preset value was used. Set it under Parameters.", info: true },
  roof_outline_invalid: { title: "Roof outline not usable", help: "The roof outline is not a closed shape with an area. A flat roof was built instead." },
  roof_skeleton_failed: { title: "Roof shape too complex", help: "A sloped roof could not be built over this outline. A flat roof was built instead." },
  roof_type_unsupported: { title: "Roof type not available", help: "This roof type is not available yet. A flat roof was built instead." },
  roof_pitch_invalid: { title: "Roof pitch not usable", help: "A gable or hip roof needs a pitch above 0 and below 90 degrees. A flat roof was built instead." },
  roof_pitch_unknown: { title: "Roof pitch needed", help: "A gable or hip roof needs a pitch. Choose a building type or set it under Parameters. A flat roof was built instead." },
  roof_ridge_ambiguous: { title: "Square gable roof", help: "On a square outline the ridge direction is unknown, so a flat roof was built. Use a hip roof or a rectangular outline.", info: true },
  roof_shape_unsupported: { title: "Roof shape not supported", help: "Gable and hip roofs need an axis-aligned rectangular outline. A flat roof was built instead.", info: true },
  roof_shed_pitch_lowered: { title: "Shed pitch lowered", help: "A shed roof rises to one side, so the default pitch was lowered to keep its high side low. Set a pitch under Parameters to choose your own.", info: true },
  roof_shed_rise_high: { title: "Tall shed roof", help: "With this pitch the high side of the shed roof rises very far. Your pitch was kept; lower it under Parameters for a flatter roof." },
  roof_style_assumed: { title: "Roof chosen by house style", help: "The roof was picked from the house style, which the room names or your choice gave. Change the house style or roof type under Parameters.", info: true },
  house_style_assumed: { title: "Window shades assumed", help: "The room names suggest a house style with shades over the windows, so they were added. Change the house style under Parameters.", info: true },
  roof_cabin_assumed: { title: "Stair room added on the roof", help: "A stair climbs to the flat roof, so a small covered room with a door was added over it. It is not in your drawing.", info: true },
  roof_cabin_skipped: { title: "No way out to the roof", help: "A stair room with a door could not be fitted on the flat roof, so none was built. Check the stair and the roof outline." },
  roof_courtyard_flat: { title: "Roof made flat for a courtyard", help: "A sloped roof cannot yet be built around an open courtyard, so a flat roof was built." },
  roof_courtyard_skipped: { title: "Courtyard roofed over", help: "A room open to the sky reaches the roof edge, so the roof was left over it. Check the roof there." },
  facade_sunshade_skipped: { title: "Window shade left out", help: "There was no room for a shade over this window, so none was built. The window is unaffected." },
  ifc_cabin_proxy: { title: "Roof stair room exported as generic elements", help: "The stair room on the roof is exported as generic building elements in IFC.", info: true },
  outdoor_area_inferred: { title: "Outdoor area worked out", help: "A veranda, balcony or terrace was built from its name and the lines around it. No railing is drawn, so none was built.", info: true },
  canopy_assumed: { title: "Light roof added", help: "A light roof was built over a covered veranda or terrace. Its height, slope and posts are assumed.", info: true },
  canopy_skipped: { title: "Light roof left out", help: "There is too little height for a roof over the covered area, so none was built." },
  terrace_stair_inferred: { title: "Roof stair added", help: "No drawn stair reaches the terrace, so a straight stair was placed outside the quietest wall. Draw your own on the stair layer to replace it.", info: true },
  terrace_no_stair: { title: "Terrace has no stair", help: "No drawn stair reaches the terrace and none fits outside the walls (or this is not the ground floor). The deck was built without one; draw a stair on the stair layer." },
  stairwell_clipped: { title: "Stair opening clipped", help: "The stair reaches past the floor outline, so the opening over it stops at the edge. Check the headroom there or move the stair inside the outline." },
  terrace_stair_level: { title: "Stair does not meet the roof", help: "A drawn stair climbs more than one riser away from the roof deck, so it was not used for the terrace." },
  terrace_stair_no_landing: { title: "No room at the stair head", help: "A drawn stair has no deck beyond its head to step onto, so it was not used for the terrace." },
  terrace_railing_too_long: { title: "Railing too long", help: "The terrace railing would need more bays than the limit, so no railing was built. Check the terrace outline and the drawing units." },
  terrace_railing_low: { title: "Railing not above the kerb", help: "The railing height is not above the terrace kerb, so no railing was built. Raise the railing height under Parameters." },
  ifc_railing_proxy: { title: "Railing exported as a proxy", help: "Terrace railings have no fitting IFC type here and are exported as generic building elements.", info: true },
  roof_type_defaulted: { title: "Roof type assumed", help: "No roof type was given, so the building-type preset was used (flat for commercial, gable for residential). Set it under Parameters.", info: true },
  roof_shape_fallback: { title: "Roof built flat", help: "The roof type was assumed (gable) but the outline is not a plain rectangle, or is square, so the roof is flat. Choose a roof type under Parameters to change it.", info: true },
  roof_type_unknown: { title: "No roof type", help: "Choose a building type or set the roof type under Parameters to get a roof.", info: true },
  roof_without_walls: { title: "Roof outline without walls", help: "There are no walls, so no roof was built (its height comes from the walls)." },
  room_split_by_outlines: { title: "Open space split into rooms", help: "No wall parts these rooms, but the drawing outlines each of them, so the space was split along the edge they share. Draw a wall there if there is one." },
  room_has_obstruction: { title: "Free-standing wall inside a room", help: "A wall piece not joined to the room's walls stands inside it; its area is excluded from the room." },
  room_label_unplaced: { title: "Text outside any closed room", help: "These text labels lie in no closed room: the room outline may be open, or the text is outside the walls. The text is not used as a name." },
  room_name_ambiguous: { title: "Several labels in one room", help: "Every label that is a room's name was used, or else the first one (top to bottom, left to right). Remove the extras or map their layer to ignore." },
  room_name_defaulted: { title: "Room names assumed", help: "No text label was found inside these rooms, so numbered names were used. Add a TEXT or MTEXT label inside the room.", info: true },
  room_outline_open: { title: "Wall outline not closed", help: "Some wall ends are not joined to another wall, so no room closes through them. Join the walls in the drawing." },
  room_region_unusable: { title: "Room region not usable", help: "A closed region was not made a room: free-standing wall pieces cut it up, or it is too small to be one." },
  rooms_not_built: { title: "Rooms not built", help: "There are no walls, so text labels were not used as room names." },
  slab_hole_without_floor: { title: "Room without a floor outline", help: "An enclosed space has no closed polyline on the floor layer, so it got no floor slab (and no walking surface). Draw the floor outline, or ignore this for a courtyard." },
  slab_thickness_defaulted: { title: "Slab thickness assumed", help: "The drawing gives none, so the preset value was used. Set it under Parameters.", info: true },
  stair_arrow_orphan: { title: "Arrow line outside any stair or ramp", help: "A line on a stair or ramp layer lies inside no outline of its kind and was not used." },
  stair_direction_ambiguous: { title: "Several arrows on one stair or ramp", help: "Keep one arrow line per flight; the direction was not guessed and nothing was built." },
  stair_direction_missing: { title: "Stair or ramp without an arrow", help: "Draw a line inside the outline from the bottom of the flight towards the top. Without it the direction is unknown and no steps or slope are built." },
  stair_direction_unusable: { title: "Arrow line not usable", help: "The arrow must be a horizontal or vertical line of non-zero length. Nothing was built." },
  stair_rise_unknown: { title: "Total rise unknown", help: "Steps need the ceiling height and slab thickness. Choose a building type or set them under Parameters." },
  stair_run_mismatch: { title: "Drawn stair does not match the tread parameter", help: "The drawn length over the number of treads differs from the stair run parameter. Built as drawn; adjust the drawing or the parameter." },
  stair_too_low: { title: "Rise too small for a stair", help: "The total rise is under 1.5 risers, so no steps were built." },
  unexplained_region: { title: "Enclosed area left empty", help: "An area enclosed by wall lines is neither a wall nor a junction, so it was left empty." },
  scale_unconfirmed: { title: "Drawing scale needed", help: "The drawing looks like a sheet, and its real size could not be worked out for certain. Give the scale (the best guess is suggested), or 1 if the sizes are already right." },
  scale_inferred: { title: "Scale worked out", help: "The drawing is at a sheet scale, and the scale was worked out from things of known size such as doors and stairs. Change it if a length you know is different." },
  units_corrected: { title: "Units corrected", help: "The drawing's stated units give an impossible building, so another unit was used. Change the scale if a length you know is different." },
  scale_user_provided: { title: "Your scale used", help: "The drawing was read at the scale you gave, so every length depends on it.", info: true },
  scale_cues_limited: { title: "Part of the drawing measured", help: "The drawing is very dense, so only part of it was used to work out the scale. Check a length you know." },
  sheet_titles_limited: { title: "Some floor titles not read", help: "The sheet has more floor titles than are read. Check the floor names." },
  perception_skipped: { title: "Drawing too dense to interpret", help: "The drawing has too many lines to work out its sheet, text and scale. Clean it up, or give the scale yourself." },
  room_names_from_text: { title: "Room names read from the picture", help: "These names were read from lettering traced as lines. Rename any that are wrong in the plan editor.", info: true },
  traced_text_unread: { title: "Some lettering not read", help: "Some groups of small strokes could not be read as text. Nothing else depends on them.", info: true },
  text_glyphs_capped: { title: "Some strokes not checked for text", help: "The drawing has more small strokes than are examined for text, so a label may be missing." },
  text_clusters_capped: { title: "Some lettering skipped", help: "Only the largest groups of traced lettering were read, so a label may be missing." },
  text_budget_reached: { title: "Text reading stopped early", help: "Reading traced lettering reached its time or size limit, so a label or note may be missing." },
  ocr_unavailable: { title: "Traced text not read", help: "The text reader could not start, so lettering drawn as lines was not read. The geometry is unaffected." },
  ocr_failed: { title: "Some traced text failed", help: "Some groups of lettering could not be read. Check room names and notes." },
  units_conflict: { title: "Units conflict", help: "The units you gave contradict the drawing's header. Fix the drawing or drop the units." },
  units_missing: { title: "Units needed", help: "The drawing does not say its units, and nothing in it proves them. Choose the unit in the form; if one fits, it is suggested." },
  units_inferred: { title: "Units worked out", help: "The drawing does not say its units, so they were taken from its written dimensions. Choose the units yourself if a length you know is different." },
  cad_tags_ignored: { title: "CAD data in texts skipped", help: "Some texts hold data of the CAD program, not names, so they were not used as room names." },
  units_unsupported: { title: "Unknown drawing units", help: "This was read before unknown units could be chosen. Read the drawing again and choose the unit." },
  units_user_provided: { title: "Units taken from you", help: "The drawing has no units, so the ones you chose were used.", info: true },
  unmapped_layer: { title: "Layers not mapped", help: "These layers are not read. Map them under Layer conventions if they hold walls, floors, doors or windows." },
  unmarked_wall_gap: { title: "Wall gaps without a marker", help: "A gap has no door or window marker, so it was left as a full-height void." },
  unpaired_segment: { title: "Wall lines without a partner", help: "These lines have no parallel partner at a wall thickness, so they were not made into walls." },
  arc_tessellated: { title: "Curved wall cut into chords", help: "A curved wall line was cut into short straight pieces so it can be paired, joined and built. Each note gives the radius, sweep, chord count and the largest gap to the true curve.", info: true },
  arc_chords_coarse: { title: "Curved wall coarser than the limit", help: "A chord limit or the wall thickness kept the chords longer than the sagitta limit, so the curve looks more faceted here. Nothing was dropped." },
  arc_unpaired: { title: "Curved wall line without a partner", help: "A curved line has no concentric partner with the same start and sweep, so it cannot form a wall. Draw both faces as arcs about one centre over the same angles." },
  opening_snapped_to_chord: { title: "Opening placed on a curved wall", help: "A door or window marker on a curved wall was turned onto the straight chord under it and sized to the wall thickness. Its length is kept.", info: true },
  opening_straddles_chords: { title: "Opening runs past its chord", help: "A door or window marker on a curved wall is longer than the chord under it or runs past the wall end, so it was not moved. Move it onto the wall." },
  unsupported_arc: { title: "Curved line not read", help: "Arcs, circles and bulged polylines on a wall layer are read as straight chords now. This one is not: it is an ellipse or spline, on another layer, or too degenerate to cut (a zero-length or near full-turn bulge)." },
  unsupported_entity: { title: "Unsupported drawing objects", help: "These object types are not read in this version and were skipped." },
  unsupported_extrusion: { title: "Objects drawn on a tilted plane", help: "These objects are not parallel to the plan and cannot be placed, so they were skipped." },
  unsupported_opening_block: { title: "Door or window block not used", help: "The block has no rectangular footprint (a flat leaf line, a rotation that is not a quarter turn, or no geometry), so no opening was made from it. Draw a closed rectangle marker filling the wall gap instead." },
  opening_from_block: { title: "Openings read from blocks", help: "These openings come from the bounding box of a door or window block, not a drawn marker. Check their sizes.", info: true },
  no_plan_geometry: { title: "No floor plan in this drawing", help: "Nothing lies on a wall or floor layer, and no lines, outlines or hatches on the other layers read as walls. This may be a title sheet or a detail. If it is a plan, map its layers under Layer conventions." },
  units_implausible: { title: "Drawing size looks wrong for its units", help: "The walls are far smaller or larger than a building, so the drawing may be in other units than its header says. Nothing was changed: choose the real unit in the form to override the header." },
  units_overridden: { title: "Header units overridden", help: "You chose units that differ from the drawing header, and yours were used.", info: true },
  wall_height_below_standard: { title: "Walls are lower than standard", help: "The wall height is below the usual minimum, so tall furniture is lowered or left out to stay under the walls. The height is kept as given. Raise it in the project parameters; 2700 mm is the standard." },
  wall_height_defaulted: { title: "Wall height assumed", help: "The drawing gives none, so the preset value was used. Enter your own to replace it.", info: true },
  wall_height_missing: { title: "Wall height needed", help: "Enter the wall height in the form before generating." },
  wall_role_conflict: { title: "Wall on conflicting role layers", help: "A wall is drawn on both the exterior and interior layers, so its position decided: a wall on the outside of the building is exterior. Check it if it looks wrong." },
  wall_role_inferred: { title: "Wall roles inferred", help: "No role layer was found, so exterior/interior was worked out from the geometry. Use role layers to be exact.", info: true },
  wall_without_length: { title: "Wall lines barely overlap", help: "Two wall lines face each other over almost no length, so no wall was built there. If a wall was meant, draw both lines over the same run." },
  block_exploded: { title: "Block read through its parts", help: "A block on a wall or floor layer was read by its contents, not as one object. Each source is listed by its insert handle and entity number. Check the walls and floors it made." },
  line_not_planar: { title: "Sloped wall line flattened", help: "A wall line slopes in height. It was read flat onto the plan, so its slope is not built. Redraw it level if it should be flat." },
  edit_value_out_of_range: { title: "Edit value outside usual range", help: "A saved edit sets a thickness or height outside the usual range. It was applied as saved. Check the value and change it if it is a typo." },
  room_label_opening_skipped: { title: "Opening label not used as room name", help: "A text label names a door or window, not a room, so it was not used as a room name. Rename the label if it is a room." },
};

export const catalogEntry = (code: string): Entry | undefined => (Object.hasOwn(CATALOG, code) ? CATALOG[code] : undefined);

const humanize = (code: string) => {
  const t = code.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export const levelOf = (i: Issue): Level =>
  i.severity === "blocking" ? "error" : catalogEntry(i.code)?.info || i.code.endsWith("_defaulted") ? "info" : "warning";

/** `info` groups are still engine *warnings* (severity is never changed); `tag` says why they are quieter. */
export type IssueGroup = { code: string; title: string; help: string; level: Level; issues: Issue[]; tag?: string; action?: FixAction };

const ORDER: Record<Level, number> = { error: 0, warning: 1, info: 2 };

/** Group by code, most severe first, then largest, then title. Every issue lands in exactly one group. */
export function groupIssues(issues: Issue[]): IssueGroup[] {
  const by = new Map<string, IssueGroup>();
  for (const i of issues) {
    const level = levelOf(i);
    const key = `${level}:${i.code}`; // one code never mixes levels
    let g = by.get(key);
    if (!g) {
      const e = catalogEntry(i.code);
      g = {
        code: i.code,
        title: e?.title ?? humanize(i.code),
        help: e?.help ?? "See the details below.",
        level,
        issues: [],
        ...(i.code.endsWith("_defaulted") ? { tag: "default" } : {}),
        ...(Object.hasOwn(ACTIONS, i.code) ? { action: ACTIONS[i.code] } : {}),
      };
      by.set(key, g);
    }
    g.issues.push(i);
  }
  return [...by.values()].sort(
    (a, b) => ORDER[a.level] - ORDER[b.level] || b.issues.length - a.issues.length || a.title.localeCompare(b.title),
  );
}

export type Summary = { error: number; warning: number; info: number; total: number };
export function summarize(issues: Issue[]): Summary {
  const s = { error: 0, warning: 0, info: 0, total: issues.length };
  for (const i of issues) s[levelOf(i)]++;
  return s;
}

/** What a badge counts: errors and warnings; info is quiet. */
export const problemCount = (issues: Issue[]) => issues.filter((i) => levelOf(i) !== "info").length;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** "2 errors, 14 warnings, 5 info"; zero counts are left out. */
export function summaryLine(s: Summary): string {
  const parts = [
    s.error && plural(s.error, "error"),
    s.warning && plural(s.warning, "warning"),
    s.info && `${s.info} info`,
  ].filter(Boolean);
  return parts.join(", ");
}

/** Where an issue points, as layer:handle strings (never dropped; the UI folds the list away). */
export const locations = (i: Issue): string[] => refs(i.sources);
