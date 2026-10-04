#include "game_analysis_wing_blocked_corridor_exit_audit.h"

#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../chain_action/simple_pass_checker_diagnostic.h"
#include "../chain_action/strict_check_pass_generator.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/geom/line_2d.h>
#include <rcsc/player/player_object.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;
constexpr double MARK_SAFE = 5.0;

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
eligibleCarrier( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9
         || ! wm.self().isKickable()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( dist <= 35.0 || dist > 60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0;
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

double
nearestOpponent( const rcsc::WorldModel & wm,
                 const rcsc::Vector2D & point,
                 int * unum_out )
{
    double best = -1.0;
    int best_u = 0;
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
        if ( ! opp || opp->unum() < 1 )
        {
            continue;
        }
        const double d = opp->pos().dist( point );
        if ( best < 0.0 || d < best )
        {
            best = d;
            best_u = u;
        }
    }
    if ( unum_out )
    {
        *unum_out = best_u;
    }
    return best;
}

bool
isSafePass( const CooperativeAction & action )
{
    return ( action.category() == CooperativeAction::Pass
             && action.safeWithNoise()
             && action.danger() <= 0
             && action.M_generator_opp_minus_ball_step >= 1 );
}

bool
hasSafeProgressivePassTo1011( const rcsc::WorldModel & wm,
                                const ActionChainGraph & graph )
{
    const double self_x = wm.self().pos().x;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafePass( action ) )
        {
            continue;
        }
        const int recv = action.targetPlayerUnum();
        if ( recv != 10 && recv != 11 )
        {
            continue;
        }
        if ( action.targetPoint().x > self_x + 0.5 )
        {
            return true;
        }
    }
    return false;
}

bool
isCorridorBlocked( const rcsc::WorldModel & wm,
                   const ActionChainGraph & graph )
{
    return ! hasSafeProgressivePassTo1011( wm, graph );
}

const char *
dribbleDirection( const rcsc::WorldModel & wm,
                  const rcsc::Vector2D & target )
{
    const rcsc::Vector2D self = wm.self().pos();
    const double dx = target.x - self.x;
    const double dy = std::fabs( target.y ) - std::fabs( self.y );
    if ( dx < -0.5 )
    {
        return "backward";
    }
    if ( dy < -0.4 && dx < 1.0 )
    {
        return "toward_center";
    }
    if ( dx > 0.5 && std::fabs( dy ) < 0.5 )
    {
        return "toward_goal";
    }
    if ( std::fabs( target.y - self.y ) > 0.5 && std::fabs( dx ) < 1.0 )
    {
        return "line";
    }
    return "mixed";
}

const char *
passDirection( const rcsc::WorldModel & wm,
               const CooperativeAction & action )
{
    const double self_x = wm.self().pos().x;
    const double self_y = wm.self().pos().y;
    const rcsc::Vector2D target = action.targetPoint();
    const int recv = action.targetPlayerUnum();
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() == recv && tm->pos().isValid() )
    {
        if ( self_y * tm->pos().y < 0.0 && std::fabs( tm->pos().y ) > 12.0 )
        {
            return "switch";
        }
    }
    if ( target.x < self_x - 1.0 )
    {
        return "backward";
    }
    if ( target.x > self_x + 0.5 )
    {
        return "forward";
    }
    return "lateral";
}

struct AltOptions {
    bool safe_recycle = false;
    bool switch_pass = false;
    bool pass_5678 = false;
    bool dribble_inside = false;
    bool dribble_line = false;
    bool short_pocket_pass = false;
};

void
scanAlternatives( const rcsc::WorldModel & wm,
                  const ActionChainGraph & graph,
                  AltOptions & out )
{
    const rcsc::Vector2D self = wm.self().pos();
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass && isSafePass( action ) )
        {
            const int recv = action.targetPlayerUnum();
            const rcsc::Vector2D target = action.targetPoint();
            if ( target.x < self.x - 1.0 )
            {
                out.safe_recycle = true;
            }
            if ( recv >= 5 && recv <= 8 )
            {
                out.pass_5678 = true;
            }
            const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
            if ( tm && tm->unum() == recv
                 && self.y * tm->pos().y < 0.0
                 && std::fabs( tm->pos().y ) > 12.0 )
            {
                out.switch_pass = true;
            }
            if ( ( recv == 10 || recv == 11 )
                 && target.x < self.x + 0.5
                 && target.x > self.x - 4.0 )
            {
                out.short_pocket_pass = true;
            }
        }
        if ( action.category() == CooperativeAction::Dribble
             && action.targetPoint().isValid() )
        {
            const rcsc::Vector2D t = action.targetPoint();
            if ( t.absY() < self.absY() - 0.5
                 && nearestOpponent( wm, t, 0 ) >= MARK_SAFE )
            {
                out.dribble_inside = true;
            }
            if ( t.x > self.x + 0.5
                 && std::fabs( t.y - self.y ) < 1.5 )
            {
                out.dribble_line = true;
            }
        }
    }
}

struct HorizonSnap {
    int horizon = 0;
    int cycle = -1;
    bool recorded = false;
    bool p9_kickable = false;
    int ball_holder_unum = 0;
    double ball_dist_to_goal = -1.0;
    double ball_abs_y = -1.0;
    const char * ball_lane = "unknown";
    bool dist_improved = false;
    bool abs_y_improved = false;
    bool left_wing = false;
    bool lost_possession = false;
    bool bucket_35_45 = false;
    bool bucket_30_35 = false;
    bool bucket_17_30 = false;
};

struct PendingExit {
    int anchor_cycle = -1;
    rcsc::Vector2D anchor_self_pos;
    rcsc::Vector2D anchor_ball_pos;
    double anchor_dist_to_goal = -1.0;
    double anchor_ball_dist = -1.0;
    double anchor_abs_y = -1.0;
    char selected_action[24];
    rcsc::Vector2D selected_target;
    int selected_receiver = 0;
    char selected_direction[24];
    double selected_score = -1.0e10;
    double delta_x = 0.0;
    double delta_abs_y = 0.0;
    double delta_dist_to_goal = 0.0;
    int nearest_opponent_unum = 0;
    double nearest_opponent_dist = -1.0;
    int dominant_blocker_unum = 0;
    rcsc::Vector2D dominant_blocker_pos;
    double blocker_dist_segment = -1.0;
    double blocker_projection = -1.0;
    AltOptions alts;
    HorizonSnap horizons[NUM_HORIZONS];
};

std::vector< PendingExit > s_pending;

int
ourKickableHolderUnum( const rcsc::WorldModel & wm )
{
    const double kickable = rcsc::ServerParam::i().defaultKickableArea() * 0.95;
    const rcsc::Vector2D ball = wm.ball().pos();
    if ( ! ball.isValid() )
    {
        return 0;
    }
    if ( wm.self().isKickable() )
    {
        return wm.self().unum();
    }
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( tm && tm->unum() == u && tm->pos().isValid()
             && ball.dist( tm->pos() ) < kickable )
        {
            return u;
        }
    }
    return 0;
}

bool
ourTeamHasBall( const rcsc::WorldModel & wm, int * holder_unum )
{
    const int holder = ourKickableHolderUnum( wm );
    if ( holder_unum )
    {
        *holder_unum = holder;
    }
    return holder > 0;
}

void
fillHorizonSnap( const rcsc::WorldModel & wm,
                 const PendingExit & pending,
                 HorizonSnap & snap )
{
    snap.recorded = true;
    snap.cycle = wm.time().cycle();
    snap.p9_kickable = wm.self().isKickable();
    const rcsc::Vector2D ball = wm.ball().pos();
    snap.ball_dist_to_goal = gameAnalysisDistToGoal( wm, ball );
    snap.ball_abs_y = std::fabs( ball.y );
    snap.ball_lane = gameAnalysisAttackLaneFromPos( ball );

    int holder = 0;
    snap.lost_possession = ! ourTeamHasBall( wm, &holder );
    snap.ball_holder_unum = holder;

    snap.dist_improved = ( snap.ball_dist_to_goal < pending.anchor_ball_dist - 0.5 );
    snap.abs_y_improved = ( snap.ball_abs_y < pending.anchor_abs_y - 0.5 );
    snap.left_wing = ( std::strcmp( snap.ball_lane, "wing" ) != 0 );

    snap.bucket_35_45 = ( snap.ball_dist_to_goal > 35.0 && snap.ball_dist_to_goal <= 45.0 );
    snap.bucket_30_35 = ( snap.ball_dist_to_goal > 30.0 && snap.ball_dist_to_goal <= 35.0 );
    snap.bucket_17_30 = ( snap.ball_dist_to_goal > 17.0 && snap.ball_dist_to_goal <= 30.0 );
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & writer,
              const char * key,
              const HorizonSnap & snap )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "cycle" ); writer.Int( snap.cycle );
    writer.Key( "p9_kickable" ); writer.Bool( snap.p9_kickable );
    writer.Key( "ball_holder_unum" ); writer.Int( snap.ball_holder_unum );
    writer.Key( "ball_dist_to_goal" ); writer.Double( snap.ball_dist_to_goal );
    writer.Key( "ball_abs_y" ); writer.Double( snap.ball_abs_y );
    writer.Key( "ball_lane" ); writer.String( snap.ball_lane );
    writer.Key( "dist_improved" ); writer.Bool( snap.dist_improved );
    writer.Key( "abs_y_improved" ); writer.Bool( snap.abs_y_improved );
    writer.Key( "left_wing" ); writer.Bool( snap.left_wing );
    writer.Key( "lost_possession" ); writer.Bool( snap.lost_possession );
    writer.Key( "bucket_35_45" ); writer.Bool( snap.bucket_35_45 );
    writer.Key( "bucket_30_35" ); writer.Bool( snap.bucket_30_35 );
    writer.Key( "bucket_17_30" ); writer.Bool( snap.bucket_17_30 );
    writer.EndObject();
}

const char *
classifyExit( const PendingExit & p )
{
    const HorizonSnap & h1 = p.horizons[0];
    const HorizonSnap & h3 = p.horizons[1];
    const HorizonSnap & h5 = p.horizons[2];

    if ( h1.recorded && h1.lost_possession )
    {
        return "blocked_corridor_lost_possession";
    }
    if ( std::strcmp( p.selected_action, "pass" ) == 0
         && std::strcmp( p.selected_direction, "backward" ) == 0 )
    {
        return "blocked_corridor_backward_pass_selected";
    }
    if ( p.alts.safe_recycle
         && std::strcmp( p.selected_action, "pass" ) != 0 )
    {
        return "blocked_corridor_safe_recycle_available";
    }
    if ( p.alts.switch_pass
         && std::strcmp( p.selected_direction, "switch" ) != 0 )
    {
        return "blocked_corridor_switch_available";
    }
    if ( std::strcmp( p.selected_action, "dribble" ) == 0 )
    {
        if ( h5.recorded && ! h5.dist_improved && ! h5.left_wing )
        {
            return "blocked_corridor_bad_dribble_selected";
        }
        if ( h3.recorded && ( h3.dist_improved || h3.left_wing ) )
        {
            return "blocked_corridor_dribble_best_available";
        }
    }
    if ( ! p.alts.safe_recycle && ! p.alts.switch_pass && ! p.alts.dribble_inside )
    {
        return "blocked_corridor_no_good_exit";
    }
    return "unknown";
}

void
flushPending( const rcsc::WorldModel & wm, const PendingExit & p )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_blocked_corridor_exit_audit" );
    writer.Key( "anchor_cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "cycle" ); writer.Int( p.anchor_cycle );
    writeVec2( writer, "self_pos", p.anchor_self_pos );
    writeVec2( writer, "ball_pos", p.anchor_ball_pos );
    writer.Key( "dist_to_goal" ); writer.Double( p.anchor_dist_to_goal );
    writer.Key( "abs_y" ); writer.Double( p.anchor_abs_y );
    writer.Key( "nearest_opponent_dist" ); writer.Double( p.nearest_opponent_dist );
    writer.Key( "nearest_opponent_unum" ); writer.Int( p.nearest_opponent_unum );
    writer.Key( "dominant_blocker_unum" ); writer.Int( p.dominant_blocker_unum );
    if ( p.dominant_blocker_pos.isValid() )
    {
        writeVec2( writer, "dominant_blocker_pos", p.dominant_blocker_pos );
    }
    writer.Key( "blocker_distance_to_pass_segment" );
    writer.Double( p.blocker_dist_segment );
    writer.Key( "blocker_projection_on_segment" );
    writer.Double( p.blocker_projection );
    writer.Key( "selected_action" ); writer.String( p.selected_action );
    if ( p.selected_target.isValid() )
    {
        writeVec2( writer, "selected_target", p.selected_target );
    }
    writer.Key( "selected_receiver" ); writer.Int( p.selected_receiver );
    writer.Key( "selected_direction" ); writer.String( p.selected_direction );
    writer.Key( "selected_score" ); writer.Double( p.selected_score );
    if ( std::strcmp( p.selected_action, "dribble" ) == 0 )
    {
        writer.Key( "delta_x" ); writer.Double( p.delta_x );
        writer.Key( "delta_abs_y" ); writer.Double( p.delta_abs_y );
        writer.Key( "delta_dist_to_goal" ); writer.Double( p.delta_dist_to_goal );
    }
    writer.Key( "alternatives" );
    writer.StartObject();
    writer.Key( "safe_recycle" ); writer.Bool( p.alts.safe_recycle );
    writer.Key( "switch_pass" ); writer.Bool( p.alts.switch_pass );
    writer.Key( "pass_to_5_6_7_8" ); writer.Bool( p.alts.pass_5678 );
    writer.Key( "dribble_inside" ); writer.Bool( p.alts.dribble_inside );
    writer.Key( "dribble_line" ); writer.Bool( p.alts.dribble_line );
    writer.Key( "short_pocket_pass" ); writer.Bool( p.alts.short_pocket_pass );
    writer.EndObject();
    writeHorizon( writer, "after_1", p.horizons[0] );
    writeHorizon( writer, "after_3", p.horizons[1] );
    writeHorizon( writer, "after_5", p.horizons[2] );
    writeHorizon( writer, "after_10", p.horizons[3] );
    writer.Key( "classification" );
    writer.String( classifyExit( p ) );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
fillBlockerFromBestAlt( const rcsc::WorldModel & wm,
                        const rcsc::AbstractPlayerObject & holder,
                        const rcsc::AbstractPlayerObject & receiver,
                        PendingExit & pending )
{
    const rcsc::Vector2D carrier = holder.pos();
    const double half_y = ( carrier.y > 0.0 ? 15.0 : -15.0 );
    const rcsc::Vector2D alt_target( carrier.x + 5.0, half_y );
    const double speed = 2.0;
    PredictState st( wm );
    SimplePassCheckDiag diag;
    simplePassCheckerDiagnose( st, holder, receiver, alt_target, speed, diag );
    if ( diag.blocker_opponent_unum_cone > 0 )
    {
        pending.dominant_blocker_unum = diag.blocker_opponent_unum_cone;
        pending.dominant_blocker_pos = diag.blocker_opponent_pos_cone;
        pending.blocker_dist_segment = diag.blocker_distance_to_pass_segment;
        pending.blocker_projection = diag.blocker_projection_on_segment;
    }
    else if ( diag.blocker_opponent_unum_intercept > 0 )
    {
        pending.dominant_blocker_unum = diag.blocker_opponent_unum_intercept;
        pending.dominant_blocker_pos = diag.blocker_opponent_pos_intercept;
    }
    else if ( diag.nearest_opp_to_target_unum > 0 )
    {
        pending.dominant_blocker_unum = diag.nearest_opp_to_target_unum;
        const rcsc::AbstractPlayerObject * opp
            = wm.theirPlayer( diag.nearest_opp_to_target_unum );
        if ( opp )
        {
            pending.dominant_blocker_pos = opp->pos();
        }
    }
    const rcsc::Line2D seg( carrier, alt_target );
    if ( pending.dominant_blocker_unum > 0 && pending.dominant_blocker_pos.isValid() )
    {
        pending.blocker_dist_segment = seg.dist( pending.dominant_blocker_pos );
    }
}

} // namespace

void
gameAnalysisRegisterWingBlockedCorridorExitAudit( const rcsc::WorldModel & wm,
                                                  const char * selected_action,
                                                  const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }
    if ( ! isCorridorBlocked( wm, graph ) )
    {
        return;
    }

    for ( std::vector< PendingExit >::const_iterator it = s_pending.begin();
          it != s_pending.end();
          ++it )
    {
        if ( it->anchor_cycle == wm.time().cycle() )
        {
            return;
        }
    }

    PendingExit pending;
    pending.anchor_cycle = wm.time().cycle();
    pending.anchor_self_pos = wm.self().pos();
    pending.anchor_ball_pos = wm.ball().pos();
    pending.anchor_dist_to_goal = gameAnalysisDistToGoal( wm, pending.anchor_self_pos );
    pending.anchor_ball_dist = gameAnalysisDistToGoal( wm, pending.anchor_ball_pos );
    pending.anchor_abs_y = pending.anchor_self_pos.absY();
    pending.nearest_opponent_dist
        = nearestOpponent( wm, pending.anchor_self_pos, &pending.nearest_opponent_unum );

    std::strncpy( pending.selected_action,
                  selected_action ? selected_action : "unknown",
                  sizeof( pending.selected_action ) - 1 );
    pending.selected_score = graph.bestEvaluation();

    const CooperativeAction & first = graph.getFirstAction();
    pending.selected_receiver = first.targetPlayerUnum();
    pending.selected_target = first.targetPoint();

    if ( std::strcmp( pending.selected_action, "dribble" ) == 0
         && pending.selected_target.isValid() )
    {
        pending.delta_x = pending.selected_target.x - pending.anchor_self_pos.x;
        pending.delta_abs_y = pending.selected_target.absY() - pending.anchor_abs_y;
        pending.delta_dist_to_goal
            = pending.anchor_dist_to_goal
              - gameAnalysisDistToGoal( wm, pending.selected_target );
        std::strncpy( pending.selected_direction,
                      dribbleDirection( wm, pending.selected_target ),
                      sizeof( pending.selected_direction ) - 1 );
    }
    else if ( std::strcmp( pending.selected_action, "pass" ) == 0 )
    {
        std::strncpy( pending.selected_direction,
                      passDirection( wm, first ),
                      sizeof( pending.selected_direction ) - 1 );
    }
    else
    {
        std::strncpy( pending.selected_direction,
                      pending.selected_action,
                      sizeof( pending.selected_direction ) - 1 );
    }

    scanAlternatives( wm, graph, pending.alts );

    const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( 10 );
    if ( ! recv || recv->unum() != 10 )
    {
        recv = wm.ourPlayer( 11 );
    }
    if ( recv && recv->pos().isValid() )
    {
        fillBlockerFromBestAlt( wm, wm.self(), *recv, pending );
    }

    for ( int i = 0; i < NUM_HORIZONS; ++i )
    {
        pending.horizons[i].horizon = HORIZONS[i];
    }

    s_pending.push_back( pending );
    if ( s_pending.size() > 32 )
    {
        flushPending( wm, s_pending.front() );
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessWingBlockedCorridorExitFollowup( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9 )
    {
        return;
    }
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const int cycle = wm.time().cycle();
    std::vector< PendingExit >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( cycle <= it->anchor_cycle )
        {
            ++it;
            continue;
        }

        bool all_done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded
                 && cycle >= it->anchor_cycle + HORIZONS[i] )
            {
                fillHorizonSnap( wm, *it, it->horizons[i] );
            }
            if ( ! it->horizons[i].recorded )
            {
                all_done = false;
            }
        }

        const bool timeout = ( cycle > it->anchor_cycle + 12 );
        const bool early_loss
            = ( it->horizons[0].recorded && it->horizons[0].lost_possession );

        if ( all_done || timeout || early_loss )
        {
            if ( diagReady( wm ) )
            {
                flushPending( wm, *it );
            }
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
