// -*-c++-*-
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "simple_pass_checker_diagnostic.h"

#include <rcsc/common/server_param.h>
#include <rcsc/geom/angle_deg.h>
#include <rcsc/geom/line_2d.h>

#include <cmath>

namespace {

void
segmentMetrics( const rcsc::Vector2D & from_pos,
                const rcsc::Vector2D & to_pos,
                const rcsc::Vector2D & point,
                double & dist_to_segment,
                double & projection01 )
{
    const rcsc::Line2D line( from_pos, to_pos );
    dist_to_segment = line.dist( point );
    const double seg_len = from_pos.dist( to_pos );
    if ( seg_len < 1.0e-6 )
    {
        projection01 = 0.0;
        return;
    }
    const rcsc::Vector2D dir = ( to_pos - from_pos ) / seg_len;
    projection01 = ( ( point - from_pos ).innerProduct( dir ) ) / seg_len;
}

} // namespace

void
simplePassCheckerDiagnose( const PredictState & state,
                           const rcsc::AbstractPlayerObject & from,
                           const rcsc::AbstractPlayerObject & to,
                           const rcsc::Vector2D & receive_point,
                           const double & first_ball_speed,
                           SimplePassCheckDiag & out,
                           const rcsc::Vector2D * receiver_hyp_pos )
{
    out = SimplePassCheckDiag();

    static const double PASS_SPEED_THRESHOLD = 1.5;
    static const long VALID_TEAMMATE_ACCURACY = 8;
    static const long VALID_OPPONENT_ACCURACY = 20;
    static const double NEAR_PASS_DIST_THR = 4.0;
    static const double FAR_PASS_DIST_THR = 35.0;

    const rcsc::ServerParam & sp = rcsc::ServerParam::i();
    out.first_ball_speed = first_ball_speed;

    if ( from.unum() == to.unum() )
    {
        out.reject_reason = "unknown";
        return;
    }

    if ( first_ball_speed < PASS_SPEED_THRESHOLD )
    {
        out.reject_reason = "ball_speed_too_low";
        return;
    }

    if ( from.isGhost()
         || to.isGhost()
         || from.posCount() > VALID_TEAMMATE_ACCURACY
         || to.posCount() > VALID_TEAMMATE_ACCURACY )
    {
        out.reject_reason = "unknown";
        return;
    }

    const rcsc::Vector2D from_pos = ( from.isSelf()
                                      ? state.ball().pos()
                                      : from.pos() );
    const rcsc::Vector2D receiver_pos = ( receiver_hyp_pos && receiver_hyp_pos->isValid()
                                            ? *receiver_hyp_pos
                                            : to.pos() );

    out.pass_distance = from_pos.dist( receive_point );
    out.pass_angle_deg = ( receive_point - from_pos ).th().degree();

    if ( out.pass_distance <= NEAR_PASS_DIST_THR )
    {
        out.reject_reason = "unknown";
        return;
    }

    if ( out.pass_distance >= FAR_PASS_DIST_THR )
    {
        out.reject_reason = "unknown";
        return;
    }

    out.offside = ( receiver_pos.x >= state.offsideLineX() );
    if ( out.offside )
    {
        out.reject_reason = "offside";
        return;
    }

    if ( receive_point.x <= sp.ourPenaltyAreaLineX() + 3.0
         && receive_point.absY() <= sp.penaltyAreaHalfWidth() + 3.0 )
    {
        out.reject_reason = "invalid_field";
        return;
    }

    if ( receive_point.absX() >= sp.pitchHalfLength()
         || receive_point.absY() >= sp.pitchHalfWidth() )
    {
        out.reject_reason = "invalid_field";
        out.field_valid = false;
        return;
    }

    out.field_valid = true;

    if ( to.goalie()
         && receive_point.x < sp.ourPenaltyAreaLineX() + 1.0
         && receive_point.absY() < sp.penaltyAreaHalfWidth() + 1.0 )
    {
        out.reject_reason = "invalid_field";
        return;
    }

    if ( to.goalie()
         && receive_point.x > state.ourDefenseLineX() - 3.0 )
    {
        out.reject_reason = "invalid_field";
        return;
    }

    const double receiver_move_dist = receiver_pos.dist( receive_point );
    const rcsc::AngleDeg pass_angle = ( receive_point - from_pos ).th();
    const double OVER_TEAMMATE_IGNORE_DISTANCE2
        = std::pow( out.pass_distance + ( receive_point.x >= +25.0 ? 2.0 : 4.0 ), 2 );

    double opp_dist_thr2 = 5.0 * 5.0;
    if ( receive_point.absY() < 20 && receive_point.x > 30 )
    {
        opp_dist_thr2 = 2.0 * 2.0;
    }

    double pass_course_cone = 360.0;
    double nearest_path = 1.0e10;
    double best_cone_angle = 360.0;

    for ( rcsc::PlayerObject::Cont::const_iterator opp = state.opponentsFromSelf().begin(),
              end = state.opponentsFromSelf().end();
          opp != end;
          ++opp )
    {
        if ( ( *opp )->posCount() > VALID_OPPONENT_ACCURACY )
        {
            continue;
        }

        const rcsc::Vector2D opp_pos_raw = ( *opp )->pos();
        const double dist_target = opp_pos_raw.dist( receive_point );
        const double dist_target2 = dist_target * dist_target;

        if ( dist_target < 3.0 )
        {
            out.opponent_count_within_3m_target += 1;
        }
        if ( dist_target < 5.0 )
        {
            out.opponent_count_within_5m_target += 1;
        }

        if ( dist_target2 < opp_dist_thr2 )
        {
            out.opponent_count_near_target += 1;
            if ( out.nearest_opp_to_target < 0.0 || dist_target < out.nearest_opp_to_target )
            {
                out.nearest_opp_to_target = dist_target;
                out.nearest_opp_to_target_unum = ( *opp )->unum();
            }
        }

        const rcsc::Vector2D opp_pos = ( *opp )->inertiaFinalPoint();
        const double opp_dist2 = from_pos.dist2( opp_pos );

        if ( opp_dist2 > OVER_TEAMMATE_IGNORE_DISTANCE2 )
        {
            continue;
        }

        const double opp_move_dist = opp_pos.dist( receive_point );
        if ( nearest_path > opp_move_dist )
        {
            nearest_path = opp_move_dist;
        }
        out.opponent_count_near_path += 1;

        if ( opp_move_dist < receiver_move_dist * 0.85 )
        {
            out.nearest_opp_to_path = nearest_path;
            out.blocker_opponent_unum_intercept = ( *opp )->unum();
            out.blocker_opponent_pos_intercept = opp_pos;
            out.reject_reason = "opponent_intercepts_before_receiver";
            return;
        }

        double angle_diff = ( ( opp_pos - from_pos ).th() - pass_angle ).abs();

        if ( from.isSelf() )
        {
            const double control_area = ( *opp )->playerTypePtr()->kickableArea();
            const double hide_radian = std::asin( std::min( control_area / std::sqrt( opp_dist2 ),
                                                            1.0 ) );
            angle_diff = std::max( angle_diff - rcsc::AngleDeg::rad2deg( hide_radian ), 0.0 );
        }

        if ( pass_course_cone > angle_diff )
        {
            pass_course_cone = angle_diff;
            if ( angle_diff < best_cone_angle )
            {
                best_cone_angle = angle_diff;
                out.blocker_opponent_unum_cone = ( *opp )->unum();
                out.blocker_opponent_pos_cone = opp_pos;
                out.cone_angle_to_receiver_deg = angle_diff;
                segmentMetrics( from_pos,
                                receive_point,
                                opp_pos,
                                out.blocker_distance_to_pass_segment,
                                out.blocker_projection_on_segment );
            }
        }
    }

    out.pass_course_cone_deg = pass_course_cone;
    if ( out.nearest_opp_to_path < 0.0 && nearest_path < 1.0e9 )
    {
        out.nearest_opp_to_path = nearest_path;
    }

    if ( out.opponent_count_near_target > 0 )
    {
        out.reject_reason = "target_congested";
        return;
    }

    double normal_eval_threshold = 20.0;
    {
        const double avg_dist = out.pass_distance / 2.0;
        const double q = sp.ballDecay();
        const double q_n = 1 - ( avg_dist / first_ball_speed * ( 1.0 - q ) );
        double cycle2avg = 1.0;
        if ( avg_dist >= first_ball_speed )
        {
            cycle2avg = std::log( q_n ) / std::log( q );
        }
        normal_eval_threshold = std::atan( cycle2avg / avg_dist ) * 180.0 / 3.1415;
    }

    double eval_threshold = normal_eval_threshold;
    if ( to.pos().x - 2.0 <= from.pos().x && receive_point.x < 20.0 )
    {
        eval_threshold = normal_eval_threshold + 2.0;
    }
    if ( from.pos().x >= +25.0 && to.pos().x >= +25.0 )
    {
        eval_threshold = normal_eval_threshold - 2.5;
    }
    if ( from.goalie() )
    {
        eval_threshold = normal_eval_threshold + 2.0;
    }

    eval_threshold *= ( 2.5 / first_ball_speed );
    out.eval_threshold_deg = eval_threshold;
    out.cone_angle_margin_deg = pass_course_cone - eval_threshold;

    if ( pass_course_cone <= eval_threshold )
    {
        out.reject_reason = "angle_invalid";
        return;
    }

    out.pass_check_ok = true;
    out.reject_reason = "";
}
