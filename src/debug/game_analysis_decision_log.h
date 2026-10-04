#ifndef GAME_ANALYSIS_DECISION_LOG_H
#define GAME_ANALYSIS_DECISION_LOG_H

#include <rcsc/geom/vector_2d.h>

#include <string>
#include <vector>

namespace rcsc {
class WorldModel;
}

struct GameAnalysisKickDecisionRecord {
    const char * decision_path = "";
    const char * selected_action = "";

    rcsc::Vector2D target_point = rcsc::Vector2D::INVALIDATED;
    bool target_point_valid = false;

    int receiver_unum = 0;
    const char * receiver_lane = "";
    double receiver_dist_to_goal = -1.0;
    double receiver_nearest_opp_dist = -1.0;

    const char * chain_first_action_type = "";
    double chain_score = -1.0e10;
    int chain_length = -1;
    bool chain_has_shoot_candidate = false;

    const char * pass_direction = "";
    double receiver_x_relative_to_carrier = -1.0e10;
    bool forward_central_option_existed_but_not_selected = false;
    int forward_central_option_count = -1;
    int backward_pass_option_count = -1;

    const char * dribble_direction = "";
    bool dribble_moves_forward = false;
    bool dribble_moves_toward_center = false;
    bool dribble_attempts_to_pass_opponent = false;
    double dribble_nearest_opp_before = -1.0;
    double dribble_nearest_opp_after = -1.0;
    const char * offensive_kick_variant = "";
};

void
gameAnalysisFillPassReceiver( const rcsc::WorldModel & wm,
                              const int receiver_unum,
                              const rcsc::Vector2D & receive_point,
                              GameAnalysisKickDecisionRecord & rec );

const char *
gameAnalysisDribbleDirection( const rcsc::WorldModel & wm,
                              const rcsc::Vector2D & target );

class GameAnalysisDecisionLog {
public:
    static bool ready( const rcsc::WorldModel & wm );

    static void logKickDecision( const rcsc::WorldModel & wm,
                                 const GameAnalysisKickDecisionRecord & rec );

    static void logCentralizingDribble( const rcsc::WorldModel & wm,
                                        const bool centralizing_enabled,
                                        const bool centralizing_applied,
                                        const rcsc::Vector2D & old_target,
                                        const rcsc::Vector2D & new_target );

    static void logCentralizingChainDribble( const rcsc::WorldModel & wm,
                                            const bool centralizing_enabled,
                                            const bool centralizing_applied,
                                            const rcsc::Vector2D & old_target,
                                            const rcsc::Vector2D & new_target,
                                            const double chain_score,
                                            const int chain_length );

    static void logCentralizingChainDribbleCandidate( const rcsc::WorldModel & wm,
                                                      const bool applied,
                                                      const char * skip_reason,
                                                      const rcsc::Vector2D & old_target,
                                                      const rcsc::Vector2D & new_target,
                                                      const double chain_score,
                                                      const int chain_length,
                                                      const bool internal_final_third,
                                                      const bool approach_zone );

    struct ChainCandidateRow {
        const char * action_type = "";
        const char * candidate_action_type = "";
        const char * candidate_lane = "";
        double evaluation = 0.0;
        rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
        double self_x = -1.0e10;
        int receiver_unum = 0;
        const char * receiver_lane = "";
        bool receiver_exists = false;
        double receiver_dist_to_goal = -1.0;
        double receiver_nearest_opp_dist = -1.0;
        double target_abs_y = -1.0e10;
        double progress_x = -1.0e10;
        double goal_distance_delta = -1.0e10;
        double centerline_distance = -1.0e10;
        double nearest_opp_to_target = -1.0e10;
        const char * field_eval_mode = "";
        double base_field_score = -1.0e10;
        double base_ball_x = -1.0e10;
        double base_goal_distance_bonus = -1.0e10;
        double base_out_channel_bonus = -1.0e10;
        double base_goal_line_bonus = -1.0e10;
        double base_shoot_bonus = -1.0e10;
        double base_self_shoot_bonus = -1.0e10;
        bool has_explicit_centrality_reward = false;
        bool has_explicit_abs_y_penalty = false;
        bool resulting_state_can_shoot = false;
        double resulting_shoot_potential = -1.0e10;
        bool danger_evaluation_enabled = false;
        bool safe_candidate = false;
        bool safe_with_noise = false;
        int action_danger = 0;
        int teammate_min_dif_cycle = -1;
        int opponent_min_dif_cycle = -1;
        double special_lane_bonus = -1.0e10;
        double close_opp_multi_kick_penalty = -1.0e10;
        double danger_eval_penalty = -1.0e10;
        double spend_penalty = -1.0e10;
        double pre_scale_score = -1.0e10;
        double intercept_scale = -1.0e10;
        bool opp_can_intercept_before_kick = false;
        bool opp_can_intercept_before_kick_maybe = false;
        bool centrality_reward_enabled = false;
        bool centrality_reward_applied = false;
        double centrality_reward_value = -1.0e10;
        bool approach_central_lane_reward_enabled = false;
        bool approach_central_lane_reward_applied = false;
        double approach_central_lane_reward_value = -1.0e10;
        double candidate_abs_y = -1.0e10;
        double candidate_x = -1.0e10;
        double score_before_centrality = -1.0e10;
        double score_after_centrality = -1.0e10;
        double score_before_approach_central_reward = -1.0e10;
        double score_after_approach_central_reward = -1.0e10;
    };

    struct ChainCandidateSummary {
        int first_step_total = 0;
        int logged_top_n = 0;
        int wing_candidate_count = 0;
        int half_space_candidate_count = 0;
        int center_candidate_count = 0;
        int pass_candidate_count = 0;
        int dribble_candidate_count = 0;
        int shoot_candidate_count = 0;
        double actgen_can_shoot_open_angle = 0.0;
        const char * chain_shoot_absence_reason = "";
        const char * best_non_shoot_action_type = "";
        double best_non_shoot_score = -1.0e10;
        int half_space_pass_candidate_count = 0;
        int center_pass_candidate_count = 0;
        int half_space_dribble_candidate_count = 0;
        int center_dribble_candidate_count = 0;
        bool has_wing_candidate = false;
        bool has_half_space_candidate = false;
        bool has_center_candidate = false;
        double best_wing_score = -1.0e10;
        double best_half_space_score = -1.0e10;
        double best_center_score = -1.0e10;
        double best_pass_score = -1.0e10;
        double best_dribble_score = -1.0e10;
        double best_shoot_score = -1.0e10;
        double best_hold_score = -1.0e10;
        double best_central_or_half_score = -1.0e10;
        const char * best_central_or_half_lane = "";
        double selected_chain_score = -1.0e10;
        const char * selected_candidate_action_type = "";
        bool any_reduces_abs_y = false;
        bool any_inside_30m = false;
        bool any_approaches_30m = false;
        const char * selected_lane = "";
        double selected_score = -1.0e10;
        double score_gap_selected_minus_best_central = 0.0;
        bool central_candidate_existed = false;
        bool selected_wing_over_better_central = false;
    };

    struct ChainActionFinalChoiceRecord {
        bool central_raw_tiebreak_enabled = false;
        bool central_raw_tiebreak_applied = false;
        double score_margin = -1.0e10;

        const char * raw_original_action_type = "";
        rcsc::Vector2D raw_original_target = rcsc::Vector2D::INVALIDATED;
        double raw_original_score = -1.0e10;

        const char * raw_best_action_type = "";
        rcsc::Vector2D raw_best_target = rcsc::Vector2D::INVALIDATED;
        double raw_best_score = -1.0e10;

        const char * replacement_action_type = "";
        rcsc::Vector2D replacement_target = rcsc::Vector2D::INVALIDATED;
        double replacement_score = -1.0e10;

        const char * final_selected_action_type = "";
        rcsc::Vector2D final_selected_target = rcsc::Vector2D::INVALIDATED;
        double final_selected_score = -1.0e10;

        bool final_choice_differs_from_raw = false;
        const char * lane_changed = "unchanged";
        const char * action_changed = "unchanged";
        const char * reason = "";

        bool central_candidate_existed = false;
        double best_central_or_half_score = -1.0e10;
        double score_gap_final_minus_best_central = -1.0e10;
        double score_gap_final_minus_raw_best = -1.0e10;

        bool choose_better_changed_tiebreak = false;
        const char * executed_action = "";
    };

    static void logChainActionCandidates( const rcsc::WorldModel & wm,
                                          const char * selected_action,
                                          const rcsc::Vector2D & selected_target,
                                          const bool selected_target_valid,
                                          const ChainCandidateSummary & summary,
                                          const std::vector< ChainCandidateRow > & top_candidates );

    static void logChainActionFinalChoice( const rcsc::WorldModel & wm,
                                           const ChainActionFinalChoiceRecord & rec );

    struct LineBreakPassPreferenceLineNearMiss {
        bool valid = false;
        int receiver_unum = 0;
        rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
        const char * lane = "";
        double score = -1.0e10;
        double selected_score = -1.0e10;
        double score_gap_to_selected = 0.0;
        double target_x_gain = 0.0;
        double reference_line_x = -1000.0;
        double target_x_minus_line = -1000.0;
        double target_x = -1.0e10;
        double receiver_mark_dist = -1.0;
        int danger_eval = 0;
        bool safe_candidate = false;
    };

    struct LineBreakPassPreferenceNearMiss {
        bool valid = false;
        int receiver_unum = 0;
        rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
        const char * lane = "";
        double score = -1.0e10;
        double score_gap_to_selected = 0.0;
        double target_x_gain = 0.0;
        bool breaks_line_v1 = false;
        bool breaks_line_v2 = false;
        double defensive_line_x = -1000.0;
        double target_x = -1.0e10;
        double carrier_x = -1.0e10;
        int opponents_between_ball_and_goal = 0;
        int compact_line_count = 0;
        const char * receiver_lane = "";
        double receiver_mark_dist = -1.0;
        int danger_eval = 0;
        bool safe_candidate = false;
        bool offside = true;
        std::vector< std::string > rejection_reasons_v1;
        std::vector< std::string > rejection_reasons_v2;
    };

    struct LineBreakPassPreferenceRecord {
        bool line_break_pass_preference_enabled = false;
        bool line_break_pass_preference_dry_run = false;
        bool line_break_pass_preference_applied = false;
        bool progressive_pass_tier_bonus_enabled = false;
        bool progressive_pass_tier_bonus_applied = false;
        int original_selected_receiver = 0;
        int original_selected_tier = -1;
        double original_selected_score = -1.0e10;
        int final_selected_receiver = 0;
        int final_selected_tier = -1;
        double final_selected_score = -1.0e10;
        int progressive_bonus_candidate_receiver = 0;
        int progressive_bonus_candidate_tier = 0;
        double progressive_bonus_candidate_score_before = -1.0e10;
        double progressive_bonus_candidate_score_after = -1.0e10;
        double progressive_bonus_value = 0.0;
        const char * progressive_bonus_risk_class = "";
        int progressive_bonus_normalized_intercept_margin = 0;
        double progressive_bonus_receiver_mark_dist = -1.0;
        double progressive_bonus_target_x_gain = -1.0e10;
        double progressive_bonus_target_dist_to_goal = -1.0;
        int selected_tier_before_bonus = -1;
        const char * selected_action_before_bonus = "";
        double selected_score_before_bonus = -1.0e10;
        const char * final_selected_after_bonus = "";
        bool bonus_changed_selection = false;
        bool winning_bonus_changed_selection = false;
        int winning_bonus_receiver = 0;
        int winning_bonus_tier = 0;
        double winning_bonus_score_before = -1.0e10;
        double winning_bonus_score_after = -1.0e10;
        double winning_bonus_score_gap_before = -1.0e10;
        double winning_bonus_score_gap_after = -1.0e10;
        const char * winning_bonus_risk_class = "";
        int winning_bonus_normalized_intercept_margin = 0;
        double winning_bonus_target_x_gain = -1.0e10;
        double winning_bonus_target_dist_to_goal = -1.0;
        bool same_target_reclassified = false;
        bool same_receiver_same_target = false;
        bool real_selection_change = false;
        int changed_from_tier = -1;
        int changed_to_tier = -1;
        bool would_apply_v1 = false;
        bool would_apply_v2_raw = false;
        bool would_apply_v2_filtered_margin_5 = false;
        bool would_apply_v2_filtered_margin_8 = false;
        bool would_apply_v2_filtered_margin_10 = false;
        const char * selected_action = "";
        const char * selected_pass_type = "";
        int selected_receiver = 0;
        rcsc::Vector2D selected_target = rcsc::Vector2D::INVALIDATED;
        const char * selected_lane = "";
        const char * selected_direction = "";
        double selected_score = -1.0e10;
        double selected_base_field_score = -1.0e10;
        int selected_danger_eval = 0;
        int selected_spend_time = -1;
        bool selected_safe_with_noise = false;
        int selected_normalized_intercept_margin = 0;
        bool selected_breaks_first_line = false;
        double selected_receiver_mark_dist = -1.0;
        double selected_target_dist_to_goal = -1.0;
        double selected_receiver_dist_to_goal = -1.0;
        bool selected_is_backward = false;
        bool selected_is_lateral = false;
        bool selected_is_wing = false;
        bool selected_is_progressive = false;
        bool selected_is_already_line_break = false;
        double selected_pass_target_x_gain = -1.0e10;
        rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
        double carrier_x = -1.0e10;
        double ball_x = -1.0e10;
        const char * carrier_lane = "";
        double defensive_line_x = -1000.0;
        double line_current_x = -1000.0;
        double line_nearest_ahead_x = -1000.0;
        double line_first_compact_band_x = -1000.0;
        double line_second_compact_band_x = -1000.0;
        double line_backline_min_x = -1000.0;
        double line_backline_median_x = -1000.0;
        double line_backline_max_x = -1000.0;
        double line_percentile_25_x = -1000.0;
        double line_percentile_50_x = -1000.0;
        double line_percentile_75_x = -1000.0;
        int opponents_ahead_count = 0;
        double opponents_ahead_x_min = -1000.0;
        double opponents_ahead_x_median = -1000.0;
        double opponents_ahead_x_max = -1000.0;
        double max_opponent_x_between_ball_and_goal = -1000.0;
        int compact_line_count = 0;
        int opponents_between_ball_and_goal = 0;
        double selected_target_x = -1.0e10;
        double max_pass_target_x = -1.0e10;
        double max_forward_pass_target_x = -1.0e10;
        double max_center_half_pass_target_x = -1.0e10;
        double max_safe_pass_target_x = -1.0e10;
        double max_safe_center_half_pass_target_x = -1.0e10;
        double max_target_x_gain = -1.0e10;
        double max_safe_target_x_gain = -1.0e10;
        int pass_candidates_inspected = 0;
        int pass_forward_count = 0;
        int pass_target_gt_carrier_count = 0;
        int pass_target_gt_carrier_plus3_count = 0;
        int pass_target_gt_carrier_plus5_count = 0;
        int pass_target_gt_def_line_count = 0;
        int pass_target_gt_def_line_plus05_count = 0;
        int pass_target_between_carrier_and_def_line_count = 0;
        int pass_center_half_count = 0;
        int pass_breaks_line_v1_count = 0;
        int pass_breaks_line_v2_count = 0;
        int raw_breaks_line_v2_count = 0;
        int pass_breaks_current_line_count = 0;
        int pass_breaks_first_line_count = 0;
        int pass_breaks_second_line_count = 0;
        int pass_breaks_backline_count = 0;
        int total_pass_candidates = 0;
        int first_line_break_count = 0;
        int first_line_forward_gain3_count = 0;
        int first_line_forward_gain5_count = 0;
        int first_line_center_half_count = 0;
        int first_line_safe_count = 0;
        int first_line_onside_count = 0;
        int first_line_mark_ok_count = 0;
        int first_line_margin5_count = 0;
        int first_line_margin8_count = 0;
        int first_line_margin10_count = 0;
        int first_line_only_gain3_count = 0;
        int first_line_gain3_center_half_count = 0;
        int first_line_gain3_center_half_safe_count = 0;
        int first_line_gain3_center_half_safe_onside_count = 0;
        int first_line_gain3_center_half_safe_onside_mark_ok_count = 0;
        int first_line_gain3_center_half_safe_onside_mark_ok_margin5_count = 0;
        int first_line_gain3_center_half_safe_onside_mark_ok_margin8_count = 0;
        int first_line_gain3_center_half_safe_onside_mark_ok_margin10_count = 0;
        int first_line_only_gain5_count = 0;
        int first_line_gain5_center_half_count = 0;
        int first_line_gain5_center_half_safe_count = 0;
        int first_line_gain5_center_half_safe_onside_count = 0;
        int first_line_gain5_center_half_safe_onside_mark_ok_count = 0;
        int first_line_gain5_center_half_safe_onside_mark_ok_margin5_count = 0;
        int first_line_gain5_center_half_safe_onside_mark_ok_margin8_count = 0;
        int first_line_gain5_center_half_safe_onside_mark_ok_margin10_count = 0;
        int safe_pass_breaks_first_line_count = 0;
        int center_half_pass_breaks_first_line_count = 0;
        int safe_center_half_pass_breaks_first_line_count = 0;
        int fully_eligible_first_line_margin_5_count = 0;
        int fully_eligible_first_line_margin_8_count = 0;
        int fully_eligible_first_line_margin_10_count = 0;
        int fully_eligible_backline_margin_5_count = 0;
        int fully_eligible_backline_margin_8_count = 0;
        int fully_eligible_backline_margin_10_count = 0;
        int pass_v2_breaks_and_forward_count = 0;
        int pass_v2_breaks_forward_center_half_count = 0;
        int pass_v2_breaks_forward_center_half_safe_count = 0;
        int pass_v2_fully_eligible_margin_5_count = 0;
        int pass_v2_fully_eligible_margin_8_count = 0;
        int pass_v2_fully_eligible_margin_10_count = 0;
        int pass_safe_count = 0;
        int pass_safe_center_half_count = 0;
        int pass_safe_forward_count = 0;
        int pass_within_margin_count = 0;
        int pass_fully_eligible_count = 0;
        int pass_all_but_breaks_line_count = 0;
        int pass_all_but_safety_count = 0;
        int pass_all_but_score_margin_count = 0;
        int pass_all_but_center_lane_count = 0;
        int pass_all_but_forward_gain_count = 0;
        int first_step_pass_total = 0;
        int logged_top_n_pass_count = 0;
        int selected_backward_and_candidate_margin5 = 0;
        int selected_backward_and_candidate_margin8 = 0;
        int selected_backward_and_candidate_margin10 = 0;
        int selected_backward_lateral_wing_and_candidate_margin5 = 0;
        int selected_backward_lateral_wing_and_candidate_margin8 = 0;
        int selected_backward_lateral_wing_and_candidate_margin10 = 0;
        int events_with_generator_trusted_candidate_margin5 = 0;
        int selected_when_candidate_pass_count = 0;
        int selected_when_candidate_dribble_count = 0;
        int selected_when_candidate_hold_count = 0;
        int selected_when_candidate_shoot_count = 0;
        int selected_when_candidate_other_count = 0;
        int selected_when_candidate_forward_non_linebreak_pass_count = 0;
        int selected_when_candidate_forward_wing_pass_count = 0;
        int selected_when_candidate_already_breaks_first_line_count = 0;
        int selected_when_candidate_score_much_better_count = 0;
        int selected_when_candidate_action_not_replaceable_count = 0;
        int selected_when_candidate_unknown_count = 0;
        int would_apply_if_replace_dribble_count = 0;
        int would_apply_if_replace_hold_count = 0;
        int would_apply_if_replace_forward_non_linebreak_pass_count = 0;
        int would_apply_if_replace_any_non_shoot_action_count = 0;
        int would_apply_if_selected_does_not_break_first_line_count = 0;
        int would_apply_if_linebreak_score_gap_le_5_count = 0;
        int would_apply_if_linebreak_score_gap_le_8_count = 0;
        int would_apply_if_linebreak_score_gap_le_10_count = 0;
        int selected_pass_decision_count = 0;
        int selected_pass_forward_center_count = 0;
        int selected_pass_breaks_first_line_count = 0;
        int selected_pass_forward_non_linebreak_count = 0;
        int progressive_pass_upgrade_candidate_count = 0;
        bool would_upgrade_margin3 = false;
        bool would_upgrade_margin5 = false;
        bool would_upgrade_margin8 = false;
        const char * upgrade_reason = "";
        double selected_vs_upgrade_score_gap = 0.0;
        double selected_vs_upgrade_x_gain_delta = 0.0;
        double selected_vs_upgrade_goal_dist_delta = 0.0;
        int progressive_pass_upgrade_reason_breaks_line_count = 0;
        int progressive_pass_upgrade_reason_more_x_gain_count = 0;
        int progressive_pass_upgrade_reason_closer_to_goal_count = 0;
        int progressive_pass_upgrade_reason_better_lane_count = 0;
        int progressive_pass_upgrade_reason_enters_35m_count = 0;
        int progressive_pass_upgrade_reason_enters_30m_count = 0;
        int progressive_pass_upgrade_reason_attacker_receiver_count = 0;
        int selected_pass_tier = -1;
        int ladder_tier1_candidate_count = 0;
        int ladder_tier2_candidate_count = 0;
        int ladder_tier3_candidate_count = 0;
        int ladder_tier4_candidate_count = 0;
        bool would_upgrade_to_tier1_margin3 = false;
        bool would_upgrade_to_tier1_margin5 = false;
        bool would_upgrade_to_tier1_margin8 = false;
        bool would_upgrade_to_tier2_margin3 = false;
        bool would_upgrade_to_tier2_margin5 = false;
        bool would_upgrade_to_tier2_margin8 = false;
        bool would_upgrade_to_tier3_margin3 = false;
        bool would_upgrade_to_tier3_margin5 = false;
        bool would_upgrade_to_tier3_margin8 = false;
        bool would_upgrade_to_tier4_margin3 = false;
        bool would_upgrade_to_tier4_margin5 = false;
        bool would_upgrade_to_tier4_margin8 = false;
        int ladder_best_tier1_receiver = 0;
        int ladder_best_tier2_receiver = 0;
        int ladder_best_tier3_receiver = 0;
        int ladder_best_tier4_receiver = 0;
        const char * ladder_best_tier1_lane = "";
        const char * ladder_best_tier2_lane = "";
        const char * ladder_best_tier3_lane = "";
        const char * ladder_best_tier4_lane = "";
        double ladder_best_tier1_score = -1.0e10;
        double ladder_best_tier2_score = -1.0e10;
        double ladder_best_tier3_score = -1.0e10;
        double ladder_best_tier4_score = -1.0e10;
        double ladder_best_tier1_score_gap = 0.0;
        double ladder_best_tier2_score_gap = 0.0;
        double ladder_best_tier3_score_gap = 0.0;
        double ladder_best_tier4_score_gap = 0.0;
        double ladder_best_tier1_x_gain = -1.0e10;
        double ladder_best_tier2_x_gain = -1.0e10;
        double ladder_best_tier3_x_gain = -1.0e10;
        double ladder_best_tier4_x_gain = -1.0e10;
        double ladder_best_tier1_dist_to_goal = -1.0;
        double ladder_best_tier2_dist_to_goal = -1.0;
        double ladder_best_tier3_dist_to_goal = -1.0;
        double ladder_best_tier4_dist_to_goal = -1.0;
        const char * ladder_best_tier1_pass_type = "";
        const char * ladder_best_tier2_pass_type = "";
        const char * ladder_best_tier3_pass_type = "";
        const char * ladder_best_tier4_pass_type = "";
        rcsc::Vector2D ladder_best_tier1_target = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D ladder_best_tier2_target = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D ladder_best_tier3_target = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D ladder_best_tier4_target = rcsc::Vector2D::INVALIDATED;
        double ladder_best_tier1_base_field_score = -1.0e10;
        double ladder_best_tier2_base_field_score = -1.0e10;
        double ladder_best_tier3_base_field_score = -1.0e10;
        double ladder_best_tier4_base_field_score = -1.0e10;
        int ladder_best_tier1_danger_eval = 0;
        int ladder_best_tier2_danger_eval = 0;
        int ladder_best_tier3_danger_eval = 0;
        int ladder_best_tier4_danger_eval = 0;
        int ladder_best_tier1_spend_time = -1;
        int ladder_best_tier2_spend_time = -1;
        int ladder_best_tier3_spend_time = -1;
        int ladder_best_tier4_spend_time = -1;
        bool ladder_best_tier1_safe_with_noise = false;
        bool ladder_best_tier2_safe_with_noise = false;
        bool ladder_best_tier3_safe_with_noise = false;
        bool ladder_best_tier4_safe_with_noise = false;
        int ladder_best_tier1_normalized_intercept_margin = 0;
        int ladder_best_tier2_normalized_intercept_margin = 0;
        int ladder_best_tier3_normalized_intercept_margin = 0;
        int ladder_best_tier4_normalized_intercept_margin = 0;
        double ladder_best_tier1_receiver_mark_dist = -1.0;
        double ladder_best_tier2_receiver_mark_dist = -1.0;
        double ladder_best_tier3_receiver_mark_dist = -1.0;
        double ladder_best_tier4_receiver_mark_dist = -1.0;
        double ladder_best_tier2_x_gain_delta_vs_selected = 0.0;
        double ladder_best_tier3_x_gain_delta_vs_selected = 0.0;
        double ladder_best_tier4_x_gain_delta_vs_selected = 0.0;
        double ladder_best_tier2_goal_dist_delta_vs_selected = 0.0;
        double ladder_best_tier3_goal_dist_delta_vs_selected = 0.0;
        double ladder_best_tier4_goal_dist_delta_vs_selected = 0.0;
        int ladder_best_tier2_danger_delta_vs_selected = 0;
        int ladder_best_tier3_danger_delta_vs_selected = 0;
        int ladder_best_tier4_danger_delta_vs_selected = 0;
        int ladder_best_tier2_spend_time_delta_vs_selected = 0;
        int ladder_best_tier3_spend_time_delta_vs_selected = 0;
        int ladder_best_tier4_spend_time_delta_vs_selected = 0;
        int ladder_best_tier2_safety_margin_delta_vs_selected = 0;
        int ladder_best_tier3_safety_margin_delta_vs_selected = 0;
        int ladder_best_tier4_safety_margin_delta_vs_selected = 0;
        int first_line_center_half_gain3_count = 0;
        int first_line_center_half_gain5_count = 0;
        int first_line_center_half_safe_with_noise_count = 0;
        int first_line_center_half_safe_margin_ge_0_count = 0;
        int first_line_center_half_safe_margin_ge_1_count = 0;
        int first_line_center_half_safe_margin_ge_2_count = 0;
        int first_line_center_half_safe_pass_type_strict_lead_count = 0;
        int first_line_center_half_safe_pass_type_lead_count = 0;
        int first_line_center_half_safe_pass_type_through_count = 0;
        int first_line_center_half_safe_pass_type_direct_count = 0;
        int first_line_center_half_safe_pass_type_other_count = 0;
        int first_line_center_half_safe_receiver_9_count = 0;
        int first_line_center_half_safe_receiver_10_count = 0;
        int first_line_center_half_safe_receiver_11_count = 0;
        int safety_passes_danger_eval_ok_count = 0;
        int safety_passes_receiver_mark_ok_count = 0;
        int safety_passes_intercept_ok_count = 0;
        int safety_passes_congestion_ok_count = 0;
        int safety_passes_score_margin_ok_count = 0;
        int safety_passes_all_except_danger_count = 0;
        int safety_passes_all_except_intercept_count = 0;
        int safety_passes_all_except_marking_count = 0;
        int safety_passes_all_except_congestion_count = 0;
        int intercept_fail_total = 0;
        int intercept_opponent_reaches_before_receiver_count = 0;
        int intercept_opponent_same_cycle_count = 0;
        int intercept_opponent_beats_by_1_count = 0;
        int intercept_opponent_beats_by_2plus_count = 0;
        int intercept_opponent_reach_diff_negative_count = 0;
        int intercept_opponent_reach_diff_0_count = 0;
        int intercept_opponent_reach_diff_1_count = 0;
        int intercept_opponent_reach_diff_2_count = 0;
        int intercept_opponent_reach_diff_3plus_count = 0;
        int safe_without_noise_true_but_safe_with_noise_false_count = 0;
        int opp_can_intercept_before_kick_true_count = 0;
        int opp_can_intercept_before_kick_maybe_true_count = 0;
        int receiver_uncertainty_fail_count = 0;
        int opponent_uncertainty_fail_count = 0;
        int safe_with_noise_reason_opponent_reaches_before_receiver_count = 0;
        int safe_with_noise_reason_opponent_same_cycle_count = 0;
        int safe_with_noise_reason_opponent_close_to_path_count = 0;
        int safe_with_noise_reason_target_congested_count = 0;
        int safe_with_noise_reason_receiver_uncertain_count = 0;
        int safe_with_noise_reason_opponent_uncertain_count = 0;
        int safe_with_noise_reason_speed_or_distance_limit_count = 0;
        int safe_with_noise_reason_unknown_count = 0;
        int safe_with_noise_reason_noise_blocks_count = 0;
        int safe_with_noise_reason_path_congestion_count = 0;
        int safe_with_noise_false_pass_type_direct_count = 0;
        int safe_with_noise_false_pass_type_lead_count = 0;
        int safe_with_noise_false_pass_type_through_count = 0;
        int safe_with_noise_false_pass_type_other_count = 0;
        int generator_downstream_comparable_count = 0;
        int generator_physical_vs_downstream_safe_count = 0;
        int mismatch_different_cycle_reference_count = 0;
        int mismatch_different_target_count = 0;
        int mismatch_different_opponent_count = 0;
        int mismatch_different_receiver_count = 0;
        int mismatch_different_speed_count = 0;
        int mismatch_missing_generator_fields_count = 0;
        int mismatch_unknown_count = 0;
        int speed_too_low_or_path_long_count = 0;
        int would_be_safe_if_allow_same_cycle_count = 0;
        int would_be_safe_if_require_opp_beats_by_2_cycles_count = 0;
        int would_be_safe_if_safe_without_noise_count = 0;
        int would_be_safe_if_ignore_maybe_flag_count = 0;
        int would_be_safe_if_receiver_mark_dist_gt_5_count = 0;
        int would_be_safe_if_first_speed_max_count = 0;
        LineBreakPassPreferenceNearMiss near_miss;
        LineBreakPassPreferenceLineNearMiss near_miss_current_line;
        LineBreakPassPreferenceLineNearMiss near_miss_first_line;
        LineBreakPassPreferenceLineNearMiss near_miss_backline;
        bool would_apply_first_line_m5_gain5_a = false;
        bool would_apply_first_line_m8_gain5_a = false;
        bool would_apply_first_line_m10_gain5_a = false;
        bool would_apply_first_line_m5_gain3_a = false;
        bool would_apply_first_line_m8_gain3_a = false;
        bool would_apply_first_line_m10_gain3_a = false;
        bool would_apply_first_line_m5_gain5_b = false;
        bool would_apply_first_line_m8_gain5_b = false;
        bool would_apply_first_line_m10_gain5_b = false;
        bool would_apply_first_line_m5_gain3_b = false;
        bool would_apply_first_line_m8_gain3_b = false;
        bool would_apply_first_line_m10_gain3_b = false;
        bool best_first_line_candidate_valid = false;
        int best_first_line_candidate_receiver_unum = 0;
        const char * best_first_line_candidate_pass_type = "";
        const char * best_first_line_candidate_receiver_lane = "";
        double best_first_line_candidate_score = -1.0e10;
        double best_first_line_candidate_score_gap = 0.0;
        double best_first_line_candidate_receiver_mark_dist = -1.0;
        double best_first_line_candidate_target_x_gain = -1.0e10;
        int best_first_line_candidate_danger_eval = 0;
        bool best_first_line_candidate_safe_candidate = false;
        bool best_first_line_candidate_breaks_first_line = false;
        bool best_first_line_candidate_gain3_ok = false;
        bool best_first_line_candidate_gain5_ok = false;
        bool best_first_line_candidate_center_half_ok = false;
        bool best_first_line_candidate_safe_ok = false;
        bool best_first_line_candidate_onside_ok = false;
        bool best_first_line_candidate_mark_ok = false;
        bool best_first_line_candidate_margin5_ok = false;
        bool best_first_line_candidate_margin8_ok = false;
        bool best_first_line_candidate_margin10_ok = false;
        bool best_first_line_candidate_selected_gate_a_ok = false;
        bool best_first_line_candidate_selected_gate_b_ok = false;
        std::vector< std::string > best_first_line_candidate_failed_gates;
        bool best_first_line_candidate_safe_with_noise = false;
        const char * best_first_line_candidate_safe_with_noise_reason = "";
        bool best_first_line_candidate_safe_without_noise = false;
        bool best_first_line_candidate_intercept_ok = false;
        bool best_first_line_candidate_congestion_ok = false;
        int best_first_line_candidate_receiver_reach_cycle = 0;
        int best_first_line_candidate_ball_travel_cycle = 0;
        int best_first_line_candidate_generator_ball_move_step = -1;
        int best_first_line_candidate_generator_receiver_step = -1;
        int best_first_line_candidate_generator_opponent_step = -1;
        int best_first_line_candidate_generator_kick_count = -1;
        int best_first_line_candidate_generator_o_step = -1;
        int best_first_line_candidate_generator_self_step = -1;
        int best_first_line_candidate_generator_tm_step = -1;
        int best_first_line_candidate_generator_opp_step = -1;
        int best_first_line_candidate_generator_opp_minus_receiver_step = 0;
        int best_first_line_candidate_generator_opp_minus_ball_step = 0;
        int best_first_line_candidate_generator_opp_minus_kick_count = 0;
        int best_first_line_candidate_opponent_reach_cycle = 0;
        int best_first_line_candidate_opponent_reach_cycle_diff = 0;
        bool best_first_line_candidate_opp_can_intercept_before_kick = false;
        bool best_first_line_candidate_opp_can_intercept_before_kick_maybe = false;
        int best_first_line_candidate_nearest_opponent_unum_to_path = 0;
        int best_first_line_candidate_generator_blocking_opponent_unum = 0;
        rcsc::Vector2D best_first_line_candidate_passer_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_ball_start_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_target
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_receiver_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_nearest_opponent_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_generator_blocking_opponent_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_generator_receiver_pos
            = rcsc::Vector2D::INVALIDATED;
        rcsc::Vector2D best_first_line_candidate_generator_ball_pos
            = rcsc::Vector2D::INVALIDATED;
        double best_first_line_candidate_opponent_to_path_min_dist = -1.0;
        double best_first_line_candidate_opponent_to_target_dist = -1.0;
        double best_first_line_candidate_opponent_to_receiver_dist = -1.0;
        const char * best_first_line_candidate_intercept_reason = "";
        double best_first_line_candidate_first_speed = -1.0;
        double best_first_line_candidate_ball_speed_max = -1.0;
        double best_first_line_candidate_pass_angle = -181.0;
        int best_first_line_candidate_receiver_pos_count = 0;
        int best_first_line_candidate_opponent_pos_count = 0;
        double best_first_line_candidate_pass_distance = -1.0;
        double best_first_line_candidate_target_nearest_opp_dist = -1.0;
        int best_first_line_candidate_opponent_count_near_path = 0;
        int best_first_line_candidate_opponent_count_near_receiver = 0;
        int best_first_line_candidate_intercept_cycle_diff = 0;
        int best_first_line_candidate_delta_generator_vs_downstream_receiver = 0;
        int best_first_line_candidate_delta_generator_vs_downstream_opponent = 0;
        int best_first_line_candidate_delta_generator_vs_downstream_ball = 0;
        const char * best_first_line_candidate_generator_safety_reference = "";
        const char * best_first_line_candidate_downstream_safety_reference = "";
        bool best_first_line_candidate_cycles_directly_comparable = false;
        int best_first_line_candidate_normalized_intercept_margin = 0;
        const char * best_first_line_candidate_normalized_intercept_reason = "";
        const char * best_first_line_candidate_mismatch_reason = "";
        std::vector< std::string > best_first_line_candidate_failed_safety_reasons;
        bool best_safe_first_line_candidate_valid = false;
        int best_safe_first_line_candidate_receiver_unum = 0;
        const char * best_safe_first_line_candidate_pass_type = "";
        const char * best_safe_first_line_candidate_receiver_lane = "";
        rcsc::Vector2D best_safe_first_line_candidate_target
            = rcsc::Vector2D::INVALIDATED;
        double best_safe_first_line_candidate_score = -1.0e10;
        double best_safe_first_line_candidate_score_gap = 0.0;
        double best_safe_first_line_candidate_target_x_gain = -1.0e10;
        int best_safe_first_line_candidate_normalized_intercept_margin = 0;
        const char * best_safe_first_line_candidate_normalized_intercept_reason = "";
        bool best_upgrade_candidate_valid = false;
        int best_upgrade_candidate_receiver_unum = 0;
        const char * best_upgrade_candidate_pass_type = "";
        const char * best_upgrade_candidate_receiver_lane = "";
        rcsc::Vector2D best_upgrade_candidate_target
            = rcsc::Vector2D::INVALIDATED;
        double best_upgrade_candidate_score = -1.0e10;
        double best_upgrade_candidate_score_gap = 0.0;
        double best_upgrade_candidate_target_x_gain = -1.0e10;
        double best_upgrade_candidate_target_dist_to_goal = -1.0;
        int best_upgrade_candidate_normalized_intercept_margin = 0;
        const char * original_action = "";
        int original_receiver = 0;
        rcsc::Vector2D original_target = rcsc::Vector2D::INVALIDATED;
        const char * original_lane = "";
        double original_score = -1.0e10;
        int replacement_receiver = 0;
        rcsc::Vector2D replacement_target = rcsc::Vector2D::INVALIDATED;
        const char * replacement_lane = "";
        double replacement_score = -1.0e10;
        double score_gap = 0.0;
        double target_x_gain = 0.0;
        bool breaks_line = false;
        double receiver_mark_dist = -1.0;
        int danger_eval = 0;
        const char * skip_reason = "";
        bool eligible_candidate_existed = false;
    };

    static void logLineBreakPassPreference( const rcsc::WorldModel & wm,
                                            const LineBreakPassPreferenceRecord & rec );
};

#endif
