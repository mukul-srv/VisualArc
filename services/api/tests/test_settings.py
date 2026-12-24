import dataclasses
import re
from pathlib import Path

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import InputError, read_dxf
from api.engine.geometry2d.walls import Segment, pair_walls
from api.engine.settings import CHECK, DEFAULTS, SCALE, Settings


def dict_preset(wall, ceiling, door, window, sill, f2f, slab, roof, pitch, railing):
    # asdict() recurses into the nested frozen dataclass, so compare as a dict
    return {
        "wall_height": float(wall),
        "ceiling_height": float(ceiling),
        "door_height": float(door),
        "window_height": float(window),
        "window_sill": float(sill),
        "floor_to_floor": float(f2f),
        "slab_thickness": float(slab),
        "roof_type": roof,
        "roof_pitch": float(pitch),
        "stair_rise": 175.0,
        "stair_run": 280.0,
        "lintel_height": 2100.0,
        "railing_height": float(railing),
        "house_style": "classic",
    }


def dict_style(**kw):
    return {"roof_type": None, "roof_pitch": None, "covering": "tile", "deck": "membrane", "overhang_mm": 500.0, "verge_mm": 300.0,
            "parapet_mm": 600.0, "sunshade_mm": 0.0, "stair_cabin": False, "words": (), "hints": (), **kw}


def test_defaults_match_document_08():
    # changing a default is a convention change: update Document 08 + ADR-003 too
    assert dataclasses.asdict(DEFAULTS) == {
        "wall_layer": "A-WALL",
        "wall_role_layers": (
            ("A-WALL-EXTR", "exterior"),
            ("A-WALL-INTR", "interior"),
        ),
        "floor_layer": "A-FLOR",
        "door_layer": "A-DOOR",
        "window_layer": "A-GLAZ",
        "wall_extra": (),  # per-project conventions: empty by default
        "floor_extra": (),  # per-project conventions: empty by default
        "door_extra": (),  # per-project conventions: empty by default
        "window_extra": (),  # per-project conventions: empty by default
        "ignore_layers": (),  # per-project conventions: empty by default
        "default_door_height_mm": 2100.0,
        "default_door_sill_mm": 0.0,
        "default_window_height_mm": 1200.0,
        "default_window_sill_mm": 900.0,
        "opening_frame_width_mm": 50.0,
        "door_leaf_thickness_mm": 40.0,
        "window_glass_thickness_mm": 24.0,
        "column_layer": "A-COLS",
        "roof_layer": "A-ROOF",
        "roof_extra": (),
        "roof_thickness_mm": 200.0,
        "roof_overhang_mm": 500.0,
        "roof_verge_mm": 300.0,
        "roof_edge_mm": 150.0,
        "roof_gable_wall_mm": 200.0,
        "roof_ridge_cap_w_mm": 250.0,
        "roof_ridge_cap_h_mm": 45.0,
        "roof_gutter": True,
        "roof_gutter_w_mm": 120.0,
        "roof_gutter_h_mm": 100.0,
        "roof_gutter_wall_mm": 10.0,
        "roof_gutter_drop_mm": 15.0,
        "roof_parapet_mm": 600.0,
        "roof_parapet_thickness_mm": 150.0,
        "roof_coping_mm": 75.0,
        "roof_coping_overhang_mm": 50.0,
        "roof_rect_fill": 0.995,
        "roof_gable_aspect": 1.1,
        "roof_mitre_limit": 10.0,
        "roof_skeleton_max_vertices": 120,
        "roof_simplify_mm": 50.0,
        "roof_skeleton_max_events": 100_000,
        "roof_skeleton_max_queue": 20_000,
        "thickness_mode_tol_mm": 10.0,
        "thickness_mode_min_share": 0.15,
        "auto_walls": True,
        "auto_skip_layer_patterns": (
            "*DIM*", "*TEXT*", "*ANNO*", "*HATC*", "*FURN*", "*MUEB*", "*MOBIL*", "*AXIS*", "*GRID*", "DEFPOINTS",
        ),
        "auto_skip_linetypes": ("*DASH*", "*HIDDEN*", "*CENTER*", "*DOT*"),
        "hatch_min_lines": 5,
        "hatch_ladder_max_step_mm": 100.0,
        "hatch_min_strips": 4,
        "hatch_swatch_max_mm": 1000.0,
        "layer_state_words": (
            ("ORIGINAL", "EXISTING", "EXIST", "OLD", "DEMO", "DEMOLISH", "DEMOLITION", "REMOVED"),
            ("ACTUAL", "NEW", "PROPOSED", "PROPOSAL", "FUTURE", "CURRENT"),
        ),
        "text_stroke_max_mm": 150.0,
        "text_cluster_gap_mm": 100.0,
        "text_cluster_min": 6,
        "tread_spacing_mm": (200.0, 400.0),
        "frame_side_cover": 0.9,
        "frame_min_segments": 5,
        "auto_walls_max_floor_prefixes": 1,
        "merge_across_layers": False,
        "drawn_outlines": frozenset(),  # set by the reader for walls drawn as closed outlines
        "trace_jitter_share": 0.2,
        "trace_axis_tol_deg": 2.0,
        "trace_jitter_mm": (15.0, 30.0),
        "trace_join_gap_mm": 45.0,
        "trace_merge_gap_mm": 350.0,
        "merge_wall_fragments_handles": frozenset(),  # set by the reader for inferred walls
        "trace_min_line_mm": 400.0,
        "dash_min_pieces": 4,
        "dash_max_mm": 600.0,
        "dash_gap_max_mm": 300.0,
        "dash_rel_tolerance": 0.2,
        "complete_snap_mm": 350.0,
        "complete_virtual_max_mm": 1500.0,
        "close_rooms_when_none": True,
        "room_seed_closing_mm": (100.0, 200.0, 350.0, 450.0),
        "room_void_area_m2": 0.1,
        "room_seed_area_m2": (2.0, 60.0),
        "room_corridor_ratio": 2.0,
        "room_outline_share": 0.9,
        "room_outline_rooms_min": 2,
        "room_outline_words": ("AREA", "ROOM", "SPACE", "ZONE", "RAUM"),
        "perception_max_segments": 20000,
        "perception_max_wall_lines": 2000,
        "auto_window_attempts": 6,
        "aggregate_issues_over": 3,
        "room_words": (
            "BALCONY",
            "BATH",
            "BATHROOM",
            "BEDROOM",
            "CHAMBER",
            "CLOSET",
            "DINING",
            "DINING ROOM",
            "DRESSING ROOM",
            "ENTRANCE HALL",
            "FAMILY ROOM",
            "FOYER",
            "GARAGE",
            "HALL",
            "HALLWAY",
            "KITCHEN",
            "LAUNDRY",
            "LIBRARY",
            "LIVING",
            "LIVING ROOM",
            "LOBBY",
            "MASTER BEDROOM",
            "NURSERY",
            "OFFICE",
            "PANTRY",
            "PARLOR",
            "PORCH",
            "SITTING ROOM",
            "STAIR HALL",
            "STAIRCASE HALL",
            "STORE",
            "STUDY",
            "TERRACE",
            "TOILET",
        ),
        "room_word_min_ratio": 0.75,
        "house_styles": (
            ("classic", dict_style()),
            ("kerala", dict_style(roof_type="hip", roof_pitch=30.0, deck="mosaic", overhang_mm=750.0, verge_mm=600.0,
                parapet_mm=1050.0, sunshade_mm=600.0, stair_cabin=True, words=("NADUMUTTAM", "POOMUKHAM"))),
            ("indian", dict_style(roof_type="flat", deck="mosaic", parapet_mm=1050.0, sunshade_mm=600.0, stair_cabin=True,
                words=("POOJA", "PUJA", "SIT OUT", "SIT-OUT", "SITOUT", "SERVANT", "OTS", "WASH AREA"),
                hints=("BED ROOM", "TOILET", "PARKING", "DRAWING", "WASH", "STAIR CASE"))),
            ("gulf", dict_style(roof_type="flat", parapet_mm=900.0, words=("MAJLIS", "MAJLES", "MAID", "DIWANIYA", "DIWANIA"))),
            ("european", dict_style(roof_type="gable", roof_pitch=40.0, overhang_mm=400.0, verge_mm=200.0)),
            ("american", dict_style(roof_type="gable", roof_pitch=27.0, covering="shingle", overhang_mm=400.0)),
            ("mediterranean", dict_style(roof_type="hip", roof_pitch=20.0, overhang_mm=300.0, verge_mm=200.0)),
            ("hill", dict_style(roof_type="gable", roof_pitch=30.0, covering="metal", overhang_mm=600.0, verge_mm=500.0)),
        ),
        "open_to_sky_words": ("OPEN TO SKY", "OPEN TO SKY AREA", "OTS", "COURTYARD", "COURT YARD", "NADUMUTTAM", "INNENHOF", "LICHTHOF"),
        "cabin_wall_mm": 150.0,
        "cabin_height_mm": 2300.0,
        "cabin_roof_mm": 120.0,
        "cabin_eave_mm": 150.0,
        "cabin_door_w_mm": 800.0,
        "cabin_door_h_mm": 2050.0,
        "cabin_leaf_mm": 40.0,
        "cabin_edge_mm": 300.0,
        "facade_sunshade_mm": 100.0,
        "roof_shed_pitch_deg": 10.0,
        "roof_shed_max_rise_mm": 1500.0,
        "roof_offset_area_tol": 0.01,
        "roof_cap_max_share": 0.5,
        "roof_cap_min_dihedral_deg": 5.0,
        "terrace_parapet_mm": 300.0,
        "terrace_railing_mm": 1100.0,
        "terrace_post_mm": 60.0,
        "terrace_post_pitch_mm": 1500.0,
        "terrace_max_bays": 2000,
        "terrace_handrail_w_mm": 60.0,
        "terrace_handrail_h_mm": 40.0,
        "terrace_baluster_mm": 16.0,
        "terrace_baluster_gap_mm": 100.0,
        "terrace_stair_width_mm": 1000.0,
        "terrace_stair_margin_mm": 300.0,
        "terrace_stair_step_mm": 250.0,
        "terrace_stair_clearance_mm": 300.0,
        "terrace_opening_clearance_mm": 1500.0,
        "terrace_landing_mm": 900.0,
        "terrace_stair_min_risers": 3,
        "stairwell_clearance_mm": 100.0,
        "stairwell_edge_mm": 50.0,
        "terrace_stair_rise_mm": 175.0,
        "terrace_stair_run_mm": 280.0,
        "facade_skin_mm": 10.0,
        "facade_edge_tol_mm": 1.0,
        "facade_min_piece_mm": 20.0,
        "facade_bend_piece_mm": 2.0,
        "facade_cover_ratio": 0.5,
        "facade_plinth_height_mm": 450.0,
        "facade_plinth_proud_mm": 25.0,
        "facade_reveal_mm": 60.0,
        "facade_sill_proud_mm": 50.0,
        "facade_sill_thickness_mm": 40.0,
        "facade_sill_overhang_mm": 100.0,
        "facade_lintel_height_mm": 150.0,
        "facade_lintel_bearing_mm": 150.0,
        "facade_lintel_proud_mm": 20.0,
        "facade_step_min_mm": 50.0,
        "facade_step_depth_mm": 400.0,
        "facade_step_side_mm": 100.0,
        "facade_canopy_depth_mm": 1200.0,
        "facade_canopy_side_mm": 400.0,
        "facade_canopy_thickness_mm": 150.0,
        "facade_canopy_gap_mm": 100.0,
        "facade_canopy_posts": False,
        "roof_step_mm": 250.0,
        "roof_ridge_cap_edge_mm": 18.0,
        "roof_ridge_strip_mm": 20.0,
        "roof_gutter_facets": 8,
        "roof_band_mm": 75.0,
        "outdoor_words": ('VERANDA', 'VERANDAH', 'TERRACE', 'PATIO', 'DECK', 'PORCH', 'SIT OUT', 'SITOUT', 'SIT-OUT', 'BALCONY', 'PERGOLA', 'PERGOLATED', 'LANAI', 'PORTICO', 'CAR PORCH', 'CARPORT', 'POOMUKHAM', 'LOGGIA', 'TERRASSE', 'BALKON', 'VARANDA', 'TERRAZA', 'BALCÓN', 'TERRAÇO', 'ВЕРАНДА', 'ТЕРРАСА', 'ТЕРАСА', 'БАЛКОН', 'КРЫЛЬЦО', 'TERAS'),
        "outdoor_work_words": ('LAUNDRY', 'UTILITY', 'WASH', 'WASH AREA', 'DRY BALCONY', 'LAVANDERIA', 'LAVANDERÍA'),
        "outdoor_covered_words": ('COVERED', 'ROOFED', 'VERANDA', 'VERANDAH', 'PORCH', 'CAR PORCH', 'CARPORT', 'PORTICO', 'LANAI', 'POOMUKHAM', 'LOGGIA', 'SIT OUT', 'SITOUT', 'SIT-OUT', 'VARANDA', 'ВЕРАНДА', 'ÜBERDACHT', 'ÜBERDACHTE', 'CUBIERTA'),
        "outdoor_label_chars": 40,
        "outdoor_line_gap_mm": 150.0,
        "outdoor_reach_mm": 12000.0,
        "outdoor_board_mm": 800.0,
        "outdoor_boards_min": 6,
        "outdoor_max_lines": 600,
        "outdoor_min_mm2": 1500000.0,
        "outdoor_max_mm2": 150000000.0,
        "outdoor_min_width_mm": 800.0,
        "outdoor_post_min_mm": 70.0,
        "outdoor_post_max_mm": 450.0,
        "canopy_pitch_deg": 12.0,
        "canopy_sheet_mm": 120.0,
        "canopy_slab_mm": 120.0,
        "canopy_eave_mm": 150.0,
        "canopy_gap_mm": 20.0,
        "canopy_clear_mm": 2050.0,
        "canopy_cantilever_mm": 1200.0,
        "canopy_post_mm": 200.0,
        "canopy_flashing_mm": 100.0,
        "canopy_flashing_t_mm": 12.0,
        "canopy_beam_mm": 180.0,
        "canopy_beam_min_mm": 80.0,
        "canopy_pitch_beam_deg": 5,
        "canopy_span_mm": 3500.0,
        "canopy_wall_mm": 500.0,
        "facade_post_mm": 120.0,
        "facade_mitre_limit": 5.0,
        "stair_layer": "A-FLOR-STRS",
        "ramp_layer": "A-FLOR-RAMP",
        "stair_extra": (),
        "ramp_extra": (),
        "stair_run_tolerance": 0.10,
        "ramp_max_slope": 1 / 12,
        "balcony_layer": "A-BALC",
        "column_extra": (),
        "balcony_extra": (),
        "railing_thickness_mm": 50.0,
        "building_presets": (
            ("residential", dict_preset(2700, 2700, 2100, 1200, 900, 3000, 200, "gable", 30, 900)),
            ("commercial", dict_preset(3000, 2700, 2100, 1500, 900, 3600, 250, "flat", 0, 1100)),
        ),
        "min_standard_wall_height_mm": 2400.0,
        "wall_thickness_min_mm": 50.0,
        "wall_thickness_max_mm": 600.0,
        "cavity_gap_min_mm": 6.0,
        "plausible_footprint_mm": (1000.0, 500_000.0),
        "partner_dominance_ratio": 0.1,
        "infer_floor_boundary": True,
        "layer_name_hints": (
            ("PUERYVENTA", "door or window"), ("PUERTA", "door"), ("VENTANA", "window"), ("MURO", "wall"),
            ("DOOR", "door"), ("WINDOW", "window"), ("FENSTER", "window"), ("DØR", "door"),
            ("VINDUE", "window"), ("TÜR", "door"), ("ESQUADRIA", "door or window"), ("JANELA", "window"),
            ("PORTA", "door"), ("PAREDE", "wall"), ("WALL", "wall"), ("A-WIND", "window"),
            ("DUVAR", "wall"), ("KAPI", "door"), ("PENCERE", "window"), ("WAND", "wall"), ("WÄNDE", "wall"), ("WAENDE", "wall"),
            ("MAUER", "wall"), ("CLOISON", "wall"), ("FENETRE", "window"), ("FENÊTRE", "window"), ("PARETE", "wall"), ("PARETI", "wall"),
            ("FINESTR", "window"), ("СТЕН", "wall"), ("ДВЕР", "door"), ("ОКН", "window"),
        ),
        "plan_overlay_max_segments": 6000,
        "edit_match_tolerance_mm": 1.0,
        "max_edits": 500,
        "bridge_unmarked_gaps": True,
        "bridged_opening_width_mm": (400.0, 2400.0),
        "diagonal_walls": True,
        "diagonal_angle_tol_deg": 0.05,
        "diagonal_tol_mm": 1.0,
        "round_off_mm": 0.01,
        "arc_chord_sagitta_mm": 5.0,
        "arc_max_chords": 128,
        "arc_max_radius_mm": 1e9,
        "arc_opening_margin_mm": 5.0,
        "arc_opening_sagitta_warn_mm": 40.0,
        "arc_opening_min_pane_mm": 300.0,
        "heal_wall_gaps": True,
        "heal_gap_max_mm": 30.0,
        "dimension_rel_tolerance": 0.02,
        "dimension_min_mm": 100.0,
        "block_name_hints": (
            ("DOOR", "door"), ("DR_", "door"), ("PUERTA", "door"), ("TÜR", "door"),
            ("WINDOW", "window"), ("WIN_", "window"), ("VENTANA", "window"), ("FENSTER", "window"),
            ("STAIR", "stair"), ("ESCALERA", "stair"), ("TREPPE", "stair"),
        ),
        "block_min_parallel_lines": 3,
        "block_min_treads": 5,
        "block_swing_span_deg": (75.0, 105.0),
        "block_rel_tolerance": 0.10,
        "role_face_tolerance_mm": 1.0,
        "tolerance_mm": 1e-6,
        "coordinate_noise_mm": 0.0025,
        "ifc_snap_mm": 0.5,
        "ifc_rect_fill": 0.98,
        "ifc_circle_fill": 0.97,
        "extrusion_tolerance": 1e-6,
        "max_dxf_bytes": 5 * 2**20,
        "max_dwg_bytes": 20 * 2**20,
        "max_pdf_bytes": 50 * 2**20,
        "max_ifc_bytes": 50 * 2**20,
        "dwg_convert_timeout_s": 120.0,
        "underlay_max_bytes": 15 * 1024 * 1024,
        "underlay_max_pixels": 40_000_000,
        "underlay_max_side_px": 4096,
        "underlay_pdf_dpi": 150.0,
        "raster_wall_min_mm": 60.0,
        "raster_wall_max_mm": 400.0,
        "raster_min_len_mm": 600.0,
        "raster_min_len_px": 25.0,
        "raster_merge_perp_px": 3.0,
        "raster_merge_gap_px": 8.0,
        "raster_merge_short_gap_px": 2.0,
        "raster_angle_tol_deg": 3.0,
        "raster_min_cover": 0.8,
        "raster_min_overlap": 0.6,
        "raster_hatch_lines": 4,
        "raster_ocr_min_score": 0.6,
        "raster_max_lines": 600,
        "raster_single_min_mm": 1000.0,
        "raster_single_join_mm": 200.0,
        "raster_single_thickness_mm": 150.0,
        "raster_snap_factor": 1.0,
        "max_ifc_elements": 2000,
        "max_parsers": 2,
        "max_parsers_per_user": 1,
        "parser_timeout_s": 120.0,
        "parser_memory_bytes": 2 * 1024**3,
        "parser_result_max_bytes": 16 * 1024**2,
        "parser_wait_s": 5.0,
        "parser_own_wait_s": 30.0,
        "parser_own_queue": 4,
        "parser_queue_total": 16,
        "max_entities": 20000,
        "max_wall_segments": 600,
        "max_opening_markers": 120,
        "max_block_expansion": 100_000,
        "max_block_depth": 8,
        "max_risers": 200,
        "terrace_max_cells": 40_000,
        "unmapped_ref_cap": 20,
        "floor_prefix_pattern": r"^(L\d+)\|",
        "glass_wall_pattern": r"(?<![A-Z])CURT(?![A-Z])|CURTAIN[\W_]*WALL",
        "floor_gap_mm": 5000.0,
        "non_floor_layer_patterns": ("A-ROOF*", "*TTLB*", "*TITLE*"),
        "material_palette": (
            ("wall_exterior", ("#b5654a", 0.9)),
            ("wall_interior", ("#e6e0d4", 0.9)),
            ("wall_neutral", ("#a8a8a8", 0.9)),
            ("floor_boundary", ("#8c7b6b", 0.8)),
            ("slab", ("#7d7266", 0.9)),
            ("roof", ("#8a4b3c", 0.8)),
            ("roof_flat", ("#aaa397", 0.95)),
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
        ),
        "check_tolerance_mm": 1.0,
        "wall_min_size_mm": 1.0,
        "floor_repair_rel_tol": 0.01,
        "hidden_version_share": 0.3,
        "hidden_version_reach": 0.001,
        "plan_block_min_share": 0.25,
        "plan_block_min_side_mm": 2000.0,
        "plan_overlaid_share": 0.5,
        "opening_marker_reach_mm": 300.0,
        "opening_marker_turn_deg": 5.0,
        "read_symbols": True,
        "door_leaf_mm": (350.0, 1450.0),
        "symbol_second_leaf_mm": 250.0,
        "symbol_wide_swing_deg": 185.0,
        "symbol_oval_ratio": 0.5, "symbol_fill_ratio": 0.8,
        "symbol_reach_mm": 100.0,
        "symbol_width_mm": (400.0, 6000.0),
        "symbol_arc_min_deg": 20.0,
        "symbol_arc_min_points": 6,
        "symbol_panel_mm": (10.0, 60.0),
        "symbol_slider_door_mm": 1700.0,
        "symbol_dashes": (3, 0.8),
        "symbol_panel_share": (0.35, 1.1, 0.2, 0.75),
    }
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULTS.tolerance_mm = 1.0


@pytest.mark.parametrize(
    "bad",
    [
        {"default_door_height_mm": 0},
        {"default_window_height_mm": -1},
        {"default_door_sill_mm": -1},
        {"default_window_sill_mm": -0.5},
    ],
)
def test_invalid_opening_defaults_rejected(bad):
    with pytest.raises(ValueError):
        Settings(**bad)


def test_scale_thresholds_for_a_wrong_header():
    assert (SCALE.min_unanimous_dimensions, SCALE.min_dimensions) == (2, 3)


def test_check_thresholds_for_quiet_layers():
    assert CHECK.service_words == ("EQUIPMENT", "MECHANICAL", "ELECTRICAL")
    assert CHECK.hand_middle_ratio == 0.1
    assert (CHECK.view_reach_mm, CHECK.service_layer_pattern) == (3000.0, r"^[EMP]-")
    assert {"ELEV", "SECT", "DETL"} <= set(CHECK.view_words) and {"MESA", "BIRÔ", "SHELF"} <= set(CHECK.furniture_words)
    assert re.match(CHECK.constraint_pattern, "iWALL4=iWALL1") and not re.match(CHECK.constraint_pattern, "d1=1500")
    assert CHECK.garage_min_mm == 2400.0 and CHECK.door_mm == (500.0, 2000.0) and CHECK.crossings_max == 20_000
    assert (CHECK.square_ratio, CHECK.part_min_mm) == (1.25, 900.0)
    assert CHECK.overhead_words == (
        "AREA", "OVHD", "OVERHEAD", "CLNG", "CEILING", "ELEC", "POWR", "HVAC", "LITE", "LIGHT", "MECH", "PLUMB")


def _wall(thickness, dy=0.0):
    return [
        Segment("H0", "A-WALL", (0, 0), (1000, 0)),
        Segment("H1", "A-WALL", (0, thickness), (1000, thickness + dy)),
    ]


@pytest.mark.parametrize(
    "thickness, widened",
    [
        (700, Settings(wall_thickness_max_mm=800)),
        (30, Settings(wall_thickness_min_mm=20)),
    ],
)
def test_thickness_range_is_configurable(thickness, widened):
    walls, issues = pair_walls(_wall(thickness))
    assert walls == [] and {i.code for i in issues} == {"unpaired_segment"}
    (w,), issues = pair_walls(_wall(thickness), widened)
    assert w.thickness == pytest.approx(thickness) and issues == []


def test_tolerance_is_configurable():
    # a 0.01 mm drafting error is NOT absorbed by the default 1e-6 mm tolerance
    walls, issues = pair_walls(_wall(200, dy=0.01))
    assert walls == [] and "non_orthogonal_segment" in {i.code for i in issues}
    walls, issues = pair_walls(_wall(200, dy=0.01), Settings(tolerance_mm=0.1))
    assert len(walls) == 1 and issues == []


def _dxf(tmp_path: Path, wall_layer: str, notes: int = 0) -> Path:
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for a, b in [((0, 0), (1000, 0)), ((0, 200), (1000, 200))]:
        msp.add_line(a, b, dxfattribs={"layer": wall_layer})
    for n in range(notes):  # apart: an exact copy counts once
        msp.add_line((0, 900 + n), (10, 900 + n), dxfattribs={"layer": "NOTES"})
    path = tmp_path / "t.dxf"
    doc.saveas(path)
    return path


def test_reader_uses_settings_layers_and_ref_cap(tmp_path: Path):
    path = _dxf(tmp_path, "s-wall", notes=3)
    auto = read_dxf(path, 3000, ceiling_height=3000)  # not a mapped layer: inferred, and said so
    assert "layers_auto_mapped" in [i.code for i in auto.issues]
    p = read_dxf(path, 3000, ceiling_height=3000, settings=Settings(wall_layer="S-WALL", unmapped_ref_cap=2))
    assert len(p.buildings[0].floors[0].walls) == 1  # layer match is case-insensitive
    (notes,) = [i for i in p.issues if i.code == "unmapped_layer"]
    assert len(notes.sources) == 2 and "first 2 of 3" in notes.message


def test_reader_size_limit_from_settings(tmp_path: Path):
    path = _dxf(tmp_path, "A-WALL")
    with pytest.raises(InputError):
        read_dxf(path, 3000, ceiling_height=3000, settings=Settings(max_dxf_bytes=100))
    # explicit max_bytes (the CLI --max-mb path) still overrides settings
    assert read_dxf(path, 3000, ceiling_height=3000, max_bytes=10**9, settings=Settings(max_dxf_bytes=100))


def test_extrusion_tolerance_is_configurable(tmp_path: Path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline(
        [(0, 0), (1000, 0), (1000, 1000)],
        close=True,
        dxfattribs={"layer": "A-FLOR", "extrusion": (1e-4, 0, 1)},
    )
    path = tmp_path / "tilt.dxf"
    doc.saveas(path)
    codes = lambda p: [i.code for i in p.issues]
    assert "unsupported_extrusion" in codes(read_dxf(path, 3000, ceiling_height=3000))
    wide = Settings(extrusion_tolerance=1e-3)
    assert "unsupported_extrusion" not in codes(read_dxf(path, 3000, ceiling_height=3000, settings=wide))
    # unrelated to tolerance_mm: widening that does not accept the tilt
    assert "unsupported_extrusion" in codes(
        read_dxf(path, 3000, ceiling_height=3000, settings=Settings(tolerance_mm=1.0))
    )
