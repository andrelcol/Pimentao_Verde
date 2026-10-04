#ifndef GAME_ANALYSIS_CHAIN_SHOOT_TRACE_H
#define GAME_ANALYSIS_CHAIN_SHOOT_TRACE_H

#include "game_analysis_decision_log.h"

#include <rcsc/player/world_model.h>

#include <vector>

class ActionStatePair;
class PredictState;

struct ChainScoreSnapshot {
    int chain_length = 0;
    char sequence[48];
    double final_ball_x = 0.0;
    double final_ball_y = 0.0;
    double final_dist_to_goal = -1.0;
    double final_open_angle = 0.0;
    int final_holder_unum = 0;
    double raw_eval = 0.0;
    double eval_ball_x_term = 0.0;
    double eval_dist_goal_term = 0.0;
    double eval_shoot_bonus = 0.0;
    double eval_shoot_self_bonus = 0.0;
    bool eval_can_shoot_final = false;
    double centrality_reward = 0.0;
    double approach_reward = 0.0;
    double danger = 0.0;
    double spend_time = 0.0;
    double z_kick = 1.0;
    double chain_score = -1.0e10;
};

struct ChainShootGenerationTrace {
    bool kickable = false;
    double self_dist_to_goal = -1.0;
    int path_size_at_generate = 0;
    int actgen_shoot_min_chain_length = 2;
    bool actgen_shoot_filter_allows = false;
    bool actgen_called = false;
    bool field_analyzer_can_shoot = false;
    double actgen_open_angle = 0.0;
    int shoot_generator_courses = 0;
    int actgen_shoot_probe_created = 0;
    int shoot_action_state_pairs_from_composite = 0;
    int shoot_candidates_inserted_into_first_step = 0;
    int shoot_candidates_in_best_chain = 0;
    int shoot_candidate_count_final = 0;
    char selected_action_type[24];
    double selected_action_score = -1.0e10;
    double best_shoot_score = -1.0e10;
    char best_non_shoot_action_type[24];
    double best_non_shoot_score = -1.0e10;
    char missing_stage[64];
    char filter_reason[64];
    char actgen_skip_reason[64];
    bool graph_search_early_exit = false;

    int second_step_path_expansions = 0;
    bool second_step_actgen_called = false;
    int second_step_shoot_candidates_created = 0;
    int second_step_shoot_in_composite = 0;
    int second_step_actgen_probe_created = 0;
    int second_step_chain_contains_shoot_count = 0;
    int second_step_chains_with_shoot_queued = 0;
    int second_step_chains_with_shoot_pruned = 0;
    double second_step_best_shoot_chain_score = -1.0e10;
    char second_step_best_shoot_first_action[24];
    char second_step_best_shoot_second_action[24];
    char second_step_best_shoot_prune_reason[48];
    bool second_step_best_shoot_queued = false;

    bool best_chain_contains_shoot = false;
    double best_chain_with_shoot_score = -1.0e10;
    char best_chain_with_shoot_first_action[24];
    char best_chain_with_shoot_second_action[24];
    bool best_chain_with_shoot_pruned = false;
    char best_chain_with_shoot_prune_reason[48];
    double best_overall_chain_score = -1.0e10;
    char best_overall_first_action[24];
    double score_gap_best_shoot_chain_vs_best_overall = 0.0;

    ChainScoreSnapshot best_overall;
    ChainScoreSnapshot best_shoot_chain;
    ChainScoreSnapshot best_first_dribble;
    char likely_score_loss_reason[64];

    char last_second_step_first_action[24];
    double last_second_step_first_action_score = -1.0e10;
    int last_second_step_shoot_candidates_created = 0;
};

void
gameAnalysisResetChainShootTrace( const rcsc::WorldModel & wm );

void
gameAnalysisRecordChainShootFirstStepGenerate(
    const rcsc::WorldModel & wm,
    const PredictState & state,
    const std::vector< ActionStatePair > & candidates,
    const std::vector< ActionStatePair > & path );

void
gameAnalysisRecordChainShootSecondStepGenerate(
    const rcsc::WorldModel & wm,
    const PredictState & state,
    const std::vector< ActionStatePair > & candidates,
    const std::vector< ActionStatePair > & path,
    double first_action_score );

void
gameAnalysisRecordChainShootTwoLinkChain(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double resulting_chain_score,
    bool entered_queue,
    const char * prune_reason );

void
gameAnalysisUpdateChainScoreSnapshot(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double raw_eval,
    double centrality_reward,
    double approach_reward,
    double danger_eval,
    double spend,
    double z_kick,
    double final_chain_score );

void
gameAnalysisMarkChainShootEvalLimitReached( const rcsc::WorldModel & wm );

void
gameAnalysisFinalizeChainShootGenerationTrace(
    const rcsc::WorldModel & wm,
    const class ActionChainGraph & graph,
    const GameAnalysisDecisionLog::ChainCandidateSummary & summary,
    const char * selected_action );

void
gameAnalysisEnsureChainShootTraceLogged(
    const rcsc::WorldModel & wm,
    const class ActionChainGraph & graph );

#endif
