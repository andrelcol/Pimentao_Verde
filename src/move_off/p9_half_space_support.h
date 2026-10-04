#ifndef P9_HALF_SPACE_SUPPORT_H
#define P9_HALF_SPACE_SUPPORT_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct P9HalfSpaceSupportDecision {
    bool apply = false;
    bool assignment_created = false;
    bool assignment_active = false;
    bool assignment_released = false;
    bool hold_window_active = false;
    bool hold_window_expired = false;
    bool reached_target = false;
    bool trigger_fired = false;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    const char * support_slot = "";
    const char * skip_reason = "";
    const char * assignment_reason = "";
    const char * trigger_reason = "";
    const char * release_reason = "";
    bool handoff_extended = false;
    bool handoff_extended_this_cycle = false;
    int assignment_id = 0;
    int trigger_cycle = -1;
    int created_cycle = -1;
    int p9_carrier_cycle = -1;
    int release_cycle = -1;
    int expire_cycle = -1;
    bool reached_before_p9_carrier = false;
    bool reached_while_p9_carrier = false;
    bool reached_after_p9_carrier = false;
    bool u10_in_pocket_at_p9_carrier = false;
    bool u10_in_pocket_at_p9_carrier_plus_1 = false;
    bool u10_in_pocket_at_p9_carrier_plus_3 = false;
    bool target_marked = false;
    bool target_heavily_marked = false;
    bool target_marked_release_suppressed = false;
    bool handoff_window_active = false;
    int suppressed_release_cycle = -1;
    bool u10_in_pocket_at_p9_plus_0 = false;
    bool u10_in_pocket_at_p9_plus_1 = false;
    bool u10_in_pocket_at_p9_plus_3 = false;
    double distance_to_target_at_p9_plus_0 = -1.0;
    double distance_to_target_at_p9_plus_1 = -1.0;
    double distance_to_target_at_p9_plus_3 = -1.0;
    double mark_dist_at_p9_plus_0 = -1.0;
    double mark_dist_at_p9_plus_1 = -1.0;
    double mark_dist_at_p9_plus_3 = -1.0;
    double distance_to_target = -1.0;
    double target_mark_dist = -1.0;
    double nearest_opponent_to_target = -1.0;
    int hold_cycle_index = 0;
    int hold_cycles = 0;
    int cycles_to_reach = -1;
    double distance_p9_to_target = -1.0;
    double shift_required = -1.0;
    bool mark_adjustment_applied = false;
    const char * adjustment_reason = "";
    const char * target_lane = "";
    rcsc::Vector2D target_base = rcsc::Vector2D::INVALIDATED;
    bool mark_escape_retargeted = false;
    int candidate_count = 0;
    int chosen_candidate_index = -1;
    double chosen_candidate_mark_dist = -1.0;
    double base_mark_dist = -1.0;
    bool release_suppressed_target_marked = false;
    bool slot_geometry_v1_enabled = false;
    bool slot_geometry_v1_used = false;
    bool target_changed_by_v1 = false;
    const char * chosen_by = "";
    double chosen_candidate_score = -1.0;
    double chosen_candidate_dx = -1.0;
    double chosen_candidate_inward = -1.0;
    double chosen_candidate_reach_cycle_estimate = -1.0;
    const char * chosen_candidate_pass_direction = "";
    bool chosen_candidate_physical_gate_proxy = false;
    double chosen_candidate_trap_escape_score = -1.0;
    const char * chosen_candidate_lane = "";
    double final_mark_dist = -1.0;
    double projected_receiver_mark_at_arrival = -1.0;
    double nearest_opp_to_pass_path = -1.0;
    static constexpr int kMaxSlotEval = 24;
    int slot_eval_count = 0;
    double slot_eval_score[kMaxSlotEval];
    const char * slot_eval_reject[kMaxSlotEval];
    double slot_eval_dx[kMaxSlotEval];
    double slot_eval_inward[kMaxSlotEval];
    bool slot_geometry_v2_enabled = false;
    bool slot_geometry_v2_used = false;
    bool handoff_freeze_active = false;
    int handoff_freeze_started_cycle = -1;
    int handoff_freeze_remaining = -1;
    bool retarget_blocked_by_handoff_freeze = false;
    bool retarget_blocked_by_stability = false;
    const char * retarget_allowed_reason = "";
    double target_move_distance = -1.0;
    bool current_target_heavily_marked = false;
    bool u11_closing_to_current_target = false;
    bool reach_soft_gate_applied = false;
    double reach_penalty = 0.0;
    bool dx4_in10_penalty_applied = false;
    bool alternative_candidate_available = false;
    double chosen_candidate_before_v2_dx = -1.0;
    double chosen_candidate_before_v2_inward = -1.0;
    double chosen_candidate_after_v2_dx = -1.0;
    double chosen_candidate_after_v2_inward = -1.0;
    bool v2_kept_previous_target = false;
    bool v2_changed_target = false;
    double current_target_score = -999.0;
    double new_candidate_score = -999.0;
    double score_delta = -999.0;
    bool slot_geometry_v3_enabled = false;
    bool slot_geometry_v3_used = false;
    int v3_candidate_count = 0;
    double v3_chosen_candidate_before_dx = -1.0;
    double v3_chosen_candidate_before_inward = -1.0;
    double v3_chosen_candidate_after_dx = -1.0;
    double v3_chosen_candidate_after_inward = -1.0;
    const char * v3_selected_family = "";
    double v3_forward_body_score = 0.0;
    double v3_body_reach_score = 0.0;
    double v3_shallow_halfspace_score = 0.0;
    double v3_deep_inward_penalty = 0.0;
    double v3_lateral_bad_penalty = 0.0;
    double v3_backward_body_penalty = 0.0;
    double v3_handoff_body_distance_penalty = 0.0;
    double v3_continue_run_bonus = 0.0;
    double v3_physical_gate_proxy_score = 0.0;
    rcsc::Vector2D estimated_u11_pos_at_handoff = rcsc::Vector2D::INVALIDATED;
    double estimated_pass_dx_to_body = -999.0;
    double estimated_pass_dy_to_body = -999.0;
    const char * estimated_pass_direction_to_body = "";
    bool estimated_lateral_bad_to_body = false;
    double u11_distance_to_target_at_selection = -1.0;
    double u11_distance_to_target_est_handoff = -1.0;
    const char * candidate_rejected_by_v3_reason = "";
};

struct P9U11ShortEscapePublicState {
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged_followup_horizons = 0;
    int p9_carrier_cycle = -1;
    bool handoff_extended = false;
};

struct P9PreSupportU10PublicState {
    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged_followup_horizons = 0;
    int p9_carrier_cycle = -1;
    bool handoff_extended = false;
};

P9HalfSpaceSupportDecision
evaluateP9HalfSpaceSupport( const rcsc::WorldModel & wm,
                              const rcsc::Vector2D & formation_target );

P9HalfSpaceSupportDecision
evaluateP9U11ShortEscape( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & formation_target );

void
logP9U11ShortEscapeEvent( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & formation_target,
                          const P9HalfSpaceSupportDecision & decision,
                          const rcsc::Vector2D & ball_pos,
                          const rcsc::Vector2D & p9_pos,
                          const rcsc::Vector2D & u11_pos,
                          bool overridden_by_unmark,
                          bool overridden_by_formation );

const P9U11ShortEscapePublicState *
p9U11ShortEscapePublicState();

void
p9U11ShortEscapeMarkFollowupLogged( int horizon );

void
p9U11ShortEscapeNotifySafePassAvailable();

P9HalfSpaceSupportDecision
evaluateP9PreSupportU10( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & formation_target );

void
logP9HalfSpaceSupportEvent( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & formation_target,
                            const P9HalfSpaceSupportDecision & decision,
                            int carrier_unum,
                            const rcsc::Vector2D & carrier_pos,
                            bool overridden_by_unmark,
                            bool overridden_by_formation );

void
logP9PreSupportU10Event( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & formation_target,
                         const P9HalfSpaceSupportDecision & decision,
                         const rcsc::Vector2D & ball_pos,
                         const rcsc::Vector2D & p9_pos,
                         const rcsc::Vector2D & u10_pos,
                         bool overridden_by_unmark,
                         bool overridden_by_formation );

void
p9HalfSpaceSupportNoteUnmarkOverride( const rcsc::WorldModel & wm );

bool
p9HalfSpaceSupportHadActiveAssignment( const rcsc::WorldModel & wm );

const P9PreSupportU10PublicState *
p9PreSupportU10PublicState();

void
p9PreSupportU10MarkFollowupLogged( int horizon );

void
p9PreSupportU10NotifySafePassAvailable();

#endif
