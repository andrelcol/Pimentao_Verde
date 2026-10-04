#include "p9_half_space_support.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_logger.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>

#include <algorithm>
#include <cmath>
#include <cstring>

namespace {

constexpr double kSafeForwardPassMaxDist = 25.0;
constexpr double kNearCarrierMaxDist = 15.0;
constexpr double kReachTargetDist = 3.0;

struct P9HeldAssignment {
    bool active = false;
    int player_unum = 0;
    int assignment_cycle = 0;
    int hold_cycles = 0;
    int carrier_unum = 0;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target_base = rcsc::Vector2D::INVALIDATED;
    const char * support_slot = "";
    double initial_distance = -1.0;
    bool handoff_extended = false;
    bool p9_was_carrier = false;
    int p9_carrier_cycle = -1;
    int p9_left_wing_streak = 0;
    bool reached_logged = false;
    int suppressed_release_count = 0;
    int handoff_freeze_started_cycle = -1;
    double prev_u11_dist_to_target = -1.0;
};

P9HeldAssignment S_p9_held_u10;
P9HeldAssignment S_p9_held_u11;
P9HeldAssignment S_p9_presupport_u10;
P9PreSupportU10PublicState S_p9_presupport_public;
P9HeldAssignment S_p9_u11_short_escape;
P9U11ShortEscapePublicState S_p9_u11_short_escape_public;
bool S_p9_pending_unmark_override = false;
int S_p9_last_trigger_log_cycle = -1000;

P9HeldAssignment *
heldForUnum( const int unum )
{
    if ( unum == 10 )
    {
        return &S_p9_held_u10;
    }
    if ( unum == 11 )
    {
        return &S_p9_held_u11;
    }
    return nullptr;
}

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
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
isCentralOrHalfSpace( const rcsc::Vector2D & pos )
{
    const char * lane = gameAnalysisAttackLaneFromPos( pos );
    return std::strcmp( lane, "center" ) == 0
        || std::strcmp( lane, "half_space" ) == 0;
}

rcsc::Vector2D
inwardYPos( const double y, const double delta )
{
    if ( y < -0.5 )
    {
        return rcsc::Vector2D( 0.0, std::min( y + delta, -0.5 ) );
    }
    if ( y > 0.5 )
    {
        return rcsc::Vector2D( 0.0, std::max( y - delta, 0.5 ) );
    }
    return rcsc::Vector2D( 0.0, y );
}

rcsc::Vector2D
clampField( rcsc::Vector2D pos )
{
    pos.x = std::max( -52.0, std::min( 52.0, pos.x ) );
    pos.y = std::max( -33.0, std::min( 33.0, pos.y ) );
    return pos;
}

bool
detectP9Carrier( const rcsc::WorldModel & wm,
                 const OffensiveMoveSetting * setting,
                 int * carrier_unum,
                 rcsc::Vector2D * carrier_pos,
                 bool * kickable )
{
    if ( ! setting || ! carrier_unum || ! carrier_pos || ! kickable )
    {
        return false;
    }

    *kickable = false;
    if ( wm.self().unum() == 9 && wm.self().isKickable() )
    {
        *carrier_unum = 9;
        *carrier_pos = wm.self().pos();
        *kickable = true;
        return true;
    }

    if ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 )
    {
        *carrier_unum = 9;
        *carrier_pos = wm.kickableTeammate()->pos();
        *kickable = true;
        return true;
    }

    if ( ! setting->mP9HalfSpaceSupportRequireP9CarrierOrKickable )
    {
        const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
        if ( ! tms.empty() && tms.front() && tms.front()->unum() == 9
             && tms.front()->pos().isValid() )
        {
            *carrier_unum = 9;
            *carrier_pos = tms.front()->pos();
            *kickable = tms.front()->isKickable();
            return true;
        }
    }

    return false;
}

void
countSupportAroundP9( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & p9_pos,
                      int * forward_support,
                      int * central_support )
{
    *forward_support = 0;
    *central_support = 0;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == 9 )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        const double x_diff = tm->pos().x - p9_pos.x;
        const double pass_dist = tm->pos().dist( p9_pos );
        const double opp_dist = nearestOpponentToPoint( wm, tm->pos() );
        const bool ahead = x_diff > 1.0;
        const bool central = isCentralOrHalfSpace( tm->pos() );
        const bool safe = pass_dist <= kSafeForwardPassMaxDist && opp_dist >= 5.0;
        if ( ahead && pass_dist <= kNearCarrierMaxDist && safe )
        {
            ++( *forward_support );
        }
        if ( ahead && central && pass_dist <= kNearCarrierMaxDist && safe )
        {
            ++( *central_support );
        }
    }
}

rcsc::Vector2D
computePocketTarget( const int self_unum,
                     const rcsc::Vector2D & p9_pos,
                     const OffensiveMoveSetting * setting )
{
    const double cy = p9_pos.y;
    const double inward_10 = 10.0;
    const double inward_11 = 7.5;
    const double inward_8 = 12.0;

    if ( self_unum == 10 )
    {
        const double x = p9_pos.x + 6.0;
        const rcsc::Vector2D inward = inwardYPos( cy, inward_10 );
        return clampField( rcsc::Vector2D( x, inward.y ) );
    }
    if ( self_unum == 11 )
    {
        const double x = p9_pos.x + 1.5;
        const rcsc::Vector2D inward = inwardYPos( cy, inward_11 );
        return clampField( rcsc::Vector2D( x, inward.y ) );
    }
    if ( self_unum == 8 )
    {
        const double x = p9_pos.x - 4.0;
        const rcsc::Vector2D inward = inwardYPos( cy, inward_8 );
        return clampField( rcsc::Vector2D( x, inward.y ) );
    }
    return rcsc::Vector2D::INVALIDATED;
}

const char *
slotNameForUnum( const int unum )
{
    if ( unum == 10 )
    {
        return "u10_ahead_half_space";
    }
    if ( unum == 11 )
    {
        return "u11_inside_support";
    }
    return "unknown";
}

bool
playerAlreadyUseful( const rcsc::WorldModel & wm,
                     const int self_unum,
                     const rcsc::Vector2D & p9_pos )
{
    const rcsc::AbstractPlayerObject * self = wm.ourPlayer( self_unum );
    if ( ! self || ! self->pos().isValid() )
    {
        return false;
    }
    const double x_diff = self->pos().x - p9_pos.x;
    const double pass_dist = self->pos().dist( p9_pos );
    const double opp_dist = nearestOpponentToPoint( wm, self->pos() );
    const bool ahead = x_diff > 0.5;
    const bool central = isCentralOrHalfSpace( self->pos() );
    if ( self_unum == 10 )
    {
        return ahead && central && pass_dist <= kNearCarrierMaxDist && opp_dist >= 5.0;
    }
    if ( self_unum == 11 )
    {
        return central && pass_dist <= 12.0 && x_diff > -2.0 && opp_dist >= 4.5;
    }
    return false;
}

bool
slotTooCongested( const rcsc::Vector2D & slot,
                  const rcsc::Vector2D & p9_pos )
{
    return slot.dist( p9_pos ) < 4.0;
}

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

rcsc::Vector2D
computePreSupportU10Target( const rcsc::Vector2D & p9_pos,
                            const OffensiveMoveSetting * setting )
{
    const double dx = setting ? setting->mP9HalfSpaceSupportU10SlotDx : 3.0;
    const double inward = setting ? setting->mP9HalfSpaceSupportU10SlotInward : 11.0;
    const double x = p9_pos.x + dx;
    rcsc::Vector2D pos( x, inwardYPos( p9_pos.y, inward ).y );
    if ( std::fabs( pos.y ) > 18.0 )
    {
        pos.y = inwardYPos( p9_pos.y, inward + 3.0 ).y;
    }
    if ( std::fabs( pos.y ) > 17.0 )
    {
        const double sign = ( p9_pos.y > 0.0 ? 1.0 : -1.0 );
        pos.y = sign * 14.0;
    }
    return clampField( pos );
}

const char *
preSupportU10SlotName( const OffensiveMoveSetting * setting )
{
    if ( setting && setting->mP9HalfSpaceSupportU10SlotDx <= 0.0 )
    {
        return "u10_aligned_escape";
    }
    return "u10_more_inside";
}

bool
detectBallWingProgression( const rcsc::WorldModel & wm,
                           rcsc::Vector2D * ball_pos,
                           rcsc::Vector2D * p9_pos,
                           const OffensiveMoveSetting * setting )
{
    if ( ! ball_pos || ! p9_pos || ! setting )
    {
        return false;
    }
    *ball_pos = wm.ball().pos();
    if ( ! ball_pos->isValid() )
    {
        return false;
    }
    const double ball_dist = gameAnalysisDistToGoal( wm, *ball_pos );
    if ( ball_dist <= setting->mP9HalfSpaceSupportMinDistToGoal
         || ball_dist > setting->mP9HalfSpaceSupportMaxDistToGoal )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( *ball_pos ), "wing" ) != 0 )
    {
        return false;
    }

    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    if ( ! p9 || p9->unum() != 9 || ! p9->pos().isValid() )
    {
        return false;
    }
    *p9_pos = p9->pos();

    const double p9_ball = p9->pos().dist( *ball_pos );
    const double p9_dist = gameAnalysisDistToGoal( wm, *p9_pos );
    const char * p9_lane = gameAnalysisAttackLaneFromPos( *p9_pos );
    const bool p9_wingish = std::strcmp( p9_lane, "wing" ) == 0
        || std::fabs( p9_pos->y ) >= 18.0;
    if ( ! p9_wingish && p9_dist > setting->mP9HalfSpaceSupportMaxDistToGoal )
    {
        return false;
    }
    if ( p9_ball > 20.0 && p9_pos->x < ball_pos->x - 6.0 )
    {
        return false;
    }
    if ( p9_ball > 18.0 && p9_pos->x < ball_pos->x - 2.0 && ! p9_wingish )
    {
        return false;
    }
    return true;
}

bool
p9PossessionLost( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() == 9 && wm.self().isKickable() )
    {
        return false;
    }
    if ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 )
    {
        return false;
    }
    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    if ( ! p9 || ! p9->pos().isValid() )
    {
        return true;
    }
    if ( wm.kickableTeammate()
         && wm.kickableTeammate()->unum() != 9
         && p9->pos().dist( wm.ball().pos() ) > 22.0 )
    {
        return true;
    }
    return false;
}

bool
p9OnWingKickable( const rcsc::WorldModel & wm,
                  const OffensiveMoveSetting * setting,
                  rcsc::Vector2D * p9_pos,
                  bool * kickable )
{
    if ( ! setting )
    {
        return false;
    }
    int carrier_unum = 0;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    bool is_kickable = false;
    if ( ! detectP9Carrier( wm, setting, &carrier_unum, &carrier_pos, &is_kickable ) )
    {
        return false;
    }
    if ( ! is_kickable )
    {
        return false;
    }
    const double p9_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    if ( p9_dist <= setting->mP9HalfSpaceSupportMinDistToGoal
         || p9_dist > setting->mP9HalfSpaceSupportMaxDistToGoal )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( carrier_pos ), "wing" ) != 0 )
    {
        return false;
    }
    if ( p9_pos )
    {
        *p9_pos = carrier_pos;
    }
    if ( kickable )
    {
        *kickable = true;
    }
    return true;
}

bool
isP9OnWingZone( const rcsc::WorldModel & wm,
                const OffensiveMoveSetting * setting,
                const rcsc::Vector2D & p9_pos )
{
    if ( ! p9_pos.isValid() || ! setting )
    {
        return false;
    }
    const double p9_dist = gameAnalysisDistToGoal( wm, p9_pos );
    return std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) == 0
        && p9_dist > setting->mP9HalfSpaceSupportMinDistToGoal
        && p9_dist <= setting->mP9HalfSpaceSupportMaxDistToGoal;
}

bool
handoffWindowActive( const P9HeldAssignment * held,
                     const OffensiveMoveSetting * setting,
                     const int cycle )
{
    if ( ! held || ! setting || ! held->handoff_extended || held->p9_carrier_cycle < 0 )
    {
        return false;
    }
    const int rel = cycle - held->p9_carrier_cycle;
    const int extend = std::max( 0, setting->mP9HalfSpaceSupportExtendCyclesAfterP9Carrier );
    return rel >= 0 && rel <= extend;
}

void
classifyTargetMark( const double mark_dist,
                    const OffensiveMoveSetting * setting,
                    bool * target_marked,
                    bool * target_heavily_marked )
{
    if ( ! target_marked || ! target_heavily_marked || ! setting )
    {
        return;
    }
    *target_marked = mark_dist >= 0.0
        && mark_dist < setting->mP9HalfSpaceSupportMinOpponentDist;
    *target_heavily_marked = mark_dist >= 0.0
        && mark_dist < setting->mP9HalfSpaceSupportHeavyMarkDist;
}

void
fillPreSupportTimingFields( const rcsc::WorldModel & wm,
                            const P9HeldAssignment * held,
                            P9HalfSpaceSupportDecision * decision,
                            const OffensiveMoveSetting * setting )
{
    if ( ! held || ! decision )
    {
        return;
    }
    decision->assignment_id = held->assignment_cycle;
    decision->trigger_cycle = held->assignment_cycle;
    decision->created_cycle = held->assignment_cycle;
    decision->p9_carrier_cycle = held->p9_carrier_cycle;
    decision->handoff_extended = held->handoff_extended;
    decision->handoff_window_active = handoffWindowActive( held, setting, wm.time().cycle() );

    const rcsc::Vector2D u10_pos = wm.self().pos();
    const double dist_to_target = u10_pos.isValid() && held->target.isValid()
        ? u10_pos.dist( held->target )
        : -1.0;
    const bool in_pocket = dist_to_target >= 0.0 && dist_to_target <= kReachTargetDist;
    const double mark_dist = decision->target_mark_dist;

    if ( held->p9_carrier_cycle >= 0 )
    {
        const int rel = wm.time().cycle() - held->p9_carrier_cycle;
        if ( S_p9_presupport_public.reached )
        {
            if ( S_p9_presupport_public.cycles_to_reach >= 0
                 && held->p9_carrier_cycle > held->assignment_cycle
                 && S_p9_presupport_public.cycles_to_reach
                    < held->p9_carrier_cycle - held->assignment_cycle )
            {
                decision->reached_before_p9_carrier = true;
            }
            else if ( rel >= 0 && rel <= 3 )
            {
                decision->reached_while_p9_carrier = true;
            }
            else if ( rel > 3 )
            {
                decision->reached_after_p9_carrier = true;
            }
        }
        if ( rel == 0 )
        {
            decision->u10_in_pocket_at_p9_carrier = in_pocket;
            decision->u10_in_pocket_at_p9_plus_0 = in_pocket;
            decision->distance_to_target_at_p9_plus_0 = dist_to_target;
            decision->mark_dist_at_p9_plus_0 = mark_dist;
        }
        else if ( rel == 1 )
        {
            decision->u10_in_pocket_at_p9_carrier_plus_1 = in_pocket;
            decision->u10_in_pocket_at_p9_plus_1 = in_pocket;
            decision->distance_to_target_at_p9_plus_1 = dist_to_target;
            decision->mark_dist_at_p9_plus_1 = mark_dist;
        }
        else if ( rel == 3 )
        {
            decision->u10_in_pocket_at_p9_carrier_plus_3 = in_pocket;
            decision->u10_in_pocket_at_p9_plus_3 = in_pocket;
            decision->distance_to_target_at_p9_plus_3 = dist_to_target;
            decision->mark_dist_at_p9_plus_3 = mark_dist;
        }
    }
}

const char *
eventTypeForPreSupport( const P9HalfSpaceSupportDecision & decision )
{
    if ( decision.handoff_extended_this_cycle )
    {
        return "p9_presupport_u10_handoff_extended";
    }
    if ( decision.assignment_created )
    {
        return "p9_presupport_u10_assignment_created";
    }
    if ( decision.hold_window_expired )
    {
        return "p9_presupport_u10_assignment_expired";
    }
    if ( decision.assignment_released )
    {
        return "p9_presupport_u10_assignment_released";
    }
    if ( decision.reached_target && decision.assignment_active
         && decision.cycles_to_reach >= 0
         && decision.cycles_to_reach == decision.hold_cycle_index )
    {
        return "p9_presupport_u10_assignment_reached";
    }
    if ( decision.trigger_fired )
    {
        return "p9_presupport_u10_trigger";
    }
    if ( decision.apply )
    {
        return "p9_presupport_u10_assignment_executed";
    }
    return "p9_presupport_u10_skip";
}

void
syncPresupportSharedState( const rcsc::WorldModel & wm )
{
    GameAnalysisLogger::i().writePreSupportU10SharedState(
        wm,
        S_p9_presupport_public.active,
        S_p9_presupport_public.anchor_cycle,
        S_p9_presupport_public.target,
        S_p9_presupport_public.reached,
        S_p9_presupport_public.cycles_to_reach,
        S_p9_presupport_public.logged_followup_horizons,
        S_p9_presupport_public.p9_carrier_cycle,
        S_p9_presupport_public.handoff_extended );
}

void
syncU11ShortEscapeSharedState( const rcsc::WorldModel & wm )
{
    GameAnalysisLogger::i().writeU11ShortEscapeSharedState(
        wm,
        S_p9_u11_short_escape_public.active,
        S_p9_u11_short_escape_public.anchor_cycle,
        S_p9_u11_short_escape_public.target,
        S_p9_u11_short_escape_public.reached,
        S_p9_u11_short_escape_public.cycles_to_reach,
        S_p9_u11_short_escape_public.logged_followup_horizons,
        S_p9_u11_short_escape_public.p9_carrier_cycle,
        S_p9_u11_short_escape_public.handoff_extended );
}

rcsc::Vector2D
computeU11ShortEscapeSlot( const rcsc::Vector2D & p9_pos,
                           const double dx,
                           const double inward )
{
    const double x = p9_pos.x + dx;
    rcsc::Vector2D pos( x, inwardYPos( p9_pos.y, inward ).y );
    if ( std::fabs( pos.y ) >= std::fabs( p9_pos.y ) - 0.5 )
    {
        pos.y = inwardYPos( p9_pos.y, inward + 2.0 ).y;
    }
    if ( std::fabs( pos.y ) > 18.0 )
    {
        pos.y = inwardYPos( p9_pos.y, inward + 3.0 ).y;
    }
    return clampField( pos );
}

constexpr int kMaxU11SlotCandidates = 40;
constexpr double kU11ReachSpeed = 1.05;
constexpr double kMarkOkDist = 5.0;
constexpr double kBallDecay = 0.94;

const char *
u11PassDirectionClass( const double pass_dx )
{
    if ( pass_dx < -0.5 )
    {
        return "backward";
    }
    if ( pass_dx < 1.0 )
    {
        return "lateral";
    }
    return "forward";
}

bool
u11BallTowardSlot( const rcsc::Vector2D & ball,
                   const rcsc::Vector2D & slot )
{
    const double dx = slot.x - ball.x;
    const double dy = slot.y - ball.y;
    const double norm = std::sqrt( dx * dx + dy * dy );
    if ( norm < 1e-6 )
    {
        return false;
    }
    const double prev = norm;
    const double step = std::min( 1.3, prev );
    const double nx = ball.x + dx / norm * step;
    const double ny = ball.y + dy / norm * step;
    const double after = std::sqrt(
        ( slot.x - nx ) * ( slot.x - nx ) + ( slot.y - ny ) * ( slot.y - ny ) );
    return after < prev - 0.05;
}

double
nearestOpponentToPassPath( const rcsc::WorldModel & wm,
                           const rcsc::Vector2D & ball,
                           const rcsc::Vector2D & slot )
{
    const rcsc::Vector2D mid( ( ball.x + slot.x ) * 0.5,
                              ( ball.y + slot.y ) * 0.5 );
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        const double d_ball = opp->pos().dist( ball );
        const double d_slot = opp->pos().dist( slot );
        const double d_mid = opp->pos().dist( mid );
        const double d = std::min( d_ball, std::min( d_slot, d_mid ) );
        if ( best < 0.0 || d < best )
        {
            best = d;
        }
    }
    return best;
}

struct U11SlotCandSpec {
    double dx;
    double inward;
    bool deep_only;
};

struct U11CandEval {
    double dx = 0.0;
    double inward = 0.0;
    rcsc::Vector2D slot = rcsc::Vector2D::INVALIDATED;
    bool valid = false;
    const char * reject_reason = "unknown";
    double mark_dist = -1.0;
    double score = -999.0;
    double reach_cycles = -1.0;
    const char * pass_dir = "";
    bool physical_gate = false;
    double trap_escape = 0.0;
    const char * lane = "";
    double shift = -1.0;
    double dist_p9 = -1.0;
    const char * v3_family = "fixed_dx_inward";
    rcsc::Vector2D u11_est_at_handoff = rcsc::Vector2D::INVALIDATED;
    double body_pass_dx = -999.0;
    double body_pass_dy = -999.0;
    const char * body_pass_dir = "";
    bool body_lateral_bad = false;
    bool body_ball_toward = false;
    bool body_physical_gate = false;
    double dist_u11_to_target_at_handoff = -1.0;
    double v3_forward_body_score = 0.0;
    double v3_aligned_body_score = 0.0;
    double v3_body_reach_score = 0.0;
    double v3_shallow_halfspace_score = 0.0;
    double v3_deep_inward_penalty = 0.0;
    double v3_lateral_bad_penalty = 0.0;
    double v3_backward_body_penalty = 0.0;
    double v3_handoff_body_distance_penalty = 0.0;
    double v3_continue_run_bonus = 0.0;
    double v3_physical_gate_proxy_score = 0.0;
};

void
fillV1CandidateSpecs( U11SlotCandSpec * out,
                      int * count )
{
    static const U11SlotCandSpec specs[] = {
        { 2.0, 6.0, false },
        { 2.0, 8.0, false },
        { 2.0, 10.0, false },
        { 2.0, 12.0, false },
        { 3.0, 6.0, false },
        { 3.0, 8.0, false },
        { 3.0, 10.0, false },
        { 3.0, 12.0, false },
        { 4.0, 6.0, false },
        { 4.0, 8.0, false },
        { 4.0, 10.0, false },
        { 4.0, 12.0, false },
        { 2.0, 14.0, true },
        { 3.0, 14.0, true },
        { 4.0, 14.0, true },
        { 3.0, 16.0, true },
        { 4.0, 16.0, true },
    };
    *count = static_cast< int >( sizeof( specs ) / sizeof( specs[0] ) );
    for ( int i = 0; i < *count; ++i )
    {
        out[i] = specs[i];
    }
}

double
scoreU11SlotV1( const U11CandEval & ev,
                const OffensiveMoveSetting * setting )
{
    if ( ! ev.valid || ! setting )
    {
        return -999.0;
    }
    const double mark_score = ev.mark_dist >= kMarkOkDist
        ? std::min( 1.0, ev.mark_dist / 8.0 )
        : std::max( 0.0, ev.mark_dist / kMarkOkDist ) * 0.5;
    const double pass_util = std::exp(
        -std::pow( ev.dist_p9 - 12.5, 2 ) / ( 2.0 * 4.0 * 4.0 ) );
    const double reach_bonus = ev.reach_cycles <= setting->mP9U11ShortEscapeHoldCycles
        ? 1.0
        : std::max( 0.0, 1.0 - ( ev.reach_cycles - setting->mP9U11ShortEscapeHoldCycles ) / 6.0 );
    double forward_bonus = 0.2;
    if ( std::strcmp( ev.pass_dir, "forward" ) == 0 )
    {
        forward_bonus = 1.0;
    }
    else if ( std::strcmp( ev.pass_dir, "backward" ) == 0 )
    {
        forward_bonus = -1.5;
    }
    const double lateral_pen = ( std::strcmp( ev.pass_dir, "lateral" ) == 0
                                 || std::strcmp( ev.pass_dir, "backward" ) == 0 )
        ? 0.8
        : 0.0;
    const double lane_score = std::strcmp( ev.lane, "half_space" ) == 0 ? 1.0
        : ( std::strcmp( ev.lane, "center" ) == 0 ? 0.4 : -0.5 );
    const double shift_pen = ev.shift > setting->mP9U11ShortEscapeMaxAssignmentDistance
        ? 1.5
        : std::max( 0.0, ( ev.shift - 12.0 ) / 10.0 );
    const double dx_bonus = ( ev.dx >= 2.9 && ev.dx <= 4.1
                              && ev.inward >= 7.0 && ev.inward <= 11.0 )
        ? 0.35
        : 0.0;
    const double deep_pen = ev.inward >= 14.0 ? 0.25 : 0.0;
    return 2.5 * mark_score
        + 1.5 * pass_util
        + 1.2 * forward_bonus
        + 1.0 * ( ev.physical_gate ? 1.0 : 0.0 )
        + 0.8 * reach_bonus
        + 0.6 * lane_score
        + 0.5 * ev.trap_escape
        + dx_bonus
        - 1.5 * lateral_pen
        - 1.0 * shift_pen
        - deep_pen
        - ( std::strcmp( ev.pass_dir, "backward" ) == 0 ? 2.0 : 0.0 );
}

void
clearSlotEvalDecision( P9HalfSpaceSupportDecision * decision )
{
    if ( ! decision )
    {
        return;
    }
    decision->slot_eval_count = 0;
    for ( int i = 0; i < P9HalfSpaceSupportDecision::kMaxSlotEval; ++i )
    {
        decision->slot_eval_score[i] = -999.0;
        decision->slot_eval_reject[i] = "";
        decision->slot_eval_dx[i] = 0.0;
        decision->slot_eval_inward[i] = 0.0;
    }
}

void
writeSlotEvalDecision( P9HalfSpaceSupportDecision * decision,
                       const U11CandEval * evals,
                       const int eval_count,
                       const U11CandEval * chosen,
                       const char * chosen_by,
                       const bool scored_grid_enabled,
                       const OffensiveMoveSetting * setting )
{
    if ( ! decision )
    {
        return;
    }
    decision->slot_geometry_v1_enabled = scored_grid_enabled;
    decision->slot_geometry_v1_used = scored_grid_enabled && chosen != nullptr;
    if ( setting )
    {
        const bool v2_or_v3 = setting->mUseP9U11ShortEscapeSlotGeometryV2
            || setting->mUseP9U11ShortEscapeSlotGeometryV3;
        decision->slot_geometry_v2_enabled = v2_or_v3;
        decision->slot_geometry_v3_enabled = setting->mUseP9U11ShortEscapeSlotGeometryV3;
        if ( v2_or_v3 && chosen )
        {
            decision->slot_geometry_v2_used = true;
        }
        if ( setting->mUseP9U11ShortEscapeSlotGeometryV3 && chosen )
        {
            decision->slot_geometry_v3_used = true;
        }
    }
    decision->chosen_by = chosen_by ? chosen_by : "";
    decision->slot_eval_count = std::min(
        eval_count, P9HalfSpaceSupportDecision::kMaxSlotEval );
    for ( int i = 0; i < decision->slot_eval_count; ++i )
    {
        decision->slot_eval_score[i] = evals[i].score;
        decision->slot_eval_reject[i] = evals[i].valid ? "" : evals[i].reject_reason;
        decision->slot_eval_dx[i] = evals[i].dx;
        decision->slot_eval_inward[i] = evals[i].inward;
    }
    decision->candidate_count = 0;
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( evals[i].valid )
        {
            ++decision->candidate_count;
        }
    }
    if ( ! chosen )
    {
        return;
    }
    decision->chosen_candidate_dx = chosen->dx;
    decision->chosen_candidate_inward = chosen->inward;
    decision->chosen_candidate_score = chosen->score;
    decision->chosen_candidate_mark_dist = chosen->mark_dist;
    decision->chosen_candidate_reach_cycle_estimate = chosen->reach_cycles;
    decision->chosen_candidate_pass_direction = chosen->pass_dir;
    decision->chosen_candidate_physical_gate_proxy = chosen->physical_gate;
    decision->chosen_candidate_trap_escape_score = chosen->trap_escape;
    decision->chosen_candidate_lane = chosen->lane;
    decision->final_mark_dist = chosen->mark_dist;
    decision->projected_receiver_mark_at_arrival = chosen->mark_dist;
}

U11CandEval
evaluateU11CandidateAtSlot( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & p9_pos,
                            const rcsc::Vector2D & u11_pos,
                            const rcsc::Vector2D & ball_pos,
                            const OffensiveMoveSetting * setting,
                            const rcsc::Vector2D & slot,
                            const double dx,
                            const double inward,
                            const bool unmark_mode,
                            const double current_mark,
                            const char * v3_family )
{
    U11CandEval ev;
    ev.dx = dx;
    ev.inward = inward;
    ev.slot = slot;
    ev.v3_family = v3_family ? v3_family : "fixed_dx_inward";
    if ( ! ev.slot.isValid() )
    {
        ev.reject_reason = "invalid";
        return ev;
    }
    ev.lane = gameAnalysisAttackLaneFromPos( ev.slot );
    ev.dist_p9 = p9_pos.dist( ev.slot );
    ev.shift = u11_pos.isValid() ? u11_pos.dist( ev.slot ) : 0.0;
    ev.reach_cycles = ev.shift / kU11ReachSpeed;
    ev.mark_dist = nearestOpponentToPoint( wm, ev.slot );
    const double pass_dx = ev.slot.x - ball_pos.x;
    ev.pass_dir = u11PassDirectionClass( pass_dx );
    const double pass_dy = ev.slot.y - ball_pos.y;
    const bool lateral_bad = std::fabs( pass_dy ) > std::fabs( pass_dx ) + 1.0
        && pass_dx < 1.5;
    const bool toward = u11BallTowardSlot( ball_pos, ev.slot );
    ev.physical_gate = pass_dx >= -0.5
        && ev.slot.x >= p9_pos.x - 0.5
        && toward
        && ! lateral_bad
        && ev.reach_cycles <= setting->mP9U11ShortEscapeHoldCycles + 2;
    ev.trap_escape = std::max(
        0.0, std::fabs( p9_pos.y ) - std::fabs( ev.slot.y ) ) / 8.0;

    if ( ev.dist_p9 < setting->mP9U11ShortEscapeMinDistP9ToTarget
         || ev.dist_p9 > setting->mP9U11ShortEscapeMaxDistP9ToTarget )
    {
        ev.reject_reason = "too_far";
        return ev;
    }
    if ( ev.slot.x < p9_pos.x - 0.5 )
    {
        ev.reject_reason = "backward";
        return ev;
    }
    if ( std::fabs( ev.slot.y ) >= std::fabs( p9_pos.y ) - 0.5 )
    {
        ev.reject_reason = "bad_lane";
        return ev;
    }
    if ( unmark_mode )
    {
        if ( std::strcmp( ev.lane, "half_space" ) != 0 )
        {
            ev.reject_reason = "bad_lane";
            return ev;
        }
    }
    else if ( std::strcmp( ev.lane, "half_space" ) != 0
              && std::strcmp( ev.lane, "center" ) != 0 )
    {
        ev.reject_reason = "bad_lane";
        return ev;
    }
    if ( std::strcmp( ev.lane, "center" ) == 0
         && ev.inward >= 14.0
         && ev.reach_cycles > setting->mP9U11ShortEscapeHoldCycles )
    {
        ev.reject_reason = "not_reachable";
        return ev;
    }
    const double shift_limit = unmark_mode
        ? setting->mP9U11ShortEscapeMaxAssignmentDistance + 4.0
        : setting->mP9U11ShortEscapeMaxAssignmentDistance;
    if ( u11_pos.isValid() && ev.shift > shift_limit )
    {
        ev.reject_reason = "not_reachable";
        return ev;
    }
    if ( rcsc::ServerParam::i().useOffside()
         && ev.slot.x > wm.offsideLineX() - 1.0 )
    {
        ev.reject_reason = "too_far";
        return ev;
    }
    if ( slotTooCongested( ev.slot, p9_pos ) )
    {
        ev.reject_reason = "congestion";
        return ev;
    }
    if ( ev.mark_dist >= 0.0
         && ev.mark_dist < setting->mP9U11ShortEscapeHeavyMarkDist )
    {
        ev.reject_reason = "heavily_marked";
        return ev;
    }
    if ( unmark_mode && ev.mark_dist <= current_mark + 0.05 )
    {
        ev.reject_reason = "no_mark_gain";
        return ev;
    }
    if ( std::strcmp( ev.pass_dir, "backward" ) == 0 )
    {
        ev.reject_reason = "backward";
        return ev;
    }
    if ( ev.reach_cycles > setting->mP9U11ShortEscapeHoldCycles + 2 )
    {
        ev.reject_reason = "not_reachable";
        return ev;
    }
    ev.valid = true;
    ev.reject_reason = "";
    ev.score = scoreU11SlotV1( ev, setting );
    return ev;
}

U11CandEval
evaluateU11Candidate( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & p9_pos,
                      const rcsc::Vector2D & u11_pos,
                      const rcsc::Vector2D & ball_pos,
                      const OffensiveMoveSetting * setting,
                      const double dx,
                      const double inward,
                      const bool unmark_mode,
                      const double current_mark )
{
    const rcsc::Vector2D slot = computeU11ShortEscapeSlot( p9_pos, dx, inward );
    return evaluateU11CandidateAtSlot(
        wm, p9_pos, u11_pos, ball_pos, setting,
        slot, dx, inward, unmark_mode, current_mark, "fixed_dx_inward" );
}

bool
selectU11SlotFromEvals( const U11CandEval * evals,
                        const int eval_count,
                        const bool use_score,
                        U11CandEval * out_chosen,
                        int * out_index )
{
    const U11CandEval * best = nullptr;
    int best_index = -1;
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( ! evals[i].valid )
        {
            continue;
        }
        if ( ! best )
        {
            best = &evals[i];
            best_index = i;
            continue;
        }
        if ( use_score )
        {
            if ( evals[i].score > best->score + 1e-6
                 || ( std::fabs( evals[i].score - best->score ) < 1e-6
                      && evals[i].mark_dist > best->mark_dist + 0.05 ) )
            {
                best = &evals[i];
                best_index = i;
            }
        }
        else if ( evals[i].mark_dist > best->mark_dist + 0.05 )
        {
            best = &evals[i];
            best_index = i;
        }
    }
    if ( ! best || best_index < 0 )
    {
        return false;
    }
    if ( out_chosen )
    {
        *out_chosen = *best;
    }
    if ( out_index )
    {
        *out_index = best_index;
    }
    return true;
}

bool
u11ScoredSlotGridEnabled( const OffensiveMoveSetting * setting )
{
    return setting
        && ( setting->mUseP9U11ShortEscapeSlotGeometryV1
             || setting->mUseP9U11ShortEscapeSlotGeometryV2
             || setting->mUseP9U11ShortEscapeSlotGeometryV3 );
}

bool
u11SlotGeometryV2OrV3Enabled( const OffensiveMoveSetting * setting )
{
    return setting
        && ( setting->mUseP9U11ShortEscapeSlotGeometryV2
             || setting->mUseP9U11ShortEscapeSlotGeometryV3 );
}

rcsc::Vector2D
estimateU11PosAtHandoff( const rcsc::Vector2D & u11_pos,
                          const rcsc::Vector2D & target,
                          const double handoff_cycles )
{
    if ( ! u11_pos.isValid() || ! target.isValid() )
    {
        return u11_pos;
    }
    const double dist = u11_pos.dist( target );
    if ( dist < 0.05 )
    {
        return target;
    }
    const double move = std::min( dist, kU11ReachSpeed * handoff_cycles );
    return u11_pos + ( target - u11_pos ) * ( move / dist );
}

rcsc::Vector2D
computeU11ContinueRunSlot( const rcsc::Vector2D & u11_pos,
                           const double advance,
                           const double inward )
{
    const double x = u11_pos.x + advance;
    rcsc::Vector2D pos( x, inwardYPos( u11_pos.y, inward ).y );
    if ( std::fabs( pos.y ) >= std::fabs( u11_pos.y ) - 0.5 )
    {
        pos.y = inwardYPos( u11_pos.y, inward + 2.0 ).y;
    }
    if ( std::fabs( pos.y ) > 18.0 )
    {
        pos.y = inwardYPos( u11_pos.y, inward + 3.0 ).y;
    }
    return clampField( pos );
}

bool
u11BodyLateralBad( const double pass_dx,
                   const double pass_dy,
                   const double ratio )
{
    const double adx = std::fabs( pass_dx );
    const double ady = std::fabs( pass_dy );
    if ( adx < 0.5 )
    {
        return ady > 0.5;
    }
    return ady > ratio * adx;
}

void
computeU11BodyPassMetrics( const rcsc::Vector2D & ball_pos,
                           const rcsc::Vector2D & u11_est,
                           const OffensiveMoveSetting * setting,
                           U11CandEval * ev )
{
    if ( ! ev || ! setting || ! u11_est.isValid() )
    {
        return;
    }
    ev->u11_est_at_handoff = u11_est;
    ev->body_pass_dx = u11_est.x - ball_pos.x;
    ev->body_pass_dy = u11_est.y - ball_pos.y;
    ev->body_pass_dir = u11PassDirectionClass( ev->body_pass_dx );
    ev->body_lateral_bad = u11BodyLateralBad(
        ev->body_pass_dx, ev->body_pass_dy,
        setting->mP9U11ShortEscapeV3LateralBadRatio );
    ev->body_ball_toward = u11BallTowardSlot( ball_pos, u11_est );
    ev->body_physical_gate = ev->body_pass_dx >= setting->mP9U11ShortEscapeV3ForwardDxMin - 0.5
        && ! ev->body_lateral_bad
        && ev->body_ball_toward;
}

bool
u11SlotDxInNear( const double dx,
                 const double inward,
                 const double ref_dx,
                 const double ref_inward,
                 const double dx_tol = 0.15,
                 const double inward_tol = 0.15 )
{
    return std::fabs( dx - ref_dx ) < dx_tol
        && std::fabs( inward - ref_inward ) < inward_tol;
}

bool
u11IsDx4In10Alternative( const double dx,
                         const double inward )
{
    return u11SlotDxInNear( dx, inward, 4.0, 8.0 )
        || u11SlotDxInNear( dx, inward, 3.0, 10.0 )
        || u11SlotDxInNear( dx, inward, 3.0, 8.0 )
        || u11SlotDxInNear( dx, inward, 4.0, 6.0 );
}

bool
u11HasDx4In10Alternative( const U11CandEval * evals,
                            const int eval_count )
{
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( evals[i].valid
             && u11IsDx4In10Alternative( evals[i].dx, evals[i].inward ) )
        {
            return true;
        }
    }
    return false;
}

void
applyV2CandidateScoreAdjustments( U11CandEval * evals,
                                  const int eval_count,
                                  const OffensiveMoveSetting * setting,
                                  P9HalfSpaceSupportDecision * decision )
{
    if ( ! setting || ! u11SlotGeometryV2OrV3Enabled( setting ) )
    {
        return;
    }
    const bool has_alt = u11HasDx4In10Alternative( evals, eval_count );
    const double hold = setting->mP9U11ShortEscapeHoldCycles;
    const double gate = setting->mP9U11ShortEscapeReachSoftGateCycles;
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( ! evals[i].valid )
        {
            continue;
        }
        if ( evals[i].reach_cycles > hold + 2.5 )
        {
            evals[i].valid = false;
            evals[i].reject_reason = "reach_soft_gate";
            continue;
        }
        double reach_pen = 0.0;
        if ( evals[i].reach_cycles > gate )
        {
            reach_pen = 0.6 * ( evals[i].reach_cycles - gate );
            if ( decision )
            {
                decision->reach_soft_gate_applied = true;
            }
        }
        if ( evals[i].reach_cycles > 6.0 )
        {
            reach_pen += 1.2;
            if ( decision )
            {
                decision->reach_soft_gate_applied = true;
            }
        }
        if ( reach_pen > 0.0 )
        {
            evals[i].score -= reach_pen;
            if ( decision )
            {
                decision->reach_penalty = std::max(
                    decision->reach_penalty, reach_pen );
            }
        }
        if ( u11SlotDxInNear( evals[i].dx, evals[i].inward, 4.0, 10.0 )
             && has_alt
             && setting->mUseP9U11ShortEscapeSlotGeometryV2 )
        {
            evals[i].score -= setting->mP9U11ShortEscapeDx4In10Penalty;
            if ( decision )
            {
                decision->dx4_in10_penalty_applied = true;
                decision->alternative_candidate_available = true;
            }
        }
    }
}

int
countValidU11Candidates( const U11CandEval * evals,
                           const int eval_count )
{
    int n = 0;
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( evals[i].valid )
        {
            ++n;
        }
    }
    return n;
}

bool
u11V3HardRejectCandidate( const U11CandEval & ev,
                          const OffensiveMoveSetting * setting,
                          const bool allow_backward_fallback )
{
    if ( ! setting )
    {
        return true;
    }
    if ( std::strcmp( ev.lane, "wing" ) == 0 )
    {
        return true;
    }
    if ( ev.body_lateral_bad )
    {
        return true;
    }
    if ( ! ev.body_ball_toward )
    {
        return true;
    }
    if ( ! ev.body_physical_gate )
    {
        return true;
    }
    if ( ev.body_pass_dx < setting->mP9U11ShortEscapeV3ForwardDxMin
         && ! allow_backward_fallback )
    {
        return true;
    }
    if ( ev.reach_cycles > 7.0 )
    {
        return true;
    }
    if ( ev.dist_u11_to_target_at_handoff > 6.0 )
    {
        return true;
    }
    if ( ev.inward >= 12.0 )
    {
        return true;
    }
    return false;
}

void
scoreU11V3CandidateComponents( U11CandEval * ev,
                               const rcsc::Vector2D & u11_pos,
                               const OffensiveMoveSetting * setting )
{
    if ( ! ev || ! setting || ! ev->valid )
    {
        return;
    }

    const double max_reach = setting->mP9U11ShortEscapeV3MaxReachAtHandoff;
    const double body_dist_start = setting->mP9U11ShortEscapeV3BodyDistancePenaltyStart;

    if ( std::strcmp( ev->body_pass_dir, "forward" ) == 0 )
    {
        ev->v3_forward_body_score = 1.0 + std::min( 0.5, ev->body_pass_dx / 6.0 );
    }
    else if ( std::strcmp( ev->body_pass_dir, "lateral" ) == 0 )
    {
        ev->v3_forward_body_score = 0.15;
    }
    else
    {
        ev->v3_forward_body_score = -2.0;
        ev->v3_backward_body_penalty = 2.5;
    }

    const double adx = std::max( 0.1, std::fabs( ev->body_pass_dx ) );
    const double ady = std::fabs( ev->body_pass_dy );
    const double align_ratio = ady / adx;
    ev->v3_aligned_body_score = std::max( 0.0, 1.0 - align_ratio / 2.5 );
    if ( align_ratio > setting->mP9U11ShortEscapeV3LateralBadRatio )
    {
        ev->v3_lateral_bad_penalty = 1.5 + ( align_ratio - setting->mP9U11ShortEscapeV3LateralBadRatio );
    }

    if ( ev->reach_cycles <= max_reach )
    {
        ev->v3_body_reach_score = 1.0;
    }
    else
    {
        ev->v3_body_reach_score = std::max(
            0.0, 1.0 - ( ev->reach_cycles - max_reach ) / 3.0 );
    }

    if ( ev->dist_u11_to_target_at_handoff <= body_dist_start )
    {
        ev->v3_handoff_body_distance_penalty = 0.0;
    }
    else
    {
        ev->v3_handoff_body_distance_penalty
            = 0.5 * ( ev->dist_u11_to_target_at_handoff - body_dist_start );
    }

    if ( setting->mP9U11ShortEscapeV3PreferDx3In8
         && u11SlotDxInNear( ev->dx, ev->inward, 3.0, 8.0 ) )
    {
        ev->v3_shallow_halfspace_score += 1.2;
    }
    if ( setting->mP9U11ShortEscapeV3PreferDx3In10
         && u11SlotDxInNear( ev->dx, ev->inward, 3.0, 10.0 ) )
    {
        ev->v3_shallow_halfspace_score += 1.0;
    }
    if ( setting->mP9U11ShortEscapeV3PreferDx4In8
         && u11SlotDxInNear( ev->dx, ev->inward, 4.0, 8.0 ) )
    {
        ev->v3_shallow_halfspace_score += 0.9;
    }
    if ( u11SlotDxInNear( ev->dx, ev->inward, 4.0, 10.0 ) )
    {
        if ( ev->body_physical_gate && ev->reach_cycles <= max_reach )
        {
            ev->v3_shallow_halfspace_score += 0.35;
        }
        else
        {
            ev->v3_shallow_halfspace_score -= 0.4;
        }
    }

    if ( ev->inward > setting->mP9U11ShortEscapeV3MaxInwardPreferred )
    {
        ev->v3_deep_inward_penalty = setting->mP9U11ShortEscapeV3DeepInwardPenalty
            * ( ev->inward - setting->mP9U11ShortEscapeV3MaxInwardPreferred ) / 2.0;
    }
    if ( ev->inward >= 14.0 )
    {
        ev->v3_deep_inward_penalty += setting->mP9U11ShortEscapeV3DeepInwardPenalty;
    }
    if ( std::strcmp( ev->lane, "center" ) == 0 && ev->inward >= 10.0 )
    {
        ev->v3_deep_inward_penalty += 0.5;
    }

    if ( std::strcmp( ev->v3_family, "continue_run" ) == 0 )
    {
        ev->v3_continue_run_bonus = 0.6;
        if ( u11_pos.isValid() )
        {
            const double closing = u11_pos.dist( ev->slot );
            if ( closing <= body_dist_start + 1.0 )
            {
                ev->v3_continue_run_bonus += 0.35;
            }
        }
    }

    ev->v3_physical_gate_proxy_score = ev->body_physical_gate ? 1.0 : -1.0;

    ev->score += 1.4 * ev->v3_forward_body_score
        + 1.0 * ev->v3_aligned_body_score
        + 1.1 * ev->v3_body_reach_score
        + 0.9 * ev->v3_shallow_halfspace_score
        + 0.8 * ev->v3_physical_gate_proxy_score
        + ev->v3_continue_run_bonus
        - ev->v3_deep_inward_penalty
        - ev->v3_lateral_bad_penalty
        - ev->v3_backward_body_penalty
        - ev->v3_handoff_body_distance_penalty;
}

void
applyV3CandidateScoreAdjustments( const rcsc::WorldModel & wm,
                                  U11CandEval * evals,
                                  const int eval_count,
                                  const rcsc::Vector2D & p9_pos,
                                  const rcsc::Vector2D & u11_pos,
                                  const rcsc::Vector2D & ball_pos,
                                  const OffensiveMoveSetting * setting,
                                  P9HalfSpaceSupportDecision * decision )
{
    if ( ! setting || ! setting->mUseP9U11ShortEscapeSlotGeometryV3
         || ! evals || eval_count <= 0 )
    {
        return;
    }

    if ( decision )
    {
        decision->slot_geometry_v3_enabled = true;
        decision->v3_candidate_count = countValidU11Candidates( evals, eval_count );
    }

    for ( int i = 0; i < eval_count; ++i )
    {
        if ( ! evals[i].valid )
        {
            continue;
        }
        const rcsc::Vector2D u11_est = estimateU11PosAtHandoff(
            u11_pos, evals[i].slot, 1.0 );
        computeU11BodyPassMetrics( ball_pos, u11_est, setting, &evals[i] );
        evals[i].dist_u11_to_target_at_handoff = u11_est.dist( evals[i].slot );
        scoreU11V3CandidateComponents( &evals[i], u11_pos, setting );
    }

    for ( int i = 0; i < eval_count; ++i )
    {
        if ( ! evals[i].valid )
        {
            continue;
        }
        const bool backward_only = evals[i].body_pass_dx
            < setting->mP9U11ShortEscapeV3ForwardDxMin;
        if ( u11V3HardRejectCandidate( evals[i], setting, false ) )
        {
            evals[i].valid = false;
            if ( backward_only )
            {
                evals[i].reject_reason = "v3_backward_body";
            }
            else if ( evals[i].body_lateral_bad )
            {
                evals[i].reject_reason = "v3_lateral_bad";
            }
            else if ( evals[i].reach_cycles > 7.0 )
            {
                evals[i].reject_reason = "v3_reach";
            }
            else if ( evals[i].dist_u11_to_target_at_handoff > 6.0 )
            {
                evals[i].reject_reason = "v3_handoff_distance";
            }
            else if ( evals[i].inward >= 12.0 )
            {
                evals[i].reject_reason = "v3_deep_inward";
            }
            else if ( ! evals[i].body_physical_gate )
            {
                evals[i].reject_reason = "v3_physical_gate";
            }
            else if ( ! evals[i].body_ball_toward )
            {
                evals[i].reject_reason = "v3_ball_not_toward";
            }
            else if ( std::strcmp( evals[i].lane, "wing" ) == 0 )
            {
                evals[i].reject_reason = "v3_wing";
            }
            else
            {
                evals[i].reject_reason = "v3_reject";
            }
        }
    }

    if ( countValidU11Candidates( evals, eval_count ) == 0 )
    {
        for ( int i = 0; i < eval_count; ++i )
        {
            if ( std::strcmp( evals[i].reject_reason, "v3_backward_body" ) != 0 )
            {
                continue;
            }
            if ( std::strcmp( evals[i].v3_family, "continue_run" ) != 0
                 && std::strcmp( evals[i].v3_family, "fallback_current" ) != 0 )
            {
                continue;
            }
            if ( ! u11V3HardRejectCandidate( evals[i], setting, true ) )
            {
                evals[i].valid = true;
                evals[i].reject_reason = "";
            }
        }
    }
}

void
fillV3DecisionFromChosen( P9HalfSpaceSupportDecision * decision,
                          const U11CandEval * chosen,
                          const U11CandEval * before_v3,
                          const rcsc::Vector2D & u11_pos )
{
    if ( ! decision || ! chosen )
    {
        return;
    }
    decision->slot_geometry_v3_used = true;
    if ( before_v3 && before_v3->valid )
    {
        decision->v3_chosen_candidate_before_dx = before_v3->dx;
        decision->v3_chosen_candidate_before_inward = before_v3->inward;
    }
    decision->v3_chosen_candidate_after_dx = chosen->dx;
    decision->v3_chosen_candidate_after_inward = chosen->inward;
    decision->v3_selected_family = chosen->v3_family;
    decision->v3_forward_body_score = chosen->v3_forward_body_score;
    decision->v3_body_reach_score = chosen->v3_body_reach_score;
    decision->v3_shallow_halfspace_score = chosen->v3_shallow_halfspace_score;
    decision->v3_deep_inward_penalty = chosen->v3_deep_inward_penalty;
    decision->v3_lateral_bad_penalty = chosen->v3_lateral_bad_penalty;
    decision->v3_backward_body_penalty = chosen->v3_backward_body_penalty;
    decision->v3_handoff_body_distance_penalty = chosen->v3_handoff_body_distance_penalty;
    decision->v3_continue_run_bonus = chosen->v3_continue_run_bonus;
    decision->v3_physical_gate_proxy_score = chosen->v3_physical_gate_proxy_score;
    decision->estimated_u11_pos_at_handoff = chosen->u11_est_at_handoff;
    decision->estimated_pass_dx_to_body = chosen->body_pass_dx;
    decision->estimated_pass_dy_to_body = chosen->body_pass_dy;
    decision->estimated_pass_direction_to_body = chosen->body_pass_dir;
    decision->estimated_lateral_bad_to_body = chosen->body_lateral_bad;
    if ( u11_pos.isValid() )
    {
        decision->u11_distance_to_target_at_selection = u11_pos.dist( chosen->slot );
    }
    decision->u11_distance_to_target_est_handoff = chosen->dist_u11_to_target_at_handoff;
}

int
appendU11V3ContinueRunCandidates( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & p9_pos,
                                  const rcsc::Vector2D & u11_pos,
                                  const rcsc::Vector2D & ball_pos,
                                  const OffensiveMoveSetting * setting,
                                  const bool unmark_mode,
                                  const double current_mark,
                                  U11CandEval * evals,
                                  const int eval_count )
{
    if ( ! setting || ! setting->mUseP9U11ShortEscapeSlotGeometryV3
         || ! u11_pos.isValid() || ! evals )
    {
        return eval_count;
    }

    static const double advances[] = { 2.0, 3.0 };
    static const double inwards[] = { 4.0, 6.0, 8.0 };
    int count = eval_count;
    for ( std::size_t ai = 0; ai < sizeof( advances ) / sizeof( advances[0] ); ++ai )
    {
        for ( std::size_t ii = 0; ii < sizeof( inwards ) / sizeof( inwards[0] ); ++ii )
        {
            if ( count >= kMaxU11SlotCandidates )
            {
                return count;
            }
            const rcsc::Vector2D slot = computeU11ContinueRunSlot(
                u11_pos, advances[ai], inwards[ii] );
            const double dx = slot.x - p9_pos.x;
            U11CandEval ev = evaluateU11CandidateAtSlot(
                wm, p9_pos, u11_pos, ball_pos, setting,
                slot, dx, inwards[ii], unmark_mode, current_mark, "continue_run" );
            if ( ev.valid )
            {
                evals[count++] = ev;
            }
        }
    }
    return count;
}

int
appendU11V3FallbackCurrentCandidate( const rcsc::WorldModel & wm,
                                     const rcsc::Vector2D & p9_pos,
                                     const rcsc::Vector2D & u11_pos,
                                     const rcsc::Vector2D & ball_pos,
                                     const OffensiveMoveSetting * setting,
                                     const bool unmark_mode,
                                     const double current_mark,
                                     U11CandEval * evals,
                                     const int eval_count )
{
    if ( ! setting || ! setting->mUseP9U11ShortEscapeSlotGeometryV3
         || ! u11_pos.isValid() || ! evals
         || eval_count >= kMaxU11SlotCandidates )
    {
        return eval_count;
    }

    rcsc::Vector2D slot = u11_pos;
    const rcsc::AbstractPlayerObject * u11 = wm.ourPlayer( 11 );
    if ( u11 && u11->vel().r() > 0.15 )
    {
        const rcsc::Vector2D dir = u11->vel() / u11->vel().r();
        slot = clampField( u11_pos + dir * 2.0 );
    }
    else
    {
        slot = computeU11ContinueRunSlot( u11_pos, 2.0, 6.0 );
    }
    const double dx = slot.x - p9_pos.x;
    const double inward = std::fabs( u11_pos.y - slot.y );
    U11CandEval ev = evaluateU11CandidateAtSlot(
        wm, p9_pos, u11_pos, ball_pos, setting,
        slot, dx, inward, unmark_mode, current_mark, "fallback_current" );
    evals[eval_count] = ev;
    return eval_count + 1;
}

bool
selectU11ScoredSlotGrid( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & p9_pos,
                         const rcsc::Vector2D & u11_pos,
                         const rcsc::Vector2D & ball_pos,
                         const OffensiveMoveSetting * setting,
                         const bool unmark_mode,
                         const double current_mark,
                         U11CandEval * evals,
                         int eval_count,
                         U11CandEval * out_chosen,
                         int * out_index,
                         P9HalfSpaceSupportDecision * decision,
                         int * out_active_count )
{
    applyV2CandidateScoreAdjustments( evals, eval_count, setting, decision );

    U11CandEval before_v3;
    int before_index = -1;
    const bool have_before = selectU11SlotFromEvals(
        evals, eval_count, true, &before_v3, &before_index );

    int active_count = eval_count;
    if ( setting->mUseP9U11ShortEscapeSlotGeometryV3 )
    {
        applyV3CandidateScoreAdjustments(
            wm, evals, active_count, p9_pos, u11_pos, ball_pos, setting, decision );
        if ( countValidU11Candidates( evals, active_count ) == 0 )
        {
            active_count = appendU11V3FallbackCurrentCandidate(
                wm, p9_pos, u11_pos, ball_pos, setting,
                unmark_mode, current_mark, evals, active_count );
            applyV3CandidateScoreAdjustments(
                wm, evals, active_count, p9_pos, u11_pos, ball_pos, setting, decision );
        }
    }

    U11CandEval chosen;
    int chosen_index = -1;
    if ( ! selectU11SlotFromEvals(
             evals, active_count, true, &chosen, &chosen_index ) )
    {
        if ( decision && setting->mUseP9U11ShortEscapeSlotGeometryV3 )
        {
            decision->candidate_rejected_by_v3_reason = "no_valid_candidate";
        }
        return false;
    }

    if ( setting->mUseP9U11ShortEscapeSlotGeometryV3 )
    {
        fillV3DecisionFromChosen(
            decision,
            &chosen,
            have_before ? &before_v3 : nullptr,
            u11_pos );
    }

    if ( out_chosen )
    {
        *out_chosen = chosen;
    }
    if ( out_index )
    {
        *out_index = chosen_index;
    }
    if ( out_active_count )
    {
        *out_active_count = active_count;
    }
    return true;
}

bool
u11HandoffFreezeActive( const P9HeldAssignment * held,
                        const OffensiveMoveSetting * setting,
                        const int cycle,
                        int * remaining_out )
{
    if ( ! setting || ! u11SlotGeometryV2OrV3Enabled( setting )
         || ! held || held->handoff_freeze_started_cycle < 0 )
    {
        if ( remaining_out )
        {
            *remaining_out = -1;
        }
        return false;
    }
    const int freeze = std::max(
        0, static_cast< int >( setting->mP9U11ShortEscapeHandoffFreezeCycles ) );
    const int elapsed = cycle - held->handoff_freeze_started_cycle;
    const int remaining = freeze - elapsed;
    if ( remaining_out )
    {
        *remaining_out = remaining;
    }
    return remaining > 0;
}

void
fillV2HandoffFreezeDecision( const P9HeldAssignment * held,
                             const OffensiveMoveSetting * setting,
                             const int cycle,
                             P9HalfSpaceSupportDecision * decision )
{
    if ( ! decision || ! setting )
    {
        return;
    }
    decision->slot_geometry_v2_enabled = u11SlotGeometryV2OrV3Enabled( setting );
    if ( ! u11SlotGeometryV2OrV3Enabled( setting ) )
    {
        return;
    }
    int remaining = -1;
    decision->handoff_freeze_started_cycle = held
        ? held->handoff_freeze_started_cycle
        : -1;
    decision->handoff_freeze_active = u11HandoffFreezeActive(
        held, setting, cycle, &remaining );
    decision->handoff_freeze_remaining = remaining;
}

bool
findCurrentTargetEval( const U11CandEval * evals,
                       const int eval_count,
                       const rcsc::Vector2D & held_target,
                       U11CandEval * out )
{
    const U11CandEval * best = nullptr;
    double best_dist = 999.0;
    for ( int i = 0; i < eval_count; ++i )
    {
        if ( ! evals[i].valid || ! evals[i].slot.isValid() )
        {
            continue;
        }
        const double d = held_target.dist( evals[i].slot );
        if ( d < best_dist )
        {
            best_dist = d;
            best = &evals[i];
        }
    }
    if ( ! best || best_dist > 2.5 )
    {
        return false;
    }
    if ( out )
    {
        *out = *best;
    }
    return true;
}

bool
tryApplyV2RetargetStability( const rcsc::WorldModel & wm,
                             const rcsc::Vector2D & p9_pos,
                             const rcsc::Vector2D & u11_pos,
                             const OffensiveMoveSetting * setting,
                             const double current_mark,
                             const U11CandEval * evals,
                             const int eval_count,
                             P9HeldAssignment * held,
                             U11CandEval * io_chosen,
                             P9HalfSpaceSupportDecision * decision )
{
    if ( ! setting || ! u11SlotGeometryV2OrV3Enabled( setting )
         || ! held || ! io_chosen || ! decision
         || ! held->target.isValid() )
    {
        return true;
    }

    fillV2HandoffFreezeDecision( held, setting, wm.time().cycle(), decision );
    decision->slot_geometry_v2_used = true;

    const bool current_heavily = current_mark >= 0.0
        && current_mark < setting->mP9U11ShortEscapeHeavyMarkDist;
    decision->current_target_heavily_marked = current_heavily;

    const double cur_u11_dist = u11_pos.isValid()
        ? u11_pos.dist( held->target )
        : -1.0;
    const bool u11_closing = held->prev_u11_dist_to_target >= 0.0
        && cur_u11_dist >= 0.0
        && cur_u11_dist < held->prev_u11_dist_to_target - 0.15;
    decision->u11_closing_to_current_target = u11_closing;

    const double move_dist = held->target.dist( io_chosen->slot );
    decision->target_move_distance = move_dist;
    decision->chosen_candidate_before_v2_dx = io_chosen->dx;
    decision->chosen_candidate_before_v2_inward = io_chosen->inward;

    U11CandEval current_ev;
    const bool have_current = findCurrentTargetEval(
        evals, eval_count, held->target, &current_ev );
    if ( have_current )
    {
        decision->current_target_score = current_ev.score;
    }
    decision->new_candidate_score = io_chosen->score;
    decision->score_delta = decision->new_candidate_score
        - decision->current_target_score;

    if ( decision->handoff_freeze_active && ! current_heavily )
    {
        const bool severe = slotTooCongested( held->target, p9_pos );
        if ( ! severe )
        {
            decision->retarget_blocked_by_handoff_freeze = true;
            decision->v2_kept_previous_target = true;
            return false;
        }
        decision->retarget_allowed_reason = "congestion_severe";
    }

    const double max_move
        = setting->mP9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark;
    if ( move_dist > max_move && ! current_heavily )
    {
        bool allow = false;
        const char * reason = "";
        if ( ! u11_closing
             && decision->score_delta > 1.5
             && have_current
             && io_chosen->reach_cycles <= current_ev.reach_cycles + 0.5 )
        {
            allow = true;
            reason = "score_reach_improved";
        }
        else if ( ! u11_closing && decision->score_delta > 2.0 )
        {
            allow = true;
            reason = "large_score_gain";
        }

        if ( ! allow )
        {
            decision->retarget_blocked_by_stability = true;
            decision->v2_kept_previous_target = true;
            return false;
        }
        decision->retarget_allowed_reason = reason;
    }
    else
    {
        decision->retarget_allowed_reason = move_dist <= max_move
            ? "small_move"
            : "current_heavily_marked";
    }

    decision->v2_changed_target = true;
    decision->chosen_candidate_after_v2_dx = io_chosen->dx;
    decision->chosen_candidate_after_v2_inward = io_chosen->inward;
    return true;
}

int
buildU11SlotEvalGrid( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & p9_pos,
                      const rcsc::Vector2D & u11_pos,
                      const rcsc::Vector2D & ball_pos,
                      const OffensiveMoveSetting * setting,
                      const bool unmark_mode,
                      const double current_mark,
                      U11CandEval * evals )
{
    U11SlotCandSpec specs[kMaxU11SlotCandidates];
    int spec_count = 0;
    fillV1CandidateSpecs( specs, &spec_count );
    int eval_count = 0;
    for ( int i = 0; i < spec_count && eval_count < kMaxU11SlotCandidates; ++i )
    {
        if ( setting && setting->mUseP9U11ShortEscapeSlotGeometryV3
             && specs[i].inward >= 12.0 && ! specs[i].deep_only )
        {
            continue;
        }
        evals[eval_count] = evaluateU11Candidate(
            wm, p9_pos, u11_pos, ball_pos, setting,
            specs[i].dx, specs[i].inward, unmark_mode, current_mark );
        if ( specs[i].deep_only && ! evals[eval_count].valid
             && std::strcmp( evals[eval_count].reject_reason, "too_far" ) == 0 )
        {
            continue;
        }
        ++eval_count;
    }
    if ( setting && setting->mUseP9U11ShortEscapeSlotGeometryV3
         && u11_pos.isValid() )
    {
        eval_count = appendU11V3ContinueRunCandidates(
            wm, p9_pos, u11_pos, ball_pos, setting,
            unmark_mode, current_mark, evals, eval_count );
    }
    return eval_count;
}

bool
u11SlotValid( const rcsc::WorldModel & wm,
              const rcsc::Vector2D & p9_pos,
              const rcsc::Vector2D & u11_pos,
              const rcsc::Vector2D & slot,
              const OffensiveMoveSetting * setting,
              double * mark_dist )
{
    if ( ! slot.isValid() || ! setting )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( slot ), "half_space" ) != 0
         && std::strcmp( gameAnalysisAttackLaneFromPos( slot ), "center" ) != 0 )
    {
        return false;
    }
    const double d_p9 = p9_pos.dist( slot );
    if ( d_p9 < setting->mP9U11ShortEscapeMinDistP9ToTarget
         || d_p9 > setting->mP9U11ShortEscapeMaxDistP9ToTarget )
    {
        return false;
    }
    if ( slot.x < p9_pos.x - 0.5 )
    {
        return false;
    }
    if ( u11_pos.isValid()
         && u11_pos.dist( slot ) > setting->mP9U11ShortEscapeMaxAssignmentDistance )
    {
        return false;
    }
    if ( rcsc::ServerParam::i().useOffside() )
    {
        if ( slot.x > wm.offsideLineX() - 1.0 )
        {
            return false;
        }
    }
    const double md = nearestOpponentToPoint( wm, slot );
    if ( mark_dist )
    {
        *mark_dist = md;
    }
    return true;
}

bool
selectU11ShortEscapeTarget( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & p9_pos,
                            const rcsc::Vector2D & u11_pos,
                            const OffensiveMoveSetting * setting,
                            rcsc::Vector2D * out_target,
                            double * out_mark,
                            bool * mark_adjusted,
                            const char ** adjust_reason,
                            P9HalfSpaceSupportDecision * decision )
{
    if ( ! out_target || ! setting )
    {
        return false;
    }

    const rcsc::Vector2D ball_pos = wm.ball().pos().isValid()
        ? wm.ball().pos()
        : p9_pos;
    const bool use_scored = u11ScoredSlotGridEnabled( setting );

    if ( use_scored )
    {
        U11CandEval evals[kMaxU11SlotCandidates];
        const int eval_count = buildU11SlotEvalGrid(
            wm, p9_pos, u11_pos, ball_pos, setting, false, -1.0, evals );
        U11CandEval chosen;
        int chosen_index = -1;
        int active_count = eval_count;
        if ( ! selectU11ScoredSlotGrid(
                 wm, p9_pos, u11_pos, ball_pos, setting,
                 false, -1.0, evals, eval_count,
                 &chosen, &chosen_index, decision, &active_count ) )
        {
            clearSlotEvalDecision( decision );
            writeSlotEvalDecision(
                decision, evals, active_count, nullptr, "score", true, setting );
            return false;
        }
        if ( chosen.mark_dist >= 0.0
             && chosen.mark_dist < setting->mP9U11ShortEscapeHeavyMarkDist )
        {
            clearSlotEvalDecision( decision );
            writeSlotEvalDecision(
                decision, evals, active_count, nullptr, "score", true, setting );
            return false;
        }
        writeSlotEvalDecision(
            decision, evals, active_count, &chosen, "score", true, setting );
        if ( decision )
        {
            decision->chosen_candidate_index = chosen_index;
            decision->target_changed_by_v1 = true;
            if ( u11SlotGeometryV2OrV3Enabled( setting ) )
            {
                decision->chosen_candidate_after_v2_dx = chosen.dx;
                decision->chosen_candidate_after_v2_inward = chosen.inward;
            }
            decision->nearest_opp_to_pass_path = nearestOpponentToPassPath(
                wm, ball_pos, chosen.slot );
        }
        *out_target = chosen.slot;
        if ( out_mark )
        {
            *out_mark = chosen.mark_dist;
        }
        if ( mark_adjusted )
        {
            *mark_adjusted = std::fabs( chosen.dx - setting->mP9U11ShortEscapeDx ) > 0.1
                || std::fabs( chosen.inward - setting->mP9U11ShortEscapeInward ) > 0.1;
        }
        if ( adjust_reason )
        {
            if ( setting->mUseP9U11ShortEscapeSlotGeometryV3 )
            {
                *adjust_reason = "slot_geometry_v3";
            }
            else if ( setting->mUseP9U11ShortEscapeSlotGeometryV2 )
            {
                *adjust_reason = "slot_geometry_v2";
            }
            else
            {
                *adjust_reason = "slot_geometry_v1";
            }
        }
        return true;
    }

    const double base_dx = setting->mP9U11ShortEscapeDx;
    const double base_inward = setting->mP9U11ShortEscapeInward;

    struct Cand {
        double dx;
        double inward;
        const char * tag;
    };
    const Cand candidates[] = {
        { base_dx, base_inward, "base" },
        { base_dx, base_inward + 2.0, "inward_plus2" },
        { base_dx, std::max( 3.0, base_inward - 2.0 ), "inward_minus2" },
        { base_dx + 2.0, base_inward, "dx_plus2" },
        { base_dx + 1.0, base_inward, "dx_plus1" },
        { 0.0, base_inward, "dx_zero" },
    };

    rcsc::Vector2D best = rcsc::Vector2D::INVALIDATED;
    double best_mark = -1.0;
    const char * best_tag = "base";

    for ( std::size_t i = 0; i < sizeof( candidates ) / sizeof( candidates[0] ); ++i )
    {
        const rcsc::Vector2D slot = computeU11ShortEscapeSlot(
            p9_pos, candidates[i].dx, candidates[i].inward );
        double md = -1.0;
        if ( ! u11SlotValid( wm, p9_pos, u11_pos, slot, setting, &md ) )
        {
            continue;
        }
        if ( md > best_mark )
        {
            best_mark = md;
            best = slot;
            best_tag = candidates[i].tag;
        }
    }

    if ( ! best.isValid() )
    {
        return false;
    }

    if ( best_mark >= 0.0
         && best_mark < setting->mP9U11ShortEscapeHeavyMarkDist )
    {
        return false;
    }

    if ( decision )
    {
        decision->slot_geometry_v1_enabled = false;
        decision->slot_geometry_v1_used = false;
        decision->chosen_by = "mark";
    }

    *out_target = best;
    if ( out_mark )
    {
        *out_mark = best_mark;
    }
    if ( mark_adjusted )
    {
        *mark_adjusted = std::strcmp( best_tag, "base" ) != 0;
    }
    if ( adjust_reason )
    {
        *adjust_reason = best_tag;
    }
    return true;
}

bool
u11UnmarkAssistSlotValid( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & p9_pos,
                          const rcsc::Vector2D & u11_pos,
                          const rcsc::Vector2D & slot,
                          const OffensiveMoveSetting * setting,
                          const double current_mark,
                          double * mark_dist )
{
    if ( ! slot.isValid() || ! setting )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( slot ), "half_space" ) != 0 )
    {
        return false;
    }
    const double d_p9 = p9_pos.dist( slot );
    if ( d_p9 < setting->mP9U11ShortEscapeMinDistP9ToTarget
         || d_p9 > setting->mP9U11ShortEscapeMaxDistP9ToTarget )
    {
        return false;
    }
    if ( slot.x < p9_pos.x - 0.5 )
    {
        return false;
    }
    if ( std::fabs( slot.y ) >= std::fabs( p9_pos.y ) - 0.5 )
    {
        return false;
    }
    const double shift_limit = setting->mP9U11ShortEscapeMaxAssignmentDistance + 4.0;
    if ( u11_pos.isValid() && u11_pos.dist( slot ) > shift_limit )
    {
        return false;
    }
    if ( rcsc::ServerParam::i().useOffside()
         && slot.x > wm.offsideLineX() - 1.0 )
    {
        return false;
    }
    if ( slotTooCongested( slot, p9_pos ) )
    {
        return false;
    }
    const double md = nearestOpponentToPoint( wm, slot );
    if ( mark_dist )
    {
        *mark_dist = md;
    }
    if ( md >= 0.0 && md < setting->mP9U11ShortEscapeHeavyMarkDist )
    {
        return false;
    }
    if ( md <= current_mark + 0.05 )
    {
        return false;
    }
    return true;
}

bool
tryU11MarkEscapeRetarget( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & p9_pos,
                          const rcsc::Vector2D & u11_pos,
                          const OffensiveMoveSetting * setting,
                          const double current_mark,
                          P9HeldAssignment * held,
                          P9HalfSpaceSupportDecision * decision )
{
    if ( ! held || ! decision || ! setting || ! p9_pos.isValid() )
    {
        return false;
    }

    decision->base_mark_dist = current_mark;
    if ( held->target_base.isValid() )
    {
        decision->target_base = held->target_base;
    }
    else
    {
        decision->target_base = computeU11ShortEscapeSlot( p9_pos, 3.0, 8.0 );
    }

    const rcsc::Vector2D ball_pos = wm.ball().pos().isValid()
        ? wm.ball().pos()
        : p9_pos;
    const bool use_scored = u11ScoredSlotGridEnabled( setting );

    if ( use_scored )
    {
        U11CandEval evals[kMaxU11SlotCandidates];
        const int eval_count = buildU11SlotEvalGrid(
            wm, p9_pos, u11_pos, ball_pos, setting, true, current_mark, evals );
        U11CandEval chosen;
        int chosen_index = -1;
        int active_count = eval_count;
        const bool picked = selectU11ScoredSlotGrid(
            wm, p9_pos, u11_pos, ball_pos, setting,
            true, current_mark, evals, eval_count,
            &chosen, &chosen_index, decision, &active_count );
        writeSlotEvalDecision(
            decision, evals, active_count, picked ? &chosen : nullptr, "score", true, setting );
        if ( ! picked || ! chosen.slot.isValid() || chosen_index < 0 )
        {
            return false;
        }
        if ( ! tryApplyV2RetargetStability(
                 wm, p9_pos, u11_pos, setting, current_mark,
                 evals, active_count, held, &chosen, decision ) )
        {
            return false;
        }
        held->target = chosen.slot;
        S_p9_u11_short_escape_public.target = chosen.slot;
        decision->target = chosen.slot;
        decision->target_lane = chosen.lane;
        decision->target_mark_dist = chosen.mark_dist;
        decision->nearest_opponent_to_target = chosen.mark_dist;
        decision->mark_escape_retargeted = true;
        decision->chosen_candidate_index = chosen_index;
        decision->chosen_candidate_mark_dist = chosen.mark_dist;
        decision->distance_p9_to_target = chosen.dist_p9;
        decision->shift_required = chosen.shift;
        decision->distance_to_target = chosen.shift;
        decision->target_changed_by_v1 = true;
        decision->nearest_opp_to_pass_path = nearestOpponentToPassPath(
            wm, ball_pos, chosen.slot );
        return true;
    }

    struct Cand {
        double dx;
        double inward;
    };
    const Cand candidates[] = {
        { 3.0, 8.0 },
        { 3.0, 10.0 },
        { 3.0, 6.0 },
        { 4.0, 8.0 },
        { 2.0, 8.0 },
        { 4.0, 6.0 },
        { 2.0, 10.0 },
    };

    rcsc::Vector2D best = rcsc::Vector2D::INVALIDATED;
    double best_mark = current_mark;
    int best_index = -1;
    int valid_count = 0;

    for ( std::size_t i = 0; i < sizeof( candidates ) / sizeof( candidates[0] ); ++i )
    {
        const rcsc::Vector2D slot = computeU11ShortEscapeSlot(
            p9_pos, candidates[i].dx, candidates[i].inward );
        double md = -1.0;
        if ( ! u11UnmarkAssistSlotValid(
                 wm, p9_pos, u11_pos, slot, setting, current_mark, &md ) )
        {
            continue;
        }
        ++valid_count;
        if ( md > best_mark + 0.05 )
        {
            best_mark = md;
            best = slot;
            best_index = static_cast< int >( i );
        }
    }

    decision->candidate_count = valid_count;
    decision->slot_geometry_v1_enabled = false;
    decision->slot_geometry_v1_used = false;
    decision->chosen_by = "mark";

    if ( ! best.isValid() || best_index < 0 )
    {
        return false;
    }

    held->target = best;
    S_p9_u11_short_escape_public.target = best;
    decision->target = best;
    decision->target_lane = gameAnalysisAttackLaneFromPos( best );
    decision->target_mark_dist = best_mark;
    decision->nearest_opponent_to_target = best_mark;
    decision->mark_escape_retargeted = true;
    decision->chosen_candidate_index = best_index;
    decision->chosen_candidate_mark_dist = best_mark;
    decision->distance_p9_to_target = p9_pos.dist( best );
    decision->shift_required = u11_pos.dist( best );
    decision->distance_to_target = decision->shift_required;
    return true;
}

bool
detectU11ShortEscapeWingContext( const rcsc::WorldModel & wm,
                                 rcsc::Vector2D * ball_pos,
                                 rcsc::Vector2D * p9_pos,
                                 const OffensiveMoveSetting * setting )
{
    if ( ! ball_pos || ! p9_pos || ! setting )
    {
        return false;
    }
    *ball_pos = wm.ball().pos();
    if ( ! ball_pos->isValid() )
    {
        return false;
    }

    bool kickable = false;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    OffensiveMoveSetting proxy = *setting;
    proxy.mP9HalfSpaceSupportMinDistToGoal = setting->mP9U11ShortEscapeMinP9DistToGoal;
    proxy.mP9HalfSpaceSupportMaxDistToGoal = setting->mP9U11ShortEscapeMaxP9DistToGoal;
    if ( p9OnWingKickable( wm, &proxy, &carrier_pos, &kickable ) )
    {
        *p9_pos = carrier_pos;
        return true;
    }

    return detectBallWingProgression( wm, ball_pos, p9_pos, &proxy );
}

bool
poorSupportForU11Escape( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & p9_pos,
                         const OffensiveMoveSetting * setting,
                         const char ** reason )
{
    int forward_support = 0;
    int central_support = 0;
    countSupportAroundP9( wm, p9_pos, &forward_support, &central_support );

    int lateral_near = 0;
    int nearby = 0;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == 9 || unum == 11 )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || ! tm->pos().isValid() )
        {
            continue;
        }
        const double pass_dist = tm->pos().dist( p9_pos );
        if ( pass_dist <= kNearCarrierMaxDist )
        {
            ++nearby;
            if ( std::strcmp( gameAnalysisAttackLaneFromPos( tm->pos() ), "wing" ) == 0 )
            {
                ++lateral_near;
            }
        }
    }

    const double p9_opp = nearestOpponentToPoint( wm, p9_pos );
    const bool pressure = p9_opp >= 0.0 && p9_opp < setting->mP9U11ShortEscapeMinOpponentDist;

    if ( forward_support < 1 || central_support < 1 )
    {
        if ( reason )
        {
            *reason = "insufficient_safe_pass_support";
        }
        return true;
    }
    if ( pressure && central_support < 1 )
    {
        if ( reason )
        {
            *reason = "under_pressure_no_escape";
        }
        return true;
    }
    if ( lateral_near >= 1 && central_support < 1 )
    {
        if ( reason )
        {
            *reason = "lateral_support_only";
        }
        return true;
    }
    if ( nearby >= 2 && central_support < 1 )
    {
        if ( reason )
        {
            *reason = "visual_not_passable_support";
        }
        return true;
    }
    (void)setting;
    return false;
}

bool
u11HandoffWindowActive( const P9HeldAssignment * held,
                        const OffensiveMoveSetting * setting,
                        const int cycle )
{
    if ( ! held || ! setting || ! held->handoff_extended || held->p9_carrier_cycle < 0 )
    {
        return false;
    }
    const int rel = cycle - held->p9_carrier_cycle;
    const int extend = std::max(
        0, setting->mP9U11ShortEscapeExtendCyclesAfterP9Carrier );
    return rel >= 0 && rel <= extend;
}

void
classifyU11TargetMark( const double mark_dist,
                       const OffensiveMoveSetting * setting,
                       bool * target_marked,
                       bool * target_heavily_marked )
{
    if ( ! target_marked || ! target_heavily_marked || ! setting )
    {
        return;
    }
    *target_marked = mark_dist >= 0.0
        && mark_dist < setting->mP9U11ShortEscapeMinOpponentDist;
    *target_heavily_marked = mark_dist >= 0.0
        && mark_dist < setting->mP9U11ShortEscapeHeavyMarkDist;
}

const char *
eventTypeForU11ShortEscape( const P9HalfSpaceSupportDecision & decision )
{
    if ( decision.handoff_extended_this_cycle )
    {
        return "p9_u11_short_escape_handoff_extended";
    }
    if ( decision.assignment_created )
    {
        return "p9_u11_short_escape_assignment_created";
    }
    if ( decision.hold_window_expired )
    {
        return "p9_u11_short_escape_assignment_expired";
    }
    if ( decision.assignment_released )
    {
        return "p9_u11_short_escape_assignment_released";
    }
    if ( decision.reached_target && decision.assignment_active
         && decision.cycles_to_reach >= 0
         && decision.cycles_to_reach == decision.hold_cycle_index )
    {
        return "p9_u11_short_escape_assignment_reached";
    }
    if ( decision.trigger_fired )
    {
        return "p9_u11_short_escape_trigger";
    }
    if ( decision.apply )
    {
        return "p9_u11_short_escape_assignment_executed";
    }
    return "p9_u11_short_escape_skip";
}

void
fillU11ShortEscapeTimingFields( const rcsc::WorldModel & wm,
                                const P9HeldAssignment * held,
                                P9HalfSpaceSupportDecision * decision,
                                const OffensiveMoveSetting * setting )
{
    if ( ! held || ! decision || ! setting )
    {
        return;
    }
    decision->assignment_id = held->assignment_cycle;
    decision->trigger_cycle = held->assignment_cycle;
    decision->created_cycle = held->assignment_cycle;
    decision->p9_carrier_cycle = held->p9_carrier_cycle;
    decision->handoff_extended = held->handoff_extended;
    decision->handoff_window_active = u11HandoffWindowActive(
        held, setting, wm.time().cycle() );

    const rcsc::Vector2D u11_pos = wm.self().pos();
    const double dist_to_target = u11_pos.isValid() && held->target.isValid()
        ? u11_pos.dist( held->target )
        : -1.0;
    const bool in_pocket = dist_to_target >= 0.0 && dist_to_target <= kReachTargetDist;
    const double mark_dist = decision->target_mark_dist;

    if ( held->p9_carrier_cycle >= 0 )
    {
        const int rel = wm.time().cycle() - held->p9_carrier_cycle;
        if ( S_p9_u11_short_escape_public.reached )
        {
            if ( S_p9_u11_short_escape_public.cycles_to_reach >= 0
                 && held->p9_carrier_cycle > held->assignment_cycle
                 && S_p9_u11_short_escape_public.cycles_to_reach
                    < held->p9_carrier_cycle - held->assignment_cycle )
            {
                decision->reached_before_p9_carrier = true;
            }
            else if ( rel >= 0 && rel <= 3 )
            {
                decision->reached_while_p9_carrier = true;
            }
            else if ( rel > 3 )
            {
                decision->reached_after_p9_carrier = true;
            }
        }
        if ( rel == 0 )
        {
            decision->u10_in_pocket_at_p9_plus_0 = in_pocket;
            decision->distance_to_target_at_p9_plus_0 = dist_to_target;
            decision->mark_dist_at_p9_plus_0 = mark_dist;
        }
        else if ( rel == 1 )
        {
            decision->u10_in_pocket_at_p9_plus_1 = in_pocket;
            decision->distance_to_target_at_p9_plus_1 = dist_to_target;
            decision->mark_dist_at_p9_plus_1 = mark_dist;
        }
        else if ( rel == 3 )
        {
            decision->u10_in_pocket_at_p9_plus_3 = in_pocket;
            decision->distance_to_target_at_p9_plus_3 = dist_to_target;
            decision->mark_dist_at_p9_plus_3 = mark_dist;
        }
    }
}

} // namespace

P9HalfSpaceSupportDecision
evaluateP9HalfSpaceSupport( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & formation_target )
{
    P9HalfSpaceSupportDecision decision;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    const int self_unum = wm.self().unum();

    if ( ! setting || ! setting->mUseP9HalfSpaceSupport )
    {
        decision.skip_reason = "disabled";
        return decision;
    }
    if ( self_unum != 10 && self_unum != 11 )
    {
        decision.skip_reason = "not_u10_u11";
        return decision;
    }
    if ( ( self_unum == 10 && ! setting->mP9HalfSpaceSupportEnableU10 )
         || ( self_unum == 11 && ! setting->mP9HalfSpaceSupportEnableU11 ) )
    {
        decision.skip_reason = "player_disabled";
        return decision;
    }
    if ( setting->mUseAdvancedOffensiveSupport
         || setting->mUseAdvancedOffensiveSupportV2
         || setting->mUseAdvancedOffensiveSupportV22 )
    {
        decision.skip_reason = "advanced_support_active";
        return decision;
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        decision.skip_reason = "not_play_on";
        return decision;
    }

    P9HeldAssignment * held = heldForUnum( self_unum );
    if ( held && held->active )
    {
        const int elapsed = wm.time().cycle() - held->assignment_cycle;
        decision.hold_cycles = held->hold_cycles;
        decision.hold_cycle_index = elapsed;
        decision.support_slot = held->support_slot;
        decision.distance_to_target = wm.self().pos().dist( held->target );

        if ( elapsed > held->hold_cycles )
        {
            held->active = false;
            decision.hold_window_expired = true;
            decision.skip_reason = "hold_expired";
            return decision;
        }

        const double mark_dist = nearestOpponentToPoint( wm, held->target );
        if ( mark_dist >= 0.0 && mark_dist < setting->mP9HalfSpaceSupportMinOpponentDist )
        {
            held->active = false;
            decision.skip_reason = "slot_unsafe";
            return decision;
        }

        decision.apply = true;
        decision.assignment_active = true;
        decision.hold_window_active = true;
        decision.target = held->target;
        decision.reached_target = decision.distance_to_target <= kReachTargetDist;
        decision.assignment_reason = "hold_window";
        return decision;
    }

    int carrier_unum = 0;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    bool kickable = false;
    if ( ! detectP9Carrier( wm, setting, &carrier_unum, &carrier_pos, &kickable ) )
    {
        decision.skip_reason = "p9_not_carrier";
        return decision;
    }

    const double dist_to_goal = gameAnalysisDistToGoal( wm, carrier_pos );
    if ( dist_to_goal < setting->mP9HalfSpaceSupportMinDistToGoal
         || dist_to_goal > setting->mP9HalfSpaceSupportMaxDistToGoal )
    {
        decision.skip_reason = "dist_out_of_range";
        return decision;
    }
    if ( setting->mP9HalfSpaceSupportRequireWing
         && std::strcmp( gameAnalysisAttackLaneFromPos( carrier_pos ), "wing" ) != 0 )
    {
        decision.skip_reason = "not_wing";
        return decision;
    }
    if ( carrier_pos.x < 0.0 )
    {
        decision.skip_reason = "defensive_third";
        return decision;
    }

    int forward_support = 0;
    int central_support = 0;
    countSupportAroundP9( wm, carrier_pos, &forward_support, &central_support );
    if ( forward_support >= 1 && central_support >= 1 )
    {
        decision.skip_reason = "support_sufficient";
        return decision;
    }

    if ( playerAlreadyUseful( wm, self_unum, carrier_pos ) )
    {
        decision.skip_reason = "already_useful";
        return decision;
    }

    rcsc::Vector2D slot = computePocketTarget( self_unum, carrier_pos, setting );
    if ( ! slot.isValid() )
    {
        decision.skip_reason = "invalid_slot";
        return decision;
    }

    if ( rcsc::ServerParam::i().useOffside() )
    {
        slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
    }

    const double shift = wm.self().pos().dist( slot );
    if ( shift > setting->mP9HalfSpaceSupportMaxAssignmentDistance )
    {
        decision.skip_reason = "target_too_far";
        decision.distance_to_target = shift;
        return decision;
    }

    const double mark_dist = nearestOpponentToPoint( wm, slot );
    if ( mark_dist >= 0.0 && mark_dist < setting->mP9HalfSpaceSupportMinOpponentDist )
    {
        decision.skip_reason = "slot_marked";
        return decision;
    }

    if ( slotTooCongested( slot, carrier_pos ) )
    {
        decision.skip_reason = "congested_with_p9";
        return decision;
    }

    if ( formation_target.isValid()
         && formation_target.dist( slot ) < 2.0
         && playerAlreadyUseful( wm, self_unum, carrier_pos ) )
    {
        decision.skip_reason = "formation_already_good";
        return decision;
    }

    if ( held )
    {
        held->active = true;
        held->player_unum = self_unum;
        held->assignment_cycle = wm.time().cycle();
        held->hold_cycles = std::max( 0, setting->mP9HalfSpaceSupportHoldCycles );
        held->carrier_unum = carrier_unum;
        held->carrier_pos = carrier_pos;
        held->target = slot;
        held->support_slot = slotNameForUnum( self_unum );
        held->initial_distance = shift;
    }

    decision.apply = true;
    decision.assignment_created = true;
    decision.assignment_active = true;
    decision.hold_window_active = true;
    decision.hold_cycles = setting->mP9HalfSpaceSupportHoldCycles;
    decision.hold_cycle_index = 0;
    decision.target = slot;
    decision.support_slot = slotNameForUnum( self_unum );
    decision.distance_to_target = shift;
    decision.assignment_reason = "p9_wing_advance";
    S_p9_pending_unmark_override = false;
    return decision;
}

void
logP9HalfSpaceSupportEvent( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & formation_target,
                            const P9HalfSpaceSupportDecision & decision,
                            const int carrier_unum,
                            const rcsc::Vector2D & carrier_pos,
                            const bool overridden_by_unmark,
                            const bool overridden_by_formation )
{
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mP9HalfSpaceSupportDebugLog )
    {
        return;
    }
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_half_space_support" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "carrier_unum" );
    writer.Int( carrier_unum );
    writeVec2( writer, "carrier_pos", carrier_pos );
    writeVec2( writer, "formation_target", formation_target );
    if ( decision.target.isValid() )
    {
        writeVec2( writer, "assignment_target", decision.target );
    }
    writer.Key( "support_slot" );
    writer.String( decision.support_slot && decision.support_slot[0] != '\0'
                   ? decision.support_slot
                   : "unknown" );
    writer.Key( "assignment_created" );
    writer.Bool( decision.assignment_created );
    writer.Key( "assignment_executed" );
    writer.Bool( decision.apply );
    writer.Key( "assignment_reason" );
    writer.String( decision.assignment_reason && decision.assignment_reason[0] != '\0'
                   ? decision.assignment_reason
                   : "none" );
    if ( decision.skip_reason && decision.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( decision.skip_reason );
    }
    writer.Key( "assignment_overridden_by_unmark" );
    writer.Bool( overridden_by_unmark );
    writer.Key( "assignment_overridden_by_formation" );
    writer.Bool( overridden_by_formation );
    writer.Key( "distance_to_target" );
    writer.Double( decision.distance_to_target );
    writer.Key( "reached_target" );
    writer.Bool( decision.reached_target );
    writer.Key( "hold_window_active" );
    writer.Bool( decision.hold_window_active );
    writer.Key( "hold_window_expired" );
    writer.Bool( decision.hold_window_expired );
    writer.Key( "hold_cycle_index" );
    writer.Int( decision.hold_cycle_index );
    writer.Key( "hold_cycles" );
    writer.Int( decision.hold_cycles );
    writer.Key( "use_p9_half_space_support" );
    writer.Bool( setting->mUseP9HalfSpaceSupport );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

void
p9HalfSpaceSupportNoteUnmarkOverride( const rcsc::WorldModel & wm )
{
    P9HeldAssignment * held = heldForUnum( wm.self().unum() );
    if ( held && held->active )
    {
        S_p9_pending_unmark_override = true;
        held->active = false;
    }
    if ( wm.self().unum() == 10 && S_p9_presupport_u10.active )
    {
        S_p9_pending_unmark_override = true;
        S_p9_presupport_u10.active = false;
        S_p9_presupport_public.active = false;
    }
    if ( wm.self().unum() == 11 && S_p9_u11_short_escape.active )
    {
        S_p9_pending_unmark_override = true;
        S_p9_u11_short_escape.active = false;
        S_p9_u11_short_escape_public.active = false;
    }
}

bool
p9HalfSpaceSupportHadActiveAssignment( const rcsc::WorldModel & wm )
{
    P9HeldAssignment * held = heldForUnum( wm.self().unum() );
    return held && held->active;
}

P9HalfSpaceSupportDecision
evaluateP9PreSupportU10( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & formation_target )
{
    struct SyncGuard {
        const rcsc::WorldModel & wm;
        ~SyncGuard()
        {
            if ( wm.self().unum() == 10 )
            {
                syncPresupportSharedState( wm );
            }
        }
    } sync_guard{ wm };

    P9HalfSpaceSupportDecision decision;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;

    if ( ! setting || ! setting->mUseP9HalfSpaceSupportPreSupportU10 )
    {
        decision.skip_reason = "disabled";
        return decision;
    }
    if ( wm.self().unum() != 10 )
    {
        decision.skip_reason = "not_u10";
        return decision;
    }
    if ( setting->mP9HalfSpaceSupportPreSupportU10Only
         && ! setting->mP9HalfSpaceSupportEnableU10 )
    {
        decision.skip_reason = "player_disabled";
        return decision;
    }
    if ( setting->mUseAdvancedOffensiveSupport
         || setting->mUseAdvancedOffensiveSupportV2
         || setting->mUseAdvancedOffensiveSupportV22 )
    {
        decision.skip_reason = "advanced_support_active";
        return decision;
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        decision.skip_reason = "not_play_on";
        return decision;
    }

    P9HeldAssignment * held = &S_p9_presupport_u10;
    rcsc::Vector2D ball_pos = wm.ball().pos();
    rcsc::Vector2D p9_pos = rcsc::Vector2D::INVALIDATED;

    if ( held->active )
    {
        const int elapsed = wm.time().cycle() - held->assignment_cycle;
        decision.hold_cycles = held->hold_cycles;
        decision.hold_cycle_index = elapsed;
        decision.support_slot = held->support_slot;
        decision.target = held->target;
        decision.distance_to_target = wm.self().pos().dist( held->target );
        decision.reached_target = decision.distance_to_target <= kReachTargetDist;
        decision.target_mark_dist = nearestOpponentToPoint( wm, held->target );
        decision.nearest_opponent_to_target = decision.target_mark_dist;

        if ( decision.reached_target && S_p9_presupport_public.cycles_to_reach < 0 )
        {
            S_p9_presupport_public.cycles_to_reach = elapsed;
            decision.cycles_to_reach = elapsed;
            S_p9_presupport_public.reached = true;
        }

        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        if ( p9 && p9->pos().isValid() )
        {
            p9_pos = p9->pos();
        }

        bool p9_kickable_wing = false;
        rcsc::Vector2D p9_wing_carrier_pos = rcsc::Vector2D::INVALIDATED;
        if ( p9OnWingKickable( wm, setting, &p9_wing_carrier_pos, &p9_kickable_wing ) )
        {
            held->p9_was_carrier = true;
            if ( setting->mP9HalfSpaceSupportExtendOnP9Carrier && ! held->handoff_extended )
            {
                held->handoff_extended = true;
                held->p9_carrier_cycle = wm.time().cycle();
                held->hold_cycles = elapsed
                    + std::max( 0, setting->mP9HalfSpaceSupportExtendCyclesAfterP9Carrier );
                S_p9_presupport_public.p9_carrier_cycle = held->p9_carrier_cycle;
                S_p9_presupport_public.handoff_extended = true;
                S_p9_presupport_public.logged_followup_horizons = 0;
                decision.handoff_extended_this_cycle = true;
                decision.handoff_extended = true;
                decision.p9_carrier_cycle = held->p9_carrier_cycle;
                if ( p9_wing_carrier_pos.isValid() )
                {
                    p9_pos = p9_wing_carrier_pos;
                }
            }
        }

        fillPreSupportTimingFields( wm, held, &decision, setting );
        classifyTargetMark( decision.target_mark_dist,
                            setting,
                            &decision.target_marked,
                            &decision.target_heavily_marked );

        if ( elapsed > held->hold_cycles )
        {
            held->active = false;
            S_p9_presupport_public.active = false;
            decision.hold_window_expired = true;
            decision.expire_cycle = wm.time().cycle();
            decision.skip_reason = "hold_expired";
            return decision;
        }

        if ( setting->mP9HalfSpaceSupportReleaseOnPossessionLost
             && p9PossessionLost( wm ) )
        {
            held->active = false;
            S_p9_presupport_public.active = false;
            decision.assignment_released = true;
            decision.release_reason = "possession_lost";
            decision.release_cycle = wm.time().cycle();
            return decision;
        }

        if ( setting->mP9HalfSpaceSupportReleaseOnP9LeftWing && p9_pos.isValid() )
        {
            const bool on_wing = isP9OnWingZone( wm, setting, p9_pos );
            if ( ! on_wing )
            {
                bool release_left_wing = false;
                if ( setting->mP9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier
                     && ! held->p9_was_carrier )
                {
                    release_left_wing = false;
                }
                else if ( held->p9_was_carrier )
                {
                    ++held->p9_left_wing_streak;
                    const int tolerance = std::max(
                        0, setting->mP9HalfSpaceSupportP9LeftWingReleaseToleranceCycles );
                    release_left_wing = held->p9_left_wing_streak > tolerance;
                }
                else
                {
                    release_left_wing = true;
                }

                if ( release_left_wing )
                {
                    held->active = false;
                    S_p9_presupport_public.active = false;
                    decision.assignment_released = true;
                    decision.release_reason = "p9_left_wing";
                    decision.release_cycle = wm.time().cycle();
                    return decision;
                }
            }
            else
            {
                held->p9_left_wing_streak = 0;
            }
        }

        if ( setting->mP9HalfSpaceSupportReleaseOnTargetMarked
             && decision.target_marked )
        {
            bool release_marked = true;
            if ( setting->mP9HalfSpaceSupportRelaxTargetMarkedDuringHandoff
                 && decision.handoff_window_active )
            {
                if ( decision.target_heavily_marked )
                {
                    release_marked = true;
                    decision.release_reason = "target_heavily_marked";
                }
                else
                {
                    release_marked = false;
                    decision.target_marked_release_suppressed = true;
                    decision.suppressed_release_cycle = wm.time().cycle();
                    ++held->suppressed_release_count;
                }
            }
            else
            {
                decision.release_reason = decision.target_heavily_marked
                    ? "target_heavily_marked"
                    : "target_marked";
            }

            if ( release_marked )
            {
                held->active = false;
                S_p9_presupport_public.active = false;
                decision.assignment_released = true;
                decision.release_cycle = wm.time().cycle();
                return decision;
            }
        }

        if ( decision.reached_target
             && ! held->reached_logged
             && S_p9_presupport_public.cycles_to_reach == elapsed )
        {
            held->reached_logged = true;
        }

        decision.apply = true;
        decision.assignment_active = true;
        decision.hold_window_active = true;
        decision.assignment_reason = held->handoff_extended
            ? "presupport_handoff_hold"
            : "presupport_hold";
        return decision;
    }

    if ( ! setting->mP9HalfSpaceSupportTriggerBallWingProgression )
    {
        decision.skip_reason = "trigger_disabled";
        return decision;
    }

    if ( ! detectBallWingProgression( wm, &ball_pos, &p9_pos, setting ) )
    {
        decision.skip_reason = "trigger_not_met";
        return decision;
    }

    decision.trigger_fired = true;
    decision.trigger_reason = "ball_wing_progression";

    int forward_support = 0;
    int central_support = 0;
    countSupportAroundP9( wm, p9_pos, &forward_support, &central_support );
    if ( forward_support >= 1 && central_support >= 1 )
    {
        decision.skip_reason = "support_sufficient";
        return decision;
    }

    if ( playerAlreadyUseful( wm, 10, p9_pos ) )
    {
        decision.skip_reason = "already_useful";
        return decision;
    }

    rcsc::Vector2D slot = computePreSupportU10Target( p9_pos, setting );
    if ( ! slot.isValid() )
    {
        decision.skip_reason = "invalid_slot";
        return decision;
    }

    if ( rcsc::ServerParam::i().useOffside() )
    {
        slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
    }

    const double shift = wm.self().pos().dist( slot );
    if ( shift > setting->mP9HalfSpaceSupportMaxAssignmentDistance )
    {
        decision.skip_reason = "target_too_far";
        decision.distance_to_target = shift;
        return decision;
    }

    const double mark_dist = nearestOpponentToPoint( wm, slot );
    decision.target_mark_dist = mark_dist;
    decision.nearest_opponent_to_target = mark_dist;
    if ( mark_dist >= 0.0 && mark_dist < setting->mP9HalfSpaceSupportMinOpponentDist )
    {
        decision.skip_reason = "slot_marked";
        return decision;
    }

    if ( slotTooCongested( slot, p9_pos ) )
    {
        decision.skip_reason = "congested_with_p9";
        return decision;
    }

    held->active = true;
    held->player_unum = 10;
    held->assignment_cycle = wm.time().cycle();
    held->hold_cycles = std::max( 0, setting->mP9HalfSpaceSupportHoldCycles );
    held->carrier_unum = 9;
    held->carrier_pos = p9_pos;
    held->target = slot;
    held->support_slot = preSupportU10SlotName( setting );
    held->initial_distance = shift;
    held->handoff_extended = false;
    held->p9_was_carrier = false;
    held->p9_carrier_cycle = -1;
    held->p9_left_wing_streak = 0;
    held->reached_logged = false;
    held->suppressed_release_count = 0;

    S_p9_presupport_public.active = true;
    S_p9_presupport_public.anchor_cycle = wm.time().cycle();
    S_p9_presupport_public.target = slot;
    S_p9_presupport_public.reached = false;
    S_p9_presupport_public.cycles_to_reach = -1;
    S_p9_presupport_public.logged_followup_horizons = 0;
    S_p9_presupport_public.p9_carrier_cycle = -1;
    S_p9_presupport_public.handoff_extended = false;

    decision.apply = true;
    decision.assignment_created = true;
    decision.assignment_active = true;
    decision.hold_window_active = true;
    decision.hold_cycles = setting->mP9HalfSpaceSupportHoldCycles;
    decision.hold_cycle_index = 0;
    decision.target = slot;
    decision.support_slot = preSupportU10SlotName( setting );
    decision.distance_to_target = shift;
    decision.assignment_reason = "ball_wing_progression";
    decision.assignment_id = held->assignment_cycle;
    decision.trigger_cycle = held->assignment_cycle;
    decision.created_cycle = held->assignment_cycle;
    S_p9_pending_unmark_override = false;
    return decision;
}

void
logP9PreSupportU10Event( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & formation_target,
                         const P9HalfSpaceSupportDecision & decision,
                         const rcsc::Vector2D & ball_pos,
                         const rcsc::Vector2D & p9_pos,
                         const rcsc::Vector2D & u10_pos,
                         const bool overridden_by_unmark,
                         const bool overridden_by_formation )
{
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mP9HalfSpaceSupportDebugLog )
    {
        return;
    }
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    const bool quiet_skip = decision.skip_reason
        && ( std::strcmp( decision.skip_reason, "trigger_not_met" ) == 0
             || std::strcmp( decision.skip_reason, "disabled" ) == 0 );
    if ( quiet_skip && ! decision.apply && ! decision.assignment_released
         && ! decision.hold_window_expired )
    {
        return;
    }

    if ( decision.trigger_fired
         && wm.time().cycle() - S_p9_last_trigger_log_cycle < 3 )
    {
        // debounce trigger spam
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( eventTypeForPreSupport( decision ) );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    if ( ball_pos.isValid() )
    {
        writeVec2( writer, "ball_pos", ball_pos );
    }
    if ( p9_pos.isValid() )
    {
        writeVec2( writer, "p9_pos", p9_pos );
    }
    if ( u10_pos.isValid() )
    {
        writeVec2( writer, "u10_pos", u10_pos );
    }
    writeVec2( writer, "formation_target", formation_target );
    if ( decision.target.isValid() )
    {
        writeVec2( writer, "target_pos", decision.target );
        writer.Key( "target_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( decision.target ) );
    }
    writer.Key( "support_slot" );
    writer.String( decision.support_slot && decision.support_slot[0] != '\0'
                   ? decision.support_slot
                   : "u10_more_inside" );
    writer.Key( "assignment_created" );
    writer.Bool( decision.assignment_created );
    writer.Key( "assignment_executed" );
    writer.Bool( decision.apply );
    if ( decision.trigger_reason && decision.trigger_reason[0] != '\0' )
    {
        writer.Key( "trigger_reason" );
        writer.String( decision.trigger_reason );
    }
    if ( decision.release_reason && decision.release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( decision.release_reason );
    }
    if ( decision.skip_reason && decision.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( decision.skip_reason );
    }
    writer.Key( "distance_to_target" );
    writer.Double( decision.distance_to_target );
    writer.Key( "target_mark_dist" );
    writer.Double( decision.target_mark_dist );
    writer.Key( "nearest_opponent_to_target" );
    writer.Double( decision.nearest_opponent_to_target );
    writer.Key( "reached_target" );
    writer.Bool( decision.reached_target );
    writer.Key( "cycles_to_reach" );
    writer.Int( decision.cycles_to_reach );
    writer.Key( "hold_window_active" );
    writer.Bool( decision.hold_window_active );
    writer.Key( "hold_window_expired" );
    writer.Bool( decision.hold_window_expired );
    writer.Key( "hold_cycle_index" );
    writer.Int( decision.hold_cycle_index );
    writer.Key( "hold_cycles" );
    writer.Int( decision.hold_cycles );
    writer.Key( "assignment_id" );
    writer.Int( decision.assignment_id );
    writer.Key( "trigger_cycle" );
    writer.Int( decision.trigger_cycle );
    writer.Key( "created_cycle" );
    writer.Int( decision.created_cycle );
    writer.Key( "p9_carrier_cycle" );
    writer.Int( decision.p9_carrier_cycle );
    writer.Key( "handoff_extended" );
    writer.Bool( decision.handoff_extended );
    if ( decision.release_cycle >= 0 )
    {
        writer.Key( "release_cycle" );
        writer.Int( decision.release_cycle );
    }
    if ( decision.expire_cycle >= 0 )
    {
        writer.Key( "expire_cycle" );
        writer.Int( decision.expire_cycle );
    }
    writer.Key( "reached_before_p9_carrier" );
    writer.Bool( decision.reached_before_p9_carrier );
    writer.Key( "reached_while_p9_carrier" );
    writer.Bool( decision.reached_while_p9_carrier );
    writer.Key( "reached_after_p9_carrier" );
    writer.Bool( decision.reached_after_p9_carrier );
    writer.Key( "u10_in_pocket_at_p9_carrier" );
    writer.Bool( decision.u10_in_pocket_at_p9_carrier );
    writer.Key( "u10_in_pocket_at_p9_carrier_plus_1" );
    writer.Bool( decision.u10_in_pocket_at_p9_carrier_plus_1 );
    writer.Key( "u10_in_pocket_at_p9_carrier_plus_3" );
    writer.Bool( decision.u10_in_pocket_at_p9_carrier_plus_3 );
    writer.Key( "target_marked" );
    writer.Bool( decision.target_marked );
    writer.Key( "target_heavily_marked" );
    writer.Bool( decision.target_heavily_marked );
    writer.Key( "target_marked_release_suppressed" );
    writer.Bool( decision.target_marked_release_suppressed );
    writer.Key( "handoff_window_active" );
    writer.Bool( decision.handoff_window_active );
    if ( decision.suppressed_release_cycle >= 0 )
    {
        writer.Key( "suppressed_release_cycle" );
        writer.Int( decision.suppressed_release_cycle );
    }
    writer.Key( "u10_in_pocket_at_p9_plus_0" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_0 );
    writer.Key( "u10_in_pocket_at_p9_plus_1" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_1 );
    writer.Key( "u10_in_pocket_at_p9_plus_3" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_3 );
    if ( decision.distance_to_target_at_p9_plus_0 >= 0.0 )
    {
        writer.Key( "distance_to_target_at_p9_plus_0" );
        writer.Double( decision.distance_to_target_at_p9_plus_0 );
    }
    if ( decision.distance_to_target_at_p9_plus_1 >= 0.0 )
    {
        writer.Key( "distance_to_target_at_p9_plus_1" );
        writer.Double( decision.distance_to_target_at_p9_plus_1 );
    }
    if ( decision.distance_to_target_at_p9_plus_3 >= 0.0 )
    {
        writer.Key( "distance_to_target_at_p9_plus_3" );
        writer.Double( decision.distance_to_target_at_p9_plus_3 );
    }
    if ( decision.mark_dist_at_p9_plus_0 >= 0.0 )
    {
        writer.Key( "mark_dist_at_p9_plus_0" );
        writer.Double( decision.mark_dist_at_p9_plus_0 );
    }
    if ( decision.mark_dist_at_p9_plus_1 >= 0.0 )
    {
        writer.Key( "mark_dist_at_p9_plus_1" );
        writer.Double( decision.mark_dist_at_p9_plus_1 );
    }
    if ( decision.mark_dist_at_p9_plus_3 >= 0.0 )
    {
        writer.Key( "mark_dist_at_p9_plus_3" );
        writer.Double( decision.mark_dist_at_p9_plus_3 );
    }
    writer.Key( "assignment_overridden_by_unmark" );
    writer.Bool( overridden_by_unmark );
    writer.Key( "assignment_overridden_by_formation" );
    writer.Bool( overridden_by_formation );
    writer.Key( "use_p9_presupport_u10" );
    writer.Bool( setting->mUseP9HalfSpaceSupportPreSupportU10 );
    writer.Key( "u10_slot_dx" );
    writer.Double( setting->mP9HalfSpaceSupportU10SlotDx );
    writer.Key( "u10_slot_inward" );
    writer.Double( setting->mP9HalfSpaceSupportU10SlotInward );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
    if ( decision.trigger_fired )
    {
        S_p9_last_trigger_log_cycle = wm.time().cycle();
    }
}

const P9PreSupportU10PublicState *
p9PreSupportU10PublicState()
{
    return &S_p9_presupport_public;
}

void
p9PreSupportU10MarkFollowupLogged( int horizon )
{
    if ( horizon >= 0 && horizon < 16 )
    {
        S_p9_presupport_public.logged_followup_horizons
            |= ( 1u << static_cast< unsigned >( horizon ) );
    }
}

void
p9PreSupportU10NotifySafePassAvailable()
{
    S_p9_presupport_u10.active = false;
    S_p9_presupport_public.active = false;
}

P9HalfSpaceSupportDecision
evaluateP9U11ShortEscape( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & formation_target )
{
    struct SyncGuard {
        const rcsc::WorldModel & wm;
        ~SyncGuard()
        {
            if ( wm.self().unum() == 11 )
            {
                syncU11ShortEscapeSharedState( wm );
            }
        }
    } sync_guard{ wm };

    P9HalfSpaceSupportDecision decision;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;

    if ( ! setting || ! setting->mUseP9U11ShortEscapeSupport )
    {
        decision.skip_reason = "disabled";
        return decision;
    }
    if ( wm.self().unum() != 11 )
    {
        decision.skip_reason = "not_u11";
        return decision;
    }
    if ( setting->mUseAdvancedOffensiveSupport
         || setting->mUseAdvancedOffensiveSupportV2
         || setting->mUseAdvancedOffensiveSupportV22 )
    {
        decision.skip_reason = "advanced_support_active";
        return decision;
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        decision.skip_reason = "not_play_on";
        return decision;
    }

    P9HeldAssignment * held = &S_p9_u11_short_escape;
    rcsc::Vector2D ball_pos = wm.ball().pos();
    rcsc::Vector2D p9_pos = rcsc::Vector2D::INVALIDATED;

    OffensiveMoveSetting proxy = *setting;
    proxy.mP9HalfSpaceSupportMinDistToGoal = setting->mP9U11ShortEscapeMinP9DistToGoal;
    proxy.mP9HalfSpaceSupportMaxDistToGoal = setting->mP9U11ShortEscapeMaxP9DistToGoal;

    if ( held->active )
    {
        const int elapsed = wm.time().cycle() - held->assignment_cycle;
        decision.hold_cycles = held->hold_cycles;
        decision.hold_cycle_index = elapsed;
        decision.support_slot = held->support_slot;
        decision.target = held->target;
        decision.distance_to_target = wm.self().pos().dist( held->target );
        decision.reached_target = decision.distance_to_target <= kReachTargetDist;
        decision.target_mark_dist = nearestOpponentToPoint( wm, held->target );
        decision.nearest_opponent_to_target = decision.target_mark_dist;
        decision.distance_p9_to_target = p9_pos.isValid()
            ? p9_pos.dist( held->target )
            : -1.0;
        decision.target_lane = held->target.isValid()
            ? gameAnalysisAttackLaneFromPos( held->target )
            : "";

        if ( decision.reached_target && S_p9_u11_short_escape_public.cycles_to_reach < 0 )
        {
            S_p9_u11_short_escape_public.cycles_to_reach = elapsed;
            decision.cycles_to_reach = elapsed;
            S_p9_u11_short_escape_public.reached = true;
        }

        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        if ( p9 && p9->pos().isValid() )
        {
            p9_pos = p9->pos();
            decision.distance_p9_to_target = p9_pos.dist( held->target );
        }

        bool p9_kickable_wing = false;
        rcsc::Vector2D p9_wing_carrier_pos = rcsc::Vector2D::INVALIDATED;
        if ( p9OnWingKickable( wm, &proxy, &p9_wing_carrier_pos, &p9_kickable_wing ) )
        {
            held->p9_was_carrier = true;
            if ( setting->mP9U11ShortEscapeExtendOnP9Carrier && ! held->handoff_extended )
            {
                held->handoff_extended = true;
                held->p9_carrier_cycle = wm.time().cycle();
                if ( u11SlotGeometryV2OrV3Enabled( setting ) )
                {
                    held->handoff_freeze_started_cycle = wm.time().cycle();
                }
                held->hold_cycles = elapsed
                    + std::max(
                        0, setting->mP9U11ShortEscapeExtendCyclesAfterP9Carrier );
                S_p9_u11_short_escape_public.p9_carrier_cycle = held->p9_carrier_cycle;
                S_p9_u11_short_escape_public.handoff_extended = true;
                S_p9_u11_short_escape_public.logged_followup_horizons = 0;
                decision.handoff_extended_this_cycle = true;
                decision.handoff_extended = true;
                decision.p9_carrier_cycle = held->p9_carrier_cycle;
                if ( p9_wing_carrier_pos.isValid() )
                {
                    p9_pos = p9_wing_carrier_pos;
                }
            }
        }

        fillU11ShortEscapeTimingFields( wm, held, &decision, setting );
        fillV2HandoffFreezeDecision( held, setting, wm.time().cycle(), &decision );
        if ( wm.self().pos().isValid() && held->target.isValid() )
        {
            held->prev_u11_dist_to_target = wm.self().pos().dist( held->target );
        }
        classifyU11TargetMark( decision.target_mark_dist,
                               setting,
                               &decision.target_marked,
                               &decision.target_heavily_marked );
        if ( held->target_base.isValid() )
        {
            decision.target_base = held->target_base;
        }

        if ( elapsed > held->hold_cycles )
        {
            held->active = false;
            S_p9_u11_short_escape_public.active = false;
            decision.hold_window_expired = true;
            decision.expire_cycle = wm.time().cycle();
            decision.skip_reason = "hold_expired";
            return decision;
        }

        if ( setting->mP9U11ShortEscapeReleaseOnPossessionLost
             && p9PossessionLost( wm ) )
        {
            held->active = false;
            S_p9_u11_short_escape_public.active = false;
            decision.assignment_released = true;
            decision.release_reason = "possession_lost";
            decision.release_cycle = wm.time().cycle();
            return decision;
        }

        if ( setting->mP9U11ShortEscapeReleaseOnP9LeftWing && p9_pos.isValid() )
        {
            const bool on_wing = isP9OnWingZone( wm, &proxy, p9_pos );
            if ( ! on_wing )
            {
                bool release_left_wing = false;
                if ( held->p9_was_carrier || held->handoff_extended )
                {
                    ++held->p9_left_wing_streak;
                    const int tolerance = std::max(
                        0, setting->mP9U11ShortEscapeP9LeftWingToleranceCycles );
                    release_left_wing = held->p9_left_wing_streak > tolerance;
                }
                else
                {
                    release_left_wing = true;
                }
                if ( release_left_wing )
                {
                    held->active = false;
                    S_p9_u11_short_escape_public.active = false;
                    decision.assignment_released = true;
                    decision.release_reason = "p9_left_wing";
                    decision.release_cycle = wm.time().cycle();
                    return decision;
                }
            }
            else
            {
                held->p9_left_wing_streak = 0;
            }
        }

        if ( setting->mP9U11ShortEscapeReleaseOnTargetMarked
             && decision.target_marked )
        {
            const rcsc::Vector2D u11_pos = wm.self().pos();
            const double mark_before = decision.target_mark_dist;
            bool retargeted = false;

            if ( setting->mUseP9U11ShortEscapeUnmarkAssist && p9_pos.isValid() )
            {
                retargeted = tryU11MarkEscapeRetarget(
                    wm, p9_pos, u11_pos, setting, mark_before, held, &decision );
                if ( retargeted )
                {
                    classifyU11TargetMark( decision.target_mark_dist,
                                           setting,
                                           &decision.target_marked,
                                           &decision.target_heavily_marked );
                    ++held->suppressed_release_count;
                }
            }

            bool release_marked = false;
            const bool handoff_pocket = decision.handoff_window_active;

            if ( ! decision.target_marked )
            {
                release_marked = false;
            }
            else if ( decision.target_heavily_marked )
            {
                if ( handoff_pocket && p9_pos.isValid()
                     && slotTooCongested( held->target, p9_pos ) )
                {
                    release_marked = true;
                    decision.release_reason = "congestion_severe";
                }
                else
                {
                    release_marked = true;
                    decision.release_reason = "target_heavily_marked";
                }
            }
            else if ( handoff_pocket )
            {
                release_marked = false;
                decision.target_marked_release_suppressed = true;
                decision.release_suppressed_target_marked = true;
                decision.suppressed_release_cycle = wm.time().cycle();
            }
            else if ( setting->mUseP9U11ShortEscapeUnmarkAssist && ! retargeted )
            {
                release_marked = true;
                decision.release_reason = "no_unmark_candidate";
            }
            else if ( setting->mUseP9U11ShortEscapeUnmarkAssist )
            {
                release_marked = false;
                decision.target_marked_release_suppressed = true;
                decision.release_suppressed_target_marked = true;
                decision.suppressed_release_cycle = wm.time().cycle();
            }
            else if ( setting->mP9U11ShortEscapeRelaxTargetMarkedDuringHandoff
                      && handoff_pocket )
            {
                release_marked = false;
                decision.target_marked_release_suppressed = true;
                decision.release_suppressed_target_marked = true;
            }
            else
            {
                release_marked = true;
                decision.release_reason = "target_marked";
            }

            if ( release_marked )
            {
                held->active = false;
                S_p9_u11_short_escape_public.active = false;
                decision.assignment_released = true;
                decision.release_cycle = wm.time().cycle();
                return decision;
            }
        }

        decision.apply = true;
        decision.assignment_active = true;
        decision.hold_window_active = true;
        decision.assignment_reason = held->handoff_extended
            ? "u11_short_escape_handoff"
            : "u11_short_escape_hold";
        return decision;
    }

    if ( ! detectU11ShortEscapeWingContext( wm, &ball_pos, &p9_pos, setting ) )
    {
        decision.skip_reason = "trigger_not_met";
        return decision;
    }

    const char * poor_reason = "";
    if ( ! poorSupportForU11Escape( wm, p9_pos, setting, &poor_reason ) )
    {
        decision.skip_reason = "support_sufficient";
        return decision;
    }

    decision.trigger_fired = true;
    decision.trigger_reason = poor_reason;

    if ( playerAlreadyUseful( wm, 11, p9_pos ) )
    {
        decision.skip_reason = "already_useful";
        return decision;
    }

    const rcsc::Vector2D u11_pos = wm.self().pos();
    rcsc::Vector2D slot = rcsc::Vector2D::INVALIDATED;
    double mark_dist = -1.0;
    bool mark_adjusted = false;
    const char * adjust_reason = "";
    if ( ! selectU11ShortEscapeTarget( wm,
                                       p9_pos,
                                       u11_pos,
                                       setting,
                                       &slot,
                                       &mark_dist,
                                       &mark_adjusted,
                                       &adjust_reason,
                                       &decision ) )
    {
        decision.skip_reason = "slot_marked_or_invalid";
        return decision;
    }

    if ( rcsc::ServerParam::i().useOffside() )
    {
        slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
    }

    const double shift = u11_pos.dist( slot );
    if ( shift > setting->mP9U11ShortEscapeMaxAssignmentDistance )
    {
        decision.skip_reason = "target_too_far";
        decision.distance_to_target = shift;
        decision.shift_required = shift;
        return decision;
    }

    if ( slotTooCongested( slot, p9_pos ) )
    {
        decision.skip_reason = "congested_with_p9";
        return decision;
    }

    held->active = true;
    held->player_unum = 11;
    held->assignment_cycle = wm.time().cycle();
    held->hold_cycles = std::max( 0, setting->mP9U11ShortEscapeHoldCycles );
    held->carrier_unum = 9;
    held->carrier_pos = p9_pos;
    held->target = slot;
    held->target_base = computeU11ShortEscapeSlot( p9_pos, 3.0, 8.0 );
    held->support_slot = "u11_short_escape";
    held->initial_distance = shift;
    held->handoff_extended = false;
    held->p9_was_carrier = false;
    held->p9_carrier_cycle = -1;
    held->p9_left_wing_streak = 0;
    held->reached_logged = false;
    held->suppressed_release_count = 0;
    held->handoff_freeze_started_cycle = -1;
    held->prev_u11_dist_to_target = shift;

    S_p9_u11_short_escape_public.active = true;
    S_p9_u11_short_escape_public.anchor_cycle = wm.time().cycle();
    S_p9_u11_short_escape_public.target = slot;
    S_p9_u11_short_escape_public.reached = false;
    S_p9_u11_short_escape_public.cycles_to_reach = -1;
    S_p9_u11_short_escape_public.logged_followup_horizons = 0;
    S_p9_u11_short_escape_public.p9_carrier_cycle = -1;
    S_p9_u11_short_escape_public.handoff_extended = false;

    decision.apply = true;
    decision.assignment_created = true;
    decision.assignment_active = true;
    decision.hold_window_active = true;
    decision.hold_cycles = setting->mP9U11ShortEscapeHoldCycles;
    decision.hold_cycle_index = 0;
    decision.target = slot;
    decision.target_base = held->target_base;
    decision.support_slot = "u11_short_escape";
    decision.distance_to_target = shift;
    decision.shift_required = shift;
    decision.distance_p9_to_target = p9_pos.dist( slot );
    decision.target_mark_dist = mark_dist;
    decision.nearest_opponent_to_target = mark_dist;
    decision.target_lane = gameAnalysisAttackLaneFromPos( slot );
    decision.mark_adjustment_applied = mark_adjusted;
    decision.adjustment_reason = adjust_reason;
    decision.assignment_reason = poor_reason;
    decision.assignment_id = held->assignment_cycle;
    decision.trigger_cycle = held->assignment_cycle;
    decision.created_cycle = held->assignment_cycle;
  (void)formation_target;
    return decision;
}

void
logP9U11ShortEscapeEvent( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & formation_target,
                          const P9HalfSpaceSupportDecision & decision,
                          const rcsc::Vector2D & ball_pos,
                          const rcsc::Vector2D & p9_pos,
                          const rcsc::Vector2D & u11_pos,
                          const bool overridden_by_unmark,
                          const bool overridden_by_formation )
{
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mP9HalfSpaceSupportDebugLog )
    {
        return;
    }
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    const bool quiet_skip = decision.skip_reason
        && ( std::strcmp( decision.skip_reason, "trigger_not_met" ) == 0
             || std::strcmp( decision.skip_reason, "disabled" ) == 0 );
    if ( quiet_skip && ! decision.apply && ! decision.assignment_released
         && ! decision.hold_window_expired )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( eventTypeForU11ShortEscape( decision ) );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( 11 );
    writer.Key( "assignment_id" );
    writer.Int( decision.assignment_id > 0 ? decision.assignment_id : decision.created_cycle );
    if ( ball_pos.isValid() )
    {
        writeVec2( writer, "ball_pos", ball_pos );
    }
    if ( p9_pos.isValid() )
    {
        writeVec2( writer, "p9_pos", p9_pos );
    }
    if ( u11_pos.isValid() )
    {
        writeVec2( writer, "u11_pos", u11_pos );
    }
    writeVec2( writer, "formation_target", formation_target );
    if ( decision.target.isValid() )
    {
        writeVec2( writer, "target_pos", decision.target );
        writeVec2( writer, "target_final", decision.target );
        if ( decision.target_base.isValid() )
        {
            writeVec2( writer, "target_base", decision.target_base );
        }
        writer.Key( "target_lane" );
        writer.String( decision.target_lane && decision.target_lane[0] != '\0'
                       ? decision.target_lane
                       : gameAnalysisAttackLaneFromPos( decision.target ) );
    }
    writer.Key( "mark_escape_retargeted" );
    writer.Bool( decision.mark_escape_retargeted );
    if ( decision.chosen_candidate_index >= 0 )
    {
        writer.Key( "chosen_candidate_index" );
        writer.Int( decision.chosen_candidate_index );
        writer.Key( "chosen_candidate_mark_dist" );
        writer.Double( decision.chosen_candidate_mark_dist );
    }
    if ( decision.base_mark_dist >= 0.0 )
    {
        writer.Key( "base_mark_dist" );
        writer.Double( decision.base_mark_dist );
    }
    writer.Key( "target_heavily_marked" );
    writer.Bool( decision.target_heavily_marked );
    writer.Key( "release_suppressed_target_marked" );
    writer.Bool( decision.release_suppressed_target_marked
                 || decision.target_marked_release_suppressed );
    writer.Key( "handoff_window_active" );
    writer.Bool( decision.handoff_window_active );
    writer.Key( "support_slot" );
    writer.String( decision.support_slot ? decision.support_slot : "u11_short_escape" );
    writer.Key( "shift_required" );
    writer.Double( decision.shift_required >= 0.0
                   ? decision.shift_required
                   : decision.distance_to_target );
    writer.Key( "distance_p9_to_target" );
    writer.Double( decision.distance_p9_to_target );
    writer.Key( "mark_adjustment_applied" );
    writer.Bool( decision.mark_adjustment_applied );
    if ( decision.adjustment_reason && decision.adjustment_reason[0] != '\0' )
    {
        writer.Key( "adjustment_reason" );
        writer.String( decision.adjustment_reason );
    }
    if ( decision.trigger_reason && decision.trigger_reason[0] != '\0' )
    {
        writer.Key( "trigger_reason" );
        writer.String( decision.trigger_reason );
    }
    if ( decision.release_reason && decision.release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( decision.release_reason );
    }
    if ( decision.skip_reason && decision.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( decision.skip_reason );
    }
    writer.Key( "target_mark_dist" );
    writer.Double( decision.target_mark_dist );
    writer.Key( "nearest_opponent_to_target" );
    writer.Double( decision.nearest_opponent_to_target );
    writer.Key( "reached" );
    writer.Bool( decision.reached_target );
    writer.Key( "cycles_to_reach" );
    writer.Int( decision.cycles_to_reach );
    writer.Key( "handoff_extended" );
    writer.Bool( decision.handoff_extended );
    writer.Key( "u11_in_pocket_at_p9_plus_0" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_0 );
    writer.Key( "u11_in_pocket_at_p9_plus_1" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_1 );
    writer.Key( "u11_in_pocket_at_p9_plus_3" );
    writer.Bool( decision.u10_in_pocket_at_p9_plus_3 );
    writer.Key( "assignment_overridden_by_unmark" );
    writer.Bool( overridden_by_unmark );
    writer.Key( "assignment_overridden_by_formation" );
    writer.Bool( overridden_by_formation );
    writer.Key( "use_p9_u11_short_escape_support" );
    writer.Bool( setting->mUseP9U11ShortEscapeSupport );
    writer.Key( "use_p9_u11_short_escape_unmark_assist" );
    writer.Bool( setting->mUseP9U11ShortEscapeUnmarkAssist );
    writer.Key( "slot_geometry_v1_enabled" );
    writer.Bool( setting->mUseP9U11ShortEscapeSlotGeometryV1 );
    writer.Key( "slot_geometry_v1_used" );
    writer.Bool( decision.slot_geometry_v1_used );
    writer.Key( "slot_geometry_v2_enabled" );
    writer.Bool( decision.slot_geometry_v2_enabled );
    writer.Key( "slot_geometry_v2_used" );
    writer.Bool( decision.slot_geometry_v2_used );
    writer.Key( "slot_geometry_v3_enabled" );
    writer.Bool( decision.slot_geometry_v3_enabled );
    writer.Key( "slot_geometry_v3_used" );
    writer.Bool( decision.slot_geometry_v3_used );
    if ( decision.v3_candidate_count > 0 )
    {
        writer.Key( "v3_candidate_count" );
        writer.Int( decision.v3_candidate_count );
    }
    if ( decision.v3_chosen_candidate_before_dx >= 0.0 )
    {
        writer.Key( "v3_chosen_candidate_before_dx" );
        writer.Double( decision.v3_chosen_candidate_before_dx );
    }
    if ( decision.v3_chosen_candidate_before_inward >= 0.0 )
    {
        writer.Key( "v3_chosen_candidate_before_inward" );
        writer.Double( decision.v3_chosen_candidate_before_inward );
    }
    if ( decision.v3_chosen_candidate_after_dx >= 0.0 )
    {
        writer.Key( "v3_chosen_candidate_after_dx" );
        writer.Double( decision.v3_chosen_candidate_after_dx );
    }
    if ( decision.v3_chosen_candidate_after_inward >= 0.0 )
    {
        writer.Key( "v3_chosen_candidate_after_inward" );
        writer.Double( decision.v3_chosen_candidate_after_inward );
    }
    if ( decision.v3_selected_family && decision.v3_selected_family[0] != '\0' )
    {
        writer.Key( "v3_selected_family" );
        writer.String( decision.v3_selected_family );
    }
    if ( decision.slot_geometry_v3_used )
    {
        writer.Key( "v3_forward_body_score" );
        writer.Double( decision.v3_forward_body_score );
        writer.Key( "v3_body_reach_score" );
        writer.Double( decision.v3_body_reach_score );
        writer.Key( "v3_shallow_halfspace_score" );
        writer.Double( decision.v3_shallow_halfspace_score );
        writer.Key( "v3_deep_inward_penalty" );
        writer.Double( decision.v3_deep_inward_penalty );
        writer.Key( "v3_lateral_bad_penalty" );
        writer.Double( decision.v3_lateral_bad_penalty );
        writer.Key( "v3_backward_body_penalty" );
        writer.Double( decision.v3_backward_body_penalty );
        writer.Key( "v3_handoff_body_distance_penalty" );
        writer.Double( decision.v3_handoff_body_distance_penalty );
        writer.Key( "v3_continue_run_bonus" );
        writer.Double( decision.v3_continue_run_bonus );
        writer.Key( "v3_physical_gate_proxy_score" );
        writer.Double( decision.v3_physical_gate_proxy_score );
        if ( decision.estimated_u11_pos_at_handoff.isValid() )
        {
            writeVec2( writer, "estimated_u11_pos_at_handoff",
                       decision.estimated_u11_pos_at_handoff );
        }
        if ( decision.estimated_pass_dx_to_body > -900.0 )
        {
            writer.Key( "estimated_pass_dx_to_body" );
            writer.Double( decision.estimated_pass_dx_to_body );
        }
        if ( decision.estimated_pass_dy_to_body > -900.0 )
        {
            writer.Key( "estimated_pass_dy_to_body" );
            writer.Double( decision.estimated_pass_dy_to_body );
        }
        if ( decision.estimated_pass_direction_to_body
             && decision.estimated_pass_direction_to_body[0] != '\0' )
        {
            writer.Key( "estimated_pass_direction_to_body" );
            writer.String( decision.estimated_pass_direction_to_body );
        }
        writer.Key( "estimated_lateral_bad_to_body" );
        writer.Bool( decision.estimated_lateral_bad_to_body );
        if ( decision.u11_distance_to_target_at_selection >= 0.0 )
        {
            writer.Key( "u11_distance_to_target_at_selection" );
            writer.Double( decision.u11_distance_to_target_at_selection );
        }
        if ( decision.u11_distance_to_target_est_handoff >= 0.0 )
        {
            writer.Key( "u11_distance_to_target_est_handoff" );
            writer.Double( decision.u11_distance_to_target_est_handoff );
        }
    }
    if ( decision.candidate_rejected_by_v3_reason
         && decision.candidate_rejected_by_v3_reason[0] != '\0' )
    {
        writer.Key( "candidate_rejected_by_v3_reason" );
        writer.String( decision.candidate_rejected_by_v3_reason );
    }
    writer.Key( "handoff_freeze_active" );
    writer.Bool( decision.handoff_freeze_active );
    if ( decision.handoff_freeze_started_cycle >= 0 )
    {
        writer.Key( "handoff_freeze_started_cycle" );
        writer.Int( decision.handoff_freeze_started_cycle );
    }
    if ( decision.handoff_freeze_remaining >= 0 )
    {
        writer.Key( "handoff_freeze_remaining" );
        writer.Int( decision.handoff_freeze_remaining );
    }
    writer.Key( "retarget_blocked_by_handoff_freeze" );
    writer.Bool( decision.retarget_blocked_by_handoff_freeze );
    writer.Key( "retarget_blocked_by_stability" );
    writer.Bool( decision.retarget_blocked_by_stability );
    if ( decision.retarget_allowed_reason
         && decision.retarget_allowed_reason[0] != '\0' )
    {
        writer.Key( "retarget_allowed_reason" );
        writer.String( decision.retarget_allowed_reason );
    }
    if ( decision.target_move_distance >= 0.0 )
    {
        writer.Key( "target_move_distance" );
        writer.Double( decision.target_move_distance );
    }
    writer.Key( "current_target_heavily_marked" );
    writer.Bool( decision.current_target_heavily_marked );
    writer.Key( "u11_closing_to_current_target" );
    writer.Bool( decision.u11_closing_to_current_target );
    writer.Key( "reach_soft_gate_applied" );
    writer.Bool( decision.reach_soft_gate_applied );
    if ( decision.reach_penalty > 0.0 )
    {
        writer.Key( "reach_penalty" );
        writer.Double( decision.reach_penalty );
    }
    writer.Key( "dx4_in10_penalty_applied" );
    writer.Bool( decision.dx4_in10_penalty_applied );
    writer.Key( "alternative_candidate_available" );
    writer.Bool( decision.alternative_candidate_available );
    if ( decision.chosen_candidate_before_v2_dx >= 0.0 )
    {
        writer.Key( "chosen_candidate_before_v2_dx" );
        writer.Double( decision.chosen_candidate_before_v2_dx );
    }
    if ( decision.chosen_candidate_before_v2_inward >= 0.0 )
    {
        writer.Key( "chosen_candidate_before_v2_inward" );
        writer.Double( decision.chosen_candidate_before_v2_inward );
    }
    if ( decision.chosen_candidate_after_v2_dx >= 0.0 )
    {
        writer.Key( "chosen_candidate_after_v2_dx" );
        writer.Double( decision.chosen_candidate_after_v2_dx );
    }
    if ( decision.chosen_candidate_after_v2_inward >= 0.0 )
    {
        writer.Key( "chosen_candidate_after_v2_inward" );
        writer.Double( decision.chosen_candidate_after_v2_inward );
    }
    writer.Key( "v2_kept_previous_target" );
    writer.Bool( decision.v2_kept_previous_target );
    writer.Key( "v2_changed_target" );
    writer.Bool( decision.v2_changed_target );
    if ( decision.current_target_score > -900.0 )
    {
        writer.Key( "current_target_score" );
        writer.Double( decision.current_target_score );
    }
    if ( decision.new_candidate_score > -900.0 )
    {
        writer.Key( "new_candidate_score" );
        writer.Double( decision.new_candidate_score );
    }
    if ( decision.score_delta > -900.0 )
    {
        writer.Key( "score_delta" );
        writer.Double( decision.score_delta );
    }
    if ( decision.chosen_by && decision.chosen_by[0] != '\0' )
    {
        writer.Key( "chosen_by" );
        writer.String( decision.chosen_by );
    }
    if ( decision.chosen_candidate_score >= -900.0 )
    {
        writer.Key( "chosen_candidate_score" );
        writer.Double( decision.chosen_candidate_score );
    }
    if ( decision.chosen_candidate_dx >= 0.0 )
    {
        writer.Key( "chosen_candidate_dx" );
        writer.Double( decision.chosen_candidate_dx );
    }
    if ( decision.chosen_candidate_inward >= 0.0 )
    {
        writer.Key( "chosen_candidate_inward" );
        writer.Double( decision.chosen_candidate_inward );
    }
    if ( decision.chosen_candidate_reach_cycle_estimate >= 0.0 )
    {
        writer.Key( "chosen_candidate_reach_cycle_estimate" );
        writer.Double( decision.chosen_candidate_reach_cycle_estimate );
    }
    if ( decision.chosen_candidate_pass_direction
         && decision.chosen_candidate_pass_direction[0] != '\0' )
    {
        writer.Key( "chosen_candidate_pass_direction" );
        writer.String( decision.chosen_candidate_pass_direction );
    }
    writer.Key( "chosen_candidate_physical_gate_proxy" );
    writer.Bool( decision.chosen_candidate_physical_gate_proxy );
    if ( decision.chosen_candidate_trap_escape_score >= 0.0 )
    {
        writer.Key( "chosen_candidate_trap_escape_score" );
        writer.Double( decision.chosen_candidate_trap_escape_score );
    }
    if ( decision.chosen_candidate_lane && decision.chosen_candidate_lane[0] != '\0' )
    {
        writer.Key( "chosen_candidate_lane" );
        writer.String( decision.chosen_candidate_lane );
    }
    writer.Key( "target_changed_by_v1" );
    writer.Bool( decision.target_changed_by_v1 );
    if ( decision.final_mark_dist >= 0.0 )
    {
        writer.Key( "final_mark_dist" );
        writer.Double( decision.final_mark_dist );
    }
    if ( decision.projected_receiver_mark_at_arrival >= 0.0 )
    {
        writer.Key( "projected_receiver_mark_at_arrival" );
        writer.Double( decision.projected_receiver_mark_at_arrival );
    }
    if ( decision.nearest_opp_to_pass_path >= 0.0 )
    {
        writer.Key( "nearest_opp_to_pass_path" );
        writer.Double( decision.nearest_opp_to_pass_path );
    }
    if ( decision.slot_eval_count > 0 )
    {
        writer.Key( "candidate_scores" );
        writer.StartArray();
        for ( int i = 0; i < decision.slot_eval_count; ++i )
        {
            writer.Double( decision.slot_eval_score[i] );
        }
        writer.EndArray();
        writer.Key( "candidate_reject_reasons" );
        writer.StartArray();
        for ( int i = 0; i < decision.slot_eval_count; ++i )
        {
            writer.String( decision.slot_eval_reject[i]
                           && decision.slot_eval_reject[i][0] != '\0'
                           ? decision.slot_eval_reject[i]
                           : "" );
        }
        writer.EndArray();
    }
    if ( decision.candidate_count > 0
         || decision.release_reason )
    {
        writer.Key( "candidate_count" );
        writer.Int( decision.candidate_count > 0
                    ? decision.candidate_count
                    : decision.slot_eval_count );
    }
    writer.Key( "u11_slot_dx" );
    writer.Double( setting->mP9U11ShortEscapeDx );
    writer.Key( "u11_slot_inward" );
    writer.Double( setting->mP9U11ShortEscapeInward );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

const P9U11ShortEscapePublicState *
p9U11ShortEscapePublicState()
{
    return &S_p9_u11_short_escape_public;
}

void
p9U11ShortEscapeMarkFollowupLogged( int horizon )
{
    if ( horizon >= 0 && horizon < 16 )
    {
        S_p9_u11_short_escape_public.logged_followup_horizons
            |= ( 1u << static_cast< unsigned >( horizon ) );
    }
}

void
p9U11ShortEscapeNotifySafePassAvailable()
{
    S_p9_u11_short_escape.active = false;
    S_p9_u11_short_escape_public.active = false;
}

