#ifndef GAME_ANALYSIS_P9_U10_WING_ESCAPE_PREFERENCE_AUDIT_H
#define GAME_ANALYSIS_P9_U10_WING_ESCAPE_PREFERENCE_AUDIT_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

#include <string>

struct P9U10WingEscapePreferenceAuditInput {
    bool enabled = false;
    bool context_eligible = false;
    bool bonus_applied = false;
    bool flipped_to_p9_u10 = false;
    const char * rejected_reason = "";

    rcsc::Vector2D p9_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D u10_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target_pos = rcsc::Vector2D::INVALIDATED;

    const char * selected_before_type = "";
    rcsc::Vector2D selected_before_target = rcsc::Vector2D::INVALIDATED;
    double selected_before_score = -1.0e10;

    double p9_u10_score_before = -1.0e10;
    double score_gap_before = -1.0e10;
    double ball_x_gap = -1.0e10;
    double bonus_value = 0.0;
    double p9_u10_score_after = -1.0e10;
    double score_gap_after = -1.0e10;

    const char * selected_after_type = "";
    rcsc::Vector2D selected_after_target = rcsc::Vector2D::INVALIDATED;
    double selected_after_score = -1.0e10;

    double u10_mark_dist = -1.0;
    double target_mark_dist = -1.0;
    const char * target_lane = "";
    const char * p9_lane = "";
    const char * u10_lane = "";
    bool presupport_active = false;
    bool isolation_context = false;
    bool safe = false;
    int rank_before = -1;
    int rank_after = -1;
    int first_step_candidate_count = 0;

    bool physical_gate_passed = false;
    bool blocked_backward_pass = false;
    bool blocked_ball_not_toward_target = false;
    bool blocked_smart_kick_failed = false;
    bool smart_kick_check_unavailable = false;
    bool blocked_receiver_cycle = false;
    bool receiver_cycle_unavailable = false;
    bool blocked_carrier_pressure = false;
    double pass_dx = -1.0e10;
    double pass_dy = -1.0e10;
    const char * pass_direction_class = "";
    bool predicted_ball_toward_target_1 = false;
    bool predicted_ball_toward_target_2 = false;
    bool predicted_ball_toward_target_3 = false;
    int expected_receiver_cycle = -1;
    double nearest_opponent_to_carrier = -1.0;
    double nearest_opponent_to_ball = -1.0;
    bool smart_kick_simulate_ok = false;
};

void
gameAnalysisLogP9U10WingEscapePreferenceAudit( const rcsc::WorldModel & wm,
                                               const P9U10WingEscapePreferenceAuditInput & input );

void
gameAnalysisRegisterP9U10WingEscapePreferenceFollowup( const rcsc::WorldModel & wm,
                                                      const P9U10WingEscapePreferenceAuditInput & input );

void
gameAnalysisProcessP9U10WingEscapePreferenceFollowup( const rcsc::WorldModel & wm );

#endif
