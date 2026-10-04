#ifndef GAME_ANALYSIS_P9_WING_TRAP_DRIBBLE_PENALTY_LOG_H
#define GAME_ANALYSIS_P9_WING_TRAP_DRIBBLE_PENALTY_LOG_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct P9WingTrapDribblePenaltyLogInput {
    bool enabled = false;
    bool eligible = false;
    bool penalty_applied = false;
    bool flipped = false;
    const char * skip_reason = "disabled";

    int cycle = -1;
    rcsc::Vector2D p9_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D ball_pos = rcsc::Vector2D::INVALIDATED;

    const char * selected_before = "";
    const char * selected_after = "";
    const char * candidate_type = "";
    const char * candidate_lane = "";
    rcsc::Vector2D candidate_target = rcsc::Vector2D::INVALIDATED;

    double candidate_score_before = -1.0e10;
    double candidate_score_after = -1.0e10;
    double penalty_value = 0.0;
    double trap_risk = 0.0;

    bool repeated_wing_dribble = false;
    bool pressure_bonus_applied = false;
    bool no_safe_forward_support = false;
    bool no_terminal_shoot = false;
    bool reduces_abs_y = false;
    bool enters_half_space = false;
    bool enters_center = false;
    bool enters_inside30 = false;

    const char * alternative_candidate_type = "";
    rcsc::Vector2D alternative_target = rcsc::Vector2D::INVALIDATED;
    double alternative_score_before = -1.0e10;
    double alternative_score_after = -1.0e10;

    const char * flip_from = "";
    const char * flip_to = "";
    double score_gap_before = 0.0;
    double score_gap_after = 0.0;
};

void
gameAnalysisLogP9WingTrapDribblePenalty( const rcsc::WorldModel & wm,
                                         const P9WingTrapDribblePenaltyLogInput & input );

void
gameAnalysisRegisterP9WingTrapDribblePenaltyFollowup( const rcsc::WorldModel & wm,
                                                      const P9WingTrapDribblePenaltyLogInput & input );

void
gameAnalysisProcessP9WingTrapDribblePenaltyFollowup( const rcsc::WorldModel & wm );

#endif
