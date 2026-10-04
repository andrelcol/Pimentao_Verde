#include "game_analysis_p9_wing_trap_dribble_penalty_log.h"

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
    P9WingTrapDribblePenaltyLogInput input;
    struct Snap {
        int cycle = -1;
        bool recorded = false;
        bool possession_kept = false;
        bool lost = false;
        bool trap = false;
        bool stagnant = false;
        bool ball_wing = false;
        bool ball_center_hs = false;
        bool final_third = false;
        bool inside30 = false;
        bool shoot = false;
        bool p9_carrier = false;
        int target_points_tested = 0;
        int courses_pushed = 0;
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
    w.Key( "possession_kept" ); w.Bool( s.possession_kept );
    w.Key( "lost" ); w.Bool( s.lost );
    w.Key( "trap" ); w.Bool( s.trap );
    w.Key( "stagnant" ); w.Bool( s.stagnant );
    w.Key( "ball_wing" ); w.Bool( s.ball_wing );
    w.Key( "ball_half_space_or_center" ); w.Bool( s.ball_center_hs );
    w.Key( "final_third" ); w.Bool( s.final_third );
    w.Key( "inside30" ); w.Bool( s.inside30 );
    w.Key( "shoot" ); w.Bool( s.shoot );
    w.Key( "p9_carrier" ); w.Bool( s.p9_carrier );
    w.Key( "target_points_tested" ); w.Int( s.target_points_tested );
    w.Key( "courses_pushed" ); w.Int( s.courses_pushed );
    w.EndObject();
}

void
writeRuntimeFlags( rapidjson::Writer< rapidjson::StringBuffer > & w )
{
    const ChainActionSetting * cfg = Setting::i()->mChainAction;
    w.Key( "runtime_flags" );
    w.StartObject();
    w.Key( "UseP9WingTrapDribblePenalty" );
    w.Bool( cfg && cfg->mUseP9WingTrapDribblePenalty );
    w.Key( "P9WingTrapDribblePenaltyValue" );
    w.Double( cfg ? cfg->mP9WingTrapDribblePenaltyValue : 0.0 );
    w.Key( "P9WingTrapDribblePenaltyMaxValue" );
    w.Double( cfg ? cfg->mP9WingTrapDribblePenaltyMaxValue : 0.0 );
    w.EndObject();
}

void
flushEvent( const rcsc::WorldModel & wm,
            const P9WingTrapDribblePenaltyLogInput & in,
            PendingFollow * follow )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "p9_wing_trap_dribble_penalty_audit" );
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "unum" ); w.Int( wm.self().unum() );
    w.Key( "enabled" ); w.Bool( in.enabled );
    w.Key( "eligible" ); w.Bool( in.eligible );
    w.Key( "skip_reason" ); w.String( in.skip_reason ? in.skip_reason : "" );
    if ( in.p9_pos.isValid() ) writeVec2( w, "p9_pos", in.p9_pos );
    if ( in.ball_pos.isValid() ) writeVec2( w, "ball_pos", in.ball_pos );
    w.Key( "selected_before" ); w.String( in.selected_before ? in.selected_before : "" );
    w.Key( "selected_after" ); w.String( in.selected_after ? in.selected_after : "" );
    w.Key( "candidate_type" ); w.String( in.candidate_type ? in.candidate_type : "" );
    w.Key( "candidate_lane" ); w.String( in.candidate_lane ? in.candidate_lane : "" );
    if ( in.candidate_target.isValid() ) writeVec2( w, "candidate_target", in.candidate_target );
    w.Key( "candidate_score_before" ); w.Double( in.candidate_score_before );
    w.Key( "candidate_score_after" ); w.Double( in.candidate_score_after );
    w.Key( "penalty_applied" ); w.Bool( in.penalty_applied );
    w.Key( "penalty_value" ); w.Double( in.penalty_value );
    w.Key( "trap_risk" ); w.Double( in.trap_risk );
    w.Key( "repeated_wing_dribble" ); w.Bool( in.repeated_wing_dribble );
    w.Key( "pressure_bonus_applied" ); w.Bool( in.pressure_bonus_applied );
    w.Key( "no_safe_forward_support" ); w.Bool( in.no_safe_forward_support );
    w.Key( "no_terminal_shoot" ); w.Bool( in.no_terminal_shoot );
    w.Key( "reduces_abs_y" ); w.Bool( in.reduces_abs_y );
    w.Key( "enters_half_space" ); w.Bool( in.enters_half_space );
    w.Key( "enters_center" ); w.Bool( in.enters_center );
    w.Key( "enters_inside30" ); w.Bool( in.enters_inside30 );
    w.Key( "alternative_candidate_type" );
    w.String( in.alternative_candidate_type ? in.alternative_candidate_type : "" );
    if ( in.alternative_target.isValid() ) writeVec2( w, "alternative_target", in.alternative_target );
    w.Key( "alternative_score_before" ); w.Double( in.alternative_score_before );
    w.Key( "alternative_score_after" ); w.Double( in.alternative_score_after );
    w.Key( "flipped" ); w.Bool( in.flipped );
    w.Key( "flip_from" ); w.String( in.flip_from ? in.flip_from : "" );
    w.Key( "flip_to" ); w.String( in.flip_to ? in.flip_to : "" );
    w.Key( "score_gap_before" ); w.Double( in.score_gap_before );
    w.Key( "score_gap_after" ); w.Double( in.score_gap_after );
    writeRuntimeFlags( w );
    if ( follow )
    {
        writeHorizon( w, "followup_after_1", follow->horizons[0] );
        writeHorizon( w, "followup_after_3", follow->horizons[1] );
        writeHorizon( w, "followup_after_5", follow->horizons[2] );
        writeHorizon( w, "followup_after_10", follow->horizons[3] );
    }
    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

int
ballCarrierUnum( const rcsc::WorldModel & wm )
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

} // namespace

void
gameAnalysisLogP9WingTrapDribblePenalty( const rcsc::WorldModel & wm,
                                         const P9WingTrapDribblePenaltyLogInput & input )
{
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    if ( ! input.eligible && ! input.penalty_applied && ! input.flipped )
    {
        return;
    }
    flushEvent( wm, input, 0 );
}

void
gameAnalysisRegisterP9WingTrapDribblePenaltyFollowup( const rcsc::WorldModel & wm,
                                                      const P9WingTrapDribblePenaltyLogInput & input )
{
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    PendingFollow p;
    p.anchor_cycle = wm.time().cycle();
    p.anchor_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
    p.input = input;
    s_pending.push_back( p );
    if ( s_pending.size() > 64 )
    {
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessP9WingTrapDribblePenaltyFollowup( const rcsc::WorldModel & wm )
{
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    const int cycle = wm.time().cycle();
    std::vector< PendingFollow >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        const int age = cycle - it->anchor_cycle;
        bool done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( it->horizons[i].recorded || age < HORIZONS[i] )
            {
                if ( age >= HORIZONS[i] && ! it->horizons[i].recorded )
                {
                    PendingFollow::Snap & s = it->horizons[i];
                    s.recorded = true;
                    s.cycle = cycle;
                    const int carrier = ballCarrierUnum( wm );
                    const rcsc::Vector2D ball = wm.ball().pos();
                    const double dist = gameAnalysisDistToGoal( wm, ball );
                    const char * lane = gameAnalysisAttackLaneFromPos( ball );
                    s.p9_carrier = carrier == 9;
                    s.possession_kept = carrier == 9;
                    s.lost = carrier != 0 && carrier != 9;
                    s.ball_wing = lane && std::strcmp( lane, "wing" ) == 0;
                    s.ball_center_hs = lane
                        && ( std::strcmp( lane, "center" ) == 0
                             || std::strcmp( lane, "half_space" ) == 0 );
                    s.stagnant = std::fabs( dist - it->anchor_dist ) < 1.0;
                    s.trap = s.ball_wing && ! s.stagnant && dist > it->anchor_dist - 1.0;
                    s.final_third = ball.x > 36.0;
                    s.inside30 = dist <= 30.0;
                }
                if ( ! it->horizons[i].recorded )
                {
                    done = false;
                }
            }
        }
        if ( done )
        {
            flushEvent( wm, it->input, & ( *it ) );
            it = s_pending.erase( it );
        }
        else if ( age > HORIZONS[NUM_HORIZONS - 1] + 2 )
        {
            flushEvent( wm, it->input, & ( *it ) );
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
