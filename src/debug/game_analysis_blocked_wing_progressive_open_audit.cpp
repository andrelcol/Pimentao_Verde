#include "game_analysis_blocked_wing_progressive_open_audit.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;
constexpr double MARK_SAFE = 5.0;

struct HorizonSnap {
    int horizon = 0;
    int cycle = -1;
    bool recorded = false;
    bool possession_kept = false;
    bool dist_improved = false;
    bool abs_y_improved = false;
    bool left_wing = false;
    bool bucket_35_45 = false;
    bool bucket_30_35 = false;
    bool bucket_17_30 = false;
    bool lost_possession = false;
};

struct ActionSnap {
    bool valid = false;
    char action_type[16];
    rcsc::Vector2D target;
    int receiver_unum = 0;
    double score = 0.0;
    char direction[16];
    char lane[16];
    bool safe_with_noise = false;
    double danger = 0.0;
    double intercept_margin = 0.0;
};

struct PendingAudit {
    int anchor_cycle = -1;
    double anchor_dist = -1.0;
    double anchor_abs_y = -1.0;
    ActionSnap selected;
    ActionSnap best_progressive;
    ActionSnap best_inside;
    double score_gap_selected_vs_progressive = 0.0;
    bool progressive_pass_open = true;
    bool selected_is_progressive_pass = false;
    bool selected_is_dribble_inside = false;
    bool selected_is_line_dribble = false;
    bool selected_is_backward_lateral_pass = false;
    bool has_inside_candidate_safe = false;
    char audit_class[64];
    HorizonSnap horizons[NUM_HORIZONS];
};

std::vector< PendingAudit > s_pending;

bool
diagReady( const rcsc::WorldModel & wm )
{
    return wm.self().isKickable()
           && wm.gameMode().type() == rcsc::GameMode::PlayOn;
}

bool
wingCarrierEligible( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9 || ! diagReady( wm ) )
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

double
nearestOpponent( const rcsc::WorldModel & wm, const rcsc::Vector2D & point )
{
    double best = -1.0;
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
        }
    }
    return best;
}

bool
isDribbleInside( const rcsc::WorldModel & wm, const CooperativeAction & action )
{
    if ( action.category() != CooperativeAction::Dribble
         || ! action.targetPoint().isValid() )
    {
        return false;
    }
    const rcsc::Vector2D self = wm.self().pos();
    const rcsc::Vector2D t = action.targetPoint();
    return ( t.absY() < self.absY() - 0.5
             && nearestOpponent( wm, t ) >= MARK_SAFE );
}

bool
isProgressivePassTo1011( const rcsc::WorldModel & wm,
                          const CooperativeAction & action )
{
    if ( ! isSafePass( action ) )
    {
        return false;
    }
    const int recv = action.targetPlayerUnum();
    if ( recv != 10 && recv != 11 )
    {
        return false;
    }
    return action.targetPoint().x > wm.self().pos().x + 0.5;
}

const char *
categoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Shoot:
        return "shoot";
    default:
        return "other";
    }
}

const char *
passDirection( const rcsc::WorldModel & wm, const CooperativeAction & action )
{
    const double self_x = wm.self().pos().x;
    const double self_y = wm.self().pos().y;
    const rcsc::Vector2D target = action.targetPoint();
    const int recv = action.targetPlayerUnum();
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() == recv
         && self_y * tm->pos().y < 0.0
         && std::fabs( tm->pos().y ) > 12.0 )
    {
        return "switch";
    }
    if ( target.x < self_x - 1.0 )
    {
        return "backward";
    }
    if ( recv >= 5 && recv <= 8 )
    {
        return "support";
    }
    if ( target.x > self_x + 0.5 )
    {
        return "forward";
    }
    return "lateral";
}

void
fillSnap( const rcsc::WorldModel & wm,
          const ActionChainFirstStepCandidate & row,
          const char * direction_override,
          ActionSnap & out )
{
    const CooperativeAction & action = row.pair.action();
    out.valid = true;
    std::strncpy( out.action_type, categoryString( action.category() ),
                  sizeof( out.action_type ) - 1 );
    out.target = action.targetPoint();
    out.receiver_unum = action.targetPlayerUnum();
    out.score = row.evaluation;
    out.safe_with_noise = action.safeWithNoise();
    out.danger = action.danger();
    out.intercept_margin = action.M_generator_opp_minus_ball_step;
    if ( action.targetPoint().isValid() )
    {
        std::strncpy( out.lane,
                      gameAnalysisAttackLaneFromPos( action.targetPoint() ),
                      sizeof( out.lane ) - 1 );
    }
    if ( direction_override )
    {
        std::strncpy( out.direction, direction_override, sizeof( out.direction ) - 1 );
    }
    else if ( action.category() == CooperativeAction::Pass )
    {
        std::strncpy( out.direction, passDirection( wm, action ),
                      sizeof( out.direction ) - 1 );
    }
    else if ( action.category() == CooperativeAction::Dribble )
    {
        const rcsc::Vector2D self = wm.self().pos();
        const rcsc::Vector2D t = action.targetPoint();
        if ( t.x > self.x + 0.5 )
        {
            std::strncpy( out.direction, "forward", sizeof( out.direction ) - 1 );
        }
        else if ( t.x < self.x - 0.5 )
        {
            std::strncpy( out.direction, "backward", sizeof( out.direction ) - 1 );
        }
        else
        {
            std::strncpy( out.direction, "lateral", sizeof( out.direction ) - 1 );
        }
    }
    else
    {
        std::strncpy( out.direction, "none", sizeof( out.direction ) - 1 );
    }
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
writeSelectedFields( rapidjson::Writer< rapidjson::StringBuffer > & w,
                     const ActionSnap & s )
{
    w.Key( "selected_action" ); w.String( s.valid ? s.action_type : "" );
    if ( s.valid && s.target.isValid() )
    {
        writeVec2( w, "selected_target", s.target );
    }
    w.Key( "selected_receiver" ); w.Int( s.receiver_unum );
    w.Key( "selected_score" ); w.Double( s.score );
    w.Key( "selected_direction" ); w.String( s.valid ? s.direction : "" );
    w.Key( "selected_lane" ); w.String( s.valid ? s.lane : "" );
}

void
writeProgressiveFields( rapidjson::Writer< rapidjson::StringBuffer > & w,
                        const ActionSnap & s )
{
    w.Key( "best_progressive_pass_receiver" ); w.Int( s.receiver_unum );
    if ( s.valid && s.target.isValid() )
    {
        writeVec2( w, "best_progressive_pass_target", s.target );
    }
    w.Key( "best_progressive_pass_score" ); w.Double( s.score );
    w.Key( "best_progressive_pass_safeWithNoise" ); w.Bool( s.safe_with_noise );
    w.Key( "best_progressive_pass_danger" ); w.Double( s.danger );
    w.Key( "best_progressive_pass_intercept_margin" ); w.Double( s.intercept_margin );
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & w,
                const char * key,
                const HorizonSnap & h )
{
    w.Key( key );
    w.StartObject();
    w.Key( "cycle" ); w.Int( h.cycle );
    w.Key( "possession_kept" ); w.Bool( h.possession_kept );
    w.Key( "dist_improved" ); w.Bool( h.dist_improved );
    w.Key( "abs_y_improved" ); w.Bool( h.abs_y_improved );
    w.Key( "left_wing" ); w.Bool( h.left_wing );
    w.Key( "bucket_35_45" ); w.Bool( h.bucket_35_45 );
    w.Key( "bucket_30_35" ); w.Bool( h.bucket_30_35 );
    w.Key( "bucket_17_30" ); w.Bool( h.bucket_17_30 );
    w.Key( "lost_possession" ); w.Bool( h.lost_possession );
    w.EndObject();
}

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

void
fillHorizon( const rcsc::WorldModel & wm,
             const PendingAudit & pending,
             HorizonSnap & snap )
{
    snap.recorded = true;
    snap.cycle = wm.time().cycle();
    snap.possession_kept = ( ourKickableHolderUnum( wm ) > 0 );
    snap.lost_possession = ! snap.possession_kept;

    const rcsc::Vector2D ball = wm.ball().pos();
    const double ball_dist = gameAnalysisDistToGoal( wm, ball );
    const double ball_abs_y = std::fabs( ball.y );
    snap.dist_improved = ( ball_dist < pending.anchor_dist - 0.5 );
    snap.abs_y_improved = ( ball_abs_y < pending.anchor_abs_y - 0.5 );
    snap.left_wing = ( std::strcmp( gameAnalysisAttackLaneFromPos( ball ), "wing" ) != 0 );
    snap.bucket_35_45 = ( ball_dist > 35.0 && ball_dist <= 45.0 );
    snap.bucket_30_35 = ( ball_dist > 30.0 && ball_dist <= 35.0 );
    snap.bucket_17_30 = ( ball_dist > 17.0 && ball_dist <= 30.0 );
}

const char *
classifyAtAnchor( const PendingAudit & p )
{
    if ( p.selected_is_progressive_pass )
    {
        return "progressive_pass_open_and_selected";
    }
    if ( p.selected_is_dribble_inside )
    {
        return "progressive_pass_open_but_inside_selected";
    }
    if ( p.selected_is_backward_lateral_pass )
    {
        return "progressive_pass_open_but_backward_selected";
    }
    if ( p.selected_is_line_dribble
         || ( p.selected.valid
              && std::strcmp( p.selected.action_type, "dribble" ) == 0 ) )
    {
        return "progressive_pass_open_but_dribble_selected";
    }
    return "unknown";
}

const char *
classifyAtFlush( const PendingAudit & p )
{
    if ( p.horizons[2].recorded && p.horizons[2].lost_possession )
    {
        return "progressive_pass_open_but_lost";
    }
    return classifyAtAnchor( p );
}

void
flushPending( const rcsc::WorldModel & wm, PendingAudit & p )
{
    std::strncpy( p.audit_class, classifyAtFlush( p ), sizeof( p.audit_class ) - 1 );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "blocked_wing_progressive_open_audit" );
    w.Key( "cycle" ); w.Int( p.anchor_cycle );
    w.Key( "unum" ); w.Int( 9 );
    w.Key( "progressive_pass_open" ); w.Bool( p.progressive_pass_open );
    w.Key( "dist_to_goal" ); w.Double( p.anchor_dist );
    w.Key( "abs_y" ); w.Double( p.anchor_abs_y );
    w.Key( "lane" ); w.String( "wing" );

    writeSelectedFields( w, p.selected );
    writeProgressiveFields( w, p.best_progressive );

    w.Key( "score_gap_selected_vs_progressive" );
    w.Double( p.score_gap_selected_vs_progressive );
    w.Key( "selected_is_progressive_pass" ); w.Bool( p.selected_is_progressive_pass );
    w.Key( "selected_is_dribble_inside" ); w.Bool( p.selected_is_dribble_inside );
    w.Key( "selected_is_line_dribble" ); w.Bool( p.selected_is_line_dribble );
    w.Key( "selected_is_backward_lateral_pass" );
    w.Bool( p.selected_is_backward_lateral_pass );
    w.Key( "has_inside_candidate_safe" ); w.Bool( p.has_inside_candidate_safe );
    w.Key( "audit_class" ); w.String( p.audit_class );

    writeHorizon( w, "after_1", p.horizons[0] );
    writeHorizon( w, "after_3", p.horizons[1] );
    writeHorizon( w, "after_5", p.horizons[2] );
    writeHorizon( w, "after_10", p.horizons[3] );

    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisRegisterBlockedWingProgressiveOpenAudit( const rcsc::WorldModel & wm,
                                                     const char * selected_action,
                                                     const ActionChainGraph & graph )
{
    (void)selected_action;

    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! wingCarrierEligible( wm )
         || graph.getAllChain().empty()
         || ! hasSafeProgressivePassTo1011( wm, graph ) )
    {
        return;
    }

    for ( std::vector< PendingAudit >::const_iterator it = s_pending.begin();
          it != s_pending.end();
          ++it )
    {
        if ( it->anchor_cycle == wm.time().cycle() )
        {
            return;
        }
    }

    const CooperativeAction & first = graph.getFirstAction();
    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       first );
    if ( ! selected_row )
    {
        return;
    }

    const double carrier_abs_y = wm.self().pos().absY();
    const ActionChainFirstStepCandidate * best_prog_row = 0;
    double best_prog_score = -1.0e10;
    const ActionChainFirstStepCandidate * best_inside_row = 0;

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( isProgressivePassTo1011( wm, action ) )
        {
            if ( ! best_prog_row || it->evaluation > best_prog_score )
            {
                best_prog_row = &( *it );
                best_prog_score = it->evaluation;
            }
        }
        if ( action.category() == CooperativeAction::Dribble
             && isDribbleInside( wm, action )
             && action.safeWithNoise()
             && action.danger() <= 0 )
        {
            if ( ! best_inside_row || it->evaluation > best_inside_row->evaluation )
            {
                best_inside_row = &( *it );
            }
        }
    }

    if ( ! best_prog_row )
    {
        return;
    }

    PendingAudit pending;
    pending.anchor_cycle = wm.time().cycle();
    pending.anchor_dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    pending.anchor_abs_y = carrier_abs_y;

    fillSnap( wm, *selected_row, 0, pending.selected );
    fillSnap( wm, *best_prog_row, "forward", pending.best_progressive );
    pending.score_gap_selected_vs_progressive
        = pending.selected.score - pending.best_progressive.score;

    pending.selected_is_progressive_pass
        = isProgressivePassTo1011( wm, first );
    pending.selected_is_dribble_inside = isDribbleInside( wm, first );
    pending.selected_is_line_dribble
        = ( first.category() == CooperativeAction::Dribble
            && ! pending.selected_is_dribble_inside );
    pending.selected_is_backward_lateral_pass
        = ( first.category() == CooperativeAction::Pass
            && ( std::strcmp( pending.selected.direction, "backward" ) == 0
                 || std::strcmp( pending.selected.direction, "lateral" ) == 0
                 || std::strcmp( pending.selected.direction, "switch" ) == 0
                 || std::strcmp( pending.selected.direction, "support" ) == 0 ) );

    pending.has_inside_candidate_safe = ( best_inside_row != 0 );
    std::strncpy( pending.audit_class,
                  classifyAtAnchor( pending ),
                  sizeof( pending.audit_class ) - 1 );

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
gameAnalysisProcessBlockedWingProgressiveOpenAuditFollowup( const rcsc::WorldModel & wm )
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
    std::vector< PendingAudit >::iterator it = s_pending.begin();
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
                fillHorizon( wm, *it, it->horizons[i] );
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
            if ( diagReady( wm ) || timeout || early_loss )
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
