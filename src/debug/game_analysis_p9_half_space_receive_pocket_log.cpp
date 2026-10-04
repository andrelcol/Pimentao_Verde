#include "game_analysis_p9_half_space_receive_pocket_log.h"

#include "../move_off/p9_half_space_receive_pocket.h"
#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cmath>
#include <cstring>

namespace {

constexpr int kFollowupHorizons[] = { 1, 3, 5, 10 };

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( v.x );
    writer.Key( "y" );
    writer.Double( v.y );
    writer.EndObject();
}

bool
isHalfSpaceOrCenter( const char * lane )
{
    return lane
        && ( std::strcmp( lane, "half_space" ) == 0
             || std::strcmp( lane, "center" ) == 0 );
}

} // namespace

void
gameAnalysisLogP9HalfSpaceReceivePocketFollowup( const rcsc::WorldModel & wm,
                                                 const ActionChainGraph & graph )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mOffensiveMove
         || ! setting->mOffensiveMove->mUseP9HalfSpaceReceivePocket )
    {
        return;
    }
    if ( ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    const P9HalfSpaceReceivePocketPublicState * st = p9HalfSpaceReceivePocketPublicState();
    if ( ! st || ! st->active || st->receive_cycle < 0 )
    {
        return;
    }

    const int cycle = wm.time().cycle();
    const int anchor = st->receive_cycle;
    if ( cycle <= anchor )
    {
        return;
    }

    for ( unsigned i = 0; i < sizeof( kFollowupHorizons ) / sizeof( kFollowupHorizons[0] ); ++i )
    {
        const int horizon = kFollowupHorizons[i];
        if ( cycle != anchor + horizon )
        {
            continue;
        }
        if ( st->logged_followup_horizons & ( 1U << horizon ) )
        {
            continue;
        }

        const rcsc::Vector2D ball = wm.ball().pos();
        const char * ball_lane = gameAnalysisAttackLaneFromPos( ball );
        const bool ball_wing = ball_lane && std::strcmp( ball_lane, "wing" ) == 0;
        const bool ball_hs_center = isHalfSpaceOrCenter( ball_lane );
        const double dg = gameAnalysisDistToGoal( wm, ball );

        rapidjson::StringBuffer buf;
        rapidjson::Writer< rapidjson::StringBuffer > writer( buf );
        writer.StartObject();
        writer.Key( "type" );
        writer.String( "p9_half_space_receive_pocket_followup" );
        writer.Key( "cycle" );
        writer.Int( cycle );
        writer.Key( "unum" );
        writer.Int( wm.self().unum() );
        writer.Key( "anchor_cycle" );
        writer.Int( anchor );
        writer.Key( "horizon" );
        writer.Int( horizon );
        writer.Key( "kept" );
        writer.Bool( wm.kickableTeammate() != nullptr
                     || wm.self().isKickable() );
        writer.Key( "lost" );
        writer.Bool( ! wm.kickableTeammate() && ! wm.self().isKickable()
                     && wm.opponentsFromBall().size() > 0 );
        writer.Key( "trap" );
        writer.Bool( ball_wing && dg > 35.0 && dg <= 60.0 );
        writer.Key( "stagnant" );
        writer.Bool( ball.x < anchor + 2.0 );
        writer.Key( "ball_wing" );
        writer.Bool( ball_wing );
        writer.Key( "ball_half_space_or_center" );
        writer.Bool( ball_hs_center );
        writer.Key( "final_third" );
        writer.Bool( ball.x >= 35.0 );
        writer.Key( "inside30" );
        writer.Bool( dg <= 30.0 );
        writer.Key( "courses_pushed" );
        writer.Int( 0 );
        writer.Key( "target_points_tested" );
        writer.Int( 0 );
        writeVec2( writer, "ball_pos", ball );
        writer.EndObject();

        GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buf.GetString() );
        p9HalfSpaceReceivePocketMarkFollowupLogged( horizon );
    }

    if ( wm.self().unum() == 9 && wm.self().isKickable() && st->receive_cycle == cycle )
    {
        bool pass_gen = false;
        bool pass_safe = false;
        bool pass_sel = false;
        const char * pass_lane = "";
        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
                  = graph.firstStepCandidates().begin();
              it != graph.firstStepCandidates().end();
              ++it )
        {
            const CooperativeAction & action = it->pair.action();
            if ( action.category() != CooperativeAction::Pass
                 || action.targetPlayerUnum() != 9 )
            {
                continue;
            }
            pass_gen = true;
            if ( action.safeWithNoise() )
            {
                pass_safe = true;
            }
            const rcsc::Vector2D target = action.targetPoint();
            pass_lane = gameAnalysisAttackLaneFromPos( target );
        }
        if ( graph.getFirstAction().category() == CooperativeAction::Pass
             && graph.getFirstAction().targetPlayerUnum() == 9 )
        {
            pass_sel = true;
        }

        const rcsc::Vector2D p9_pos = wm.self().pos();
        const char * recv_lane = gameAnalysisAttackLaneFromPos( p9_pos );
        p9HalfSpaceReceivePocketNotifyReceive( cycle );

        rapidjson::StringBuffer buf;
        rapidjson::Writer< rapidjson::StringBuffer > writer( buf );
        writer.StartObject();
        writer.Key( "type" );
        writer.String( "p9_half_space_receive_pocket_audit" );
        writer.Key( "cycle" );
        writer.Int( cycle );
        writer.Key( "unum" );
        writer.Int( 9 );
        writer.Key( "trigger_matched" );
        writer.Bool( true );
        writer.Key( "skip_reason" );
        writer.String( "" );
        writeVec2( writer, "p9_pos", p9_pos );
        writer.Key( "p9_lane_before" );
        writer.String( recv_lane ? recv_lane : "" );
        writer.Key( "pass_to_p9_generated" );
        writer.Bool( pass_gen );
        writer.Key( "pass_to_p9_safe" );
        writer.Bool( pass_safe );
        writer.Key( "pass_to_p9_selected" );
        writer.Bool( pass_sel );
        writer.Key( "pass_to_p9_lane" );
        writer.String( pass_lane ? pass_lane : "" );
        writer.Key( "p9_receives_half_space" );
        writer.Bool( recv_lane && std::strcmp( recv_lane, "half_space" ) == 0 );
        writer.Key( "p9_receives_wing" );
        writer.Bool( recv_lane && std::strcmp( recv_lane, "wing" ) == 0 );
        writer.Key( "p9_carrier_after_receive" );
        writer.Bool( true );
        writer.Key( "released" );
        writer.Bool( false );
        writer.Key( "release_reason" );
        writer.String( "" );
        writer.EndObject();
        GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buf.GetString() );
    }
}
