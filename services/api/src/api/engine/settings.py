"""Engine thresholds and tolerances, in one place (T7, ADR-003).

Every value here changes what the engine accepts or how it interprets a drawing,
so each one says WHY it has its value. Change a default only with a reason
recorded in Document 08; pass a modified `Settings` to experiment instead.
All lengths are canonical millimetres (ADR-001).
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class BuildingPreset:
    """Nominal dimensions (mm) used, tagged `defaulted`, for values the user left out."""

    wall_height: float
    ceiling_height: float
    door_height: float
    window_height: float
    window_sill: float
    floor_to_floor: float  # next-floor elevation step when none is given
    # project parameters (engine/parameters.py); `roof_type` / `roof_pitch` (degrees) are
    # read by the roof step, stair and railing values by the stair/railing steps
    slab_thickness: float = 200.0
    roof_type: str = "flat"
    roof_pitch: float = 0.0
    stair_rise: float = 175.0
    stair_run: float = 280.0
    lintel_height: float = 2100.0  # opening head height above the floor
    railing_height: float = 900.0
    house_style: str = "classic"


@dataclass(frozen=True)
class HouseStyle:
    """How homes of one building tradition are roofed and shaded. No floor plan shows this, so it is always an
    assumption the user can change. PROVISIONAL: typical trade values, unverified against any code."""

    roof_type: str | None = None  # None: the building type's
    roof_pitch: float | None = None  # degrees; None: the building type's
    covering: str = "tile"  # of a pitched roof: tile | shingle | metal | slate
    deck: str = "membrane"  # finish of a flat roof: membrane | mosaic
    overhang_mm: float = 500.0
    verge_mm: float = 300.0
    parapet_mm: float = 600.0  # parapet top above a flat roof
    sunshade_mm: float = 0.0  # depth of the concrete shade over exterior windows (chajja); 0 = none
    stair_cabin: bool = False  # a drawn stair to the flat roof ends in a covered cabin (mumty)
    words: tuple[str, ...] = ()  # one of these whole words in a drawn room label tells the style
    hints: tuple[str, ...] = ()  # words other traditions use too: two different ones tell it


@dataclass(frozen=True)
class SheetThresholds:
    """PROVISIONAL: page frame and plans of a sheet (perceive/sheet.py); shares of the drawing's size."""

    axis_slope: float = 0.02
    frame_band: float = 0.03  # a frame line (single or double) lies within this share of the extent's edge
    frame_cover: float = 0.7  # ... and its pieces cover this share of that side
    frame_line: float = 0.005  # pieces this close across (traced lines wobble) are one line
    frame_clear: float = 0.01  # nothing inside comes this close to it; walls meeting an outer wall do
    plan_gap: float = 0.03  # strokes closer than this share of the content size belong together
    plan_min_side: float = 0.15  # a plan is at least this share of the content size both ways
    plan_min_line: float = 0.10  # ... and has a line this long for its size (a block of lettering does not)
    title_reach: float = 0.10  # a floor title is at most this share of the content size from its plan
    max_titles: int = 100  # floor titles read from one sheet


SHEET = SheetThresholds()


@dataclass(frozen=True)
class ScaleThresholds:
    """PROVISIONAL: drawing-scale cues (perceive/scale.py)."""

    agree_tol: float = 0.10  # owner decision: 2+ independent cues within 10 % are applied
    paper_max_mm: float = 2000.0  # a drawing no longer than this is a sheet (A0 is 1189); above it, it is drawn full size
    axis_slope: float = 0.02  # off-axis run/rise still read as horizontal or vertical (traced lines wobble)
    door_mm: tuple[float, ...] = (650.0, 850.0, 950.0)  # (low, typical, high) leaf width; bathroom doors are narrow
    tread_mm: tuple[float, ...] = (250.0, 275.0, 300.0)
    wall_mm: tuple[float, ...] = (100.0, 200.0, 350.0)  # interior partition to exterior wall: the weakest cue
    swing_deg: tuple[float, ...] = (75.0, 105.0)
    swing_min_share: float = 0.005  # of the drawing's size: a smaller arc is a fillet, not a door swing
    min_doors: int = 2
    min_treads: int = 5
    tread_rel_tol: float = 0.12  # spacing and line ends within this share of the spacing
    tread_width_per_run: tuple[float, ...] = (2.5, 8.0)  # stair width / tread run; outside it the lines are hatching or something else
    min_wall_pairs: int = 4
    wall_overlap_per_thickness: float = 3.0  # a face pair is at least this many times longer than it is thick
    wall_thickness_max_share: float = 0.05  # of the drawing's longest side
    wall_line_min_share: float = 0.03  # a shorter line is lettering or a symbol, not a wall face
    min_dimensions: int = 3
    min_unanimous_dimensions: int = 2  # enough to correct a header when every typed dimension agrees and the walls do too
    dim_agree_tol: float = 0.05
    object_slack: float = 2.0  # doors, walls or stairs this many times outside their usual sizes: the stated unit is wrong
    dim_near_share: float = 0.15  # a dimension text is at most this share of the line's length away from it
    max_dim_texts: int = 500  # bounds the matching and pairing work
    max_lines: int = 4000
    max_scan: int = 200  # neighbours (by position) a line is compared with: bounds the pairing loops on dense drawings
    join_share: float = 0.003  # of the drawing's size: collinear pieces this close are one line (traced strokes)
    gap_per_thickness: tuple[float, ...] = (2.0, 12.0)  # door width / wall thickness: 750-950 mm in a 75-350 mm wall
    min_rooms: int = 2
    room_ray_offsets: tuple[float, ...] = (-0.02, -0.01, 0.0, 0.01, 0.02)  # of the drawing's size; the median ray ignores a doorway
    room_axes_tol: float = 0.10  # a room's width and depth must imply the same scale this closely
    bare_feet: tuple[int, ...] = (4, 60)  # "15 x 20" without a unit: whole numbers in this range are feet


SCALE = ScaleThresholds()


@dataclass(frozen=True)
class TextSettings:
    """PROVISIONAL: round values, tried on one traced sheet and synthetic lettering only."""

    glyph_max_ratio: float = 0.02  # a connected set of strokes no larger than this may be a letter
    cluster_gap_ratio: float = 0.007  # letters this close belong to one label
    min_segments: int = 6
    min_side_ratio: float = 0.003  # flatter clusters are dash rows, not lettering
    min_score: float = 0.5  # OCR confidence below this is not text
    # bounds
    max_glyphs: int = 50_000
    max_clusters: int = 200
    max_cluster_px: int = 1_000_000
    max_total_px: int = 40_000_000  # all pictures of one drawing
    max_seconds: float = 60.0  # all OCR of one drawing
    glyph_px: int = 32  # letter height in the picture given to OCR


TEXT = TextSettings()


@dataclass(frozen=True)
class CheckThresholds:
    """The drawing check (engine/check_drawing.py). PROVISIONAL: round values, tried on 14 real plans.
    A looser value can hide a wrong wall or door; a tighter one only asks the user to look once more."""

    max_seconds: float = 10.0  # the check's own budget; past it the model is `not checked`
    max_block_depth: int = 8  # blocks in blocks; deeper is reported, not read
    # A drawn face and the built face are the same line within this (over the 5 mm chord error of a drawn curve).
    face_tol_mm: float = 6.0
    face_tol_ratio: float = 0.04  # of the wall thickness
    parallel_ratio: float = 0.01  # sideways per length: about half a degree
    turned_ratio: float = 0.2  # the same for a door symbol, which may be drawn with its leaf slightly turned
    near_tols: float = 2.0  # tolerances: a line this close to the end of a stretch is that end
    beyond_tols: float = 4.0  # tolerances: where to look for faces that run on past the end of a wall
    half_ratio: float = 0.5  # of the smaller: two stretches that share this much are about the same thing
    single_line_ratio: float = 0.9  # of a wall: one line along its middle is all that is drawn of it
    same_wall_ratio: float = 0.9  # of the smaller wall: two walls that share this much area are one wall twice
    outline_tol_mm: float = 1.0  # jogs of the built outline up to this are rounding
    smooth_turn_deg: float = 30.0  # pieces of a line that turn less than this go on as one curve
    tick_every: int = 200  # items between two looks at the clock
    crossings_max: int = 20_000  # lines of one layer that cross more often take too long to join, and nothing can stop that
    bare_mm: float = 40.0  # a shorter stretch of face without a line is a pen gap
    treads_min: int = 4  # this many equal lines at the steps of a stair (Settings.tread_spacing_mm) are treads, not walls
    stub_mm: float = 60.0  # wall lines shorter than this in all, outside every wall, are an overshoot
    group_mm: float = 300.0  # loose wall lines this close are one finding,
    group_max_mm: float = 2000.0  # which covers at most this much of the plan, so its place still tells where to look
    # Doors and windows
    symbol_gap_mm: float = 25.0  # lines of one symbol are this close; also the play of a drawn rectangle in its gap
    opening_min_mm: float = 300.0  # a narrower line in a wall is no door or window
    garage_min_mm: float = 2400.0  # one thin panel as wide as this, on a layer that says nothing, may be a garage door
    opening_mm: tuple[float, float] = (400.0, 4000.0)  # a possible median width of the doors and windows of a plan
    door_mm: tuple[float, float] = (500.0, 2000.0)  # and of its doors alone
    swing_radius_mm: tuple[float, float] = (400.0, 2000.0)  # one door leaf
    # An arc of another turn or size is a door only with its leaf drawn: a line from its centre to its open end.
    loose_swing_span_deg: tuple[float, float] = (20.0, 200.0)
    loose_swing_radius_mm: tuple[float, float] = (250.0, 2500.0)
    swing_reach_ratio: float = 0.75  # of the wall thickness: a hinge this far from the wall's face still belongs to it
    leaf_meet_ratio: float = 0.15  # of the leaf: two leaves that end this close are one double door
    opening_tol_mm: float = 60.0  # a swing is drawn from the frame, so it is a little narrower than the gap
    opening_tol_ratio: float = 0.07  # of the opening's width
    # Rooms
    floor_gap_mm: float = 200.0  # a strip without floor narrower than this is a threshold or a wall face
    space_min_mm: float = 500.0  # a closed space narrower than this is a shaft or a wall cavity
    # Words that name a room in a label, with Settings.room_words. A label outside this list is only ever "unsure".
    room_words: tuple[str, ...] = (
        "BED", "MASTER", "GUEST", "STAIR", "STAIRS", "STORAGE", "UTILITY", "WC", "WARDROBE", "ENTRY", "ENTRANCE", "CORRIDOR",
        "PASSAGE", "FAMILY", "POWDER", "MAJLIS", "MAID", "PRAYER", "GYM", "DEN", "MUDROOM", "VERANDA", "VERANDAH", "PATIO",
        "DECK", "GARDEN", "ROOM", "DRESSING", "SHOWER",
        "ZIMMER", "WOHNEN", "WOHNZIMMER", "SCHLAFEN", "SCHLAFZIMMER", "KINDERZIMMER", "KIND", "KÜCHE", "BAD", "FLUR", "DIELE",
        "ESSEN", "ABSTELLRAUM", "HWR", "GARDEROBE", "BÜRO", "EINGANG", "TERRASSE", "BALKON", "WINDFANG", "KELLER",
        "SALA", "QUARTO", "SUITE", "SUÍTE", "COZINHA", "BANHEIRO", "BANHO", "LAVABO", "VARANDA", "GARAGEM", "ESCRITÓRIO",
        "YATAK", "ODASI", "MUTFAK", "BANYO", "HOL", "GİRİŞ", "GIRIS",
        "DORMITORIO", "COCINA", "BAÑO", "COMEDOR", "ESTAR", "PASILLO", "TERRAZA", "LAVANDERIA",
        "CHAMBRE", "CUISINE", "SALON", "SÉJOUR", "COULOIR", "TOILETTES",
        "КУХНЯ", "СПАЛЬНЯ", "ГОСТИНАЯ", "КОРИДОР", "ВАННАЯ", "САНУЗЕЛ", "ВЕРАНДА", "ТЕРРАСА", "БАЛКОН", "ПРИХОЖАЯ", "ТУАЛЕТ",
        "ХОЛЛ", "ДЕТСКАЯ", "СПАЛНЯ", "БАНЯ", "ХОЛ", "ТРАПЕЗАРИЯ", "ТЕРАСА", "КОМНАТА", "ГАРАЖ", "ТАМБУР", "КЛАДОВАЯ",
    )
    garden_words: tuple[str, ...] = ("GARDEN", "PATIO", "YARD")  # never built, so their label outside every room is right
    label_max_chars: int = 40  # longer text is a note, not a name
    name_max_words: int = 3  # a text of more words that holds no room word is a note
    title_words: tuple[str, ...] = (  # of the drawing or its surroundings, not of a room
        "PLAN", "FLOOR", "LEVEL", "SCALE", "SECTION", "ELEVATION", "NOTES", "DRAWING", "FFL", "SSL", "STREET", "ENTRANCE",
        "GRUNDRISS", "GESCHOSS", "ERDGESCHOSS", "OBERGESCHOSS", "MASSSTAB", "SCHNITT", "ANSICHT", "PLANTA", "ESCALA", "CORTE",
        "ПЛАН", "ЭТАЖ", "ЕТАЖ", "МАСШТАБ", "МАЩАБ",
    )
    place_words: tuple[str, ...] = ("LEVEL", "STREET")  # of `title_words`: before another word they say where the room is
    # Rooms that are often one open space, so two of these names in it are right
    open_words: tuple[str, ...] = (
        "KITCHEN", "DINING", "DINING ROOM", "LIVING", "LIVING ROOM", "KÜCHE", "ESSEN", "WOHNEN", "COZINHA", "SALA", "COCINA", "COMEDOR", "ESTAR",
        "CUISINE", "SALON", "SÉJOUR",
    )
    # Words that may stand beside the word for wall in the name of a layer that holds walls, and how many letters may follow it.
    wall_layer_words: tuple[str, ...] = (
        "AR", "ARCH", "ARQ", "EXT", "INT", "EXTR", "INTR", "EXTERIOR", "INTERIOR", "OUTER", "INNER", "NEW", "FULL", "MAIN",
        "EXTERNAL", "INTERNAL", "PARTITION", "PARTITIONS", "GF", "FF", "MM", "CM", "AUSSEN", "INNEN",
        "EXTERIORES", "INTERIORES", "EXTERNA", "EXTERNAS", "EXTERNO", "EXTERNOS", "INTERNA", "INTERNAS", "INTERNO", "INTERNOS",
        "НАРУЖНЫЕ", "НАРУЖНАЯ", "ВНУТРЕННИЕ", "ВНУТРЕННЯЯ")
    word_ending: int = 2
    letter_ratio: float = 0.7  # width of a letter to its height, to find the middle of a label
    machine_tag_pattern: str = r"^@\w+="  # written by a CAD tool for itself, not for a reader of the plan
    # iWALL4=iWALL1, one name set to another: a rule of a parametric drawing, not a length. d1=1500 does state one.
    constraint_pattern: str = r"^\s*[^\W\d]\w*\s*=\s*[^\W\d]\w*\s*$"
    service_words: tuple[str, ...] = ("EQUIPMENT", "MECHANICAL", "ELECTRICAL")  # harmless as a layer; alone in a label they name a room
    note_reach_mm: float = 1200.0  # a note such as SLIDING DOOR stands this close to what it names
    # Scale
    scale_min_dimensions: int = 2  # one written length may be a slip; two that agree prove the scale
    scale_tol_ratio: float = 0.01  # rounding of a written length
    # A number with other words (9000 TYP) contradicts what it measures only between these: 3 STEPS is no length.
    loose_number_ratio: tuple[float, float] = (0.2, 5.0)
    hand_middle_ratio: float = 0.1  # of a line drawn by hand as a dimension: its number stands this near the middle
    building_mm: tuple[float, float] = (2000.0, 100_000.0)  # the longest side of one floor
    # Left over: double lines as far apart as the faces of a wall, on a layer nobody read as walls
    pair_min_mm: float = 1500.0
    lone_space_mm: float = 1500.0  # a space this wide, closed by double lines on a notes layer beside the plan, is a building
    door_gap_mm: float = 1200.0  # a door gap this wide leaves such a space closed
    pair_joined_min_mm: float = 1000.0  # the same where the line starts at a wall that was built
    sill_mm: float = 300.0  # the sill or the opened sash of a window reaches this far from its wall
    # Whole words of a layer that holds another view of the building; quiet only where it lies beside the plan
    view_words: tuple[str, ...] = ("ELEV", "ELEVATION", "ELEVATIONS", "SECT", "SECTION", "SECTIONS", "DETL", "DETAIL", "DETAILS")
    view_reach_mm: float = 3000.0  # the caption of such a view stands this near its lines
    # Electrical, mechanical and plumbing sheets (US National CAD Standard: the first letter names the discipline)
    service_layer_pattern: str = r"^[EMP]-"
    axis_linetypes: tuple[str, ...] = ("*CENTER*", "*DASHDOT*", "*DASH_DOT*", "*MITTE*", "*EIXO*")
    # Words of a layer or block name that say its lines are no part of the building: (what they are, how such a word starts,
    # whole words). Everything else that the model does not show is reported (`drawn_not_used`). A short word stands only as a
    # whole word: CASE is a cupboard, CASEMENT a window. Lines that look like a building are reported on these layers too.
    harmless_words: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
        ("thing", (  # as large as a column, or larger
            "FURN", "MOEB", "MÖB", "MOBEL", "MOBILI", "MOBILYA", "MUEB", "MEUB", "ARRED", "МЕБЕЛ", "SOFA", "CHAIR", "CARPET", "FIXT", "SANI", "SANR",
            "PLUMB", "PFIX", "LOUCA", "LOUÇA", "САНТЕХ", "TOILET", "BATHTUB", "EQPM", "EQUIP", "APPL", "KITCHEN", "KÜCHE", "ELEC", "POWR",
            "HVAC", "SYMB", "CLNG", "CEILING", "PLANTING", "LANDSC", "VEGET"),
         ("MOB", "TABLE", "DESK", "RUG", "SINK", "SHOWER", "BASIN", "CASE", "CASEWORK", "COUNTER", "LITE", "LIGHT", "LIGHTING", "MECH", "MECHANICAL",
          "CAR", "PEOPLE", "PLANT", "TREE", "GRASS")),
        ("finish", (  # drawn from wall to wall, on the floor or overhead
            "FINISH", "PAVE", "THRESH"),
         ("AREA", "FLOR", "FLOORING", "TILE", "TILING", "PISO", "OVHD", "OVERHEAD")),
        ("note", ("ANNO", "BEMASS", "LEGEND", "TITLE", "TTLB", "SCHRIFTFELD", "CARIMBO", "MARGEN", "MARGEM", "VIEWPORT", "VPORT"),
         ("AKS", "METIN", "OLCU", "ÖLÇÜ", "ANTET", "AXIS", "AXES", "ACHSE", "ACHSEN", "EIXO", "EJE", "ОСИ", "GRID", "GRIDLINE", "NOTE", "TEXT", "TAG", "COTA", "SECTION",
          "BORDER", "SHEET", "LOGO", "NORTH", "SITE", "KERB", "CURB", "ROAD", "PLOT", "PROPERTY")),
    )
    # Whole words of a label on a piece of furniture; as a layer name some mean something else (ARM: reinforcement)
    furniture_words: tuple[str, ...] = (
        "SHELF", "SHELVES", "BENCH", "BOOKCASE", "CABINET", "CUPBOARD", "MESA", "ESTANTE", "BIRÔ", "BANCADA", "ARM", "ARMÁRIO", "ARMARIO",
        "TISCH", "SCHRANK", "REGAL")
    building_words: tuple[str, ...] = ("HOUSE", "BLOCK")  # whole words that outweigh a short harmless one: SITE-HOUSE, not TITLE-BLOCK
    # What looks like a building on a layer of notes or furniture
    column_mm: tuple[float, float] = (150.0, 800.0)  # sides of a closed solid that may be a column or a pier
    solid_fill: float = 0.95  # of the rectangle around it, or of the circle of its outline
    quiet_wall_ratio: float = 1.25  # of the thickest wall of the plan: a wider double line there is a counter or a table
    square_ratio: float = 1.25  # the longer side to the shorter: a filled square is a column, whatever its layer says
    # A strip narrower than this beside a line from wall to wall is a worktop, a wardrobe or a row of tiles, not a room
    part_min_mm: float = 900.0
    # Starts of words of harmless layers with lines from wall to wall that part no room: measured areas, ceilings, pipes, wires
    overhead_words: tuple[str, ...] = ("AREA", "OVHD", "OVERHEAD", "CLNG", "CEILING", "ELEC", "POWR", "HVAC", "LITE", "LIGHT", "MECH", "PLUMB")
    annex_mm: float = 2550.0  # a closed space this wide is a building: wider than a car, a parking bay or a bed
    annex_reach_mm: float = 7000.0  # and this near the plan
    annex_drawn: float = 0.75  # of its outline is drawn; the rest are doors
    drawn_share: float = 0.4  # of the outline of a pier in a corner is drawn, the rest is wall
    stair_max_mm: float = 1500.0  # width of a flight
    # Words in a flight that say which way its arrow points
    up_words: tuple[str, ...] = ("UP", "AUF", "SUBE", "SOBE")
    down_words: tuple[str, ...] = ("DN", "DOWN", "AB", "BAJA", "DESCE")
    sheet_share: float = 0.75  # the plan's own part of the sheet; the rest is a title table
    # In the sweep of a door or at the sill of a window
    leaf_max_mm: float = 70.0  # a leaf or a frame is thinner than this, a wall is thicker
    stub_wall_mm: float = 600.0  # two faces this long are a wall
    sill_share: float = 0.8  # of the opening: a sill or a step is as wide as the opening, a pier is not
    jamb_tol_mm: float = 15.0  # where both faces of a wall stop at a gap, the opening ends there
    harmless_blocks: tuple[str, ...] = ("BED", "WC", "TUB", "COUCH", "STOVE", "FRIDGE", "LAVATORY", "WARDROBE", "ARMCHAIR")
    stair_words: tuple[str, ...] = ("STAIR", "STRS", "TREPP", "ESCAL", "ESCAD", "SCALA", "STEP", "TREAD", "ЛЕСТН", "TUER", "TÜR",
                                    "FENST", "PUERTA", "PORTE", "FENETRE", "GLAS", "GLAZ", "VIDR", "ДВЕР", "ОКН", "CASEMENT", "LIGHTWELL")
    # Words in a layer name that say walls or columns, with the "wall" words of Settings.layer_name_hints
    solid_words: tuple[str, ...] = (
        "PARTITION", "PARTN", "BLOCKWORK", "BRICKWORK", "MASONRY", "SHEETROCK", "PLASTERBOARD", "PARTICION", "PARTICIÓN", "TABIQUE", "WAND", "WÄNDE", "WAENDE", "MAUER", "MUR", "CLOISON", "PARETE", "PARETI",
        "СТЕН", "ПЕРЕГОРОД", "COLUMN", "COLS", "PILLAR", "PILAR", "COLUMNA", "COLUNA", "STÜTZE", "STUETZE", "POTEAU", "КОЛОНН",
    )

    # Notes of the reader that leave a model `checked`; every other code, a new one too, keeps it from that until it is answered.
    harmless_notes: tuple[str, ...] = (
        # heights, roofs and looks: no plan shows them, so there is nothing to compare
        "elevation_defaulted", "ceiling_height_defaulted", "ceiling_above_walls", "walls_above_ceiling", "wall_height_defaulted",
        "wall_height_below_standard", "slab_thickness_defaulted", "opening_dimension_defaulted", "opening_detail_skipped",
        "railing_height_defaulted", "roof_type_unknown", "roof_type_defaulted", "roof_pitch_defaulted", "roof_style_assumed", "house_style_assumed",
        "roof_cabin_assumed", "roof_cabin_skipped", "roof_courtyard_flat", "roof_courtyard_skipped", "facade_sunshade_skipped", "canopy_assumed", "canopy_skipped",
        "facade_entrance_inferred", "facade_entrance_no_room", "facade_canopy_skipped", "roof_not_top_floor", "roof_shed_pitch_lowered", "roof_shed_rise_high", "terrace_no_stair",
        # what the check compares itself, on its own evidence
        "unmapped_layer", "layers_auto_mapped", "wall_role_inferred", "content_not_reconstructed", "floor_boundary_inferred", "outdoor_area_inferred",
        "floor_boundary_not_inferred", "unpaired_segment", "noise_segments_skipped", "overlapping_wall_lines", "wall_gap_healed",
        "wall_end_caps_consumed", "wall_fragments_merged", "corner_square_inferred", "single_line_walls_used", "polyline_width_ignored",
        "arc_tessellated", "arc_treated_straight", "arc_unpaired", "block_exploded", "block_element_inferred", "block_symbol_recognised",
        "opening_from_block", "opening_cut_into_wall", "unmarked_gap_bridged", "opening_symbol_ignored", "window_from_inner_lines",
        "door_swing_not_found", "room_name_defaulted", "room_names_from_text", "room_label_unplaced", "room_name_ambiguous",
        "dimension_text_unreadable", "dimension_unit_interpreted", "units_corrected",
        # nothing of the plan is lost
        "duplicates_counted_once", "hidden_content_not_built", "cad_tags_ignored", "degenerate_segment",
        # the user's own choice
        "units_user_provided", "units_overridden", "scale_user_provided", "layer_ignored_by_user",
    )
    # notes about a mark on a door or window layer: harmless only when the check found the opening of that mark in the model
    opening_mark_notes: tuple[str, ...] = (
        "opening_marker_outside_wall", "opening_marker_without_gap", "unsupported_opening_block", "orphan_door_swing", "door_swing_ambiguous",
    )


CHECK = CheckThresholds()


@dataclass(frozen=True)
class Settings:
    # Layer names of the MVP-0 convention. Matched case-insensitively (the reader
    # upper-cases the entity's layer), so these must be written in upper case.
    wall_layer: str = "A-WALL"
    # Role layers: walls read exactly like wall_layer walls, but the layer names the
    # role (user decision: layer first, geometry only as fallback). Upper case.
    wall_role_layers: tuple[tuple[str, str], ...] = (
        ("A-WALL-EXTR", "exterior"),
        ("A-WALL-INTR", "interior"),
    )
    floor_layer: str = "A-FLOR"
    # Opening marker layers (ADR-002 §1): AIA names; the layer is the opening kind.
    door_layer: str = "A-DOOR"
    window_layer: str = "A-GLAZ"
    # Structure layers (project extension, not AIA text; the iso13567 subset has no codes for
    # them, so it keeps these names and further layers are mapped with Custom). Upper case.
    column_layer: str = "A-COLS"
    balcony_layer: str = "A-BALC"  # closed outline of a balcony or terrace slab
    column_extra: tuple[str, ...] = ()
    balcony_extra: tuple[str, ...] = ()
    # Roof-plan layer (AIA A-ROOF): closed polygons there are the roof outlines, used instead of
    # the wall/slab outline. Per-project additions go in roof_extra. Upper case.
    roof_layer: str = "A-ROOF"
    roof_extra: tuple[str, ...] = ()
    # model check (engine/check.py): differences from the model thinner than twice this are export rounding
    check_tolerance_mm: float = 1.0
    wall_min_size_mm: float = 1.0  # a shorter wall or a thinner junction is float noise: it has no 3D body
    # Roof numbers (mm unless noted). Nominal round values, never read from a drawing, recorded
    # `defaulted`. PROVISIONAL: unverified against any standard.
    roof_thickness_mm: float = 200.0  # flat roof slab
    roof_overhang_mm: float = 500.0  # eave: the roof edge beyond the wall line (450-600 typical)
    roof_verge_mm: float = 300.0  # verge: the sloped edge over a gable end
    roof_edge_mm: float = 150.0  # pitched roof sheet thickness = fascia height (100-150 typical)
    roof_gable_wall_mm: float = 200.0  # thickness of the wall that rises to a gable or shed high side
    roof_step_mm: float = 250.0  # a step in the walls up to this (a change of wall thickness) does not break the eave line
    roof_ridge_cap_w_mm: float = 250.0
    roof_ridge_cap_h_mm: float = 45.0  # how far a ridge or hip tile stands above the roof face
    roof_ridge_cap_edge_mm: float = 18.0  # and at its two edges
    roof_ridge_strip_mm: float = 20.0  # the same for shingle, slate and metal: a folded strip; half of it at the edges
    roof_gutter: bool = True  # channel along the horizontal eaves
    roof_gutter_w_mm: float = 120.0
    roof_gutter_h_mm: float = 100.0
    roof_gutter_wall_mm: float = 10.0
    roof_gutter_facets: int = 8  # across its half-round
    roof_gutter_drop_mm: float = 15.0  # its rim below the top of the roof edge
    roof_parapet_mm: float = 600.0  # flat roof: parapet top (coping included) above the slab top; 0 = none
    roof_parapet_thickness_mm: float = 150.0
    roof_band_mm: float = 75.0  # flat roof: the slab edge stands this far out of the wall face, as a drip course
    roof_coping_mm: float = 75.0  # precast or stone
    roof_coping_overhang_mm: float = 50.0
    # Gable only on an outline that fills its minimum rotated rectangle this much and whose long
    # side is at least `roof_gable_aspect` times the short one (a clear ridge axis); else a hip roof.
    roof_rect_fill: float = 0.995
    roof_gable_aspect: float = 1.1
    roof_mitre_limit: float = 10.0  # offset corners sharper than this are bevelled
    roof_skeleton_max_vertices: int = 120  # a hip outline with more vertices is simplified, then refused (flat roof + issue)
    roof_simplify_mm: float = 50.0  # simplification tolerance for that
    roof_skeleton_max_events: int = 100_000  # events processed beyond this abort the skeleton (flat roof + issue)
    roof_skeleton_max_queue: int = 20_000  # queued events beyond this abort it too: bounds memory
    roof_shed_pitch_deg: float = 10.0  # shed (mono-pitch) default; a project pitch tuned for gables is far too steep
    roof_shed_max_rise_mm: float = 1500.0  # high-side rise cap for a default shed pitch; a user's pitch above it is only reported
    roof_offset_area_tol: float = 0.01  # an overhang that changes the outline's area by more closed a notch
    roof_cap_max_share: float = 0.5  # caps covering more of the roof than this are too big for it: left out
    roof_cap_min_dihedral_deg: float = 5.0  # flatter ridges and hips (facets of a round roof) get no cap
    # Terrace roof (a flat deck with a low parapet kerb, a railing on every open edge, a stair up).
    terrace_parapet_mm: float = 300.0  # kerb: top (coping included) above the deck; the railing stands on it
    terrace_railing_mm: float = 1100.0  # railing top above the deck (1000-1100 typical); a user's railing_height wins
    terrace_post_mm: float = 60.0  # square post section
    terrace_post_pitch_mm: float = 1500.0  # largest distance between post centres
    terrace_max_bays: int = 2000  # railing bays on one roof (~3 km of railing); beyond it none is built and an issue says so
    terrace_handrail_w_mm: float = 60.0
    terrace_handrail_h_mm: float = 40.0
    terrace_baluster_mm: float = 16.0  # square baluster section
    terrace_baluster_gap_mm: float = 100.0  # largest clear gap between balusters (the 100 mm sphere rule)
    terrace_stair_width_mm: float = 1000.0  # inferred stair
    terrace_stair_margin_mm: float = 300.0  # an inferred stair keeps this from the ends of its wall
    terrace_stair_step_mm: float = 250.0  # positions tried along a wall
    terrace_stair_clearance_mm: float = 300.0  # an inferred stair keeps this from anything else
    terrace_opening_clearance_mm: float = 1500.0  # ... and this from doors and windows (step and canopy reach)
    terrace_landing_mm: float = 900.0  # deck depth needed beyond the head of a drawn stair
    terrace_stair_min_risers: int = 3
    stairwell_clearance_mm: float = 100.0  # the ceiling opening over a stair reaches this far beyond its footprint
    stairwell_edge_mm: float = 50.0  # a stairwell opening leaves this much slab to the slab's edge
    terrace_stair_rise_mm: float = 175.0  # used when the project has no stair_rise / stair_run (no building type)
    terrace_stair_run_mm: float = 280.0

    # Facade (outside of the building; built from the walls, nothing is drawn): millimetres. Round
    # trade values, not a standard. The skin is the exterior finish layer on the wall faces on the
    # outline of the wall union; every other part stands proud of it.
    facade_skin_mm: float = 10.0
    facade_edge_tol_mm: float = 1.0  # a wall face this close to the outline counts as on it
    facade_min_piece_mm: float = 20.0  # shorter face pieces are noise
    facade_bend_piece_mm: float = 2.0  # ... except a junction's, which closes the bend between two wall panels
    facade_cover_ratio: float = 0.5  # an enclosed void is a courtyard (outside) when under this share has a floor
    facade_plinth_height_mm: float = 450.0  # 300-600 typical
    facade_plinth_proud_mm: float = 25.0  # 20-30 typical
    facade_reveal_mm: float = 60.0  # the frame sits this far behind the exterior wall face
    facade_sill_proud_mm: float = 50.0
    facade_sill_thickness_mm: float = 40.0
    facade_sill_overhang_mm: float = 100.0  # each side of the window
    facade_lintel_height_mm: float = 150.0
    facade_lintel_bearing_mm: float = 150.0  # each side of the opening
    facade_lintel_proud_mm: float = 20.0
    facade_step_min_mm: float = 50.0  # step height when there is no slab to step down from
    facade_step_depth_mm: float = 400.0
    facade_step_side_mm: float = 100.0  # the step is wider than the door by this each side
    facade_canopy_depth_mm: float = 1200.0
    facade_canopy_side_mm: float = 400.0  # the canopy is wider than the door by this each side
    facade_canopy_thickness_mm: float = 150.0
    facade_canopy_gap_mm: float = 100.0  # canopy underside above the door lintel
    facade_canopy_posts: bool = False  # off = cantilever
    facade_post_mm: float = 120.0
    facade_mitre_limit: float = 5.0  # plinth corners sharper than this are bevelled

    # Stair/ramp layers: AIA A-FLOR-STRS for stairs; the ramp layer is a project extension.
    # Each holds closed axis-aligned rectangles (the flight outline) and one axis-aligned LINE per
    # flight drawn from the bottom towards the top (the direction). Upper case.
    stair_layer: str = "A-FLOR-STRS"
    ramp_layer: str = "A-FLOR-RAMP"
    stair_extra: tuple[str, ...] = ()
    ramp_extra: tuple[str, ...] = ()
    # A drawn stair whose tread depth (footprint / treads) is off the stair_run parameter by more
    # than this fraction is reported. PROVISIONAL: a round tolerance, not from a standard.
    stair_run_tolerance: float = 0.10
    # Steeper ramps (rise / length) are reported. 1:12 is the commonly cited accessible-ramp
    # maximum; PROVISIONAL, unverified against any code.
    ramp_max_slope: float = 1 / 12

    # Railing member thickness (balcony edges); nominal, never read from a drawing. PROVISIONAL.
    railing_thickness_mm: float = 50.0

    # Per-project additions (conventions.py): more layers with the same meaning as the
    # primary ones above, and layers the user chose to ignore (still reported, never silent).
    # Upper case. Empty = the plain convention above.
    wall_extra: tuple[str, ...] = ()
    floor_extra: tuple[str, ...] = ()
    door_extra: tuple[str, ...] = ()
    window_extra: tuple[str, ...] = ()
    ignore_layers: tuple[str, ...] = ()

    # Opening height/sill used when no CLI flag supplies them; result is
    # provenance `defaulted` plus an opening_dimension_defaulted warning
    # (ADR-002 §5). Common residential values, sill above floor elevation.
    # PROVISIONAL: unverified against any standard (ADR-002 Q10).
    default_door_height_mm: float = 2100.0
    default_door_sill_mm: float = 0.0
    default_window_height_mm: float = 1200.0
    default_window_sill_mm: float = 900.0

    # Opening detail (medium): frame width, door leaf and window glass thickness. Nominal round
    # values (leaf 40 mm solid-core door, 24 mm double glazing unit), never read from a drawing,
    # recorded `defaulted`. PROVISIONAL: unverified against any standard.
    opening_frame_width_mm: float = 50.0
    door_leaf_thickness_mm: float = 40.0
    window_glass_thickness_mm: float = 24.0

    # Nominal presets per building type, the single source of truth (the web reads them
    # from GET /api/v1/presets). A missing height is filled from here, provenance
    # `defaulted` plus a warning naming the value. Round trade values, not a standard.
    # PROVISIONAL: unverified against any code or standard.
    building_presets: tuple[tuple[str, BuildingPreset], ...] = (
        ("residential", BuildingPreset(2700.0, 2700.0, 2100.0, 1200.0, 900.0, 3000.0, 200.0, "gable", 30.0)),
        ("commercial", BuildingPreset(3000.0, 2700.0, 2100.0, 1500.0, 900.0, 3600.0, 250.0, "flat", 0.0, railing_height=1100.0)),
    )

    # A wall height below this is reported (`wall_height_below_standard`), never changed: it is the user's
    # or the file's measurement. Typical minimum habitable room height; the preset wall (2700) is the
    # standard fill-in. PROVISIONAL: unverified against any local code.
    min_standard_wall_height_mm: float = 2400.0

    # Two parallel wall lines pair into a wall only if their distance is within
    # [min, max]. 50 mm admits thin partitions/linings; 600 mm admits thick
    # masonry/external walls. Outside this, parallel lines are more likely to be
    # unrelated (furniture, a corridor), so they are reported, not paired.
    # Also bounds junction size: a corner gap wider than wall_thickness_max_mm
    # in both directions is reported as an unexplained region.
    # PROVISIONAL: not yet reviewed by an architect (MC-3).
    wall_thickness_min_mm: float = 50.0
    wall_thickness_max_mm: float = 600.0
    cavity_gap_min_mm: float = 6.0  # lines of a cavity wall closer than the thinnest lining are not one. PROVISIONAL.

    # A wall line with partners at different distances over the same stretch is resolved only when
    # one distance clearly dominates: every other partner shares at most this fraction of the chosen
    # distance's shared length with the line (a corner or a stub touching it, not a second wall).
    # Otherwise the drawing's own wall thicknesses decide, or the line is left out. PROVISIONAL: a round
    # fraction, not from a standard.
    partner_dominance_ratio: float = 0.1
    # Competing partners are then settled by the dominant thicknesses of the clear pairs: distances within
    # thickness_mode_tol_mm are one thickness, which counts when it has at least two pairs and this share of
    # the clear pairs' length. PROVISIONAL: round values.
    thickness_mode_tol_mm: float = 10.0
    thickness_mode_min_share: float = 0.15

    # A floor drawn without any floor-outline entity gets one inferred from the closed wall perimeter
    # (the interior faces of the walls around each enclosed space), reported as a warning.
    infer_floor_boundary: bool = True
    floor_repair_rel_tol: float = 0.01  # a crossed floor outline is repaired when its area changes by at most this share

    # Hidden layers that are versions of one plan (content.py): this share of the shorter one's lines lies on the
    # other's, within this share of its size. PROVISIONAL.
    hidden_version_share: float = 0.3
    hidden_version_reach: float = 0.001
    # A block on layer 0 beside lines that already read as walls is the plan (those lines a sheet frame) only when its
    # extents cover this share of theirs; below it is furniture. PROVISIONAL.
    plan_block_min_share: float = 0.25
    # A block with walls of its own on wall layers, along three sides of a space at least this wide, is part of the plan
    # whatever is drawn outside it; narrower is a bath, a bed or a window. PROVISIONAL.
    plan_block_min_side_mm: float = 2000.0
    # Two plans that share this much of the larger one lie on top of each other: versions, not parts. PROVISIONAL.
    plan_overlaid_share: float = 0.5

    # The plan overlay (source linework under the model) sends at most this many segments; a longer drawing is
    # cut, wall layers kept first, and the response says it was cut.
    plan_overlay_max_segments: int = 6000

    # User edits (engine/edits.py): an edit's target (a wall or opening snapshot taken from the model) is matched to the
    # drawing's lines within this distance (mm), and at most this many edits are accepted per floor.
    edit_match_tolerance_mm: float = 1.0
    max_edits: int = 500

    # Words that suggest what an unmapped layer holds (upper case substring -> role text). Only ever shown as a
    # suggestion next to the unmapped layer, never applied. Kept short on purpose.
    layer_name_hints: tuple[tuple[str, str], ...] = (
        ("PUERYVENTA", "door or window"), ("PUERTA", "door"), ("VENTANA", "window"), ("MURO", "wall"),
        ("DOOR", "door"), ("WINDOW", "window"), ("FENSTER", "window"), ("DØR", "door"),
        ("VINDUE", "window"), ("TÜR", "door"), ("ESQUADRIA", "door or window"), ("JANELA", "window"),
        ("PORTA", "door"), ("PAREDE", "wall"), ("WALL", "wall"), ("A-WIND", "window"),
        ("DUVAR", "wall"), ("KAPI", "door"), ("PENCERE", "window"), ("WAND", "wall"), ("WÄNDE", "wall"), ("WAENDE", "wall"),
        ("MAUER", "wall"), ("CLOISON", "wall"), ("FENETRE", "window"), ("FENÊTRE", "window"), ("PARETE", "wall"), ("PARETI", "wall"),
        ("FINESTR", "window"), ("СТЕН", "wall"), ("ДВЕР", "door"), ("ОКН", "window"),
    )

    # Layer-agnostic walls (engine/perceive/): used only when nothing lies on a mapped wall or floor layer.
    # Layers whose names say annotation or furniture are not read as walls (fnmatch, upper case), nor are
    # dashed linetypes (overhead or hidden). Both are cues only and always reported.
    auto_walls: bool = True
    auto_skip_layer_patterns: tuple[str, ...] = (
        "*DIM*", "*TEXT*", "*ANNO*", "*HATC*", "*FURN*", "*MUEB*", "*MOBIL*", "*AXIS*", "*GRID*", "DEFPOINTS",
    )
    auto_skip_linetypes: tuple[str, ...] = ("*DASH*", "*HIDDEN*", "*CENTER*", "*DOT*")
    # Words in a layer name (split at anything but letters and digits) that mark one state of a drawing that holds
    # several (before / after a renovation). Wall layers of different states are alternative plans drawn on top of
    # each other, not parts of one: auto-mapping reads each state alone and keeps the most plausible, and says so.
    layer_state_words: tuple[tuple[str, ...], ...] = (
        ("ORIGINAL", "EXISTING", "EXIST", "OLD", "DEMO", "DEMOLISH", "DEMOLITION", "REMOVED"),
        ("ACTUAL", "NEW", "PROPOSED", "PROPOSAL", "FUTURE", "CURRENT"),
    )
    # Text traced as lines: at least text_cluster_min strokes shorter than text_stroke_max_mm, each within
    # text_cluster_gap_mm of the next. PROVISIONAL: round values (drawing lettering is 100-300 mm high).
    text_stroke_max_mm: float = 150.0
    text_cluster_gap_mm: float = 100.0
    text_cluster_min: int = 6
    # Stair treads: block_min_treads or more equal parallel lines, equally spaced this far apart.
    tread_spacing_mm: tuple[float, float] = (200.0, 400.0)
    # A sheet frame is a rectangle around everything else; each side spans at least this share of it, and a
    # drawing of fewer than frame_min_segments lines is only the rectangle itself.
    frame_side_cover: float = 0.9
    frame_min_segments: int = 5
    # Walls are not inferred when one read holds more floor prefixes than this: floors may lie on top of each other.
    auto_walls_max_floor_prefixes: int = 1
    # Traced scans (inferred walls only): lines vectorised from a picture wobble and come in short pieces. When
    # at least trace_jitter_share of the near-straight lines are slightly off the axes, lines within
    # trace_axis_tol_deg are straightened, offsets within one of trace_jitter_mm become one line (each value is a
    # hypothesis, the plausibility score picks) and pieces at most trace_join_gap_mm apart are joined (below the
    # thinnest wall, so no opening is closed). PROVISIONAL: round values.
    trace_jitter_share: float = 0.2
    trace_axis_tol_deg: float = 2.0
    trace_jitter_mm: tuple[float, ...] = (15.0, 30.0)
    trace_join_gap_mm: float = 45.0
    # Collinear pieces of one inferred wall up to this far apart are fragments of it (below the narrowest bridged
    # opening, so a door or window is never closed).
    trace_merge_gap_mm: float = 350.0
    # Set by the reader to the handles of the inferred (unmapped-layer) wall lines: only these are joined. Empty = off:
    # drawn walls and walls made by user edits keep every gap as an opening or an issue.
    merge_wall_fragments_handles: frozenset[str] = frozenset()
    # After joining, a traced stroke still shorter than this is not read as a wall face (lettering, symbols),
    # unless it is a jamb: both of its ends lie on longer lines. PROVISIONAL: a round value.
    trace_min_line_mm: float = 400.0
    # A dashed line drawn as pieces: dash_min_pieces or more near-equal collinear pieces at near-equal gaps.
    dash_min_pieces: int = 4
    dash_max_mm: float = 600.0
    dash_gap_max_mm: float = 300.0
    dash_rel_tolerance: float = 0.2
    # Hatching of a cut wall: hatch_min_lines or more parallel slanted lines, equally spaced, each ending on the
    # same two parallel lines a wall thickness apart. The strip is a wall: a face line the drawing leaves out is
    # inferred on that line. PROVISIONAL: a round count.
    hatch_min_lines: int = 5
    # Ladder hatching (strokes square to the wall) is this closely spaced, under any stair tread spacing. A drawing
    # with hatch_min_strips hatched strips may mark all its walls so; a hatched strip shorter than
    # hatch_swatch_max_mm with no wall near it is a legend swatch. PROVISIONAL: round values.
    hatch_ladder_max_step_mm: float = 100.0
    hatch_min_strips: int = 4
    hatch_swatch_max_mm: float = 1000.0
    # Completion of inferred walls: an open wall end this close to another wall is joined to it (a solid fill,
    # below the narrowest bridged opening); up to complete_virtual_max_mm the room is closed there by a virtual
    # edge only (a doorway beside a corner), nothing solid is built. PROVISIONAL: round values.
    complete_snap_mm: float = 350.0
    complete_virtual_max_mm: float = 1500.0
    # Drawn (mapped) walls that close no room: try the completion above before giving up on rooms.
    close_rooms_when_none: bool = True
    # A traced room name that lies in no closed room: the walls grown by each radius (up to half a 900 mm door)
    # close doorways and broken wall lines; the smallest that encloses the name makes the room, if its area (m2)
    # is plausible. PROVISIONAL: round values.
    room_seed_closing_mm: tuple[float, ...] = (100.0, 200.0, 350.0, 450.0)
    room_void_area_m2: float = 0.1  # a closed space this small with no text in it is a void in a wall, not a room
    room_seed_area_m2: tuple[float, float] = (2.0, 60.0)
    # A space as wide as the undrawn gap into it is the rest of a corridor when it is at least this many times longer than wide.
    room_corridor_ratio: float = 2.0
    # Rooms outlined on a layer of their own split a space with no wall in it when each outline lies in the space, and
    # together they fill it, by at least this share: outlines are drawn a little off the wall faces. PROVISIONAL: round value.
    room_outline_share: float = 0.9
    # Outlines may also be floor finishes or rugs. They are rooms where their layer traces this many other rooms (and half of
    # all), or where one of these words starts a word of its name. PROVISIONAL: round values.
    room_outline_rooms_min: int = 2
    room_outline_words: tuple[str, ...] = ("AREA", "ROOM", "SPACE", "ZONE", "RAUM")
    # Set by the reader for auto-mapped layers: they carry no wall role, so a line repeated on two is one line.
    merge_across_layers: bool = False
    # Set by the reader: (line handle, outline id) of the lines that draw one wall footprint (`drawn_outlines`).
    # They pair with each other only.
    drawn_outlines: frozenset[tuple[str, str]] = frozenset()

    # An unmarked gap in a wall run (no opening marker) becomes an opening when its width is within this
    # range (doors and windows; narrower is a slot, wider is a missing wall or an open front). Reported per
    # gap, kind decided by a documented rule, never silent. PROVISIONAL: round numbers, not a standard.
    bridge_unmarked_gaps: bool = True
    bridged_opening_width_mm: tuple[float, float] = (400.0, 2400.0)

    # A drawn opening marker that lies beside the walls is moved onto the one wall line parallel to it within
    # opening_marker_reach_mm: a door leaf or window symbol is drawn against the wall's face, off it by up to
    # about one wall thickness (100-300 mm is usual), while the far side of a corridor or closet is 600 mm or
    # more away. A marker turned up to opening_marker_turn_deg off the wall beside it is a drawing slip, not
    # another direction. PROVISIONAL: round values.
    opening_marker_reach_mm: float = 300.0
    opening_marker_turn_deg: float = 5.0

    # Non-orthogonal ("diagonal") walls: wall lines that are not horizontal or vertical are grouped by direction
    # (angles within diagonal_angle_tol_deg, mod 180) and each group is paired in its own rotated frame, where
    # the lines count as parallel/collinear within diagonal_tol_mm. Off = such lines are reported and not read.
    # PROVISIONAL: round numbers (hand-entered CAD angles are exact to well under 0.05 deg).
    diagonal_walls: bool = True
    diagonal_angle_tol_deg: float = 0.05
    diagonal_tol_mm: float = 1.0
    round_off_mm: float = 0.01  # a line this little off its axis is straight: the drawing program rounded its ends

    # Curved walls: a wall-layer ARC, CIRCLE or bulged LWPOLYLINE segment is cut into straight chords (each a
    # normal wall line, so every diagonal-wall rule applies). Chord count per arc = fewest chords whose sagitta
    # (gap between chord and true arc) stays within arc_chord_sagitta_mm, at most arc_max_chords. Concentric
    # arcs with the same start and sweep (the two faces of one wall) share a chord count so their chords pair.
    # PROVISIONAL: 5 mm is invisible at plan and 3D scale; 128 keeps a 10 m radius circle under 3 deg a chord.
    arc_chord_sagitta_mm: float = 5.0
    arc_max_chords: int = 128
    # An opening marker on a curve gets one straight chord of its own, only this much longer than it on each side
    # (the inner face; a flat frame cannot follow the curve, so the chord's gap to the arc is the sagitta of the
    # opening width). Above arc_opening_sagitta_warn_mm that gap is reported (`opening_chord_deviates`). PROVISIONAL.
    arc_opening_margin_mm: float = 5.0
    arc_opening_sagitta_warn_mm: float = 40.0
    # A window past that limit is split into flat panes, none narrower than this. PROVISIONAL.
    arc_opening_min_pane_mm: float = 300.0

    # Gap healing: a gap up to this wide between two collinear wall lines on the same layer is closed
    # (the lines are joined), ALWAYS reported as `wall_gap_healed` with its size. Never applied at or above
    # wall_thickness_min_mm (see heal_gaps), so a wall's end or a perpendicular wall is never "healed". PROVISIONAL.
    heal_wall_gaps: bool = True
    heal_gap_max_mm: float = 30.0

    # DIMENSION check (units sanity): a measured value (text override or stored measurement, assumed mm)
    # differing from the length between its definition points by more than this fraction is a mismatch.
    dimension_rel_tolerance: float = 0.02
    dimension_min_mm: float = 100.0  # shorter dimensions are ignored (rounding noise)

    # Block symbol recognition (doors, windows, stairs) by name and by geometry. Upper-case substrings.
    block_name_hints: tuple[tuple[str, str], ...] = (
        ("DOOR", "door"), ("DR_", "door"), ("PUERTA", "door"), ("TÜR", "door"),
        ("WINDOW", "window"), ("WIN_", "window"), ("VENTANA", "window"), ("FENSTER", "window"),
        ("STAIR", "stair"), ("ESCALERA", "stair"), ("TREPPE", "stair"),
    )
    block_min_parallel_lines: int = 3  # window: this many parallel lines of equal extent inside a wall thickness
    block_min_treads: int = 5  # stair: this many equally spaced parallel lines
    block_swing_span_deg: tuple[float, float] = (75.0, 105.0)  # a door swing arc is about a quarter turn
    block_rel_tolerance: float = 0.10  # leaf vs radius, tread spacing, line lengths

    # Door and window symbols read by shape (perceive/symbols.py). A leaf is 350 mm (half of a small double door) to
    # 1450 mm; the small leaf of an unequal double door may be 250 mm, but only beside the other one; a symbol lies on the wall or off its face by a frame's depth; a door drawn part open has a short arc.
    # A sliding panel is 10-60 mm thick; its length and its overlap are shares of the gap: (shortest, longest,
    # overlap with the gap, longest inside the wall before it is a window frame). PROVISIONAL: round values.
    read_symbols: bool = True
    door_leaf_mm: tuple[float, float] = (350.0, 1450.0)
    symbol_second_leaf_mm: float = 250.0
    symbol_wide_swing_deg: float = 185.0  # a leaf that opens past a quarter turn, at most folded back onto the wall
    symbol_oval_ratio: float = 0.5  # a door block scaled unequally: its short way over its long way is at least this
    symbol_fill_ratio: float = 0.8  # of the two together: a door symbol and an unmarked gap that share this much are one opening
    symbol_reach_mm: float = 100.0
    symbol_width_mm: tuple[float, float] = (400.0, 6000.0)
    symbol_arc_min_deg: float = 20.0
    symbol_arc_min_points: int = 6  # a polyline with fewer corners is no drawn curve
    symbol_panel_mm: tuple[float, float] = (10.0, 60.0)
    # a layer with such a name (AIA: A-WALL-CURT) holds walls of glass from floor to ceiling
    glass_wall_pattern: str = r"(?<![A-Z])CURT(?![A-Z])|CURTAIN[\W_]*WALL"
    symbol_slider_door_mm: float = 1700.0  # two sliding sashes at least this wide are a door, narrower ones a window
    symbol_dashes: tuple[int, float] = (3, 0.8)  # an edge drawn on in dashes: at least so many, over at most this share
    symbol_panel_share: tuple[float, float, float, float] = (0.35, 1.1, 0.2, 0.75)

    # Plausible size of a building plan (its longest side). A plan outside this is more likely
    # read in the wrong units (a metre drawing flagged as inches is ~25x too small) than real;
    # it is reported, never corrected. PROVISIONAL: a round range, not from a standard.
    plausible_footprint_mm: tuple[float, float] = (1000.0, 500_000.0)

    # Geometric equality tolerance. Deliberately tiny (1e-6 mm): it only absorbs
    # float round-off from unit scaling, not drafting error. A 0.01 mm drafting
    # error is therefore NOT tolerated (line reported non-orthogonal / not
    # paired). Also reused as the "positive area" threshold (in mm2) for floor
    # polygons and junction/leftover regions.
    tolerance_mm: float = 1e-6

    # Coordinate noise of the file (a plan turned in CAD, or saved with few digits): the x (or y) values of the plan's
    # upright and level lines that lie within this of each other are one value, up to 0.001 mm either way. Far
    # below the 0.01 mm drafting error that is still reported.
    coordinate_noise_mm: float = 0.0025

    # IFC import (tessellated geometry from IfcOpenShell, so float noise is ~1e-3 mm): corners and levels closer
    # than this are the same; a footprint filling at least `ifc_rect_fill` of its bounding rectangle is read
    # as that rectangle (else approximated, with a warning); a column footprint filling at least
    # `ifc_circle_fill` of its circumscribed circle is a circle. PROVISIONAL: round values, not from a standard.
    ifc_snap_mm: float = 0.5
    ifc_rect_fill: float = 0.98
    ifc_circle_fill: float = 0.97

    # Role inference (no role layer): a wall face counts as lying on the exterior
    # ring of the wall union when it is within this distance of it. 1 mm absorbs
    # drafting noise while staying far below the thinnest wall (50 mm).
    role_face_tolerance_mm: float = 1.0

    # Extrusion (OCS normal) counts as parallel to Z when |x| and |y| are within
    # this. Unitless direction cosine, NOT millimetres, so it must not share
    # tolerance_mm. 1e-6 absorbs float round-off in a normalised vector while a
    # 1e-4 tilt (about 0.006 deg, but ~0.1 mm over 1 m) is flagged rather than
    # silently flattened onto the plan.
    extrusion_tolerance: float = 1e-6

    # Input limits (T4, T21a). All PROVISIONAL (approved at MC-8 for the local MVP):
    # derived from synthetic, regular benchmark fixtures only, not validated against
    # representative drawings or hosted infrastructure. Interpretation time grows
    # ~cubically with wall pieces (known debt: docs T21 report), so what is capped is
    # what drives cost. Rejected before interpretation, as InputError (exit 3 / 422).
    # File size is a backstop (~170 B/entity in the fixtures); CLI --max-mb overrides.
    max_dxf_bytes: int = 5 * 1024 * 1024
    # the other kinds are larger on disk for the same plan (PROVISIONAL, round values)
    max_dwg_bytes: int = 20 * 1024 * 1024
    max_pdf_bytes: int = 50 * 1024 * 1024
    max_ifc_bytes: int = 50 * 1024 * 1024
    dwg_convert_timeout_s: float = 120.0  # ODA File Converter run; PROVISIONAL, a round value
    # IFC/PDF parser child process (engine/isolate.py); PROVISIONAL, round values
    parser_timeout_s: float = 120.0
    parser_memory_bytes: int = 2 * 1024**3  # virtual address space on Linux, committed memory on Windows
    # JSON the parent reads back from that child. PROVISIONAL: the fixtures' largest is 17 KB from a 200 KB IFC,
    # so a file at the 5 MB upload limit stays far below this.
    parser_result_max_bytes: int = 16 * 1024**2
    # Trace-assist underlay images (PROVISIONAL, round values): input bytes and pixels (the decompression-bomb
    # guard), the longest side kept after downscaling, and the render resolution of a PDF page.
    underlay_max_bytes: int = 15 * 1024 * 1024
    underlay_max_pixels: int = 40_000_000
    underlay_max_side_px: int = 4096
    underlay_pdf_dpi: float = 150.0
    # Picture trace suggestions (engine/perceive/raster.py, all PROVISIONAL, tuned on drawn test pictures only):
    # wall thickness and length in mm at the calibrated scale; strokes, gaps and angles in pixels or degrees.
    raster_wall_min_mm: float = 60.0  # PROVISIONAL
    raster_wall_max_mm: float = 400.0  # PROVISIONAL
    raster_min_len_mm: float = 600.0  # shorter lines are lettering, symbols or hatch pieces (PROVISIONAL)
    raster_min_len_px: float = 25.0  # PROVISIONAL
    raster_merge_perp_px: float = 3.0  # PROVISIONAL
    raster_merge_gap_px: float = 8.0  # PROVISIONAL
    raster_merge_short_gap_px: float = 2.0  # the same for a piece under raster_min_len_px: lettering near a face (PROVISIONAL)
    raster_angle_tol_deg: float = 3.0  # PROVISIONAL
    raster_min_cover: float = 0.8  # share of a merged line that really is drawn (a gapped dotted line is not a wall) (PROVISIONAL)
    raster_min_overlap: float = 0.6  # share of the shorter line of a pair that faces the other (PROVISIONAL)
    raster_hatch_lines: int = 4  # this many parallel lines within a wall's reach on one side = hatch, not a wall (PROVISIONAL)
    raster_ocr_min_score: float = 0.6  # PROVISIONAL
    raster_max_lines: int = 600  # longest lines kept for pairing: pairing is quadratic, a noisy photo must not hang a worker (PROVISIONAL)
    raster_single_min_mm: float = 1000.0  # a one-line wall is at least this long (PROVISIONAL)
    raster_single_join_mm: float = 200.0  # both ends of a one-line wall must lie this close to another long line (PROVISIONAL)
    raster_single_thickness_mm: float = 150.0  # ASSUMED thickness of a one-line wall: the picture does not show it (PROVISIONAL)
    raster_snap_factor: float = 1.0  # a wall end moves to a crossing wall's centreline within this many wall thicknesses (PROVISIONAL)
    # IFC elements (IfcElement + IfcSpace) per file, PROVISIONAL: the largest round-trip fixture has 74, so 2000 is
    # 25x that; a file past it means minutes of meshing in a thread that cannot be cancelled.
    max_ifc_elements: int = 2000
    # Parsers (DWG convert, IFC read, PDF inspect/convert) running at once, PROVISIONAL: the VM has 2 cores. A request
    # that cannot get a slot within parser_wait_s is refused as busy (429), not queued without end.
    max_parsers: int = 2
    max_parsers_per_user: int = 1  # of those, one signed-in user may hold this many, so one user cannot take them all
    parser_wait_s: float = 5.0
    # Behind the user's own earlier read the wait is longer: each read costs about 2.5 s to start, so the last page's
    # two would already refuse the next upload. The queue is short because each one waiting holds a server thread.
    parser_own_wait_s: float = 30.0
    parser_own_queue: int = 4
    parser_queue_total: int = 16  # the same over all users: the server has 40 threads for every request
    max_entities: int = 20000  # all modelspace entities; backstop (PROVISIONAL: the 3 vector PDFs of 5.7k-14k read in 7-25 s)
    max_wall_segments: int = 600  # LINEs + polyline edges on the wall layer. Kept: after the EC-11 STRtree fixture_d reads in 0.7 s (1.1 s before) but a 2x tiling took 3.0 s read, so growth is still superlinear (pairing), not safe to lift
    max_opening_markers: int = 120  # LWPOLYLINEs and INSERTs on door/window layers (ratio-derived)
    # Block expansion (PROVISIONAL, round values far above the fixtures): total virtual entities the modelspace
    # INSERTs expand to, and the nesting depth. A block that nests blocks can otherwise expand to millions.
    max_block_expansion: int = 100_000
    max_block_depth: int = 8
    max_risers: int = 200  # a stair of more risers is a wrong rise or a wrong unit: no steps built, reported
    terrace_max_cells: int = 40_000  # positions tried per direction by the inside-stair search; a larger floor gets a coarser step
    # A curved wall of a larger radius (or a bulge whose sagitta is within tolerance_mm) is read as straight and
    # reported (`arc_treated_straight`): its chord count would otherwise be a division by ~0. 1000 km.
    arc_max_radius_mm: float = 1e9

    # An unmapped_layer issue lists at most this many entity refs per layer (the
    # total count is still in the message) so one noisy layer, e.g. thousands of
    # TEXT entities, cannot flood the report (T5).
    unmapped_ref_cap: int = 20

    # Floor split of a consolidated DXF (B8). Layer-prefix mode: a layer matching this
    # regex (group 1 = floor key) belongs to that floor; the rest of the name is mapped
    # by the normal layer rules. `|` is the usual AIA-style sheet separator.
    floor_prefix_pattern: str = r"^(L\d+)\|"
    # Spatial mode: wall/floor-boundary geometry closer than this (per axis) is one
    # floor. PROVISIONAL: 5 m is wider than the 1 m tile gap of the benchmark
    # fixtures and any gap inside one plan we have seen, but a detached garage 5 m
    # away would also split off; the user confirms every split, so it is a proposal.
    floor_gap_mm: float = 5000.0
    # Layers never reconstructed as floors (roof outlines, title blocks); fnmatch on
    # the upper-cased layer. Reported as content_not_reconstructed, never dropped.
    non_floor_layer_patterns: tuple[str, ...] = ("A-ROOF*", "*TTLB*", "*TITLE*")

    # Presentation only (never changes geometry): kind -> (sRGB hex, roughness).
    # Kinds: wall role, "wall_neutral" (junctions, and walls whose role is unresolved),
    # floor_boundary, slab, ceiling. Junctions get the neutral tone, not a wall role's:
    # they sit between walls of mixed roles, and a distinct tone keeps them visible
    # when checking the model. Mid-light, non-metal values so every kind reads
    # against the viewer background and under the selection highlight.
    material_palette: tuple[tuple[str, tuple[str, float]], ...] = (
        ("wall_exterior", ("#b5654a", 0.9)),
        ("wall_interior", ("#e6e0d4", 0.9)),
        ("wall_neutral", ("#a8a8a8", 0.9)),
        ("floor_boundary", ("#8c7b6b", 0.8)),
        ("slab", ("#7d7266", 0.9)),
        ("roof", ("#8a4b3c", 0.8)),
        ("roof_flat", ("#aaa397", 0.95)),  # concrete / membrane: a flat roof is not tiled
        ("roof_fascia", ("#e8e4dc", 0.7)),
        ("roof_soffit", ("#d8d2c6", 0.9)),
        ("roof_ridge", ("#6e382c", 0.8)),
        ("roof_gutter", ("#4d5560", 0.5)),
        ("roof_gable_wall", ("#e6e0d4", 0.9)),
        ("roof_parapet", ("#e6e0d4", 0.9)),
        ("roof_coping", ("#c9c4ba", 0.7)),
        ("roof_cabin", ("#e6e0d4", 0.9)),
        ("roof_cabin_roof", ("#c9c4ba", 0.8)),
        ("roof_cabin_door", ("#7a5a3e", 0.7)),
        ("roof_post", ("#4d5560", 0.5)),
        ("roof_handrail", ("#3d444c", 0.5)),
        ("roof_baluster", ("#6b737c", 0.5)),
        ("stair", ("#b8ad9e", 0.85)),
        ("ramp", ("#a39b8f", 0.85)),
        ("column", ("#9a9a94", 0.85)),
        ("balcony", ("#8f8579", 0.85)),
        ("balcony_railing", ("#4d5560", 0.6)),
        ("facade_skin", ("#e0d6c4", 0.95)),
        ("facade_plinth", ("#8d877d", 0.9)),
        ("facade_sill", ("#cfc9bd", 0.8)),
        ("facade_lintel", ("#cfc9bd", 0.8)),
        ("facade_reveal", ("#e0d6c4", 0.95)),
        ("facade_step", ("#b9b3a8", 0.9)),
        ("facade_canopy", ("#d9d4ca", 0.8)),
        ("facade_sunshade", ("#d9d4ca", 0.8)),
        ("facade_veranda_roof", ("#d9d4ca", 0.8)),
        ("facade_veranda_post", ("#d9d4ca", 0.8)),
        ("facade_veranda_flashing", ("#4d5560", 0.5)),
        ("facade_post", ("#d9d4ca", 0.8)),
        ("opening_frame", ("#5b4636", 0.7)),
        ("opening_leaf", ("#a9824f", 0.7)),
        ("opening_glass", ("#9fd0e6", 0.1)),
        ("ceiling", ("#f4f4f0", 0.95)),
    )

    # Perception of drawings the rules above cannot read (engine/perceive/reading.py). PROVISIONAL.
    # A drawing with more straight edges than this is not examined (sheet, text and scale reading grow with it).
    perception_max_segments: int = 20_000
    # Wall-like lines (after noise is set aside) that wall inference will pair: a layer-less sheet holds far more than
    # a mapped wall layer (~10 s at this size on the vector-PDF corpus).
    perception_max_wall_lines: int = 2_000
    # Windows read from lines inside walls are re-tried without the ones that made no opening; each try resolves
    # every opening again, so after this many none is read.
    auto_window_attempts: int = 6
    # An inferred or rescaled reading can raise hundreds of like notes: more than this many of one code become one.
    aggregate_issues_over: int = 3
    # Room names read from traced lettering (OCR): only a close match to one of these words names a room.
    room_words: tuple[str, ...] = (
        "BALCONY", "BATH", "BATHROOM", "BEDROOM", "CHAMBER", "CLOSET", "DINING", "DINING ROOM", "DRESSING ROOM",
        "ENTRANCE HALL", "FAMILY ROOM", "FOYER", "GARAGE", "HALL", "HALLWAY", "KITCHEN", "LAUNDRY", "LIBRARY",
        "LIVING", "LIVING ROOM", "LOBBY", "MASTER BEDROOM", "NURSERY", "OFFICE", "PANTRY", "PARLOR", "PORCH",
        "SITTING ROOM", "STAIR HALL", "STAIRCASE HALL", "STORE", "STUDY", "TERRACE", "TOILET",
    )
    room_word_min_ratio: float = 0.75  # difflib similarity of the letters read to the word

    # House styles, in the order their label words are tried (case-insensitive whole words of drawn room labels).
    # `words` are only strong regional words: STORE or TRAY alone say nothing about the region.
    house_styles: tuple[tuple[str, HouseStyle], ...] = (
        ("classic", HouseStyle()),
        # the wet coast and the Western Ghats: clay tiles on a steep hip with deep eaves
        ("kerala", HouseStyle("hip", 30.0, "tile", "mosaic", overhang_mm=750.0, verge_mm=600.0, parapet_mm=1050.0, sunshade_mm=600.0,
                              stair_cabin=True, words=("NADUMUTTAM", "POOMUKHAM"))),
        # most of India: a used flat roof behind a 1.05 m parapet, white mosaic, shades over the windows
        ("indian", HouseStyle("flat", None, "tile", "mosaic", parapet_mm=1050.0, sunshade_mm=600.0, stair_cabin=True,
                              words=("POOJA", "PUJA", "SIT OUT", "SIT-OUT", "SITOUT", "SERVANT", "OTS", "WASH AREA"),
                              hints=("BED ROOM", "TOILET", "PARKING", "DRAWING", "WASH", "STAIR CASE"))),
        ("gulf", HouseStyle("flat", None, "tile", "membrane", parapet_mm=900.0,
                            words=("MAJLIS", "MAJLES", "MAID", "DIWANIYA", "DIWANIA"))),
        ("european", HouseStyle("gable", 40.0, "tile", "membrane", overhang_mm=400.0, verge_mm=200.0)),
        ("american", HouseStyle("gable", 27.0, "shingle", "membrane", overhang_mm=400.0, verge_mm=300.0)),
        ("mediterranean", HouseStyle("hip", 20.0, "tile", "membrane", overhang_mm=300.0, verge_mm=200.0)),
        ("hill", HouseStyle("gable", 30.0, "metal", "membrane", overhang_mm=600.0, verge_mm=500.0)),
    )
    # rooms with one of these labels have no roof: it is open over them, and so is the ceiling
    open_to_sky_words: tuple[str, ...] = ("OPEN TO SKY", "OPEN TO SKY AREA", "OTS", "COURTYARD", "COURT YARD", "NADUMUTTAM", "INNENHOF", "LICHTHOF")
    # an area outside the walls that the drawing names and outlines (geometry2d/outdoor.py)
    outdoor_words: tuple[str, ...] = (
        "VERANDA", "VERANDAH", "TERRACE", "PATIO", "DECK", "PORCH", "SIT OUT", "SITOUT", "SIT-OUT", "BALCONY", "PERGOLA", "PERGOLATED", "LANAI", "PORTICO",
        "CAR PORCH", "CARPORT", "POOMUKHAM", "LOGGIA", "TERRASSE", "BALKON", "VARANDA", "TERRAZA", "BALCÓN", "TERRAÇO",
        "ВЕРАНДА", "ТЕРРАСА", "ТЕРАСА", "БАЛКОН", "КРЫЛЬЦО", "TERAS",
    )
    outdoor_work_words: tuple[str, ...] = ("LAUNDRY", "UTILITY", "WASH", "WASH AREA", "DRY BALCONY", "LAVANDERIA", "LAVANDERÍA")  # may be in the open too
    outdoor_covered_words: tuple[str, ...] = (
        "COVERED", "ROOFED", "VERANDA", "VERANDAH", "PORCH", "CAR PORCH", "CARPORT", "PORTICO", "LANAI", "POOMUKHAM", "LOGGIA",
        "SIT OUT", "SITOUT", "SIT-OUT", "VARANDA", "ВЕРАНДА", "ÜBERDACHT", "ÜBERDACHTE", "CUBIERTA",
    )
    outdoor_label_chars: int = 40
    outdoor_line_gap_mm: float = 150.0  # an outline may stop this far from the wall
    outdoor_reach_mm: float = 12_000.0  # how far from the building its label can be
    outdoor_board_mm: float = 800.0  # equal lines this close, side by side, are boards or tiles
    outdoor_boards_min: int = 6
    outdoor_max_lines: int = 600  # a layer with more lines near the label is a pattern, not an outline
    outdoor_min_mm2: float = 1.5e6
    outdoor_max_mm2: float = 1.5e8
    outdoor_min_width_mm: float = 800.0
    outdoor_post_min_mm: float = 70.0
    outdoor_post_max_mm: float = 450.0
    # the light roof over a covered one (geometry2d/canopy.py): assumed, typical trade values
    canopy_pitch_deg: float = 12.0  # at most; less where the eaves or the head room need it
    canopy_sheet_mm: float = 120.0  # a sloped one, with its rafters
    canopy_slab_mm: float = 120.0  # a flat one
    canopy_eave_mm: float = 150.0
    canopy_gap_mm: float = 20.0  # under the eaves of the building
    canopy_clear_mm: float = 2050.0  # head room under its lowest edge
    canopy_cantilever_mm: float = 1200.0  # one this shallow needs no posts
    canopy_post_mm: float = 200.0
    canopy_flashing_mm: float = 100.0  # metal strip up the wall over its high edge
    canopy_flashing_t_mm: float = 12.0
    canopy_beam_mm: float = 180.0  # between posts, under the sheet; shallower where the head room needs it
    canopy_beam_min_mm: float = 80.0  # a shallower one is left out
    canopy_pitch_beam_deg: int = 5  # the slope is not lowered below this to fit a beam
    canopy_span_mm: float = 3500.0  # between posts, at most
    canopy_wall_mm: float = 500.0  # nearer than this the wall carries it
    # the cabin over the head of a stair to a flat roof
    cabin_wall_mm: float = 150.0
    cabin_height_mm: float = 2300.0  # clear, above the deck
    cabin_roof_mm: float = 120.0
    cabin_eave_mm: float = 150.0
    cabin_door_w_mm: float = 800.0
    cabin_door_h_mm: float = 2050.0
    cabin_leaf_mm: float = 40.0
    cabin_edge_mm: float = 300.0  # a cabin wall this close to the roof edge moves out to it
    facade_sunshade_mm: float = 100.0  # thickness of a window shade

    def house_style(self, name: str) -> HouseStyle:
        return dict(self.house_styles)[name]

    def preset(self, building_type: str) -> BuildingPreset:
        return dict(self.building_presets)[building_type]

    @property
    def wall_layers(self) -> frozenset[str]:
        return frozenset({self.wall_layer, *(l for l, _ in self.wall_role_layers), *self.wall_extra})

    @property
    def floor_layers(self) -> frozenset[str]:
        return frozenset({self.floor_layer, *self.floor_extra})

    @property
    def door_layers(self) -> frozenset[str]:
        return frozenset({self.door_layer, *self.door_extra})

    @property
    def window_layers(self) -> frozenset[str]:
        return frozenset({self.window_layer, *self.window_extra})

    @property
    def column_layers(self) -> frozenset[str]:
        return frozenset({self.column_layer, *self.column_extra})

    @property
    def roof_layers(self) -> frozenset[str]:
        return frozenset({self.roof_layer, *self.roof_extra})

    @property
    def stair_layers(self) -> frozenset[str]:
        return frozenset({self.stair_layer, *self.stair_extra})

    @property
    def ramp_layers(self) -> frozenset[str]:
        return frozenset({self.ramp_layer, *self.ramp_extra})

    @property
    def balcony_layers(self) -> frozenset[str]:
        return frozenset({self.balcony_layer, *self.balcony_extra})

    @property  # for messages: the primary layer, plus any user-mapped ones
    def wall_label(self) -> str:
        return ", ".join([self.wall_layer, *self.wall_extra])

    @property
    def floor_label(self) -> str:
        return ", ".join([self.floor_layer, *self.floor_extra])

    def __post_init__(self) -> None:
        if re.compile(self.floor_prefix_pattern).groups < 1:
            raise ValueError("floor_prefix_pattern needs a group for the floor key")
        if self.floor_gap_mm <= 0:
            raise ValueError("floor_gap_mm must be > 0 mm")
        # ADR-002 §5: reject impossible opening defaults up front, not per opening
        if min(self.default_door_height_mm, self.default_window_height_mm) <= 0:
            raise ValueError("default opening heights must be > 0 mm")
        if min(self.default_door_sill_mm, self.default_window_sill_mm) < 0:
            raise ValueError("default opening sills must be >= 0 mm")


DEFAULTS = Settings()
