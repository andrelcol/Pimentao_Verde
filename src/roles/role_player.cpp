// -*-c++-*-

/*
 *Copyright:

 Copyright (C) Hidehisa AKIYAMA

 This code is free software; you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation; either version 3, or (at your option)
 any later version.

 This code is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with this code; see the file COPYING.  If not, write to
 the Free Software Foundation, 675 Mass Ave, Cambridge, MA 02139, USA.

 *EndCopyright:
 */

/////////////////////////////////////////////////////////////////////

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "role_player.h"

#include "bhv_chain_action.h"
#include "chain_action/bhv_open_goal_shoot.h"
#include "chain_action/bhv_strict_check_shoot.h"
#include "chain_action/field_analyzer.h"
#include "bhv_one_vs_one_feint.h"
#include "bhv_basic_offensive_kick.h"
#include "bhv_basic_move.h"
#include "../chain_action/shoot_generator.h"
#include "debug/p9_pressure_relief_touch_k0.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_logger.h"
#include "../setting.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/player/debug_client.h>

#include <rcsc/common/logger.h>

#include <algorithm>

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

using namespace rcsc;

const std::string RolePlayer::NAME( "Player" );

/*-------------------------------------------------------------------*/
/*!

 */
namespace {
rcss::RegHolder role = SoccerRole::creators().autoReg( &RolePlayer::create,
                                                       RolePlayer::NAME );

double
preHookOpenAngle( const WorldModel & wm )
{
    AbstractPlayerObject::Cont opponents;
    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    opponents.reserve( opps.size() );
    for ( PlayerObject::Cont::const_iterator it = opps.begin(); it != opps.end(); ++it )
    {
        if ( *it && ( *it )->posCount() <= 10 )
        {
            opponents.push_back( *it );
        }
    }
    return FieldAnalyzer::can_shoot_from( true, wm.self().pos(), opponents, 10 );
}

void
logFinalApproachPreHookSnapshot( const WorldModel & wm,
                                 const char * behavior_path )
{
    const Setting * setting = Setting::i();
    if ( ! setting
         || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    const ShootGenerator::Container & courses = ShootGenerator::instance().courses( wm, 0.0 );
    const int courses_pushed = static_cast< int >( courses.size() );
    const double nearest_opp_dist
        = wm.opponentsFromSelf().empty() ? 999.0 : wm.opponentsFromSelf().front()->distFromSelf();
    bool smart_shoot_valid = false;
    if ( ! courses.empty() )
    {
        ShootGenerator::Container::const_iterator best = std::min_element(
            courses.begin(), courses.end(), ShootGenerator::ScoreCmp() );
        if ( best != courses.end() && best->score_ >= -100000.0 )
        {
            smart_shoot_valid = true;
        }
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" ); writer.String( "final_approach_pre_hook_snapshot" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "play_mode" ); writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "kickable" ); writer.Bool( wm.self().isKickable() );
    writer.Key( "self_pos" ); writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.self().pos().x );
    writer.Key( "y" ); writer.Double( wm.self().pos().y );
    writer.EndObject();
    writer.Key( "ball_pos" ); writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.ball().pos().x );
    writer.Key( "y" ); writer.Double( wm.ball().pos().y );
    writer.EndObject();
    writer.Key( "self_dist_to_goal" ); writer.Double( gameAnalysisDistToGoal( wm, wm.self().pos() ) );
    writer.Key( "ball_dist_to_goal" ); writer.Double( gameAnalysisDistToGoal( wm, wm.ball().pos() ) );
    writer.Key( "lane" ); writer.String( gameAnalysisAttackLaneFromPos( wm.self().pos() ) );
    writer.Key( "abs_y" ); writer.Double( wm.self().pos().absY() );
    writer.Key( "final_third" ); writer.Bool( gameAnalysisIsFinalThird( wm ) );
    writer.Key( "internal_field_zone" ); writer.String( gameAnalysisFieldZoneString( gameAnalysisFieldZone( wm ) ).c_str() );
    writer.Key( "nearest_opponent_dist" ); writer.Double( nearest_opp_dist );
    writer.Key( "target_points_tested" ); writer.Int( ShootGenerator::instance().diagTargetPointsTested() );
    writer.Key( "courses_pushed" ); writer.Int( courses_pushed );
    writer.Key( "smart_shoot_valid" ); writer.Bool( smart_shoot_valid );
    writer.Key( "open_angle" ); writer.Double( preHookOpenAngle( wm ) );
    writer.Key( "behavior_path" ); writer.String( behavior_path ? behavior_path : "unknown" );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
}

/*-------------------------------------------------------------------*/
/*!

 */
bool
RolePlayer::execute( PlayerAgent * agent )
{
    bool kickable = agent->world().self().isKickable();
    if ( agent->world().kickableTeammate()
         && agent->world().teammatesFromBall().front()->distFromBall()
         < agent->world().ball().distFromSelf() )
    {
        kickable = false;
    }

    if ( kickable )
    {
        doKick( agent );
    }
    else
    {
        doMove( agent );
    }

    return true;
}

/*-------------------------------------------------------------------*/
/*!

 */
void
RolePlayer::doKick( PlayerAgent * agent )
{
    const WorldModel & wm = agent->world();
    logFinalApproachPreHookSnapshot( wm, "role_doKick_entry" );

    if ( Bhv_OneVsOneFeint().execute( agent ) )
    {
        logFinalApproachPreHookSnapshot( wm, "one_vs_one_feint" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) 1v1 feint" );
        return;
    }

    if ( Bhv_OpenGoalShoot().execute( agent ) )
    {
        logFinalApproachPreHookSnapshot( wm, "open_goal_shoot" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) open goal shoot" );
        agent->debugClient().addMessage( "OpenGoalShoot" );
        return;
    }

    {
        if ( FieldAnalyzer::isTitasDaRobotica( wm )
             && wm.ball().pos().x > 20.0
             && Bhv_StrictCheckShoot( -0.8 ).execute( agent ) )
        {
            logFinalApproachPreHookSnapshot( wm, "strict_check_shoot" );
            dlog.addText( Logger::TEAM,
                          __FILE__": (execute) titas relaxed shoot" );
            agent->debugClient().addMessage( "TitasShoot" );
            return;
        }
    }

    if ( Bhv_ChainAction().execute( agent ) )
    {
        logFinalApproachPreHookSnapshot( wm, "Bhv_ChainAction" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) do chain action" );
        agent->debugClient().addMessage( "ChainAction" );
        return;
    }

    // K0 / K0 V2.1.2: after Shoot/Pass/chain declined, before BasicOffensiveKick.
    if ( P9PressureReliefTouchK0::tryRandomizedPilotV212( agent, "chain_returned_false" ) )
    {
        logFinalApproachPreHookSnapshot( wm, "K0_V212_PILOT_Body_KickOneStep" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) K0 V2.1.2 randomized pilot treatment" );
        agent->debugClient().addMessage( "K0V212Pilot" );
        return;
    }
    if ( P9PressureReliefTouchK0::tryApplyV212( agent, "chain_returned_false" ) )
    {
        logFinalApproachPreHookSnapshot( wm, "K0_V212_Body_KickOneStep" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) K0 V2.1.2 one-cycle touch" );
        agent->debugClient().addMessage( "K0V212Touch" );
        return;
    }
    if ( P9PressureReliefTouchK0::tryApply( agent, "chain_returned_false" ) )
    {
        logFinalApproachPreHookSnapshot( wm, "K0_Body_KickOneStep" );
        dlog.addText( Logger::TEAM,
                      __FILE__": (execute) K0 one-cycle touch" );
        agent->debugClient().addMessage( "K0Touch" );
        return;
    }
    P9PressureReliefTouchK0::shadowMaybeLog(
        agent,
        "chain_returned_false",
        "shadow_only_before_Bhv_BasicOffensiveKick" );

    logFinalApproachPreHookSnapshot( wm, "Bhv_BasicOffensiveKick" );
    Bhv_BasicOffensiveKick().execute( agent );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
RolePlayer::doMove( PlayerAgent * agent )
{
    Bhv_BasicMove().execute( agent );
}
