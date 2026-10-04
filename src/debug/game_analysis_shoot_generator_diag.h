#ifndef GAME_ANALYSIS_SHOOT_GENERATOR_DIAG_H
#define GAME_ANALYSIS_SHOOT_GENERATOR_DIAG_H

#include <vector>

struct ShootTargetBlockDetailDiag {
    int target_index = -1;
    double target_x = 0.0;
    double target_y = 0.0;
    const char * target_lane = "";
    const char * first_fail_reason = "";
    int blocking_opponent_unum = 0;
    double blocking_opponent_x = 0.0;
    double blocking_opponent_y = 0.0;
    bool blocking_opponent_pos_valid = false;
    double blocking_opponent_dist_to_shot_path = -1.0;
    int opponent_reach_cycle = -1;
    int ball_travel_cycle = -1;
    int opponent_reach_margin = 0;
    bool blocker_is_goalie = false;
    int nearest_opponent_to_ball_unum = 0;
    double nearest_opponent_to_ball_dist = -1.0;
    int nearest_opponent_to_self_unum = 0;
    double nearest_opponent_to_self_dist = -1.0;
    bool goalie_pos_valid = false;
    double goalie_x = 0.0;
    double goalie_y = 0.0;
    double goalie_dist_to_target_line = -1.0;
};

struct ShootGeneratorSummaryDiag {
    double opp_dist_thr;
    int target_points_tested;
    int courses_pushed;
    int rejected_goalie_precheck;
    int rejected_opponent_reach;
    int rejected_inner_failed;
    int rejected_other;
    const char * early_exit;
    bool generate_ran;

    double self_dist_to_goal;
    double ball_dist_to_goal;
    double shootable_radius;
    bool self_within_shoot_range;
    bool ball_in_final_third;
    const char * gate_failed;

    int targets_first_fail_goalie_precheck;
    int targets_first_fail_opponent_reach;
    int targets_first_fail_speed_search_failed;
    int targets_first_fail_pushed;
    int targets_first_fail_unknown;

    int goalie_precheck_events;
    int goalie_pos_count_min;
    int goalie_pos_count_max;
    int dir_count_min;
    int dir_count_max;
    bool goalie_precheck_diag_valid;
    int goalie_out_of_goal_true_count;

    bool goal_range_logged;
    double goal_l_x;
    double goal_l_y;
    double goal_r_x;
    double goal_r_y;
    double goal_width_after_safe;

    bool use_side_aware_shoot_goal;
    double attack_goal_x;
    double attack_goal_y;
    double dist_to_left_goal;
    double dist_to_right_goal;

    bool opponent_reach_diag_valid;
    int opponent_reach_block_count;
    int first_blocking_opponent_unum;
    int most_frequent_blocking_opponent_unum;
    double nearest_blocking_opponent_dist_min;
    double nearest_blocking_opponent_dist_avg;
    int opponent_reach_cycle_diff_min;
    int opponent_reach_cycle_diff_avg;
    double blocked_target_y_min;
    double blocked_target_y_max;
    int blocked_target_count;
    std::vector< ShootTargetBlockDetailDiag > target_block_details;
};

#endif
