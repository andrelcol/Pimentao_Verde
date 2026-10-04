#ifndef GAME_ANALYSIS_BLOCKED_WING_INSIDE_PREFERENCE_LOG_H
#define GAME_ANALYSIS_BLOCKED_WING_INSIDE_PREFERENCE_LOG_H

#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

struct BlockedWingInsidePreferenceLogInput {
    bool enabled = false;
    bool applied = false;
    const char * skip_reason = "";
    int unum = 0;
    rcsc::Vector2D self_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D ball_pos = rcsc::Vector2D::INVALIDATED;
    double dist_to_goal = -1.0;
    double abs_y = -1.0;
    const char * lane = "";
    int blocker_unum = 0;
    const char * final_selected_action = "";
    rcsc::Vector2D final_selected_target = rcsc::Vector2D::INVALIDATED;
    double final_selected_score = -1.0e10;
    char final_selected_sequence[64];
    rcsc::Vector2D inside_target = rcsc::Vector2D::INVALIDATED;
    double inside_score = -1.0e10;
    double inside_chain_score = -1.0e10;
    double score_gap_inside_vs_selected = 0.0;
    double inside_delta_abs_y = 0.0;
    double inside_delta_dist_to_goal = 0.0;
    const char * inside_target_lane = "";
    double nearest_opponent_dist = -1.0;
    const char * replaced_action_type = "";
    bool executed_inside_dribble = false;
};

void
gameAnalysisLogBlockedWingInsideDribblePreference(
    const rcsc::WorldModel & wm,
    const BlockedWingInsidePreferenceLogInput & input );

void
gameAnalysisRegisterBlockedWingInsidePreferenceFollowup(
    const rcsc::WorldModel & wm,
    const BlockedWingInsidePreferenceLogInput & input );

void
gameAnalysisProcessBlockedWingInsidePreferenceFollowup( const rcsc::WorldModel & wm );

#endif
