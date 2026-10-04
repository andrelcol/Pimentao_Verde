#include "game_analysis_pass_to_9_trap_risk_penalty_log.h"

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

constexpr int HORIZONS[] = { 1, 3, 5, 10, 20 };
constexpr int NUM_HORIZONS = 5;

struct PendingFollow {
    int anchor_cycle = -1;
    int passer_unum = 0;
    double anchor_dist = -1.0;
    PassTo9TrapRiskPenaltyLogInput input;
    struct Snap {
        int cycle = -1;
        bool recorded = false;
        bool p9_kickable = false;
        bool p9_wing_35_60 = false;
        bool trap_confirmed = false;
        bool possession_kept = false;
        bool lost_possession = false;
        bool dist_improved = false;
        bool left_wing = false;
        double p9_dist_to_goal = -1.0;
        double ball_dist_to_goal = -1.0;
        double ball_abs_y = -1.0;
        bool ball_dist_improved = false;
        bool final_third = false;
        bool inside30 = false;
    } horizons[NUM_HORIZONS];
};

std::vector< PendingFollow > s_pending;

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

bool
isWingTrapPos( const rcsc::WorldModel & wm, const rcsc::Vector2D & pos )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, pos );
    if ( dist <= 35.0 || dist > 60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "wing" ) == 0
           || pos.absY() >= 15.0;
}

int
kickableHolder( const rcsc::WorldModel & wm )
{
    if ( wm.self().isKickable() )
    {
        return wm.self().unum();
    }
    const rcsc::Vector2D ball = wm.ball().pos();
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
    w.Key( "did_receiver9_become_kickable" ); w.Bool( s.p9_kickable );
    w.Key( "did_p9_enter_wing_35_60" ); w.Bool( s.p9_wing_35_60 );
    w.Key( "trap_confirmed" ); w.Bool( s.trap_confirmed );
    w.Key( "possession_kept" ); w.Bool( s.possession_kept );
    w.Key( "lost_possession" ); w.Bool( s.lost_possession );
    w.Key( "dist_to_goal_improved" ); w.Bool( s.dist_improved );
    w.Key( "left_wing" ); w.Bool( s.left_wing );
    if ( s.p9_dist_to_goal >= 0.0 )
    {
        w.Key( "p9_dist_to_goal" ); w.Double( s.p9_dist_to_goal );
    }
    if ( s.ball_dist_to_goal >= 0.0 )
    {
        w.Key( "ball_dist_to_goal" ); w.Double( s.ball_dist_to_goal );
    }
    if ( s.ball_abs_y >= 0.0 )
    {
        w.Key( "ball_abs_y" ); w.Double( s.ball_abs_y );
    }
    w.Key( "ball_dist_to_goal_improved" ); w.Bool( s.ball_dist_improved );
    w.Key( "ball_entered_final_third" ); w.Bool( s.final_third );
    w.Key( "ball_entered_inside30" ); w.Bool( s.inside30 );
    w.EndObject();
}

void
writeRuntimeFlags( rapidjson::Writer< rapidjson::StringBuffer > & w )
{
    const ChainActionSetting * cfg = Setting::i()->mChainAction;
    w.Key( "runtime_flags" );
    w.StartObject();
    w.Key( "UsePassTo9TrapRiskPenalty" );
    w.Bool( cfg && cfg->mUsePassTo9TrapRiskPenalty );
    w.Key( "PassTo9TrapRiskPenaltyValue" );
    w.Double( cfg ? cfg->mPassTo9TrapRiskPenaltyValue : 0.0 );
    w.Key( "PassTo9TrapRiskPenaltyMinDistToGoal" );
    w.Double( cfg ? cfg->mPassTo9TrapRiskPenaltyMinDistToGoal : 0.0 );
    w.Key( "PassTo9TrapRiskPenaltyMaxDistToGoal" );
    w.Double( cfg ? cfg->mPassTo9TrapRiskPenaltyMaxDistToGoal : 0.0 );
    w.Key( "PassTo9TrapRiskPenaltyMinTrapRiskScore" );
    w.Double( cfg ? cfg->mPassTo9TrapRiskPenaltyMinTrapRiskScore : 0.0 );
    w.Key( "PassTo9TrapRiskPenaltyRequirePasserUnum" );
    w.Bool( cfg && cfg->mPassTo9TrapRiskPenaltyRequirePasserUnum );
    w.Key( "PassTo9TrapRiskPenaltyPasserUnum" );
    w.Int( cfg ? cfg->mPassTo9TrapRiskPenaltyPasserUnum : 0 );
    w.EndObject();
}

void
flushEvent( const rcsc::WorldModel & wm,
            const PassTo9TrapRiskPenaltyLogInput & in,
            PendingFollow * follow )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "pass_to_9_trap_risk_penalty" );
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "enabled" ); w.Bool( in.enabled );
    w.Key( "applied" ); w.Bool( in.applied );
    w.Key( "skip_reason" ); w.String( in.skip_reason ? in.skip_reason : "" );
    w.Key( "passer_unum" ); w.Int( in.passer_unum );
    w.Key( "receiver_unum" ); w.Int( in.receiver_unum );
    w.Key( "selected_before_action" ); w.String( in.selected_before_action ? in.selected_before_action : "" );
    w.Key( "selected_before_receiver" ); w.Int( in.selected_before_receiver );
    w.Key( "selected_after_action" ); w.String( in.selected_after_action ? in.selected_after_action : "" );
    w.Key( "selected_after_receiver" ); w.Int( in.selected_after_receiver );
    if ( in.pass9_target.isValid() ) writeVec2( w, "pass9_target", in.pass9_target );
    w.Key( "pass9_score_before" ); w.Double( in.pass9_score_before );
    w.Key( "pass9_score_after" ); w.Double( in.pass9_score_after );
    w.Key( "penalty_value" ); w.Double( in.penalty_value );
    w.Key( "target_lane" ); w.String( in.target_lane ? in.target_lane : "" );
    w.Key( "target_dist_to_goal" ); w.Double( in.target_dist_to_goal );
    w.Key( "target_abs_y" ); w.Double( in.target_abs_y );
    w.Key( "trap_risk_score" ); w.Double( in.trap_risk_score );
    w.Key( "has_safe_alternative" ); w.Bool( in.has_safe_alternative );
    w.Key( "best_safe_alternative_category" );
    w.String( in.best_safe_alternative_category ? in.best_safe_alternative_category : "" );
    w.Key( "best_safe_alternative_receiver" ); w.Int( in.best_safe_alternative_receiver );
    w.Key( "best_safe_alternative_score" ); w.Double( in.best_safe_alternative_score );
    if ( in.best_safe_alternative_target.isValid() )
    {
        writeVec2( w, "best_safe_alternative_target", in.best_safe_alternative_target );
    }
    w.Key( "best_safe_alternative_lane" );
    w.String( in.best_safe_alternative_lane ? in.best_safe_alternative_lane : "" );
    w.Key( "best_safe_alternative_dist_to_goal" );
    w.Double( in.best_safe_alternative_dist_to_goal );
    w.Key( "best_safe_alternative_abs_y" ); w.Double( in.best_safe_alternative_abs_y );
    w.Key( "score_gap_before" ); w.Double( in.score_gap_before );
    w.Key( "score_gap_after" ); w.Double( in.score_gap_after );
    w.Key( "action_changed" ); w.Bool( in.action_changed );
    w.Key( "changed_to_category" );
    w.String( in.changed_to_category ? in.changed_to_category : "" );
    writeRuntimeFlags( w );
    if ( follow )
    {
        writeHorizon( w, "followup_after_1", follow->horizons[0] );
        writeHorizon( w, "followup_after_3", follow->horizons[1] );
        writeHorizon( w, "followup_after_5", follow->horizons[2] );
        writeHorizon( w, "followup_after_10", follow->horizons[3] );
        writeHorizon( w, "followup_after_20", follow->horizons[4] );
    }
    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisLogPassTo9TrapRiskPenalty( const rcsc::WorldModel & wm,
                                       const PassTo9TrapRiskPenaltyLogInput & input )
{
    if ( ! diagReady( wm ) )
    {
        return;
    }
    flushEvent( wm, input, 0 );
}

void
gameAnalysisRegisterPassTo9TrapRiskPenaltyFollowup( const rcsc::WorldModel & wm,
                                                    const PassTo9TrapRiskPenaltyLogInput & input )
{
    if ( ! diagReady( wm ) )
    {
        return;
    }
    PendingFollow p;
    p.anchor_cycle = wm.time().cycle();
    p.passer_unum = wm.self().unum();
    p.anchor_dist = input.target_dist_to_goal;
    p.input = input;
    for ( int i = 0; i < NUM_HORIZONS; ++i )
    {
        p.horizons[i].cycle = -1;
    }
    s_pending.push_back( p );
    if ( s_pending.size() > 64 )
    {
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessPassTo9TrapRiskPenaltyFollowup( const rcsc::WorldModel & wm )
{
    if ( ! diagReady( wm ) )
    {
        return;
    }
    const int cycle = wm.time().cycle();
    const int self = wm.self().unum();
    std::vector< PendingFollow >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( it->passer_unum != self )
        {
            ++it;
            continue;
        }
        const int age = cycle - it->anchor_cycle;
        bool done = false;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( it->horizons[i].recorded || age < HORIZONS[i] )
            {
                continue;
            }
            PendingFollow::Snap & snap = it->horizons[i];
            snap.recorded = true;
            snap.cycle = cycle;
            const int holder = kickableHolder( wm );
            snap.possession_kept = ( holder > 0 );
            snap.lost_possession = ! snap.possession_kept;
            const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
            snap.p9_kickable = ( holder == 9 );
            rcsc::Vector2D p9_pos = snap.p9_kickable && p9 ? p9->pos()
                : ( p9 && p9->unum() == 9 ? p9->pos() : wm.ball().pos() );
            if ( p9_pos.isValid() )
            {
                snap.p9_dist_to_goal = gameAnalysisDistToGoal( wm, p9_pos );
                snap.p9_wing_35_60 = isWingTrapPos( wm, p9_pos );
                snap.left_wing = std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) != 0;
                snap.dist_improved = ( snap.p9_dist_to_goal > 0.0
                                       && snap.p9_dist_to_goal < it->anchor_dist - 0.5 );
            }
            snap.trap_confirmed = snap.p9_wing_35_60 && snap.p9_kickable;
            const rcsc::Vector2D ball = wm.ball().pos();
            if ( ball.isValid() )
            {
                snap.ball_dist_to_goal = gameAnalysisDistToGoal( wm, ball );
                snap.ball_abs_y = ball.absY();
                if ( it->anchor_dist > 0.0 && snap.ball_dist_to_goal > 0.0 )
                {
                    snap.ball_dist_improved
                        = snap.ball_dist_to_goal < it->anchor_dist - 0.5;
                }
                snap.final_third = ( snap.ball_dist_to_goal > 0.0
                                     && snap.ball_dist_to_goal <= 35.0 );
                snap.inside30 = ( snap.ball_dist_to_goal > 0.0
                                  && snap.ball_dist_to_goal <= 30.0 );
            }
            if ( i == NUM_HORIZONS - 1 )
            {
                done = true;
            }
        }
        if ( done )
        {
            flushEvent( wm, it->input, &( *it ) );
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
