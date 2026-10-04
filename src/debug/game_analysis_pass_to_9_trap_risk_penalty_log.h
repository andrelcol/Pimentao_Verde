#ifndef GAME_ANALYSIS_PASS_TO_9_TRAP_RISK_PENALTY_LOG_H
#define GAME_ANALYSIS_PASS_TO_9_TRAP_RISK_PENALTY_LOG_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct PassTo9TrapRiskPenaltyLogInput {
    bool enabled = false;
    bool applied = false;
    const char * skip_reason = "";
    int passer_unum = 0;
    int receiver_unum = 0;
    const char * selected_before_action = "";
    int selected_before_receiver = 0;
    const char * selected_after_action = "";
    int selected_after_receiver = 0;
    rcsc::Vector2D pass9_target = rcsc::Vector2D::INVALIDATED;
    double pass9_score_before = -1.0e10;
    double pass9_score_after = -1.0e10;
    double penalty_value = 0.0;
    const char * target_lane = "unknown";
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    double trap_risk_score = 0.0;
    bool has_safe_alternative = false;
    const char * best_safe_alternative_category = "";
    int best_safe_alternative_receiver = 0;
    double best_safe_alternative_score = -1.0e10;
    rcsc::Vector2D best_safe_alternative_target = rcsc::Vector2D::INVALIDATED;
    const char * best_safe_alternative_lane = "unknown";
    double best_safe_alternative_dist_to_goal = -1.0;
    double best_safe_alternative_abs_y = -1.0;
    double score_gap_before = 0.0;
    double score_gap_after = 0.0;
    bool action_changed = false;
    const char * changed_to_category = "";
};

void
gameAnalysisLogPassTo9TrapRiskPenalty( const rcsc::WorldModel & wm,
                                       const PassTo9TrapRiskPenaltyLogInput & input );

void
gameAnalysisRegisterPassTo9TrapRiskPenaltyFollowup( const rcsc::WorldModel & wm,
                                                    const PassTo9TrapRiskPenaltyLogInput & input );

void
gameAnalysisProcessPassTo9TrapRiskPenaltyFollowup( const rcsc::WorldModel & wm );

#endif
