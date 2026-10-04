#ifndef SAMPLE_FIELD_EVALUATOR_DIAGNOSTIC_H
#define SAMPLE_FIELD_EVALUATOR_DIAGNOSTIC_H

class PredictState;

namespace rcsc {
class WorldModel;
}

struct SampleFieldEvaluatorComponents {
    const char * eval_mode = "evaluate_state";
    double ball_x_term = 0.0;
    double dist_goal_term = 0.0;
    double out_channel_bonus = 0.0;
    double goal_line_bonus = 0.0;
    double shoot_open_angle = 0.0;
    bool can_shoot_from = false;
    bool holder_is_self = false;
    int possession_owner_unum = 0;
    double shoot_bonus = 0.0;
    double shoot_self_bonus = 0.0;
    double in_goal_score = 0.0;
    bool in_opponent_goal = false;
    bool invalid_holder = false;
    double raw_total = 0.0;
};

void
sampleFieldEvaluatorDecompose( const PredictState & state,
                             const rcsc::WorldModel & wm,
                             SampleFieldEvaluatorComponents & out );

#endif
