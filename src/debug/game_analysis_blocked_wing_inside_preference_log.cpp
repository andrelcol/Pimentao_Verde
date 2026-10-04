#include "game_analysis_blocked_wing_inside_preference_log.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;

struct PendingFollow {
    int anchor_cycle = -1;
    double anchor_dist = -1.0;
    double anchor_abs_y = -1.0;
    BlockedWingInsidePreferenceLogInput input;
    struct Snap {
        int cycle = -1;
        bool recorded = false;
        bool still_kickable = false;
        bool possession_kept = false;
        double dist_to_goal = -1.0;
        double abs_y = -1.0;
        char lane[16];
        char bucket[16];
        bool lost_possession = false;
    } horizons[NUM_HORIZONS];
};

std::vector< PendingFollow > s_pending;

const char *
distBucket( const double dist )
{
    if ( dist > 60.0 ) return ">60";
    if ( dist > 45.0 ) return "45-60";
    if ( dist > 35.0 ) return "35-45";
    if ( dist > 30.0 ) return "30-35";
    if ( dist > 17.0 ) return "17-30";
    return "<=17";
}

int
kickableHolder( const rcsc::WorldModel & wm )
{
    if ( wm.self().isKickable() )
    {
        return wm.self().unum();
    }
    const rcsc::Vector2D ball = wm.ball().pos();
    if ( ! ball.isValid() )
    {
        return 0;
    }
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( tm && tm->unum() == u && ball.dist( tm->pos() ) < 1.0 )
        {
            return u;
        }
    }
    return 0;
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    w.Key( "x" ); w.Double( v.x );
    w.Key( "y" ); w.Double( v.y );
    w.EndObject();
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & w,
              const char * key,
              const PendingFollow::Snap & s )
{
    w.Key( key );
    w.StartObject();
    w.Key( "cycle" ); w.Int( s.cycle );
    w.Key( "still_kickable" ); w.Bool( s.still_kickable );
    w.Key( "possession_kept" ); w.Bool( s.possession_kept );
    w.Key( "dist_to_goal" ); w.Double( s.dist_to_goal );
    w.Key( "abs_y" ); w.Double( s.abs_y );
    w.Key( "lane" ); w.String( s.lane );
    w.Key( "bucket" ); w.String( s.bucket );
    w.Key( "lost_possession" ); w.Bool( s.lost_possession );
    w.EndObject();
}

void
flushFollow( const rcsc::WorldModel & wm, PendingFollow & p )
{
    const BlockedWingInsidePreferenceLogInput & in = p.input;
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "blocked_wing_inside_dribble_preference" );
    w.Key( "cycle" ); w.Int( p.anchor_cycle );
    w.Key( "enabled" ); w.Bool( in.enabled );
    w.Key( "applied" ); w.Bool( in.applied );
    w.Key( "skip_reason" ); w.String( in.skip_reason ? in.skip_reason : "" );
    w.Key( "unum" ); w.Int( in.unum );
    if ( in.self_pos.isValid() ) writeVec2( w, "self_pos", in.self_pos );
    if ( in.ball_pos.isValid() ) writeVec2( w, "ball_pos", in.ball_pos );
    w.Key( "dist_to_goal" ); w.Double( in.dist_to_goal );
    w.Key( "abs_y" ); w.Double( in.abs_y );
    w.Key( "lane" ); w.String( in.lane ? in.lane : "" );
    w.Key( "blocker_unum" ); w.Int( in.blocker_unum );
    w.Key( "final_selected_action" ); w.String( in.final_selected_action ? in.final_selected_action : "" );
    if ( in.final_selected_target.isValid() ) writeVec2( w, "final_selected_target", in.final_selected_target );
    w.Key( "final_selected_score" ); w.Double( in.final_selected_score );
    w.Key( "final_selected_sequence" ); w.String( in.final_selected_sequence );
    if ( in.inside_target.isValid() ) writeVec2( w, "inside_target", in.inside_target );
    w.Key( "inside_score" ); w.Double( in.inside_score );
    w.Key( "inside_chain_score" ); w.Double( in.inside_chain_score );
    w.Key( "score_gap_inside_vs_selected" ); w.Double( in.score_gap_inside_vs_selected );
    w.Key( "inside_delta_abs_y" ); w.Double( in.inside_delta_abs_y );
    w.Key( "inside_delta_dist_to_goal" ); w.Double( in.inside_delta_dist_to_goal );
    w.Key( "inside_target_lane" ); w.String( in.inside_target_lane ? in.inside_target_lane : "" );
    w.Key( "nearest_opponent_dist" ); w.Double( in.nearest_opponent_dist );
    w.Key( "replaced_action_type" ); w.String( in.replaced_action_type ? in.replaced_action_type : "" );
    w.Key( "executed_inside_dribble" ); w.Bool( in.executed_inside_dribble );
    writeHorizon( w, "after_1", p.horizons[0] );
    writeHorizon( w, "after_3", p.horizons[1] );
    writeHorizon( w, "after_5", p.horizons[2] );
    writeHorizon( w, "after_10", p.horizons[3] );
    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
fillSnap( const rcsc::WorldModel & wm, PendingFollow & p, int idx )
{
    PendingFollow::Snap & s = p.horizons[idx];
    s.recorded = true;
    s.cycle = wm.time().cycle();
    s.still_kickable = wm.self().isKickable();
    s.possession_kept = ( kickableHolder( wm ) > 0 );
    s.lost_possession = ! s.possession_kept;
    const rcsc::Vector2D ball = wm.ball().pos();
    s.dist_to_goal = gameAnalysisDistToGoal( wm, ball );
    s.abs_y = std::fabs( ball.y );
    std::strncpy( s.lane, gameAnalysisAttackLaneFromPos( ball ), sizeof( s.lane ) - 1 );
    std::strncpy( s.bucket, distBucket( s.dist_to_goal ), sizeof( s.bucket ) - 1 );
}

} // namespace

void
gameAnalysisLogBlockedWingInsideDribblePreference(
    const rcsc::WorldModel & wm,
    const BlockedWingInsidePreferenceLogInput & input )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    if ( input.applied )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "blocked_wing_inside_dribble_preference" );
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "enabled" ); w.Bool( input.enabled );
    w.Key( "applied" ); w.Bool( input.applied );
    w.Key( "skip_reason" ); w.String( input.skip_reason ? input.skip_reason : "" );
    w.Key( "unum" ); w.Int( input.unum );
    if ( input.self_pos.isValid() ) writeVec2( w, "self_pos", input.self_pos );
    if ( input.ball_pos.isValid() ) writeVec2( w, "ball_pos", input.ball_pos );
    w.Key( "dist_to_goal" ); w.Double( input.dist_to_goal );
    w.Key( "abs_y" ); w.Double( input.abs_y );
    w.Key( "lane" ); w.String( input.lane ? input.lane : "" );
    w.Key( "blocker_unum" ); w.Int( input.blocker_unum );
    w.Key( "final_selected_action" ); w.String( input.final_selected_action ? input.final_selected_action : "" );
    if ( input.final_selected_target.isValid() ) writeVec2( w, "final_selected_target", input.final_selected_target );
    w.Key( "final_selected_score" ); w.Double( input.final_selected_score );
    w.Key( "final_selected_sequence" ); w.String( input.final_selected_sequence );
    if ( input.inside_target.isValid() ) writeVec2( w, "inside_target", input.inside_target );
    w.Key( "inside_score" ); w.Double( input.inside_score );
    w.Key( "inside_chain_score" ); w.Double( input.inside_chain_score );
    w.Key( "score_gap_inside_vs_selected" ); w.Double( input.score_gap_inside_vs_selected );
    w.Key( "inside_delta_abs_y" ); w.Double( input.inside_delta_abs_y );
    w.Key( "inside_delta_dist_to_goal" ); w.Double( input.inside_delta_dist_to_goal );
    w.Key( "inside_target_lane" ); w.String( input.inside_target_lane ? input.inside_target_lane : "" );
    w.Key( "nearest_opponent_dist" ); w.Double( input.nearest_opponent_dist );
    w.Key( "replaced_action_type" ); w.String( input.replaced_action_type ? input.replaced_action_type : "" );
    w.Key( "executed_inside_dribble" ); w.Bool( input.executed_inside_dribble );
    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
gameAnalysisRegisterBlockedWingInsidePreferenceFollowup(
    const rcsc::WorldModel & wm,
    const BlockedWingInsidePreferenceLogInput & input )
{
    PendingFollow p;
    p.anchor_cycle = wm.time().cycle();
    p.anchor_dist = input.dist_to_goal;
    p.anchor_abs_y = input.abs_y;
    p.input = input;
    p.input.applied = true;
    s_pending.push_back( p );
}

void
gameAnalysisProcessBlockedWingInsidePreferenceFollowup( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9 )
    {
        return;
    }
    const int cycle = wm.time().cycle();
    std::vector< PendingFollow >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( cycle <= it->anchor_cycle )
        {
            ++it;
            continue;
        }
        bool done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded
                 && cycle >= it->anchor_cycle + HORIZONS[i] )
            {
                fillSnap( wm, *it, i );
            }
            if ( ! it->horizons[i].recorded )
            {
                done = false;
            }
        }
        if ( done || cycle > it->anchor_cycle + 12
             || ( it->horizons[0].recorded && it->horizons[0].lost_possession ) )
        {
            flushFollow( wm, *it );
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
