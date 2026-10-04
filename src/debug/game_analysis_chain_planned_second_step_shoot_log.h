#ifndef GAME_ANALYSIS_CHAIN_PLANNED_SECOND_STEP_SHOOT_LOG_H
#define GAME_ANALYSIS_CHAIN_PLANNED_SECOND_STEP_SHOOT_LOG_H

#include <rcsc/player/world_model.h>

class ChainPlannedSecondStepShootLog {
public:
    static void logEvent( const rcsc::WorldModel & wm,
                          const char * phase,
                          const char * release_reason,
                          int plan_cycle,
                          int wait_cycles,
                          const char * previous_chain_sequence,
                          const char * first_action_type,
                          const char * planned_second_action_type,
                          bool current_kickable,
                          double current_self_dist_to_goal,
                          int courses_pushed,
                          bool smart_shoot_valid,
                          const char * smart_shoot_invalid_reason,
                          const char * strict_shoot_result,
                          const char * shoot_attempt_result,
                          bool do_shoot_invoked,
                          bool do_shoot_success,
                          const char * selected_action_without_override,
                          int courses_zero_count,
                          bool kept_alive_on_courses_zero,
                          bool released_after_courses_zero_limit,
                          int max_courses_zero_cycles,
                          int max_wait_cycles,
                          int plan_age,
                          double distance_delta_since_plan,
                          bool carrier_still_same,
                          bool normal_behavior_allowed_this_cycle );
};

#endif
