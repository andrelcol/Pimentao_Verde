#include "p9_half_space_receive_pocket.h"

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

constexpr double kReachDist = 3.0;
constexpr double kMateAvoidDist = 4.0;

struct PocketAssignment {
    bool active = false;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D home_at_assign = rcsc::Vector2D::INVALIDATED;
    int assign_cycle = -1;
    bool reached = false;
    int cycles_to_reach = -1;
    double abs_y_before = -1.0;
    bool p9_was_wide = false;
    int receive_cycle = -1;
};

PocketAssignment S_assign;
P9HalfSpaceReceivePocketPublicState S_public;
int S_last_log_cycle = -1000;
int S_last_our_possession_cycle = -1000;
int S_possession_lost_streak = 0;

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

rcsc::Vector2D
clampField( rcsc::Vector2D pos )
{
    pos.x = std::max( -52.0, std::min( 52.0, pos.x ) );
    pos.y = std::max( -33.0, std::min( 33.0, pos.y ) );
    return pos;
}

bool
hasOurPossession( const rcsc::WorldModel & wm )
{
    if ( wm.kickableTeammate() )
    {
        return true;
    }
    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
    const rcsc::PlayerObject::Cont & opps = wm.opponentsFromBall();
    if ( tms.empty() )
    {
        return false;
    }
    if ( opps.empty() )
    {
        return true;
    }
    return tms.front()->pos().dist( wm.ball().pos() )
        <= opps.front()->pos().dist( wm.ball().pos() ) + 1.0;
}

bool
isWingLane( const char * lane )
{
    return lane && std::strcmp( lane, "wing" ) == 0;
}

bool
p9TooWideOrTrending( const rcsc::Vector2D & p9_pos,
                       const rcsc::Vector2D & home_pos,
                       const double min_abs_y )
{
    if ( ! p9_pos.isValid() )
    {
        return false;
    }
    if ( std::fabs( p9_pos.y ) >= min_abs_y )
    {
        return true;
    }
    if ( isWingLane( gameAnalysisAttackLaneFromPos( p9_pos ) ) )
    {
        return true;
    }
    if ( home_pos.isValid() && std::fabs( home_pos.y ) >= min_abs_y + 2.0 )
    {
        return true;
    }
    return false;
}

rcsc::Vector2D
avoidMateCollision( const rcsc::WorldModel & wm,
                    rcsc::Vector2D slot )
{
    for ( int unum : { 7, 10, 11 } )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || ! tm->pos().isValid() )
        {
            continue;
        }
        if ( tm->pos().dist( slot ) < kMateAvoidDist )
        {
            const double sign = slot.y >= 0.0 ? 1.0 : -1.0;
            slot.y = sign * std::max( 10.0, std::fabs( slot.y ) - 2.0 );
        }
    }
    return clampField( slot );
}

double
offensiveCoordX( const rcsc::WorldModel & wm,
                 const double x )
{
    return ( wm.ourSide() == rcsc::LEFT ) ? x : -x;
}

rcsc::Vector2D
offensivePoint( const rcsc::WorldModel & wm,
                const rcsc::Vector2D & pos )
{
    if ( wm.ourSide() == rcsc::LEFT )
    {
        return pos;
    }
    return rcsc::Vector2D( -pos.x, pos.y );
}

rcsc::Vector2D
fieldPointFromOffensive( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & off_pos )
{
    if ( wm.ourSide() == rcsc::LEFT )
    {
        return off_pos;
    }
    return rcsc::Vector2D( -off_pos.x, off_pos.y );
}

rcsc::Vector2D
computeReceivePocket( const rcsc::WorldModel & wm,
                      const OffensiveMoveSetting * setting,
                      const rcsc::Vector2D & ball_pos )
{
    const rcsc::Vector2D off_ball = offensivePoint( wm, ball_pos );
    const double dx = 6.0;
    double tx = off_ball.x + dx;
    tx = std::max( setting->mP9HalfSpaceReceivePocketMinP9X,
                   std::min( setting->mP9HalfSpaceReceivePocketMaxP9X, tx ) );

    double ty = setting->mP9HalfSpaceReceivePocketTargetAbsY;
    if ( std::fabs( off_ball.y ) > 0.5 )
    {
        ty = ( off_ball.y > 0.0 ? 1.0 : -1.0 ) * ty;
    }
    else if ( wm.self().pos().isValid() && std::fabs( wm.self().pos().y ) > 0.5 )
    {
        ty = ( wm.self().pos().y > 0.0 ? 1.0 : -1.0 ) * ty;
    }

    if ( std::fabs( off_ball.y ) >= 20.0 && wm.self().pos().isValid() )
    {
        const double cur_abs = std::fabs( wm.self().pos().y );
        const double target_abs = std::fabs( ty );
        if ( target_abs < cur_abs - 0.5 )
        {
            ty = ( ty >= 0.0 ? 1.0 : -1.0 ) * target_abs;
        }
    }

    const double min_abs = setting->mP9HalfSpaceReceivePocketMinAbsY;
    const double max_abs = setting->mP9HalfSpaceReceivePocketMaxAbsY;
    if ( std::fabs( ty ) < min_abs )
    {
        ty = ( ty >= 0.0 ? min_abs : -min_abs );
    }
    if ( std::fabs( ty ) > max_abs )
    {
        ty = ( ty >= 0.0 ? max_abs : -max_abs );
    }

    rcsc::Vector2D slot = fieldPointFromOffensive( wm, rcsc::Vector2D( tx, ty ) );
    slot = avoidMateCollision( wm, slot );
    return clampField( slot );
}

bool
probablePossession( const rcsc::WorldModel & wm )
{
    if ( hasOurPossession( wm ) )
    {
        return true;
    }
    const double off_ball_x = offensiveCoordX( wm, wm.ball().pos().x );
    if ( off_ball_x < 8.0 )
    {
        return false;
    }
    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
    const rcsc::PlayerObject::Cont & opps = wm.opponentsFromBall();
    if ( tms.empty() || opps.empty() )
    {
        return off_ball_x > 15.0;
    }
    return tms.front()->pos().dist( wm.ball().pos() )
        <= opps.front()->pos().dist( wm.ball().pos() ) + 4.0;
}

struct PossessionCheck {
    bool ok = false;
    bool strict = false;
    bool probable = false;
    bool recent = false;
    bool grace = false;
    int recent_age = -1;
};

PossessionCheck
checkPossession( const rcsc::WorldModel & wm,
                 const OffensiveMoveSetting * om )
{
    PossessionCheck out;
    const int cycle = wm.time().cycle();
    const bool strict = hasOurPossession( wm );
    const bool probable = probablePossession( wm );

    if ( strict )
    {
        S_last_our_possession_cycle = cycle;
        S_possession_lost_streak = 0;
        out.ok = true;
        out.strict = true;
        return out;
    }

    if ( probable && om->mP9HalfSpaceReceivePocketAllowProbablePossession )
    {
        S_last_our_possession_cycle = cycle;
        S_possession_lost_streak = 0;
        out.ok = true;
        out.probable = true;
        return out;
    }

    ++S_possession_lost_streak;

    if ( om->mP9HalfSpaceReceivePocketAllowRecentPossession
         && S_last_our_possession_cycle >= 0 )
    {
        out.recent_age = cycle - S_last_our_possession_cycle;
        if ( out.recent_age <= om->mP9HalfSpaceReceivePocketRecentPossessionCycles )
        {
            out.ok = true;
            out.recent = true;
            return out;
        }
    }

    if ( S_assign.active
         && S_possession_lost_streak <= om->mP9HalfSpaceReceivePocketPossessionGraceCycles )
    {
        out.ok = true;
        out.grace = true;
        return out;
    }

    return out;
}

rcsc::Vector2D
clampTargetToMoveCap( const rcsc::WorldModel & wm,
                      const OffensiveMoveSetting * om,
                      const rcsc::Vector2D & home,
                      const rcsc::Vector2D & target,
                      double * move_before,
                      double * move_after,
                      bool * clamped )
{
    if ( ! home.isValid() || ! target.isValid() )
    {
        return target;
    }
    const double max_move = om->mP9HalfSpaceReceivePocketMaxMoveFromHome;
    const double d = home.dist( target );
    *move_before = d;
    if ( d <= max_move + 0.01 )
    {
        *move_after = d;
        *clamped = false;
        return target;
    }

    const double ratio = max_move / d;
    rcsc::Vector2D out(
        home.x + ( target.x - home.x ) * ratio,
        home.y + ( target.y - home.y ) * ratio );

    const double sign = out.y >= 0.0 ? 1.0 : -1.0;
    double abs_y = std::fabs( out.y );
    if ( abs_y > 18.0 )
    {
        abs_y = 18.0;
    }
    else if ( abs_y < 16.0 && abs_y > om->mP9HalfSpaceReceivePocketMinAbsY )
    {
        abs_y = 16.0;
    }
    abs_y = std::max( om->mP9HalfSpaceReceivePocketMinAbsY,
                      std::min( om->mP9HalfSpaceReceivePocketMaxAbsY, abs_y ) );
    out.y = sign * abs_y;

    const double off_x = offensiveCoordX( wm, out.x );
    if ( off_x < om->mP9HalfSpaceReceivePocketMinP9X )
    {
        out = fieldPointFromOffensive(
            wm,
            rcsc::Vector2D( om->mP9HalfSpaceReceivePocketMinP9X, out.y ) );
    }

    out = clampField( out );
    *move_after = home.dist( out );
    if ( *move_after > max_move + 0.01 )
    {
        const double ratio2 = max_move / *move_after;
        out = rcsc::Vector2D(
            home.x + ( out.x - home.x ) * ratio2,
            home.y + ( out.y - home.y ) * ratio2 );
        out = clampField( out );
        *move_after = home.dist( out );
    }
    *clamped = true;
    return out;
}

bool
defensiveEmergency( const rcsc::WorldModel & wm )
{
    const double off_ball_x = offensiveCoordX( wm, wm.ball().pos().x );
    if ( off_ball_x < -30.0 )
    {
        return true;
    }
    if ( off_ball_x < -10.0 && wm.kickableOpponent() )
    {
        return true;
    }
    return false;
}

bool
terminalShootContext( const rcsc::WorldModel & wm )
{
    const rcsc::AbstractPlayerObject * carrier = wm.kickableTeammate();
    if ( ! carrier || ! carrier->pos().isValid() )
    {
        return false;
    }
    const double dg = gameAnalysisDistToGoal( wm, carrier->pos() );
    return dg <= 20.0;
}

void
releaseAssignment( const char * reason )
{
    S_assign.active = false;
    S_assign.target = rcsc::Vector2D::INVALIDATED;
    S_public.active = false;
    S_public.target = rcsc::Vector2D::INVALIDATED;
    ( void )reason;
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

} // namespace

P9HalfSpaceReceivePocketDecision
evaluateP9HalfSpaceReceivePocket( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & formation_target )
{
    P9HalfSpaceReceivePocketDecision decision;
    const Setting * setting = Setting::i();
    const OffensiveMoveSetting * om = setting ? setting->mOffensiveMove : nullptr;
    if ( ! om || ! om->mUseP9HalfSpaceReceivePocket || wm.self().unum() != 9 )
    {
        decision.skip_reason = "feature_off";
        return decision;
    }

    const rcsc::Vector2D p9_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const double off_ball_x = offensiveCoordX( wm, ball_pos.x );
    const double off_p9_x = offensiveCoordX( wm, p9_pos.x );
    decision.p9_lane_before = gameAnalysisAttackLaneFromPos( p9_pos );
    decision.abs_y_before = std::fabs( p9_pos.y );
    decision.ball_x = off_ball_x;
    decision.ball_lane = gameAnalysisAttackLaneFromPos( ball_pos );
    decision.p9_off_ball = ! wm.self().isKickable();

    decision.p9_x_range_relaxed = true;
    decision.ball_x_range_relaxed = true;

    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        decision.skip_reason = "not_play_on";
        if ( S_assign.active )
        {
            decision.released = true;
            decision.release_reason = "not_play_on";
            releaseAssignment( "not_play_on" );
        }
        return decision;
    }

    if ( defensiveEmergency( wm ) )
    {
        decision.skip_reason = "defensive_emergency";
        if ( S_assign.active )
        {
            decision.released = true;
            decision.release_reason = "defensive_emergency";
            releaseAssignment( "defensive_emergency" );
        }
        return decision;
    }

    if ( wm.self().isKickable() )
    {
        if ( S_assign.active && S_assign.receive_cycle < 0 )
        {
            p9HalfSpaceReceivePocketNotifyReceive( wm.time().cycle() );
        }
        decision.skip_reason = "p9_carrier";
        decision.p9_off_ball = false;
        if ( S_assign.active )
        {
            decision.released = true;
            decision.release_reason = "p9_carrier";
            releaseAssignment( "p9_carrier" );
        }
        return decision;
    }

    if ( om->mP9HalfSpaceReceivePocketRequirePossession )
    {
        const PossessionCheck poss = checkPossession( wm, om );
        decision.probable_possession = poss.probable;
        decision.recent_possession = poss.recent;
        decision.possession_grace_active = poss.grace;
        decision.recent_possession_age = poss.recent_age;
        if ( ! poss.ok )
        {
            decision.skip_reason = "no_possession";
            decision.skip_reason_original = "no_possession";
            decision.possession_status = "lost";
            if ( S_assign.active )
            {
                decision.released = true;
                decision.release_reason = "no_possession";
                releaseAssignment( "no_possession" );
            }
            return decision;
        }
        if ( poss.strict )
        {
            decision.possession_status = "ours";
        }
        else if ( poss.probable )
        {
            decision.possession_status = "probable";
        }
        else if ( poss.recent )
        {
            decision.possession_status = "recent";
        }
        else if ( poss.grace )
        {
            decision.possession_status = "grace";
        }
    }
    else
    {
        decision.possession_status = "not_required";
    }

    if ( terminalShootContext( wm ) )
    {
        decision.skip_reason = "terminal_shoot_context";
        return decision;
    }

    if ( off_ball_x < om->mP9HalfSpaceReceivePocketMinBallX
         || off_ball_x > om->mP9HalfSpaceReceivePocketMaxBallX )
    {
        decision.skip_reason = "ball_x_out_of_range";
        if ( S_assign.active )
        {
            decision.released = true;
            decision.release_reason = "ball_x_out_of_range";
            releaseAssignment( "ball_x_out_of_range" );
        }
        return decision;
    }

    if ( off_p9_x < om->mP9HalfSpaceReceivePocketMinP9X - 3.0
         || off_p9_x > om->mP9HalfSpaceReceivePocketMaxP9X + 2.0 )
    {
        decision.skip_reason = "p9_x_out_of_range";
        return decision;
    }

    const bool wide = p9TooWideOrTrending(
        p9_pos, formation_target, om->mP9HalfSpaceReceivePocketMaxAbsY - 4.0 );
    decision.p9_was_wide = wide;
    if ( ! wide && ! S_assign.active )
    {
        decision.skip_reason = "p9_not_wide_enough";
        return decision;
    }

    rcsc::Vector2D slot = computeReceivePocket( wm, om, ball_pos );
    decision.original_target = slot;
    decision.move_cap_used = true;

    const rcsc::Vector2D home = formation_target.isValid() ? formation_target : p9_pos;
    double move_before = -1.0;
    double move_after = -1.0;
    bool clamped = false;
    slot = clampTargetToMoveCap( wm, om, home, slot, &move_before, &move_after, &clamped );
    decision.clamped_target = slot;
    decision.move_from_home_before_clamp = move_before;
    decision.move_from_home_after_clamp = move_after;
    decision.move_cap_clamped = clamped;
    decision.target_clamped_by_move_cap = clamped;
    if ( clamped && move_before > om->mP9HalfSpaceReceivePocketMaxMoveFromHome + 0.01 )
    {
        decision.skip_reason_original = "move_from_home_too_far";
    }

    decision.target = slot;
    decision.target_lane = gameAnalysisAttackLaneFromPos( slot );
    decision.p9_lane_after_target = decision.target_lane;
    decision.abs_y_target = std::fabs( slot.y );
    decision.abs_y_reduction = decision.abs_y_before - decision.abs_y_target;
    decision.p9_narrowed = decision.abs_y_reduction > 1.0;
    decision.target_source = clamped ? "ball_ref_pocket_clamped" : "ball_ref_pocket";
    decision.pocket_mark_dist = nearestOpponentToPoint( wm, slot );
    decision.move_dist_from_home = move_after >= 0.0 ? move_after : home.dist( slot );

    if ( decision.move_dist_from_home > om->mP9HalfSpaceReceivePocketMaxMoveFromHome + 0.5
         && ! S_assign.active && ! clamped )
    {
        decision.skip_reason = "move_from_home_too_far";
        decision.skip_reason_original = "move_from_home_too_far";
        return decision;
    }

    decision.trigger_matched = true;
    decision.trigger_matched_after_relax = true;

    if ( ! S_assign.active )
    {
        S_assign.active = true;
        S_assign.assign_cycle = wm.time().cycle();
        S_assign.home_at_assign = formation_target;
        S_assign.abs_y_before = decision.abs_y_before;
        S_assign.p9_was_wide = wide;
        S_assign.reached = false;
        S_assign.cycles_to_reach = -1;
        decision.assignment_created = true;
    }

    S_assign.target = slot;
    S_public.active = true;
    S_public.anchor_cycle = S_assign.assign_cycle;
    S_public.target = slot;
    S_public.reached = S_assign.reached;
    S_public.cycles_to_reach = S_assign.cycles_to_reach;
    S_public.receive_cycle = S_assign.receive_cycle;

    const int hold_age = wm.time().cycle() - S_assign.assign_cycle;
    decision.hold_cycle_index = hold_age;
    decision.assignment_active = true;

    if ( p9_pos.dist( slot ) <= kReachDist )
    {
        S_assign.reached = true;
        if ( S_assign.cycles_to_reach < 0 )
        {
            S_assign.cycles_to_reach = hold_age;
        }
        decision.reached_pocket = true;
        decision.cycles_to_reach_est = S_assign.cycles_to_reach;
        S_public.reached = true;
        S_public.cycles_to_reach = S_assign.cycles_to_reach;
    }

    if ( hold_age >= om->mP9HalfSpaceReceivePocketMaxHoldCycles )
    {
        decision.released = true;
        decision.release_reason = "max_hold";
        releaseAssignment( "max_hold" );
        decision.assignment_active = false;
        return decision;
    }

    if ( hold_age >= om->mP9HalfSpaceReceivePocketMinHoldCycles
         && ! wide && decision.reached_pocket )
    {
        decision.released = true;
        decision.release_reason = "pocket_reached_not_wide";
        releaseAssignment( "pocket_reached_not_wide" );
        decision.assignment_active = false;
        return decision;
    }

    decision.apply = true;
    return decision;
}

void
logP9HalfSpaceReceivePocketAudit( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & formation_target,
                                  const P9HalfSpaceReceivePocketDecision & decision,
                                  const rcsc::Vector2D & ball_pos )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    const int cycle = wm.time().cycle();
    const bool quiet = decision.skip_reason
        && ( std::strcmp( decision.skip_reason, "p9_not_wide_enough" ) == 0
             || std::strcmp( decision.skip_reason, "ball_x_out_of_range" ) == 0
             || std::strcmp( decision.skip_reason, "feature_off" ) == 0 );
    if ( quiet && ! decision.apply && ! decision.released && ! decision.assignment_created )
    {
        return;
    }
    if ( cycle == S_last_log_cycle && ! decision.released && ! decision.assignment_created )
    {
        return;
    }
    S_last_log_cycle = cycle;

    const rcsc::Vector2D p9_pos = wm.self().pos();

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
    writer.Bool( decision.trigger_matched );
    writer.Key( "trigger_matched_after_relax" );
    writer.Bool( decision.trigger_matched_after_relax );
    writer.Key( "skip_reason" );
    writer.String( decision.skip_reason ? decision.skip_reason : "" );
    writer.Key( "skip_reason_original" );
    writer.String( decision.skip_reason_original ? decision.skip_reason_original : "" );
    writer.Key( "skip_reason_final" );
    writer.String( decision.skip_reason ? decision.skip_reason : "" );
    writeVec2( writer, "ball_pos", ball_pos );
    writeVec2( writer, "p9_pos", p9_pos );
    writeVec2( writer, "p9_home_pos", formation_target );
    writeVec2( writer, "target_pos", decision.target );
    writeVec2( writer, "original_target_pos", decision.original_target );
    writeVec2( writer, "clamped_target_pos", decision.clamped_target );
    writer.Key( "p9_x_range_relaxed" );
    writer.Bool( decision.p9_x_range_relaxed );
    writer.Key( "ball_x_range_relaxed" );
    writer.Bool( decision.ball_x_range_relaxed );
    writer.Key( "possession_grace_active" );
    writer.Bool( decision.possession_grace_active );
    writer.Key( "probable_possession" );
    writer.Bool( decision.probable_possession );
    writer.Key( "recent_possession_age" );
    writer.Int( decision.recent_possession_age );
    writer.Key( "move_cap_used" );
    writer.Bool( decision.move_cap_used );
    writer.Key( "move_cap_clamped" );
    writer.Bool( decision.move_cap_clamped );
    writer.Key( "target_clamped_by_move_cap" );
    writer.Bool( decision.target_clamped_by_move_cap );
    writer.Key( "move_from_home_before_clamp" );
    writer.Double( decision.move_from_home_before_clamp );
    writer.Key( "move_from_home_after_clamp" );
    writer.Double( decision.move_from_home_after_clamp );
    writer.Key( "target_lane" );
    writer.String( decision.target_lane ? decision.target_lane : "" );
    writer.Key( "target_source" );
    writer.String( decision.target_source ? decision.target_source : "" );
    writer.Key( "move_dist_from_home" );
    writer.Double( decision.move_dist_from_home );
    writer.Key( "p9_lane_before" );
    writer.String( decision.p9_lane_before ? decision.p9_lane_before : "" );
    writer.Key( "p9_lane_after_target" );
    writer.String( decision.p9_lane_after_target ? decision.p9_lane_after_target : "" );
    writer.Key( "abs_y_before" );
    writer.Double( decision.abs_y_before );
    writer.Key( "abs_y_target" );
    writer.Double( decision.abs_y_target );
    writer.Key( "abs_y_reduction" );
    writer.Double( decision.abs_y_reduction );
    writer.Key( "p9_off_ball" );
    writer.Bool( decision.p9_off_ball );
    writer.Key( "possession_status" );
    writer.String( decision.possession_status ? decision.possession_status : "" );
    writer.Key( "ball_lane" );
    writer.String( decision.ball_lane ? decision.ball_lane : "" );
    writer.Key( "ball_x" );
    writer.Double( decision.ball_x );
    writer.Key( "p9_was_wide" );
    writer.Bool( decision.p9_was_wide );
    writer.Key( "p9_narrowed" );
    writer.Bool( decision.p9_narrowed );
    writer.Key( "reached_pocket" );
    writer.Bool( decision.reached_pocket );
    writer.Key( "cycles_to_reach_est" );
    writer.Int( decision.cycles_to_reach_est );
    writer.Key( "pocket_mark_dist" );
    writer.Double( decision.pocket_mark_dist );
    writer.Key( "released" );
    writer.Bool( decision.released );
    writer.Key( "release_reason" );
    writer.String( decision.release_reason ? decision.release_reason : "" );
    writer.Key( "pass_to_p9_generated" );
    writer.Bool( false );
    writer.Key( "pass_to_p9_safe" );
    writer.Bool( false );
    writer.Key( "pass_to_p9_selected" );
    writer.Bool( false );
    writer.Key( "pass_to_p9_lane" );
    writer.String( "" );
    writer.Key( "p9_receives_half_space" );
    writer.Bool( false );
    writer.Key( "p9_receives_wing" );
    writer.Bool( false );
    writer.Key( "p9_carrier_after_receive" );
    writer.Bool( false );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buf.GetString() );
}

const P9HalfSpaceReceivePocketPublicState *
p9HalfSpaceReceivePocketPublicState()
{
    return &S_public;
}

void
p9HalfSpaceReceivePocketMarkFollowupLogged( int horizon )
{
    S_public.logged_followup_horizons |= ( 1U << horizon );
}

void
p9HalfSpaceReceivePocketNotifyReceive( int cycle )
{
    S_assign.receive_cycle = cycle;
    S_public.receive_cycle = cycle;
}
