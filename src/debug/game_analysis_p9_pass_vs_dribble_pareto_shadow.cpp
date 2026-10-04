#include "game_analysis_p9_pass_vs_dribble_pareto_shadow.h"
#include "p9_pass_vs_dribble_pareto_common.h"

#include "game_analysis_logger.h"
#include "game_analysis_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>
#include <rcsc/player/abstract_player_object.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <string>
#include <vector>

namespace {

bool
envTrue( const char * name )
{
    const char * v = std::getenv( name );
    if ( ! v || ! v[0] )
    {
        return false;
    }
    return std::strcmp( v, "1" ) == 0
           || std::strcmp( v, "true" ) == 0
           || std::strcmp( v, "TRUE" ) == 0
           || std::strcmp( v, "yes" ) == 0
           || std::strcmp( v, "on" ) == 0;
}

bool
shadowEnabled()
{
    if ( envTrue( "PV_LOG_P9_PASS_VS_DRIBBLE_PARETO_SHADOW" ) )
    {
        return true;
    }
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mLogP9PassVsDribbleParetoShadow;
}

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && shadowEnabled()
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

double
sideSign( const rcsc::WorldModel & wm )
{
    return ( wm.ourSide() == rcsc::LEFT ? 1.0 : -1.0 );
}

rcsc::Vector2D
toAttack( const rcsc::WorldModel & wm, const rcsc::Vector2D & p )
{
    if ( ! p.isValid() )
    {
        return p;
    }
    const double s = sideSign( wm );
    return rcsc::Vector2D( s * p.x, s * p.y );
}

rcsc::Vector2D
velToAttack( const rcsc::WorldModel & wm, const rcsc::Vector2D & v )
{
    if ( ! v.isValid() )
    {
        return rcsc::Vector2D( 0.0, 0.0 );
    }
    const double s = sideSign( wm );
    return rcsc::Vector2D( s * v.x, s * v.y );
}

const char *
classifyShapeSimple( const rcsc::WorldModel & wm,
                     const rcsc::Vector2D & ball_a )
{
    // Frozen thresholds from DEFENSIVE_SHAPE_CLASSIFIER_V1 (same as Finalists probe).
    std::vector< double > xs;
    for ( const rcsc::AbstractPlayerObject * o : wm.theirPlayers() )
    {
        if ( ! o || ! o->pos().isValid() || o->goalie() || o->isGhost() )
        {
            continue;
        }
        const rcsc::Vector2D a = toAttack( wm, o->pos() );
        xs.push_back( a.x );
    }
    if ( xs.size() < 6 )
    {
        return "UNCLASSIFIED";
    }
    std::sort( xs.begin(), xs.end(), std::greater< double >() );
    std::vector< double > back4( xs.begin(), xs.begin() + 4 );
    std::sort( back4.begin(), back4.end() );
    const double med = 0.5 * ( back4[1] + back4[2] );
    double mean = 0.0;
    for ( double x : back4 ) mean += x;
    mean /= 4.0;
    double var = 0.0;
    for ( double x : back4 ) var += ( x - mean ) * ( x - mean );
    const double disp = std::sqrt( var / 4.0 );
    int between = 0;
    for ( double x : xs )
    {
        if ( ball_a.x <= x && x <= 52.5 )
        {
            ++between;
        }
    }
    if ( med <= 9.0 && disp <= 2.0 && between >= 4 )
    {
        return "HIGH_COMPACT_LINE";
    }
    if ( med > 28.0 )
    {
        return "DEEP_BLOCK";
    }
    if ( 18.0 < med && med <= 28.0 && disp <= 3.0 )
    {
        return "LOW_WALL";
    }
    if ( 9.0 < med && med <= 18.0 )
    {
        return "MID_BLOCK";
    }
    return "UNCLASSIFIED";
}

const char *
routeType( const CooperativeAction & action )
{
    if ( action.category() == CooperativeAction::Dribble )
    {
        return "DRIBBLE";
    }
    if ( action.category() != CooperativeAction::Pass )
    {
        return "OTHER";
    }
    const char * d = action.description() ? action.description() : "";
    if ( std::strstr( d, "hrough" ) || std::strstr( d, "THROUGH" ) )
    {
        return "THROUGH_PASS";
    }
    if ( std::strstr( d, "ead" ) || std::strstr( d, "LEAD" ) || std::strstr( d, "strictLead" ) )
    {
        return "LEAD_PASS";
    }
    if ( std::strstr( d, "irect" ) || std::strstr( d, "DIRECT" ) )
    {
        return "DIRECT_PASS";
    }
    // lead if target far from receiver current
    return "LEAD_PASS";
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    if ( v.isValid() )
    {
        w.Key( "x" ); w.Double( v.x );
        w.Key( "y" ); w.Double( v.y );
    }
    else
    {
        w.Key( "x" ); w.Null();
        w.Key( "y" ); w.Null();
    }
    w.EndObject();
}

void
writeMetrics( rapidjson::Writer< rapidjson::StringBuffer > & w,
              const char * key,
              const pv_pareto::ActionMetrics & m )
{
    w.Key( key );
    w.StartObject();
    w.Key( "progress_x" ); w.Double( m.progress_x );
    w.Key( "pressure_reserve" ); w.Double( m.pressure_reserve );
    w.Key( "bypassed_opponents" ); w.Int( m.bypassed_opponents );
    w.Key( "completion_cycles" ); w.Int( m.completion_cycles );
    w.Key( "distance" ); w.Double( m.distance );
    w.Key( "observable" ); w.Bool( m.observable );
    w.EndObject();
}

} // namespace

void
gameAnalysisLogP9PassVsDribbleParetoShadow(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    // Flag false → zero evaluation, zero events, zero mutation.
    if ( ! shadowEnabled() )
    {
        return;
    }
    if ( ! diagReady( wm )
         || wm.gameMode().type() != rcsc::GameMode::PlayOn
         || ! wm.self().isKickable()
         || ! wm.ball().pos().isValid() )
    {
        return;
    }

    const int carrier = wm.self().unum();
    if ( carrier != 9 )
    {
        return;
    }

    const bool selected_dribble
        = selected_action
          && ( std::strcmp( selected_action, "dribble" ) == 0
               || std::strcmp( selected_action, "DRIBBLE" ) == 0 );

    const rcsc::Vector2D ball_a = toAttack( wm, wm.ball().pos() );

    // Selected dribble action from chain first action when category matches.
    const CooperativeAction * dribble_act = nullptr;
    if ( graph.bestChainLength() > 0 )
    {
        const CooperativeAction & first = graph.getFirstAction();
        if ( first.category() == CooperativeAction::Dribble )
        {
            dribble_act = &first;
        }
    }

    // Best accepted central/half-space forward pass from first-step candidates.
    std::vector< ActionChainFirstStepCandidate > cands = graph.firstStepCandidates();
    std::sort( cands.begin(), cands.end(),
               []( const ActionChainFirstStepCandidate & a,
                   const ActionChainFirstStepCandidate & b ) {
                   return a.evaluation > b.evaluation;
               } );

    const ActionChainFirstStepCandidate * best_pass = nullptr;
    int pass_rank = -1;
    int dribble_rank = -1;
    int rank = 0;
    for ( const ActionChainFirstStepCandidate & row : cands )
    {
        ++rank;
        const CooperativeAction & action = row.pair.action();
        if ( action.category() == CooperativeAction::Dribble
             && dribble_act
             && action.targetPoint().equals( dribble_act->targetPoint() )
             && dribble_rank < 0 )
        {
            dribble_rank = rank;
        }
        if ( action.category() != CooperativeAction::Pass )
        {
            continue;
        }
        const bool accepted = action.safeWithNoise() && action.danger() <= 0;
        if ( ! accepted || ! action.targetPoint().isValid() )
        {
            continue;
        }
        const rcsc::Vector2D tgt_a = toAttack( wm, action.targetPoint() );
        const double dx = tgt_a.x - ball_a.x;
        const char * corr = pv_pareto::corridorFromAbsY( std::fabs( tgt_a.y ) );
        if ( ! pv_pareto::isForwardDx( dx ) )
        {
            continue;
        }
        if ( std::strcmp( corr, "CENTER" ) != 0 && std::strcmp( corr, "HALF_SPACE" ) != 0 )
        {
            continue;
        }
        if ( ! best_pass || row.evaluation > best_pass->evaluation )
        {
            best_pass = &row;
            pass_rank = rank;
        }
    }

    pv_pareto::ComparatorInput in;
    in.carrier_unum = carrier;
    in.selected_is_dribble = selected_dribble && dribble_act != nullptr;
    in.ball_x = ball_a.x;
    in.ball_y = ball_a.y;
    in.shape = classifyShapeSimple( wm, ball_a );

    // Opponents
    int n_opp = 0;
    for ( const rcsc::AbstractPlayerObject * o : wm.theirPlayers() )
    {
        if ( n_opp >= pv_pareto::kMaxOpponents )
        {
            break;
        }
        if ( ! o || ! o->pos().isValid() )
        {
            continue;
        }
        const rcsc::Vector2D pa = toAttack( wm, o->pos() );
        const rcsc::Vector2D va = velToAttack( wm, o->vel() );
        in.opponents[n_opp].x = pa.x;
        in.opponents[n_opp].y = pa.y;
        in.opponents[n_opp].vx = va.x;
        in.opponents[n_opp].vy = va.y;
        in.opponents[n_opp].valid = true;
        in.opponents[n_opp].ghost = o->isGhost();
        ++n_opp;
    }
    in.n_opponents = n_opp;

    bool action_replayable = false;
    if ( dribble_act && dribble_act->targetPoint().isValid() )
    {
        const rcsc::Vector2D end_a = toAttack( wm, dribble_act->targetPoint() );
        in.dribble.ball_x = end_a.x;
        in.dribble.ball_y = end_a.y;
        in.dribble.completion_cycles = std::max( 0, dribble_act->durationStep() );
        in.dribble.observable = true;
        in.dribble_eval = 0.0;
        in.dribble_rank = dribble_rank;
        // Prefer evaluation from candidate list
        for ( const ActionChainFirstStepCandidate & row : cands )
        {
            const CooperativeAction & a = row.pair.action();
            if ( a.category() == CooperativeAction::Dribble
                 && a.targetPoint().equals( dribble_act->targetPoint() ) )
            {
                in.dribble_eval = row.evaluation;
                break;
            }
        }
    }

    if ( best_pass )
    {
        const CooperativeAction & pass = best_pass->pair.action();
        const rcsc::Vector2D tgt_a = toAttack( wm, pass.targetPoint() );
        in.has_central_pass = true;
        in.pass_accepted = pass.safeWithNoise() && pass.danger() <= 0;
        in.pass_valid_same_cycle = true;
        in.pass_forward = pv_pareto::isForwardDx( tgt_a.x - ball_a.x );
        in.corridor = pv_pareto::corridorFromAbsY( std::fabs( tgt_a.y ) );
        in.pass_central_or_half
            = ( std::strcmp( in.corridor, "CENTER" ) == 0
                || std::strcmp( in.corridor, "HALF_SPACE" ) == 0 );
        in.receiver_unum = pass.targetPlayerUnum();
        const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( in.receiver_unum );
        in.receiver_valid = recv && recv->pos().isValid();
        in.receiver_ghost = recv ? recv->isGhost() : true;
        in.pass_type = routeType( pass );
        in.pass.ball_x = tgt_a.x;
        in.pass.ball_y = tgt_a.y;
        in.pass.completion_cycles = std::max( 0, pass.durationStep() );
        in.pass.observable = pass.targetPoint().isValid();
        in.pass_eval = best_pass->evaluation;
        in.pass_rank = pass_rank;
        // Replayability: production Pass fields present
        action_replayable
            = pass.targetPoint().isValid()
              && pass.targetPlayerUnum() >= 1
              && pass.firstBallSpeed() > 0.0
              && pass.durationStep() >= 0
              && pass.description() != nullptr;
    }

    const pv_pareto::ComparatorOutput result = pv_pareto::evaluateP0( in );

    // Event type labels for counters
    const char * event_tag = "PARETO_SHADOW_EVALUATED";
    if ( ! result.eligible && std::strcmp( result.reason, "METRIC_NOT_OBSERVABLE" ) == 0 )
    {
        event_tag = "PARETO_NOT_OBSERVABLE";
    }
    else if ( std::strcmp( result.decision, "PASS_PREFERRED" ) == 0 )
    {
        event_tag = "PARETO_PASS_PREFERRED";
    }
    else if ( result.eligible )
    {
        event_tag = "PARETO_DRIBBLE_RETAINED";
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_pass_vs_dribble_pareto_shadow_v1" );
    writer.Key( "label" );
    writer.String( "SHADOW_ONLY" );
    writer.Key( "event_tag" );
    writer.String( event_tag );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "playmode" );
    writer.String( "play_on" );
    writer.Key( "side" );
    writer.String( wm.ourSide() == rcsc::LEFT ? "l" : "r" );
    writer.Key( "carrier" );
    writer.Int( carrier );
    writer.Key( "possession_id" );
    {
        char pid[64];
        std::snprintf( pid, sizeof( pid ), "%d|%ld",
                       carrier,
                       static_cast< long >( wm.time().cycle() ) );
        writer.String( pid );
    }
    writer.Key( "selected_action" );
    writer.String( selected_action ? selected_action : "" );
    writer.Key( "eligible" );
    writer.Bool( result.eligible );
    writer.Key( "decision" );
    writer.String( result.decision );
    writer.Key( "reason" );
    writer.String( result.reason );
    writer.Key( "PARETO_APPLIED" );
    writer.Int( 0 );
    writer.Key( "action_replayable" );
    writer.Bool( action_replayable );
    if ( ! action_replayable && best_pass )
    {
        writer.Key( "action_replayable_status" );
        writer.String( "P9_PASS_COMPARATOR_ACTION_NOT_REPLAYABLE" );
    }
    writer.Key( "receiver" );
    writer.Int( result.receiver );
    writer.Key( "pass_type" );
    writer.String( result.pass_type );
    writer.Key( "corridor" );
    writer.String( in.corridor ? in.corridor : "NOT_OBSERVABLE" );
    writer.Key( "shape" );
    writer.String( result.shape );
    writeVec2( writer, "ball_pos_attack", ball_a );
    if ( dribble_act )
    {
        writeVec2( writer, "dribble_target_attack", toAttack( wm, dribble_act->targetPoint() ) );
        writer.Key( "dribble_duration_step" );
        writer.Int( dribble_act->durationStep() );
        writer.Key( "dribble_description" );
        writer.String( dribble_act->description() ? dribble_act->description() : "" );
        writer.Key( "dribble_dash_count" );
        writer.Int( dribble_act->dashCount() );
        writer.Key( "dribble_kick_count" );
        writer.Int( dribble_act->kickCount() );
        writer.Key( "dribble_first_speed" );
        writer.Double( dribble_act->firstBallSpeed() );
        writer.Key( "dribble_rank" );
        writer.Int( in.dribble_rank );
        writer.Key( "dribble_eval" );
        writer.Double( in.dribble_eval );
        writer.Key( "dribble_module" );
        writer.String( "ActionChainGraph/Bhv_NormalDribble" );
    }
    if ( best_pass )
    {
        const CooperativeAction & pass = best_pass->pair.action();
        writeVec2( writer, "pass_target_attack", toAttack( wm, pass.targetPoint() ) );
        writer.Key( "pass_duration_step" );
        writer.Int( pass.durationStep() );
        writer.Key( "pass_first_speed" );
        writer.Double( pass.firstBallSpeed() );
        writer.Key( "pass_description" );
        writer.String( pass.description() ? pass.description() : "" );
        writer.Key( "pass_rank" );
        writer.Int( in.pass_rank );
        writer.Key( "pass_eval" );
        writer.Double( in.pass_eval );
        writer.Key( "pass_safe_with_noise" );
        writer.Bool( pass.safeWithNoise() );
        writer.Key( "pass_danger" );
        writer.Int( pass.danger() );
        writer.Key( "pass_accepted" );
        writer.Bool( in.pass_accepted );
    }
    writeMetrics( writer, "dribble_metrics", result.dribble );
    writeMetrics( writer, "pass_metrics", result.pass );
    writer.Key( "strict_improvement_dimensions" );
    writer.StartArray();
    if ( result.strict_progress ) writer.String( "progress_x" );
    if ( result.strict_pressure ) writer.String( "pressure_reserve" );
    if ( result.strict_bypass ) writer.String( "bypassed_opponents" );
    writer.EndArray();
    writer.Key( "secondary" );
    writer.StartObject();
    writer.Key( "P1_PROGRESS_ONLY" ); writer.Bool( result.p1_progress_only );
    writer.Key( "P2_PRESSURE_RELIEF_ONLY" ); writer.Bool( result.p2_pressure_relief_only );
    writer.Key( "P3_LINE_BREAK_ONLY" ); writer.Bool( result.p3_line_break_only );
    writer.EndObject();
    writer.Key( "compute_time_ns" );
    writer.Int64( result.compute_time_ns );
    writer.Key( "n_opponents_used" );
    writer.Int( in.n_opponents );
    writer.Key( "final_body_action" );
    writer.String( selected_action ? selected_action : "" );
    writer.Key( "mutation" );
    writer.StartObject();
    writer.Key( "body" ); writer.Bool( false );
    writer.Key( "neck" ); writer.Bool( false );
    writer.Key( "view" ); writer.Bool( false );
    writer.Key( "candidate_order" ); writer.Bool( false );
    writer.Key( "action_object_touched" ); writer.Bool( false );
    writer.EndObject();
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}
