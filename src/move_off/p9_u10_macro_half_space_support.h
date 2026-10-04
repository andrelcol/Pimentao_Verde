#ifndef P9_U10_MACRO_HALF_SPACE_SUPPORT_H
#define P9_U10_MACRO_HALF_SPACE_SUPPORT_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct P9U10MacroHalfSpaceDecision {
    bool apply = false;
    bool trigger_matched = false;
    bool released = false;
    bool reached_slot = false;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    const char * skip_reason = "";
    const char * target_source = "";
    const char * release_reason = "";
    const char * possession_status = "";
    double u10_dist_to_p9_before = -1.0;
    double u10_dist_to_p9_after_target = -1.0;
    double u10_gap_to_slot = -1.0;
    double target_move_dist_from_home = -1.0;
    double mark_dist_at_target = -1.0;
    double cycles_to_reach_est = -1.0;
    bool p9_wide = false;
    bool pass_to_p9_candidate_present = false;
    bool pass_to_p9_selected = false;
    bool safe_pass_p9_to_u10_proxy = false;
    bool forward_or_aligned_support = false;
    bool recycle_or_progressive = false;
    bool move_dist_risk = false;
    const char * ball_lane = "";
    const char * p9_lane = "";
    const char * target_lane = "";
    // reach-stable audit
    bool reach_stable_enabled = false;
    int assignment_id = 0;
    int assignment_age = 0;
    int hold_min_cycles = 0;
    bool hold_active = false;
    int hold_remaining = 0;
    bool target_frozen = false;
    rcsc::Vector2D target_original = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target_current = rcsc::Vector2D::INVALIDATED;
    double target_move_dist = 0.0;
    bool possession_grace_active = false;
    int possession_grace_age = 0;
    bool ball_x_grace_active = false;
    int ball_x_grace_age = 0;
    bool keep_because_reducing_distance = false;
    bool release_blocked_by_hold = false;
    bool release_blocked_by_grace = false;
    bool release_blocked_by_reducing_distance = false;
    const char * final_release_reason = "";
    bool early_build_trigger = false;
    double early_build_ball_x = 0.0;
    bool early_build_p9_wide = false;
    bool early_build_ball_side = false;
    bool emergency_release = false;
    // lead-pocket V3 audit
    bool lead_pocket_enabled = false;
    const char * slot_family = "";
    bool p9_carrier_wing_now = false;
    bool pass_to_p9_predicted = false;
    double target_dx_relative_to_p9 = 0.0;
    double target_inward_relative_to_p9 = 0.0;
    const char * target_forward_aligned = "";
    double p9_to_target_dist = -1.0;
    double u10_to_target_dist = -1.0;
    double target_mark_dist = -1.0;
    double selected_slot_score = -1.0;
    const char * rejected_slot_reasons = "";
    bool used_fallback_v2 = false;
    bool backward_recycle_risk = false;
    bool pocket_forward_proxy = false;
    bool pocket_passable_proxy = false;
    // timing-sync V4 audit
    bool timing_sync_enabled = false;
    const char * stage = "";
    int stage_age = 0;
    int max_hold_cycles = 0;
    int freeze_cycles = 0;
    bool freeze_active = false;
    bool target_smoothed = false;
    bool target_move_clamped = false;
    const char * early_trigger_reason = "";
    const char * early_trigger_ball_side = "";
    bool pass_to_9_candidate_seen = false;
    bool p9_carrier_seen = false;
    bool switched_to_p9_ref = false;
    const char * switch_reason = "";
    bool release_blocked_by_ball_side_grace = false;
    bool carrier_without_assignment_marker = false;
    // stage-lock V5 audit
    bool stage_lock_enabled = false;
    bool stage_lock_active = false;
    int ball_ref_age = 0;
    bool p9_ref_switch_allowed = false;
    bool p9_ref_switch_blocked = false;
    const char * switch_block_reason = "";
    rcsc::Vector2D ball_ref_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D p9_ref_candidate_target = rcsc::Vector2D::INVALIDATED;
    double target_jump_dist = -1.0;
    double body_dist_to_ball_ref_target = -1.0;
    double body_dist_to_p9_ref_target = -1.0;
    double body_progress_to_target = -1.0;
    bool body_progress_positive = false;
    int first_reach_cycle = -1;
    bool switched_after_reach = false;
    bool switched_before_reach = false;
    bool p9_runs_away_keep_ball_ref = false;
    double lead_dx_allowed = -1.0;
    double lead_dx_used = -1.0;
    bool body_pocket_good = false;
    bool target_good_body_bad = false;
    bool target_good_body_good = false;
};

struct P9U10MacroHalfSpacePublicState {
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged_followup_horizons = 0;
    int assignment_id = 0;
    int last_active_cycle = -1;
    const char * stage = "";
    int stage_age = 0;
    bool timing_sync_active = false;
};

P9U10MacroHalfSpaceDecision
evaluateP9U10MacroHalfSpaceSupport( const rcsc::WorldModel & wm,
                                      const rcsc::Vector2D & formation_target );

void
logP9U10MacroHalfSpaceSupportAudit( const rcsc::WorldModel & wm,
                                    const rcsc::Vector2D & formation_target,
                                    const P9U10MacroHalfSpaceDecision & decision,
                                    const rcsc::Vector2D & ball_pos,
                                    const rcsc::Vector2D & p9_pos );

const P9U10MacroHalfSpacePublicState *
p9U10MacroHalfSpacePublicState();

void
p9U10MacroHalfSpaceMarkFollowupLogged( int horizon );

bool
p9U10MacroHalfSpaceWasActiveWithin( int cycle, int window );

#endif
