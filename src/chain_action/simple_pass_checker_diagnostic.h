// -*-c++-*-
#ifndef SIMPLE_PASS_CHECKER_DIAGNOSTIC_H
#define SIMPLE_PASS_CHECKER_DIAGNOSTIC_H

#include "predict_state.h"

#include <rcsc/player/abstract_player_object.h>
#include <rcsc/geom/vector_2d.h>

struct SimplePassCheckDiag {
    bool pass_check_ok = false;
    const char * reject_reason = "unknown";
    double pass_distance = -1.0;
    double pass_angle_deg = -1.0;
    double first_ball_speed = -1.0;
    double pass_course_cone_deg = -1.0;
    double eval_threshold_deg = -1.0;
    double cone_angle_margin_deg = -1.0;
    double nearest_opp_to_target = -1.0;
    double nearest_opp_to_path = -1.0;
    int opponent_count_near_target = 0;
    int opponent_count_near_path = 0;
    int opponent_count_within_3m_target = 0;
    int opponent_count_within_5m_target = 0;
    int nearest_opp_to_target_unum = 0;
    bool offside = false;
    bool field_valid = false;

    int blocker_opponent_unum_cone = 0;
    rcsc::Vector2D blocker_opponent_pos_cone = rcsc::Vector2D::INVALIDATED;
    double blocker_distance_to_pass_segment = -1.0;
    double blocker_projection_on_segment = -1.0;
    double cone_angle_to_receiver_deg = -1.0;

    int blocker_opponent_unum_intercept = 0;
    rcsc::Vector2D blocker_opponent_pos_intercept = rcsc::Vector2D::INVALIDATED;
};

void
simplePassCheckerDiagnose( const PredictState & state,
                           const rcsc::AbstractPlayerObject & from,
                           const rcsc::AbstractPlayerObject & to,
                           const rcsc::Vector2D & receive_point,
                           const double & first_ball_speed,
                           SimplePassCheckDiag & out,
                           const rcsc::Vector2D * receiver_hyp_pos = 0 );

#endif
