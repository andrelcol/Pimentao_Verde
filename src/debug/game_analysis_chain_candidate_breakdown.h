#ifndef GAME_ANALYSIS_CHAIN_CANDIDATE_BREAKDOWN_H
#define GAME_ANALYSIS_CHAIN_CANDIDATE_BREAKDOWN_H

#include "../chain_action/action_state_pair.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"

#include <rcsc/player/world_model.h>

struct GameAnalysisFieldScoreBreakdown {
    const char * mode = "";
    double total = -1.0e10;
    double ball_x = -1.0e10;
    double goal_distance_bonus = -1.0e10;
    double out_channel_bonus = -1.0e10;
    double goal_line_bonus = -1.0e10;
    double shoot_bonus = -1.0e10;
    double self_shoot_bonus = -1.0e10;
};

struct GameAnalysisCandidateScoreBreakdown {
    GameAnalysisFieldScoreBreakdown field;
    double target_abs_y = -1.0e10;
    double progress_x = -1.0e10;
    double goal_distance_delta = -1.0e10;
    double centerline_distance = -1.0e10;
    double nearest_opp_to_target = -1.0e10;
    bool resulting_state_can_shoot = false;
    double resulting_shoot_potential = -1.0e10;
    bool danger_evaluation_enabled = false;
    bool safe_candidate = false;
    bool safe_with_noise = false;
    int action_danger = 0;
    int teammate_min_dif_cycle = -1;
    int opponent_min_dif_cycle = -1;
    double special_lane_bonus = 0.0;
    double close_opp_multi_kick_penalty = 0.0;
    double danger_eval_penalty = 0.0;
    double raw_danger_eval = 0.0;
    double spend_penalty = 0.0;
    double pre_scale_score = -1.0e10;
    double intercept_scale = 1.0;
    bool opp_can_intercept_before_kick = false;
    bool opp_can_intercept_before_kick_maybe = false;
};

const ActionChainFirstStepCandidate *
gameAnalysisFindFirstStepCandidateForAction(
    const std::vector< ActionChainFirstStepCandidate > & candidates,
    const CooperativeAction & action );

GameAnalysisCandidateScoreBreakdown
gameAnalysisBuildCandidateScoreBreakdown(
    const rcsc::WorldModel & wm,
    const ActionStatePair & pair,
    const bool danger_evaluation_enabled );

double
gameAnalysisDangerEvalForTarget( const rcsc::WorldModel & wm,
                               const rcsc::Vector2D & target );

double
gameAnalysisNearestOpponentDist( const rcsc::WorldModel & wm,
                                 const rcsc::Vector2D & point );

double
gameAnalysisNearestOpponentDistToSegment( const rcsc::WorldModel & wm,
                                          const rcsc::Vector2D & from,
                                          const rcsc::Vector2D & to );

#endif
