// Short plain-language hints shown on hover (title) next to controls. One place so wording stays
// consistent and every parameter has one (tested).
export const HELP = {
  buildingType: "Residential or commercial. It decides the typical room height, roof, stair and slab values used wherever your drawing says nothing.",
  advancedUpload: "Heights, units for the drawing, and adding the model to a project. Empty fields use the defaults for the building type, and every default is reported as assumed.",
  conventions: "Which CAD layer means what (walls, floors, doors, columns...). The standard names work as they are; open this only when your drawing uses other names.",
  roles: "Viewer: can look. Editor: can add floors and change parameters. Only you (the owner) can share and delete.",
  link: "Anyone with the link can look at the model, read-only. Revoke it to stop that.",
  versions: "Every change makes a new version. Open one to look at it, or restore it to make it current again.",
  parameters: "Values used to build the model where the drawing is silent. Change one and every floor is rebuilt as a new version.",
  more: "Less common actions",
  exportObj: "Download the model as OBJ (metres, Y up, like the GLB).",
  exportIfc: "Download the model as IFC4 (millimetres) with typed elements and provenance properties.",
  provenance: "Where a value comes from: read from your drawing, given by you, or a typical value we used because your drawing did not say.",
  walk: "Walk through the building: move with W A S D or the arrow keys (on a touch screen, the on-screen stick); drag to look; click or tap the floor to walk straight there, or a nearby door to open it.",
  record: "Record up to 20 seconds of the view (orbit or walk) as a video file. It stays on your device; press again to stop early.",
  roof: "Show or hide the roof to see inside.",
  ceiling: "Show or hide the ceilings while walking. The view from above never draws them.",
  cutaway: "Cut the walls low (and hide the roof) so the rooms read from above. A view only: the model and its measurements are unchanged. Walking shows full height.",
  furniture: "Staged furniture, trim and default finishes, set by rule from the room names or the types chosen under Furnish as. Not in your drawing; your own material choices win.",
  style: "Colour scheme of the staged finishes. For this visit only; your own material choices stay as they are.",
  bake: "Compute soft light and shadow for the staged rooms on the server. It takes a few minutes; any change to the furniture or finishes needs a new bake.",
  light: "Baked light shows the open-top view. Walking, measuring, the roof and the Accuracy quality use the live light.",
  topdown: "Look straight down at the plan.",
  measure: "Click two points to measure the distance between them.",
} as const;

export const PARAM_HELP: Record<string, string> = {
  wall_height: "How tall the walls are: the height of the rooms you see.",
  ceiling_height: "Height of the ceiling inside rooms. Only drawn in walk mode.",
  slab_thickness: "Thickness of the floor slab under the building (it sits below the floor level).",
  roof_type: "Applies to the whole project. Flat slab, or gable (two slopes, ridge along the long side; rectangular buildings only, other shapes stay flat). Residential defaults to gable on a rectangle. A terrace roof is not available yet.",
  roof_pitch: "Slope of a gable or hip roof, in degrees.",
  stair_rise: "Height of one step. Sets how many steps a stair has.",
  stair_run: "Depth of one step. The drawn stair length is checked against it.",
  window_sill: "Height of the bottom of windows above the floor.",
  lintel_height: "Height of the top of door and window openings above the floor.",
  railing_height: "Height of balcony railings.",
};
