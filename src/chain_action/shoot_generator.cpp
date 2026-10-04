// -*-c++-*-

/*!
  \file shoot_generator.cpp
  \brief shoot course generator class Source File
*/

/*
 *Copyright:

 Copyright (C) Hidehisa AKIYAMA

 This code is free software; you can redistribute it and/or
 modify it under the terms of the GNU Lesser General Public
 License as published by the Free Software Foundation; either
 version 3 of the License, or (at your option) any later version.

 This library is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 Lesser General Public License for more details.

 You should have received a copy of the GNU Lesser General Public
 License along with this library; if not, write to the Free Software
 Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  USA

 *EndCopyright:
 */

/////////////////////////////////////////////////////////////////////

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "shoot_generator.h"

#include "field_analyzer.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_shoot_log.h"
#include "../setting.h"
#include "basic_actions/kick_table.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/cut_ball_calculator.h>
#include <rcsc/common/logger.h>
#include <rcsc/common/server_param.h>
#include <rcsc/geom/segment_2d.h>
#include <rcsc/math_util.h>
#include <rcsc/types.h>
#include <rcsc/timer.h>

#include <algorithm>
#include <cstring>

//#define SEARCH_UNTIL_MAX_SPEED_AT_SAME_POINT

//#define DEBUG_PROFILE
// #define DEBUG_PRINT

// #define DEBUG_PRINT_SUCCESS_COURSE
// #define DEBUG_PRINT_FAILED_COURSE

// #define DEBUG_PRINT_EVALUATE

using namespace rcsc;

namespace {

static const double SHOOTABLE_RADIUS = 30.0;

enum {
    TARGET_FIRST_FAIL_UNKNOWN = 0,
    TARGET_FIRST_FAIL_GOALIE_PRECHECK = 1,
    TARGET_FIRST_FAIL_OPPONENT_REACH = 2,
    TARGET_FIRST_FAIL_SPEED_SEARCH_FAILED = 3,
    TARGET_FIRST_FAIL_PUSHED = 4
};

const char *
targetLaneLabel( const double y )
{
    const double ay = std::fabs( y );
    if ( ay < 10.0 ) return "center";
    if ( ay < 20.0 ) return "half_space";
    return "wing";
}

const char *
gateFailedString( const char * early_exit )
{
    if ( ! early_exit )
    {
        return "none";
    }

    if ( std::strcmp( early_exit, "over_distance" ) == 0 )
    {
        return "self_distance";
    }

    if ( std::strcmp( early_exit, "game_mode" ) == 0 )
    {
        return "game_mode";
    }

    return early_exit;
}

// attackGoalPos: default theirTeamGoalPos() (+X) matches team-centric WorldModel.
// UseSideAwareShootGoal is experimental only; stadium-signed goals double-flip RIGHT WM.
Vector2D
attackGoalPos( const WorldModel & wm,
               const ServerParam & SP,
               const bool use_side_aware_shoot_goal )
{
    if ( wm.gameMode().isPenaltyKickMode() )
    {
        Vector2D goal_pos = SP.theirTeamGoalPos();
        if ( wm.ball().pos().x < 0 )
        {
            goal_pos *= -1.0;
        }
        return goal_pos;
    }

    if ( use_side_aware_shoot_goal )
    {
        const double dir = ( wm.ourSide() == LEFT ? 1.0 : -1.0 );
        return Vector2D( dir * SP.pitchHalfLength(), 0.0 );
    }

    return SP.theirTeamGoalPos();
}

double
attackGoalLineX( const WorldModel & wm,
                   const ServerParam & SP,
                   const bool use_side_aware_shoot_goal )
{
    if ( wm.gameMode().isPenaltyKickMode() )
    {
        return SP.pitchHalfLength() * sign( wm.ball().pos().x );
    }

    if ( use_side_aware_shoot_goal )
    {
        return ( wm.ourSide() == LEFT ? 1.0 : -1.0 ) * SP.pitchHalfLength();
    }

    return SP.pitchHalfLength();
}

void
recordAttackGoalDiagnostics( const WorldModel & wm,
                             const ServerParam & SP,
                             const Vector2D & attack_goal_pos,
                             const bool use_side_aware_shoot_goal,
                             double & self_dist_to_goal,
                             double & ball_dist_to_goal,
                             bool & use_side_aware_diag,
                             double & attack_goal_x,
                             double & attack_goal_y,
                             double & dist_to_left_goal,
                             double & dist_to_right_goal )
{
    const Vector2D left_goal( -SP.pitchHalfLength(), 0.0 );
    const Vector2D right_goal( SP.pitchHalfLength(), 0.0 );

    self_dist_to_goal = wm.self().pos().dist( attack_goal_pos );
    ball_dist_to_goal = wm.ball().pos().dist( attack_goal_pos );
    use_side_aware_diag = use_side_aware_shoot_goal;
    attack_goal_x = attack_goal_pos.x;
    attack_goal_y = attack_goal_pos.y;
    dist_to_left_goal = wm.self().pos().dist( left_goal );
    dist_to_right_goal = wm.self().pos().dist( right_goal );
}

}

/*-------------------------------------------------------------------*/
/*!

 */
ShootGenerator::ShootGenerator()
{
    M_courses.reserve( 32 );

    clear();
}

/*-------------------------------------------------------------------*/
/*!

 */
ShootGenerator &
ShootGenerator::instance()
{
    static ShootGenerator s_instance;
    return s_instance;
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::clear()
{
    M_total_count = 0;
    M_courses.clear();
    resetDiagnostics();
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::resetDiagnostics()
{
    M_diag_opp_dist_thr = 0.0;
    M_diag_target_points_tested = 0;
    M_diag_courses_pushed = 0;
    M_diag_rejected_goalie_precheck = 0;
    M_diag_rejected_opponent_reach = 0;
    M_diag_rejected_inner_failed = 0;
    M_diag_rejected_other = 0;
    M_diag_early_exit = 0;

    M_diag_self_dist_to_goal = 0.0;
    M_diag_ball_dist_to_goal = 0.0;
    M_diag_ball_in_final_third = false;

    M_diag_targets_first_fail_goalie_precheck = 0;
    M_diag_targets_first_fail_opponent_reach = 0;
    M_diag_targets_first_fail_speed_search_failed = 0;
    M_diag_targets_first_fail_pushed = 0;
    M_diag_targets_first_fail_unknown = 0;

    M_diag_goalie_precheck_events = 0;
    M_diag_goalie_pos_count_min = 0;
    M_diag_goalie_pos_count_max = 0;
    M_diag_dir_count_min = 0;
    M_diag_dir_count_max = 0;
    M_diag_goalie_precheck_diag_valid = false;
    M_diag_goalie_out_of_goal_true_count = 0;

    M_diag_goal_range_logged = false;
    M_diag_goal_l_x = 0.0;
    M_diag_goal_l_y = 0.0;
    M_diag_goal_r_x = 0.0;
    M_diag_goal_r_y = 0.0;
    M_diag_goal_width_after_safe = 0.0;

    M_diag_use_side_aware_shoot_goal = false;
    M_diag_attack_goal_x = 0.0;
    M_diag_attack_goal_y = 0.0;
    M_diag_dist_to_left_goal = 0.0;
    M_diag_dist_to_right_goal = 0.0;

    M_diag_opponent_reach_valid = false;
    M_diag_opponent_reach_block_count = 0;
    M_diag_first_blocking_opponent_unum = 0;
    M_diag_most_frequent_blocking_opponent_unum = 0;
    std::memset( M_diag_block_count_by_unum, 0, sizeof( M_diag_block_count_by_unum ) );
    M_diag_nearest_blocking_opponent_dist_min = 0.0;
    M_diag_nearest_blocking_opponent_dist_sum = 0.0;
    M_diag_nearest_blocking_opponent_dist_samples = 0;
    M_diag_opponent_reach_cycle_diff_min = 0;
    M_diag_opponent_reach_cycle_diff_max = 0;
    M_diag_opponent_reach_cycle_diff_sum = 0;
    M_diag_opponent_reach_cycle_diff_samples = 0;
    M_diag_blocked_target_y_min = 0.0;
    M_diag_blocked_target_y_max = 0.0;
    M_diag_blocked_target_count = 0;
    std::memset( M_diag_blocked_target_y_seen, 0, sizeof( M_diag_blocked_target_y_seen ) );
    M_diag_current_target_index = -1;
    M_diag_current_target_point = Vector2D::INVALIDATED;
    M_diag_target_block_details.clear();
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::setCurrentTargetContext( const int target_index,
                                         const Vector2D & target_point )
{
    M_diag_current_target_index = target_index;
    M_diag_current_target_point = target_point;
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::recordTargetBlockDetail( const WorldModel & wm,
                                         const char * first_fail_reason,
                                         const AbstractPlayerObject * blocker,
                                         const Vector2D & blocker_pos,
                                         const bool,
                                         const double blocker_dist_to_shot_path,
                                         const int opponent_reach_cycle,
                                         const int ball_travel_cycle,
                                         const int opponent_reach_margin )
{
    if ( M_diag_current_target_index < 0 || ! M_diag_current_target_point.isValid() )
    {
        return;
    }

    TargetBlockDiagEntry entry;
    entry.target_index = M_diag_current_target_index;
    entry.target_point = M_diag_current_target_point;
    entry.target_lane = targetLaneLabel( M_diag_current_target_point.y );
    entry.first_fail_reason = first_fail_reason ? first_fail_reason : "";
    if ( blocker )
    {
        entry.blocking_opponent_unum = blocker->unum();
        entry.blocker_is_goalie = blocker->goalie();
    }
    entry.blocking_opponent_pos = blocker_pos;
    entry.blocking_opponent_dist_to_shot_path = blocker_dist_to_shot_path;
    entry.opponent_reach_cycle = opponent_reach_cycle;
    entry.ball_travel_cycle = ball_travel_cycle;
    entry.opponent_reach_margin = opponent_reach_margin;

    if ( const AbstractPlayerObject * nball = wm.getOpponentNearestToBall( 10 ) )
    {
        entry.nearest_opponent_to_ball_unum = nball->unum();
        entry.nearest_opponent_to_ball_dist = nball->distFromBall();
    }
    if ( ! wm.opponentsFromSelf().empty() && wm.opponentsFromSelf().front() )
    {
        const AbstractPlayerObject * nself = wm.opponentsFromSelf().front();
        entry.nearest_opponent_to_self_unum = nself->unum();
        entry.nearest_opponent_to_self_dist = nself->distFromSelf();
    }
    if ( const AbstractPlayerObject * goalie = wm.getTheirGoalie() )
    {
        entry.goalie_pos = goalie->pos();
        if ( goalie->pos().isValid() )
        {
            const Segment2D shot_line( M_first_ball_pos, M_diag_current_target_point );
            entry.goalie_dist_to_target_line = shot_line.dist( goalie->pos() );
        }
    }
    M_diag_target_block_details.push_back( entry );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::recordOpponentReachBlock( const int opponent_unum,
                                            const double opponent_to_ball_dist,
                                            const double target_y,
                                            const int ball_cycle,
                                            const int opp_reach_cycle_adj )
{
    ++M_diag_opponent_reach_block_count;

    if ( opponent_unum >= 1 && opponent_unum <= 11 )
    {
        ++M_diag_block_count_by_unum[ opponent_unum ];
    }

    const int cycle_diff = ball_cycle - opp_reach_cycle_adj;

    if ( ! M_diag_opponent_reach_valid )
    {
        M_diag_opponent_reach_valid = true;
        M_diag_first_blocking_opponent_unum = opponent_unum;
        M_diag_nearest_blocking_opponent_dist_min = opponent_to_ball_dist;
        M_diag_blocked_target_y_min = target_y;
        M_diag_blocked_target_y_max = target_y;
        M_diag_opponent_reach_cycle_diff_min = cycle_diff;
        M_diag_opponent_reach_cycle_diff_max = cycle_diff;
    }
    else
    {
        M_diag_nearest_blocking_opponent_dist_min
            = std::min( M_diag_nearest_blocking_opponent_dist_min, opponent_to_ball_dist );
        M_diag_blocked_target_y_min = std::min( M_diag_blocked_target_y_min, target_y );
        M_diag_blocked_target_y_max = std::max( M_diag_blocked_target_y_max, target_y );
        M_diag_opponent_reach_cycle_diff_min
            = std::min( M_diag_opponent_reach_cycle_diff_min, cycle_diff );
        M_diag_opponent_reach_cycle_diff_max
            = std::max( M_diag_opponent_reach_cycle_diff_max, cycle_diff );
    }

    M_diag_nearest_blocking_opponent_dist_sum += opponent_to_ball_dist;
    ++M_diag_nearest_blocking_opponent_dist_samples;
    M_diag_opponent_reach_cycle_diff_sum += cycle_diff;
    ++M_diag_opponent_reach_cycle_diff_samples;

    int bucket = static_cast< int >( ( target_y + 7.0 ) * 4.0 );
    bucket = std::max( 0, std::min( 63, bucket ) );
    M_diag_blocked_target_y_seen[ bucket ] = 1;
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::finalizeOpponentReachDiagnostics()
{
    if ( ! M_diag_opponent_reach_valid )
    {
        return;
    }

    int most_frequent_unum = 0;
    int most_frequent_count = 0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( M_diag_block_count_by_unum[ unum ] > most_frequent_count )
        {
            most_frequent_count = M_diag_block_count_by_unum[ unum ];
            most_frequent_unum = unum;
        }
    }
    M_diag_most_frequent_blocking_opponent_unum = most_frequent_unum;

    M_diag_blocked_target_count = 0;
    for ( int i = 0; i < 64; ++i )
    {
        if ( M_diag_blocked_target_y_seen[ i ] )
        {
            ++M_diag_blocked_target_count;
        }
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::recordGoaliePrecheckDiag( const WorldModel & wm,
                                         const AbstractPlayerObject * goalie,
                                         const AngleDeg & ball_move_angle )
{
    if ( ! goalie )
    {
        return;
    }

    const int pos_count = goalie->posCount();
    const int dir_count = wm.dirCount( ball_move_angle );

    if ( ! M_diag_goalie_precheck_diag_valid )
    {
        M_diag_goalie_pos_count_min = pos_count;
        M_diag_goalie_pos_count_max = pos_count;
        M_diag_dir_count_min = dir_count;
        M_diag_dir_count_max = dir_count;
        M_diag_goalie_precheck_diag_valid = true;
    }
    else
    {
        M_diag_goalie_pos_count_min = std::min( M_diag_goalie_pos_count_min, pos_count );
        M_diag_goalie_pos_count_max = std::max( M_diag_goalie_pos_count_max, pos_count );
        M_diag_dir_count_min = std::min( M_diag_dir_count_min, dir_count );
        M_diag_dir_count_max = std::max( M_diag_dir_count_max, dir_count );
    }

    ++M_diag_goalie_precheck_events;

    if ( FieldAnalyzer::isTheirGoalieOutOfGoal( wm ) )
    {
        ++M_diag_goalie_out_of_goal_true_count;
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::recordTargetFirstFail( const int first_fail_kind )
{
    switch ( first_fail_kind )
    {
    case TARGET_FIRST_FAIL_GOALIE_PRECHECK:
        ++M_diag_targets_first_fail_goalie_precheck;
        break;
    case TARGET_FIRST_FAIL_OPPONENT_REACH:
        ++M_diag_targets_first_fail_opponent_reach;
        break;
    case TARGET_FIRST_FAIL_SPEED_SEARCH_FAILED:
        ++M_diag_targets_first_fail_speed_search_failed;
        break;
    case TARGET_FIRST_FAIL_PUSHED:
        ++M_diag_targets_first_fail_pushed;
        break;
    default:
        ++M_diag_targets_first_fail_unknown;
        break;
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::maybeLogDiagnostics( const WorldModel & wm )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    finalizeOpponentReachDiagnostics();

    ShootGeneratorSummaryDiag diag{};
    diag.opp_dist_thr = M_diag_opp_dist_thr;
    diag.target_points_tested = M_diag_target_points_tested;
    diag.courses_pushed = M_diag_courses_pushed;
    diag.rejected_goalie_precheck = M_diag_rejected_goalie_precheck;
    diag.rejected_opponent_reach = M_diag_rejected_opponent_reach;
    diag.rejected_inner_failed = M_diag_rejected_inner_failed;
    diag.rejected_other = M_diag_rejected_other;
    diag.early_exit = M_diag_early_exit;
    diag.generate_ran = true;

    diag.self_dist_to_goal = M_diag_self_dist_to_goal;
    diag.ball_dist_to_goal = M_diag_ball_dist_to_goal;
    diag.shootable_radius = SHOOTABLE_RADIUS;
    diag.self_within_shoot_range
        = ( M_diag_self_dist_to_goal <= SHOOTABLE_RADIUS + 1.0e-6 );
    diag.ball_in_final_third = M_diag_ball_in_final_third;
    diag.gate_failed = gateFailedString( M_diag_early_exit );

    diag.targets_first_fail_goalie_precheck
        = M_diag_targets_first_fail_goalie_precheck;
    diag.targets_first_fail_opponent_reach
        = M_diag_targets_first_fail_opponent_reach;
    diag.targets_first_fail_speed_search_failed
        = M_diag_targets_first_fail_speed_search_failed;
    diag.targets_first_fail_pushed = M_diag_targets_first_fail_pushed;
    diag.targets_first_fail_unknown = M_diag_targets_first_fail_unknown;

    diag.goalie_precheck_events = M_diag_goalie_precheck_events;
    diag.goalie_pos_count_min = M_diag_goalie_pos_count_min;
    diag.goalie_pos_count_max = M_diag_goalie_pos_count_max;
    diag.dir_count_min = M_diag_dir_count_min;
    diag.dir_count_max = M_diag_dir_count_max;
    diag.goalie_precheck_diag_valid = M_diag_goalie_precheck_diag_valid;
    diag.goalie_out_of_goal_true_count = M_diag_goalie_out_of_goal_true_count;

    diag.goal_range_logged = M_diag_goal_range_logged;
    diag.goal_l_x = M_diag_goal_l_x;
    diag.goal_l_y = M_diag_goal_l_y;
    diag.goal_r_x = M_diag_goal_r_x;
    diag.goal_r_y = M_diag_goal_r_y;
    diag.goal_width_after_safe = M_diag_goal_width_after_safe;

    diag.use_side_aware_shoot_goal = M_diag_use_side_aware_shoot_goal;
    diag.attack_goal_x = M_diag_attack_goal_x;
    diag.attack_goal_y = M_diag_attack_goal_y;
    diag.dist_to_left_goal = M_diag_dist_to_left_goal;
    diag.dist_to_right_goal = M_diag_dist_to_right_goal;

    diag.opponent_reach_diag_valid = M_diag_opponent_reach_valid;
    diag.opponent_reach_block_count = M_diag_opponent_reach_block_count;
    diag.first_blocking_opponent_unum = M_diag_first_blocking_opponent_unum;
    diag.most_frequent_blocking_opponent_unum = M_diag_most_frequent_blocking_opponent_unum;
    diag.nearest_blocking_opponent_dist_min = M_diag_nearest_blocking_opponent_dist_min;
    if ( M_diag_nearest_blocking_opponent_dist_samples > 0 )
    {
        diag.nearest_blocking_opponent_dist_avg
            = M_diag_nearest_blocking_opponent_dist_sum
              / static_cast< double >( M_diag_nearest_blocking_opponent_dist_samples );
    }
    else
    {
        diag.nearest_blocking_opponent_dist_avg = 0.0;
    }
    diag.opponent_reach_cycle_diff_min = M_diag_opponent_reach_cycle_diff_min;
    if ( M_diag_opponent_reach_cycle_diff_samples > 0 )
    {
        diag.opponent_reach_cycle_diff_avg
            = M_diag_opponent_reach_cycle_diff_sum
              / M_diag_opponent_reach_cycle_diff_samples;
    }
    else
    {
        diag.opponent_reach_cycle_diff_avg = 0;
    }
    diag.blocked_target_y_min = M_diag_blocked_target_y_min;
    diag.blocked_target_y_max = M_diag_blocked_target_y_max;
    diag.blocked_target_count = M_diag_blocked_target_count;
    diag.target_block_details.clear();
    diag.target_block_details.reserve( M_diag_target_block_details.size() );
    for ( std::vector< TargetBlockDiagEntry >::const_iterator it = M_diag_target_block_details.begin();
          it != M_diag_target_block_details.end();
          ++it )
    {
        ShootTargetBlockDetailDiag out;
        out.target_index = it->target_index;
        out.target_x = it->target_point.x;
        out.target_y = it->target_point.y;
        out.target_lane = it->target_lane;
        out.first_fail_reason = it->first_fail_reason;
        out.blocking_opponent_unum = it->blocking_opponent_unum;
        out.blocking_opponent_x = it->blocking_opponent_pos.x;
        out.blocking_opponent_y = it->blocking_opponent_pos.y;
        out.blocking_opponent_pos_valid = it->blocking_opponent_pos.isValid();
        out.blocking_opponent_dist_to_shot_path = it->blocking_opponent_dist_to_shot_path;
        out.opponent_reach_cycle = it->opponent_reach_cycle;
        out.ball_travel_cycle = it->ball_travel_cycle;
        out.opponent_reach_margin = it->opponent_reach_margin;
        out.blocker_is_goalie = it->blocker_is_goalie;
        out.nearest_opponent_to_ball_unum = it->nearest_opponent_to_ball_unum;
        out.nearest_opponent_to_ball_dist = it->nearest_opponent_to_ball_dist;
        out.nearest_opponent_to_self_unum = it->nearest_opponent_to_self_unum;
        out.nearest_opponent_to_self_dist = it->nearest_opponent_to_self_dist;
        out.goalie_pos_valid = it->goalie_pos.isValid();
        out.goalie_x = it->goalie_pos.x;
        out.goalie_y = it->goalie_pos.y;
        out.goalie_dist_to_target_line = it->goalie_dist_to_target_line;
        diag.target_block_details.push_back( out );
    }

    GameAnalysisShootLog::logShootGeneratorSummary( wm, diag );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::generate( const WorldModel & wm , double opp_dist_thr)
{
    static GameTime s_update_time( 0, 0 );

    if ( s_update_time == wm.time() )
    {
//        return;
    }
    s_update_time = wm.time();

    clear();
    M_diag_opp_dist_thr = opp_dist_thr;

    const ServerParam & SP = ServerParam::i();
    const bool use_side_aware_shoot_goal
        = Setting::i()->mChainAction->mUseSideAwareShootGoal;
    const Vector2D attack_goal_pos
        = attackGoalPos( wm, SP, use_side_aware_shoot_goal );

    recordAttackGoalDiagnostics( wm, SP, attack_goal_pos, use_side_aware_shoot_goal,
                                 M_diag_self_dist_to_goal,
                                 M_diag_ball_dist_to_goal,
                                 M_diag_use_side_aware_shoot_goal,
                                 M_diag_attack_goal_x,
                                 M_diag_attack_goal_y,
                                 M_diag_dist_to_left_goal,
                                 M_diag_dist_to_right_goal );
    M_diag_ball_in_final_third = gameAnalysisIsFinalThird( wm );

    if ( ! wm.self().isKickable()
         && wm.interceptTable().selfStep() > 2 )
    {
        M_diag_early_exit = "not_kickable_intercept";
        M_diag_courses_pushed = 0;
        maybeLogDiagnostics( wm );
        return;
    }

    if ( wm.time().stopped() > 0
         || wm.gameMode().type() == GameMode::KickOff_
         // || wm.gameMode().type() == GameMode::KickIn_
         || wm.gameMode().type() == GameMode::IndFreeKick_ )
    {
        M_diag_early_exit = "game_mode";
        M_diag_courses_pushed = 0;
        maybeLogDiagnostics( wm );
        return;
    }

    if ( wm.self().pos().dist2( attack_goal_pos ) > std::pow( 30.0, 2 ) )
    {
#ifdef DEBUG_PRINT
        dlog.addText( Logger::SHOOT,
                      __FILE__": over shootable distance" );
#endif
        M_diag_early_exit = "over_distance";
        M_diag_courses_pushed = 0;
        maybeLogDiagnostics( wm );
        return;
    }

    int self_min = wm.interceptTable().selfStep();
    M_first_ball_pos = ( wm.self().isKickable()
                         ? wm.ball().pos()
                         : (self_min == 1?wm.ball().pos() + wm.ball().vel():wm.ball().inertiaPoint(2)) );

#ifdef DEBUG_PROFILE
    MSecTimer timer;
#endif
    const double goal_x = attackGoalLineX( wm, SP, use_side_aware_shoot_goal );
    Vector2D goal_l( goal_x, -SP.goalHalfWidth() );
    Vector2D goal_r( goal_x, +SP.goalHalfWidth() );

    goal_l.y += std::min( 1.5,
                          0.6 + goal_l.dist( M_first_ball_pos ) * 0.042 );
    goal_r.y -= std::min( 1.5,
                          0.6 + goal_r.dist( M_first_ball_pos ) * 0.042 );
    if(wm.gameMode().isPenaltyKickMode()&& wm.ball().pos().x <0)
    {
        if ( -wm.self().pos().x > SP.pitchHalfLength() - 1.0
             && wm.self().pos().absY() < SP.goalHalfWidth() )
        {
            goal_l.x = wm.self().pos().x - 1.5;
            goal_r.x = wm.self().pos().x - 1.5;
        }
    }

    else if ( goal_x > 0.0
              && wm.self().pos().x > SP.pitchHalfLength() - 1.0
              && wm.self().pos().absY() < SP.goalHalfWidth() )
    {
        goal_l.x = wm.self().pos().x + 1.5;
        goal_r.x = wm.self().pos().x + 1.5;
    }
    else if ( goal_x < 0.0
              && wm.self().pos().x < -SP.pitchHalfLength() + 1.0
              && wm.self().pos().absY() < SP.goalHalfWidth() )
    {
        goal_l.x = wm.self().pos().x - 1.5;
        goal_r.x = wm.self().pos().x - 1.5;
    }

    if(ShootGenerator::shouldShootSafe(wm)||wm.gameMode().isPenaltyKickMode())
    {
        goal_l.y += 0.3;
        goal_r.y -= 0.3;
    }

    M_diag_goal_range_logged = true;
    M_diag_goal_l_x = goal_l.x;
    M_diag_goal_l_y = goal_l.y;
    M_diag_goal_r_x = goal_r.x;
    M_diag_goal_r_y = goal_r.y;
    M_diag_goal_width_after_safe = std::fabs( goal_r.y - goal_l.y );

    const int DIST_DIVS = 25;
    const double dist_step = std::fabs( goal_l.y - goal_r.y ) / ( DIST_DIVS - 1 );

#ifdef DEBUG_PRINT
    dlog.addText( Logger::SHOOT,
                  __FILE__": ===== Shoot search range=(%.1f %.1f)-(%.1f %.1f) dist_step=%.1f =====",
                  goal_l.x, goal_l.y, goal_r.x, goal_r.y, dist_step );
#endif

    for ( int i = 0; i < DIST_DIVS; ++i )
    {
        ++M_total_count;
        ++M_diag_target_points_tested;

        Vector2D target_point = goal_l;
        target_point.y += dist_step * i;
        setCurrentTargetContext( i, target_point );

#ifdef DEBUG_PRINT
        dlog.addText( Logger::SHOOT,
                      "%d: ===== shoot target(%.2f %.2f) ===== ",
                      M_total_count,
                      target_point.x, target_point.y );
#endif
        const std::size_t courses_before = M_courses.size();
        createShoot( wm, target_point,opp_dist_thr );
        if ( M_courses.size() == courses_before )
        {
            ++M_diag_rejected_other;
        }
    }

    M_diag_courses_pushed = static_cast< int >( M_courses.size() );

    evaluateCourses( wm );

    maybeLogDiagnostics( wm );

#ifdef DEBUG_PROFILE
    dlog.addText( Logger::SHOOT,
                  __FILE__": PROFILE %d/%d. elapsed=%.3f [ms]",
                  (int)M_courses.size(),
                  DIST_DIVS,
                  timer.elapsedReal() );
#endif

}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::createShoot( const WorldModel & wm,
                             const Vector2D & target_point,
                             const double & opp_dist_thr)
{
    const AngleDeg ball_move_angle = ( target_point - M_first_ball_pos ).th();

    // const PlayerObject * goalie = wm.getTheirGoalie();
    const AbstractPlayerObject * goalie = wm.getTheirGoalie();

    if ( goalie
         && 5 < goalie->posCount()
         && goalie->posCount() < 30
         && wm.dirCount( ball_move_angle ) > 3
         && ! FieldAnalyzer::isTheirGoalieOutOfGoal( wm ) )
    {
#ifdef DEBUG_PRINT
        dlog.addText( Logger::SHOOT,
                      "%d: __ xxx goalie_count=%d, low dir accuracy",
                      M_total_count,
                      goalie->posCount() );
#endif
        recordGoaliePrecheckDiag( wm, goalie, ball_move_angle );
        recordTargetBlockDetail( wm,
                                 "goalie_precheck",
                                 goalie,
                                 goalie->pos(),
                                 goalie->pos().isValid(),
                                 -1.0,
                                 -1,
                                 -1,
                                 0 );
        ++M_diag_rejected_goalie_precheck;
        recordTargetFirstFail( TARGET_FIRST_FAIL_GOALIE_PRECHECK );
        return;
    }

    const std::size_t courses_at_start = M_courses.size();
    int first_fail_kind = TARGET_FIRST_FAIL_UNKNOWN;
    bool seen_opponent_fail = false;

    const ServerParam & SP = ServerParam::i();

    const double ball_speed_max = ( wm.gameMode().type() == GameMode::PlayOn
                                    || wm.gameMode().isPenaltyKickMode()
                                    ? SP.ballSpeedMax()
                                    : wm.self().kickRate() * SP.maxPower() );

    const double ball_move_dist = M_first_ball_pos.dist( target_point );

    const Vector2D max_one_step_vel
        = ( wm.self().isKickable()
            ? KickTable::calc_max_velocity( ball_move_angle,
                                            wm.self().kickRate(),
                                            wm.ball().vel() )
            : ( target_point - M_first_ball_pos ).setLengthVector( 0.1 ) );
    const double max_one_step_speed = max_one_step_vel.r();

    double first_ball_speed
        = std::max( ( ball_move_dist + 5.0 ) * ( 1.0 - SP.ballDecay() ),
                    std::max( max_one_step_speed,
                              1.5 ) );

    bool over_max = false;
    bool speed_search_success = false;
#ifdef DEBUG_PRINT_FAILED_COURSE
    bool success = false;
#endif
    while ( ! over_max )
    {
        if ( first_ball_speed > ball_speed_max - 0.001 )
        {
            over_max = true;
            first_ball_speed = ball_speed_max;
        }

        if ( createShoot( wm,
                          target_point,
                          first_ball_speed,
                          ball_move_angle,
                          ball_move_dist ,
                          opp_dist_thr) )
        {
            Course & course = M_courses.back();
            speed_search_success = true;

            if ( first_ball_speed <= max_one_step_speed + 0.001 )
            {
                course.kick_step_ = 1;
            }

#ifdef DEBUG_PRINT_SUCCESS_COURSE
            dlog.addText( Logger::SHOOT,
                          "%d: ok shoot target=(%.2f %.2f)"
                          " speed=%.3f angle=%.1f",
                          M_total_count,
                          target_point.x, target_point.y,
                          first_ball_speed,
                          ball_move_angle.degree() );
            dlog.addRect( Logger::SHOOT,
                          target_point.x - 0.1, target_point.y - 0.1,
                          0.2, 0.2,
                          "#00ff00" );
            char num[8];
            snprintf( num, 8, "%d", M_total_count );
            dlog.addMessage( Logger::SHOOT,
                             target_point, num, "#ffffff" );
#endif
#ifdef DEBUG_PRINT_FAILED_COURSE
            success = true;
#endif
#ifdef SEARCH_UNTIL_MAX_SPEED_AT_SAME_POINT
            if ( course.goalie_never_reach_
                 && course.opponent_never_reach_ )
            {
                recordTargetFirstFail( TARGET_FIRST_FAIL_PUSHED );
                return;
            }
            ++M_total_count;
#else
//            return;
#endif
        }
        else if ( ! seen_opponent_fail )
        {
            seen_opponent_fail = true;
            first_fail_kind = TARGET_FIRST_FAIL_OPPONENT_REACH;
        }

        first_ball_speed += 0.3;
    }

    if ( speed_search_success
         || M_courses.size() > courses_at_start )
    {
        recordTargetFirstFail( TARGET_FIRST_FAIL_PUSHED );
    }
    else if ( first_fail_kind == TARGET_FIRST_FAIL_OPPONENT_REACH )
    {
        recordTargetFirstFail( TARGET_FIRST_FAIL_OPPONENT_REACH );
    }
    else if ( first_fail_kind == TARGET_FIRST_FAIL_UNKNOWN )
    {
        recordTargetFirstFail( TARGET_FIRST_FAIL_SPEED_SEARCH_FAILED );
    }
    else
    {
        recordTargetFirstFail( TARGET_FIRST_FAIL_UNKNOWN );
    }

    if ( ! speed_search_success )
    {
        ++M_diag_rejected_inner_failed;
    }

#ifdef DEBUG_PRINT_FAILED_COURSE
    if ( success )
    {
        return;
    }

    dlog.addText( Logger::SHOOT,
                  "%d: xxx shoot target=(%.2f %.2f)"
                  " speed=%.3f angle=%.1f",
                  M_total_count,
                  target_point.x, target_point.y,
                  first_ball_speed,
                  ball_move_angle.degree() );
    dlog.addRect( Logger::SHOOT,
                  target_point.x - 0.1, target_point.y - 0.1,
                  0.2, 0.2,
                  "#ff0000" );
    char num[8];
    snprintf( num, 8, "%d", M_total_count );
    dlog.addMessage( Logger::SHOOT,
                     target_point, num, "#ffffff" );
#endif
}

/*-------------------------------------------------------------------*/
/*!

 */
bool
ShootGenerator::createShoot( const WorldModel & wm,
                             const Vector2D & target_point,
                             const double & first_ball_speed,
                             const rcsc::AngleDeg & ball_move_angle,
                             const double & ball_move_dist ,
                             const double & opp_dist_thr)
{
    const ServerParam & SP = ServerParam::i();

    const int ball_reach_step
        = static_cast< int >( std::ceil( calc_length_geom_series( first_ball_speed,
                                                                   ball_move_dist + 0.1,
                                                                   SP.ballDecay() ) ) );
#ifdef DEBUG_PRINT
    dlog.addText( Logger::SHOOT,
                  "%d: target=(%.2f %.2f) speed=%.3f angle=%.1f"
                  " ball_reach_step=%d",
                  M_total_count,
                  target_point.x, target_point.y,
                  first_ball_speed,
                  ball_move_angle.degree(),
                  ball_reach_step );
#endif

    Course course( M_total_count,
                   target_point,
                   first_ball_speed,
                   ball_move_angle,
                   ball_move_dist,
                   ball_reach_step );

    if ( ball_reach_step <= 1 )
    {
        course.ball_reach_step_ = 1;
        M_courses.push_back( course );
#ifdef DEBUG_PRINT
        dlog.addText( Logger::SHOOT,
                      "%d: one step to the goal" );
#endif
        return true;
    }

    // estimate opponent interception

    const double opponent_x_thr = SP.theirPenaltyAreaLineX() - 30.0;
    const double opponent_y_thr = SP.penaltyAreaHalfWidth();

    int nearest_step_diff = 5;
    for ( PlayerObject::Cont::const_iterator o = wm.opponentsFromSelf().begin(),
            end = wm.opponentsFromSelf().end();
        o != end;
        ++o )
    {
        if ( (*o)->isTackling() ) continue;
        if ( (*o)->pos().x < opponent_x_thr ) continue;
        if ( (*o)->pos().absY() > opponent_y_thr ) continue;

        // behind of shoot course
        if ( ( ball_move_angle - (*o)->angleFromSelf() ).abs() > 90.0 )
        {
            continue;
        }

        //
        // check field player
        //

        if ( (*o)->posCount() > 10 && !(*o)->goalie()) continue;
        if ( (*o)->isGhost() && (*o)->posCount() > 5 && !(*o)->goalie()) continue;

        if ( opponentCanReach( *o, course,wm ,opp_dist_thr,nearest_step_diff) )
        {
#ifdef DEBUG_PRINT
                dlog.addText( Logger::SHOOT,
                              "%d: maybe opponent", M_total_count );
#endif
            ++M_diag_rejected_opponent_reach;
            return false;
        }
    }
    course.min_dif = nearest_step_diff;
    M_courses.push_back( course );
    return true;

}

/*-------------------------------------------------------------------*/
/*!

 */
bool
ShootGenerator::opponentCanReach( const PlayerObject * opponent,
                                  Course & course,
                                  const WorldModel & wm,
                                  const double & opp_dist_thr,
                                  int & nearest_step_diff)
{
    static const Rect2D penalty_area( Vector2D( ServerParam::i().theirPenaltyAreaLineX(),
                                                -ServerParam::i().penaltyAreaHalfWidth() ),
                                      Size2D( ServerParam::i().penaltyAreaLength(),
                                              ServerParam::i().penaltyAreaWidth() ) );
    const ServerParam & SP = ServerParam::i();

    const PlayerType * ptype = opponent->playerTypePtr();
    double control_area = ptype->kickableArea();

    int min_cycle = FieldAnalyzer::estimate_min_reach_cycle( opponent->pos(),
                                                                   ptype->realSpeedMax(),
                                                                   M_first_ball_pos,
                                                                   course.ball_move_angle_ );

    if ( min_cycle < 0 )
    {
// #ifdef DEBUG_PRINT
//         dlog.addText( Logger::SHOOT,
//                       "%d: (opponent) [%d](%.2f %.2f) never reach",
//                       M_total_count,
//                       opponent->unum(),
//                       opponent->pos().x, opponent->pos().y );
// #endif
        return false;
    }

    min_cycle -= opponent->posCount();
    if(min_cycle < 0)
        min_cycle = 0;
    const double opponent_speed = opponent->vel().r();
    const int max_cycle = course.ball_reach_step_;

    bool maybe_reach = false;
    bool maybe_reach_tackle = false;
#ifdef DEBUG_PRINT
    int nearest_cycle = 1000;
#endif


    Vector2D opp_pos = opponent->pos();
    Vector2D opp_vel = opponent->vel();
    opp_pos += Vector2D::polar2vector(ptype->playerSpeedMax() * (opp_vel.r() / 0.4),opp_vel.th());

    for ( int cycle = min_cycle; cycle < max_cycle; ++cycle )
    {
        Vector2D ball_pos = inertia_n_step_point( M_first_ball_pos,
                                                  course.first_ball_vel_,
                                                  cycle,
                                                  SP.ballDecay() );

        Vector2D inertia_pos = opp_pos;
        double target_dist = inertia_pos.dist( ball_pos );

        if((opponent->goalie() && penalty_area.contains(ball_pos)) || wm.gameMode().type() == GameMode::PenaltyTaken_)
        {
            control_area = ServerParam::i().catchableArea();
            if(ShootGenerator::shouldShootSafe(wm))
            {
                control_area += 0.2;
            }
        }
        else
        {
            control_area = ptype->kickableArea();
        }
        control_area += opp_dist_thr;

        if ( target_dist - control_area < 0.001 )
        {
#ifdef DEBUG_PRINT
            dlog.addText( Logger::SHOOT,
                          "%d: (opponent) [%d] inertiaPos=(%.2f %.2f) can kick without dash",
                          M_total_count,
                          opponent->unum(),
                          inertia_pos.x, inertia_pos.y );
#endif
            recordTargetBlockDetail( wm,
                                     "opponent_reach_no_dash",
                                     opponent,
                                     inertia_pos,
                                     true,
                                     target_dist,
                                     cycle,
                                     cycle,
                                     0 );
            recordOpponentReachBlock( opponent->unum(),
                                      target_dist,
                                      course.target_point_.y,
                                      cycle,
                                      cycle );
            ++M_diag_rejected_opponent_reach;
            return true;
        }

        double dash_dist = target_dist;

        int n_turn;
        int n_dash;
        int n_view;

        int opp_cycle = CutBallCalculator().cycles_to_cut_ball(opponent,
                                                    ball_pos,
                                                    cycle,
                                                    (wm.gameMode().type() == GameMode::PenaltyTaken_? true : false),
                                                    n_dash,
                                                    n_turn,
                                                    n_view,
                                                    opp_pos,
                                                    opp_vel);

        int bonus_step = bound( 0, opponent->posCount(), 1 );
        int penalty_step = 0; //-3;

        if ( opponent->isTackling() )
        {
            penalty_step -= 5;
        }

        if ( opp_cycle - bonus_step - penalty_step <= cycle )
        {
#ifdef DEBUG_PRINT
            dlog.addText( Logger::SHOOT,
                          "%d: xxx (opponent)%d can reach. cycle=%d ball_pos(%.1f %.1f)"
                          " oppStep=%d(t:%d,d%d) bonus=%d",
                          M_total_count,opponent->unum(),
                          cycle,
                          ball_pos.x, ball_pos.y,
                          n_step, n_turn, n_dash, bonus_step );
#endif
            const int opp_reach_adj = opp_cycle - bonus_step - penalty_step;
            recordTargetBlockDetail( wm,
                                     "opponent_reach_cut_ball",
                                     opponent,
                                     inertia_pos,
                                     true,
                                     target_dist,
                                     opp_reach_adj,
                                     cycle,
                                     cycle - opp_reach_adj );
            recordOpponentReachBlock( opponent->unum(),
                                      target_dist,
                                      course.target_point_.y,
                                      cycle,
                                      opp_reach_adj );
            ++M_diag_rejected_opponent_reach;
            return true;
        }

        int diff = (opp_cycle - bonus_step - penalty_step) - cycle;
        if ( diff < nearest_step_diff )
        {
            nearest_step_diff = diff;
        }

        if ( opp_cycle <= cycle + opponent->posCount() +1 )
        {
            maybe_reach = true;
        }
        if(opponent->goalie())
        {
            int n_turn;
            int n_dash;
            int n_view;
             int opp_cycle = CutBallCalculator().cycles_to_cut_ball(opponent,
                                                          ball_pos,
                                                          cycle,
                                                          true,
                                                          n_dash,
                                                          n_turn,
                                                          n_view,
                                                          opp_pos,
                                                          opp_vel);
            int bonus_step = bound( 0, opponent->posCount(), 2 );
            int penalty_step = 0; //-3;

            if ( opponent->isTackling() )
            {
                penalty_step -= 5;
            }

            if ( opp_cycle <= cycle + bonus_step + penalty_step )
            {
                maybe_reach_tackle = true;
            }
        }
    }

    if ( maybe_reach )
    {
#ifdef DEBUG_PRINT
        dlog.addText( Logger::SHOOT,
                      "%d: (opponent) maybe reach. nearest_step=%d diff=%d",
                      M_total_count,
                      nearest_cycle, nearest_step_diff );
#endif
        course.opponent_never_reach_ = false;
    }
    if( maybe_reach_tackle ){
        course.goalie_never_reach_ = false;
    }


    return false;
}

/*-------------------------------------------------------------------*/
/*!

 */
void
ShootGenerator::evaluateCourses( const WorldModel & wm )
{
    const double y_dist_thr2 = std::pow( 8.0, 2 );

    const ServerParam & SP = ServerParam::i();
    // const PlayerObject * goalie = wm.getTheirGoalie();
    const AbstractPlayerObject * goalie = wm.getTheirGoalie();

    const AngleDeg goalie_angle = ( goalie
                                    ? ( goalie->pos() - M_first_ball_pos ).th()
                                    : 180.0 );

    AngleDeg amax = (Vector2D(52.5, +7) - wm.ball().pos()).th() - AngleDeg(3);
    AngleDeg amin = (Vector2D(52.5, -7) - wm.ball().pos()).th() + AngleDeg(3);
    const Container::iterator end = M_courses.end();
    for ( Container::iterator it = M_courses.begin();
          it != end;
          ++it )
    {
        dlog.addText(Logger::SHOOT,"shoot targ(%.1f,%.1f",it->target_point_.x,it->target_point_.y);
        double score = 1.0;

        if ( it->kick_step_ == 1 )
        {
            dlog.addText(Logger::SHOOT,"kickstep=1");
            score += 50.0;
            if(wm.kickableOpponent()){
                score += 1000;
            }
        }else{
            if(wm.kickableOpponent()){
                score = -1000000;
                        it->score_ = score;
                continue;
            }
        }

        if ( it->goalie_never_reach_ )
        {
            dlog.addText(Logger::SHOOT,"never reach tackle");
            score += 100.0;
        }

        if ( it->opponent_never_reach_ )
        {
            dlog.addText(Logger::SHOOT,"never reach");
            score += 100.0;
        }

        // GR adversário longe da baliza: favorecer remate (especialmente ao centro)
        if ( FieldAnalyzer::isTheirGoalieOutOfGoal( wm ) )
        {
            score += 220.0;
            dlog.addText( Logger::SHOOT, "open goal bonus" );
            if ( std::fabs( it->target_point_.y ) < 4.0 )
                score += 180.0;
        }

        double y_rate = 1.0;
        if ( it->target_point_.dist2( M_first_ball_pos ) > y_dist_thr2 )
        {
            double besty = 1000;
            if(goalie){
                if(goalie->pos().dist(Vector2D(52,-6.5)) < goalie->pos().dist(Vector2D(52,6.5))){
                    besty = 6.5;
                }else{
                    besty = -6.5;
                }

            }
            double y_dist = std::max( 0.0, it->target_point_.absY() - 6.0 );
            if(FieldAnalyzer::isHFUT(wm) && wm.ball().pos().y < -5 && wm.ball().pos().x > 40){
                y_dist = std::max( 0.0, it->target_point_.absY() - 3.0 );
            }
//            if(goalie)
                y_dist = std::fabs( it->target_point_.y - besty );
//            y_rate = std::exp( - std::pow( y_dist, 2.0 )
//                               / ( 2.0 * std::pow( SP.goalHalfWidth() - 1.5, 2 ) ) );
                y_rate = 7 - y_dist;
                if(y_rate < 0)
                    y_rate = 0.1;
        }
        score *= y_rate;
        score *= it->min_dif;
        if(wm.gameMode().type() != GameMode::PenaltyTaken_)
            if( !( it->target_point_ - wm.ball().pos()).th().isWithin(amin,amax)){
                score /= 2.0;
            }
        dlog.addText(Logger::SHOOT,"yrate:%.1f,mindif:%.1f,score",y_rate,it->min_dif,score);
        if(wm.opponentsFromBall().size() > 0
                && wm.opponentsFromBall().front()->distFromBall() < 2.5)
            if (it->kick_step_ > 1)
                score *= 0.3;
        it->score_ = score;
#ifdef DEBUG_PRINT_EVALUATE
        dlog.addText( Logger::SHOOT,
                      "(shoot eval) %d: score(%f) pos(%.2f %.2f) speed=%.3f mindif=%f y_rate=%f",
                      it->index_, score,
                      it->target_point_.x, it->target_point_.y,
                      it->first_ball_speed_,
                      it->min_dif,
                      y_rate );
#endif
    }
}

bool ShootGenerator::shouldShootSafe(const WorldModel &wm)
{
    if(wm.gameMode().type() == GameMode::PenaltyTaken_)
        return false;
    if ( !Setting::i()->mChainAction->mUseShootSafe )
        return false;
    if ( !wm.self().isKickable() )
        return false;
    Vector2D ballPos = wm.ball().pos();
    AngleDeg tir1 = (Vector2D(52.5,7.0) - ballPos).th();
    AngleDeg tir2 = (Vector2D(52.5,-7.0) - ballPos).th();
    bool existOpp = false;
    for(int o = 1; o <= 11; o++)
    {
        const AbstractPlayerObject * opp = wm.theirPlayer(o);
        if(opp == nullptr || opp->unum() != o)
            continue;
        if(opp->goalie())
            continue;
        AngleDeg oppAngle = (opp->pos() - ballPos).th();
        if(oppAngle.isWithin(tir2, tir1))
            existOpp = true;
    }
    if(existOpp)
        return false;
    if(wm.getDistOpponentNearestToBall(10, true) < 3)
        return false;
    dlog.addText(Logger::SHOOT, "Safe Shoot!!");
    return true;
}
