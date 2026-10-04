#ifndef GAME_ANALYSIS_P9_EXPLICIT_WING_CUT_IN_LOG_H
#define GAME_ANALYSIS_P9_EXPLICIT_WING_CUT_IN_LOG_H

#include "../chain_action/cooperative_action.h"

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

#include <vector>

struct P9ExplicitWingCutInCandidateLog {
    int candidate_id = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    double dx = 0.0;
    double inward = 0.0;
    char lane[16];
    double abs_y_reduction = 0.0;
    double forward_dx = 0.0;
    bool safety_passed = false;
    char reject_reason[48];
    double evaluation = -1.0e10;
    int rank = -1;
    bool selected = false;

    P9ExplicitWingCutInCandidateLog()
    {
        lane[0] = '\0';
        reject_reason[0] = '\0';
    }
};

struct P9ExplicitWingCutInLogInput {
    bool feature_enabled = false;
    bool trigger_matched = false;
    const char * trigger_skip_reason = "disabled";

    int cycle = -1;
    rcsc::Vector2D p9_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D ball_pos = rcsc::Vector2D::INVALIDATED;

    CooperativeAction::ActionCategory selected_before = CooperativeAction::Hold;
    CooperativeAction::ActionCategory selected_after = CooperativeAction::Hold;

    int original_dribble_candidates_count = 0;
    int original_wing_candidates_count = 0;
    int original_half_space_candidates_count = 0;
    int original_center_candidates_count = 0;
    int explicit_candidates_generated = 0;
    int explicit_candidates_accepted = 0;
    int explicit_candidates_rejected = 0;

    bool selected_is_explicit_cut_in = false;
    int selected_candidate_id = -1;
    rcsc::Vector2D selected_target = rcsc::Vector2D::INVALIDATED;
    char selected_lane[16];
    double selected_score = -1.0e10;
    bool selected_reduces_abs_y = false;
    double selected_abs_y_reduction = 0.0;
    double selected_forward_dx = 0.0;
    const char * selected_safety_status = "";

    int target_points_tested = 0;
    int courses_pushed = 0;

    std::vector< P9ExplicitWingCutInCandidateLog > candidates;

    P9ExplicitWingCutInLogInput()
    {
        selected_lane[0] = '\0';
    }
};

void
gameAnalysisLogP9ExplicitWingCutIn( const rcsc::WorldModel & wm,
                                    const P9ExplicitWingCutInLogInput & input );

void
gameAnalysisRegisterP9ExplicitWingCutInFollowup( const rcsc::WorldModel & wm,
                                                 const P9ExplicitWingCutInLogInput & input );

void
gameAnalysisProcessP9ExplicitWingCutInFollowupImpl( const rcsc::WorldModel & wm );

#endif
