#include "p9_u10_macro_half_space_support.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_logger.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <deque>

namespace {

constexpr double kGoalX = 52.5;
constexpr double kReachSlotDist = 3.0;
constexpr double kU10Speed = 1.0;
constexpr int kRecentActiveHistory = 20;

struct MacroAssignment {
    bool active = false;
    int assignment_id = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D frozen_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D original_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D prev_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D home_at_assign = rcsc::Vector2D::INVALIDATED;
    int assign_cycle = -1;
    bool reached = false;
    int cycles_to_reach = -1;
    double assign_side_y = 0.0;
    int possession_lost_streak = 0;
    int ball_x_low_streak = 0;
    int ball_side_incompat_streak = 0;
    double last_gap_to_target = -1.0;
    double prev_gap_to_target = -1.0;
    bool switched_to_p9_ref = false;
    int stage = 0;
    int stage_start_cycle = -1;
    int ball_ref_start_cycle = -1;
    int first_reach_cycle = -1;
    rcsc::Vector2D ball_ref_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D p9_ref_candidate = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D p9_pos_at_ball_ref = rcsc::Vector2D::INVALIDATED;
};

MacroAssignment S_macro;

enum MacroTargetStage {
    STAGE_NONE = 0,
    STAGE_EARLY_BALL_REF = 1,
    STAGE_TRANSITION_TO_P9_REF = 2,
    STAGE_P9_REF_POCKET = 3,
    STAGE_FALLBACK_V3 = 4
};

const char *
stageName( const int stage )
{
    switch ( stage )
    {
    case STAGE_EARLY_BALL_REF:
        return "early_ball_ref";
    case STAGE_TRANSITION_TO_P9_REF:
        return "transition_to_p9_ref";
    case STAGE_P9_REF_POCKET:
        return "p9_ref_pocket";
    case STAGE_FALLBACK_V3:
        return "fallback_v3";
    default:
        return "";
    }
}

int
effectiveHoldMin( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncHoldMinCycles;
    }
    return setting->mP9U10MacroHalfSpaceHoldMinCycles;
}

int
effectiveMaxHold( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncMaxHoldCycles;
    }
    return setting->mP9U10MacroHalfSpaceMaxHoldCycles;
}

int
effectiveFreezeCycles( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncFreezeCycles;
    }
    return setting->mP9U10MacroHalfSpaceHoldMinCycles;
}

int
effectivePossessionGrace( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncPossessionGraceCycles;
    }
    return setting->mP9U10MacroHalfSpacePossessionGraceCycles;
}

int
effectiveBallSideGrace( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncBallSideGraceCycles;
    }
    return setting->mP9U10MacroHalfSpaceBallXGraceCycles;
}

double
effectiveEarlyBuildMinBallX( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX;
    }
    return setting->mP9U10MacroHalfSpaceEarlyBuildMinBallX;
}

double
effectiveMaxLeadDx( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportStageLock )
    {
        const bool reached = S_macro.reached
            || S_macro.first_reach_cycle >= 0;
        if ( ! reached )
        {
            return setting->mP9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach;
        }
        return setting->mP9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach;
    }
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncMaxLeadDx;
    }
    return 4.0;
}

double
effectiveMinPocketDx( const OffensiveMoveSetting * setting )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncMinPocketDx;
    }
    return -2.0;
}

double
effectiveTargetMovePerCycle( const OffensiveMoveSetting * setting,
                             const bool transitioning )
{
    if ( setting->mUseP9U10MacroHalfSpaceSupportStageLock
         && transitioning )
    {
        return setting->mP9U10MacroHalfSpaceStageLockSwitchSmoothing;
    }
    if ( setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return setting->mP9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle;
    }
    return 2.0;
}

bool
bodyReachedForStageLock( const OffensiveMoveSetting * setting,
                         const rcsc::Vector2D & u10_pos,
                         const rcsc::Vector2D & target )
{
    if ( S_macro.reached || S_macro.first_reach_cycle >= 0 )
    {
        return true;
    }
    if ( ! target.isValid() || ! u10_pos.isValid() )
    {
        return false;
    }
    return u10_pos.dist( target )
        <= setting->mP9U10MacroHalfSpaceStageLockReachDist;
}

P9U10MacroHalfSpacePublicState S_public;
int S_next_assignment_id = 1;
std::deque< int > S_recent_active_cycles;
char S_last_rejected_slot_reasons[384];

double
distToGoal( const rcsc::Vector2D & pos )
{
    return std::sqrt( ( kGoalX - pos.x ) * ( kGoalX - pos.x ) + pos.y * pos.y );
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

rcsc::Vector2D
clampField( rcsc::Vector2D pos )
{
    pos.x = std::max( -52.0, std::min( 52.0, pos.x ) );
    pos.y = std::max( -33.0, std::min( 33.0, pos.y ) );
    return pos;
}

rcsc::Vector2D
inwardY( const double y, const double delta )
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
computeMacroSlot( const rcsc::Vector2D & ref,
                    const double dx,
                    const double inward,
                    const double max_abs_y )
{
    rcsc::Vector2D slot( ref.x + dx, ref.y );
    if ( std::fabs( ref.y ) > 0.5 )
    {
        const double sign = ref.y > 0.0 ? 1.0 : -1.0;
        slot.y = ref.y - sign * inward;
    }
    else
    {
        slot.y = inwardY( ref.y, inward ).y;
    }
    if ( std::fabs( slot.y ) >= std::fabs( ref.y ) - 0.5 )
    {
        slot.y = inwardY( ref.y, inward + 2.0 ).y;
    }
    if ( std::fabs( slot.y ) > 18.0 )
    {
        slot.y = inwardY( ref.y, inward + 3.0 ).y;
    }
    const double min_abs = 10.0;
    if ( std::fabs( slot.y ) < min_abs )
    {
        slot.y = ( slot.y >= 0.0 ? min_abs : -min_abs );
    }
    if ( std::fabs( slot.y ) > max_abs_y )
    {
        slot.y = ( slot.y >= 0.0 ? max_abs_y : -max_abs_y );
    }
    return clampField( slot );
}

bool
isWingLane( const char * lane )
{
    return lane && std::strcmp( lane, "wing" ) == 0;
}

bool
isHalfSpaceOrCenter( const char * lane )
{
    return lane
        && ( std::strcmp( lane, "half_space" ) == 0
             || std::strcmp( lane, "center" ) == 0 );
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
p9WideAt( const rcsc::Vector2D & p9_pos )
{
    if ( ! p9_pos.isValid() )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( p9_pos );
    const double dg = distToGoal( p9_pos );
    return isWingLane( lane ) && dg > 35.0 && dg <= 60.0 && std::fabs( p9_pos.y ) >= 18.0;
}

bool
p9ApproachingWide( const rcsc::Vector2D & p9_pos,
                     const double min_abs_y )
{
    if ( ! p9_pos.isValid() )
    {
        return false;
    }
    if ( std::fabs( p9_pos.y ) < min_abs_y )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( p9_pos );
    return isWingLane( lane ) || std::fabs( p9_pos.y ) >= min_abs_y + 2.0;
}

bool
ballOnSameSideAs( const rcsc::Vector2D & ball,
                    const rcsc::Vector2D & ref )
{
    if ( ! ref.isValid() )
    {
        return true;
    }
    if ( std::fabs( ball.y ) < 8.0 )
    {
        return false;
    }
    return ( ball.y >= 0.0 ) == ( ref.y >= 0.0 );
}

bool
ballOppositeSide( const rcsc::Vector2D & ball,
                    const double assign_side_y )
{
    if ( std::fabs( assign_side_y ) < 0.5 )
    {
        return false;
    }
    if ( std::fabs( ball.y ) < 14.0 )
    {
        return false;
    }
    return ( ball.y >= 0.0 ) != ( assign_side_y >= 0.0 );
}

bool
passDirectionForwardOrAligned( const rcsc::Vector2D & from,
                               const rcsc::Vector2D & to )
{
    return to.x >= from.x - 1.0;
}

bool
safePassProxy( const rcsc::WorldModel & wm,
               const rcsc::Vector2D & p9_pos,
               const rcsc::Vector2D & slot,
               const double mark_dist )
{
    if ( ! p9_pos.isValid() || ! slot.isValid() )
    {
        return false;
    }
    const double d = p9_pos.dist( slot );
    if ( d < 8.0 || d > 22.0 )
    {
        return false;
    }
    if ( mark_dist >= 0.0 && mark_dist < 3.0 )
    {
        return false;
    }
    const double pass_dx = slot.x - p9_pos.x;
    const double pass_dy = slot.y - p9_pos.y;
    const double angle = std::fabs(
        std::atan2( pass_dy, pass_dx ) * 180.0 / M_PI );
    if ( angle > 110.0 )
    {
        return false;
    }
    if ( pass_dx < -0.5 && ! isHalfSpaceOrCenter( gameAnalysisAttackLaneFromPos( slot ) ) )
    {
        return false;
    }
    return passDirectionForwardOrAligned( p9_pos, slot );
}

const char *
classifyForwardAligned( const rcsc::Vector2D & from,
                        const rcsc::Vector2D & to )
{
    if ( ! from.isValid() || ! to.isValid() )
    {
        return "unknown";
    }
    const double dx = to.x - from.x;
    if ( dx > 0.5 )
    {
        return "forward";
    }
    if ( dx >= -1.0 )
    {
        return "aligned";
    }
    return "backward";
}

bool
p9CarrierWingNow( const rcsc::WorldModel & wm,
                    const rcsc::Vector2D & p9_pos )
{
    if ( ! p9_pos.isValid() )
    {
        return false;
    }
    const rcsc::AbstractPlayerObject * kicker = wm.kickableTeammate();
    if ( ! kicker || kicker->unum() != 9 )
    {
        return false;
    }
    return p9WideAt( p9_pos )
        || std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) == 0;
}

bool
passToP9Predicted( const rcsc::WorldModel & wm,
                   const rcsc::Vector2D & ball,
                   const rcsc::Vector2D & p9_pos,
                   const bool p9_wide,
                   const bool early_build )
{
    if ( ! p9_pos.isValid() || p9_wide )
    {
        return false;
    }
    const rcsc::AbstractPlayerObject * kicker = wm.kickableTeammate();
    if ( kicker && kicker->unum() == 9 )
    {
        return false;
    }
    if ( ! ballOnSameSideAs( ball, p9_pos ) )
    {
        return false;
    }
    if ( early_build )
    {
        return true;
    }
    return p9ApproachingWide( p9_pos, 16.0 )
        && ball.x >= 20.0
        && ball.x <= 55.0;
}

rcsc::Vector2D
computeBallRefEarlySlot( const rcsc::WorldModel & wm,
                           const rcsc::Vector2D & ball,
                           const rcsc::Vector2D & u10_pos,
                           const OffensiveMoveSetting * setting )
{
    const double dx_opts[] = { 2.0, 4.0 };
    const double inward_opts[] = { 8.0, 10.0 };
    const double max_abs_y = setting->mP9U10MacroHalfSpaceMaxAbsY;
    rcsc::Vector2D best = rcsc::Vector2D::INVALIDATED;
    double best_score = -1.0e10;

    for ( std::size_t i = 0; i < 2; ++i )
    {
        for ( std::size_t j = 0; j < 2; ++j )
        {
            rcsc::Vector2D slot = computeMacroSlot(
                ball, dx_opts[i], inward_opts[j], max_abs_y );
            const char * lane = gameAnalysisAttackLaneFromPos( slot );
            if ( isWingLane( lane )
                 || ( lane && std::strcmp( lane, "center" ) == 0 ) )
            {
                continue;
            }
            if ( std::strcmp( lane, "half_space" ) != 0 )
            {
                continue;
            }
            if ( wm.offsideLineX() < 52.0 )
            {
                slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
            }
            double score = 40.0;
            score -= u10_pos.dist( slot ) * 0.5;
            score -= std::fabs( slot.x - ball.x - 3.0 ) * 2.0;
            if ( score > best_score )
            {
                best_score = score;
                best = slot;
            }
        }
    }
    if ( best.isValid() )
    {
        return best;
    }
    return computeMacroSlot( ball, 2.0, 10.0, max_abs_y );
}

bool
shouldSwitchToP9Ref( const OffensiveMoveSetting * setting,
                     const P9U10MacroHalfSpaceDecision & decision,
                     const bool pass_to_9_candidate )
{
    if ( ! setting->mP9U10MacroHalfSpaceTimingSyncUseTwoStageTarget )
    {
        return true;
    }
    if ( decision.p9_carrier_wing_now )
    {
        return true;
    }
    if ( setting->mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenP9Wide
         && decision.p9_wide )
    {
        return true;
    }
    if ( setting->mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenPassTo9Candidate
         && pass_to_9_candidate )
    {
        return true;
    }
    if ( decision.pass_to_p9_predicted )
    {
        return true;
    }
    return false;
}

void
fillBodyPocketAudit( const rcsc::WorldModel & wm,
                     P9U10MacroHalfSpaceDecision & decision,
                     const rcsc::Vector2D & p9_pos,
                     const rcsc::Vector2D & u10_pos,
                     const OffensiveMoveSetting * setting )
{
    if ( ! u10_pos.isValid() )
    {
        return;
    }
    const char * body_rel = classifyForwardAligned(
        p9_pos.isValid() ? p9_pos : u10_pos, u10_pos );
    const char * lane = gameAnalysisAttackLaneFromPos( u10_pos );
    const double mark = nearestOpponentToPoint( wm, u10_pos );
    const double d_p9 = p9_pos.isValid() ? u10_pos.dist( p9_pos ) : -1.0;
    const double pocket_dist = setting->mP9U10MacroHalfSpaceStageLockBodyPocketTargetDist;

    decision.body_pocket_good = p9_pos.isValid()
        && ( std::strcmp( body_rel, "forward" ) == 0
             || std::strcmp( body_rel, "aligned" ) == 0 )
        && std::strcmp( lane, "half_space" ) == 0
        && d_p9 >= 8.0 && d_p9 <= pocket_dist
        && ( mark < 0.0 || mark >= setting->mP9U10MacroHalfSpaceMinMarkDist );

    const bool target_fwd = decision.pocket_forward_proxy
        || ( decision.target_forward_aligned
             && ( std::strcmp( decision.target_forward_aligned, "forward" ) == 0
                  || std::strcmp( decision.target_forward_aligned, "aligned" ) == 0 ) );
    decision.target_good_body_good = target_fwd && decision.body_pocket_good;
    decision.target_good_body_bad = target_fwd && ! decision.body_pocket_good;
}

bool
stageLockAllowsP9RefSwitch( const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & p9_pos,
                            const rcsc::Vector2D & ball,
                            const rcsc::Vector2D & u10_pos,
                            const OffensiveMoveSetting * setting,
                            const rcsc::Vector2D & ball_ref_slot,
                            const rcsc::Vector2D & p9_ref_slot,
                            const rcsc::Vector2D & current_target,
                            P9U10MacroHalfSpaceDecision & decision )
{
    decision.stage_lock_enabled
        = setting->mUseP9U10MacroHalfSpaceSupportStageLock;
    decision.p9_ref_switch_allowed = false;
    decision.p9_ref_switch_blocked = false;
    decision.switch_block_reason = "";
    decision.p9_runs_away_keep_ball_ref = false;

    if ( ! setting->mUseP9U10MacroHalfSpaceSupportStageLock )
    {
        return shouldSwitchToP9Ref(
            setting, decision, decision.pass_to_p9_candidate_present );
    }

    if ( S_macro.switched_to_p9_ref )
    {
        return true;
    }

    const int assignment_age = S_macro.active
        ? wm.time().cycle() - S_macro.assign_cycle : 0;
    const int ball_ref_age = S_macro.ball_ref_start_cycle >= 0
        ? wm.time().cycle() - S_macro.ball_ref_start_cycle : assignment_age;
    decision.ball_ref_age = ball_ref_age;
    decision.stage_lock_active = true;

    decision.ball_ref_target = ball_ref_slot;
    decision.p9_ref_candidate_target = p9_ref_slot;
    decision.body_dist_to_ball_ref_target = ball_ref_slot.isValid()
        ? u10_pos.dist( ball_ref_slot ) : -1.0;
    decision.body_dist_to_p9_ref_target = p9_ref_slot.isValid()
        ? u10_pos.dist( p9_ref_slot ) : -1.0;
    decision.target_jump_dist = ( current_target.isValid() && p9_ref_slot.isValid() )
        ? current_target.dist( p9_ref_slot ) : -1.0;

    const double gap_now = current_target.isValid()
        ? u10_pos.dist( current_target ) : decision.body_dist_to_ball_ref_target;
    decision.body_progress_to_target = gap_now;
    decision.body_progress_positive = S_macro.prev_gap_to_target >= 0.0
        && gap_now < S_macro.prev_gap_to_target - 0.25;

    const bool reached_ball_ref = bodyReachedForStageLock(
        setting, u10_pos, ball_ref_slot );

    if ( setting->mP9U10MacroHalfSpaceStageLockKeepBallRefIfP9RunsAway
         && p9_pos.isValid() && S_macro.p9_pos_at_ball_ref.isValid() )
    {
        const double u10_p9 = u10_pos.dist( p9_pos );
        const double p9_move = p9_pos.dist( S_macro.p9_pos_at_ball_ref );
        if ( u10_p9 > setting->mP9U10MacroHalfSpaceStageLockP9RunAwayDist
             && p9_move > 3.0
             && ! reached_ball_ref )
        {
            decision.p9_ref_switch_blocked = true;
            decision.p9_runs_away_keep_ball_ref = true;
            decision.switch_block_reason = "p9_runs_away";
            return false;
        }
    }

    if ( ball_ref_age < setting->mP9U10MacroHalfSpaceStageLockMinBallRefCycles )
    {
        decision.p9_ref_switch_blocked = true;
        decision.switch_block_reason = "min_ball_ref_not_met";
        return false;
    }

    if ( setting->mP9U10MacroHalfSpaceStageLockRequireBodyProgress
         && ! reached_ball_ref
         && ! decision.body_progress_positive )
    {
        decision.p9_ref_switch_blocked = true;
        decision.switch_block_reason = "u10_not_reducing_distance";
        return false;
    }

    const double max_jump
        = setting->mP9U10MacroHalfSpaceStageLockMaxSwitchTargetJump;
    if ( decision.target_jump_dist > max_jump
         && ! decision.p9_carrier_wing_now )
    {
        decision.p9_ref_switch_blocked = true;
        decision.switch_block_reason = "target_jump_too_large";
        return false;
    }

    if ( ! reached_ball_ref
         && decision.body_dist_to_ball_ref_target
            > setting->mP9U10MacroHalfSpaceStageLockReachDist + 3.0
         && ! decision.p9_carrier_wing_now )
    {
        decision.p9_ref_switch_blocked = true;
        decision.switch_block_reason = "body_not_ready";
        return false;
    }

    if ( setting->mP9U10MacroHalfSpaceStageLockSwitchOnlyAfterReachOrAge )
    {
        const bool age_ok = ball_ref_age
            >= setting->mP9U10MacroHalfSpaceStageLockMinBallRefCycles;
        const bool reach_ok = reached_ball_ref;
        const bool carrier_ok = decision.p9_carrier_wing_now
            && decision.target_jump_dist <= max_jump + 2.0;
        if ( ! ( age_ok && ( reach_ok || carrier_ok ) ) )
        {
            decision.p9_ref_switch_blocked = true;
            if ( ! decision.switch_block_reason
                 || decision.switch_block_reason[0] == '\0' )
            {
                decision.switch_block_reason = "body_not_ready";
            }
            return false;
        }
    }

    decision.p9_ref_switch_allowed = true;
    return true;
}

rcsc::Vector2D
smoothTargetMove( const rcsc::Vector2D & prev,
                  const rcsc::Vector2D & desired,
                  const double max_move,
                  bool & clamped,
                  bool & smoothed )
{
    clamped = false;
    smoothed = false;
    if ( ! prev.isValid() || ! desired.isValid() )
    {
        return desired;
    }
    const double d = prev.dist( desired );
    if ( d <= max_move + 1e-6 )
    {
        return desired;
    }
    clamped = true;
    smoothed = true;
    const double ratio = max_move / d;
    rcsc::Vector2D out(
        prev.x + ( desired.x - prev.x ) * ratio,
        prev.y + ( desired.y - prev.y ) * ratio );
    return clampField( out );
}

bool
timingSyncEarlyTrigger( const rcsc::WorldModel & wm,
                          const rcsc::Vector2D & ball,
                          const rcsc::Vector2D & p9_pos,
                          const bool our_possession,
                          P9U10MacroHalfSpaceDecision & decision,
                          const OffensiveMoveSetting * setting )
{
    if ( ! setting->mUseP9U10MacroHalfSpaceSupportTimingSync )
    {
        return false;
    }
    if ( ! our_possession )
    {
        return false;
    }
    if ( ball.x < effectiveEarlyBuildMinBallX( setting )
         || ball.x > setting->mP9U10MacroHalfSpaceMaxBallX )
    {
        return false;
    }
    if ( ball.x < 15.0 )
    {
        return false;
    }

    const bool p9_opening = decision.p9_wide
        || p9ApproachingWide( p9_pos, 12.0 )
        || ( p9_pos.isValid() && std::fabs( p9_pos.y ) >= 12.0 );
    const char * ball_lane = gameAnalysisAttackLaneFromPos( ball );
    const bool ball_build_side = std::fabs( ball.y ) >= 12.0
        || isWingLane( ball_lane )
        || std::strcmp( ball_lane, "half_space" ) == 0;
    const bool side_ok = ! p9_pos.isValid()
        || ballOnSameSideAs( ball, p9_pos )
        || std::fabs( ball.y ) < 8.0;

    if ( p9_opening && ball_build_side && side_ok )
    {
        decision.early_trigger_reason = ball.x
            >= setting->mP9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX
            ? "build_preferred_ball_x"
            : "build_min_ball_x";
        decision.early_trigger_ball_side = side_ok ? "compatible" : "neutral";
        return true;
    }
    return false;
}

bool
ballSideCompatible( const rcsc::Vector2D & ball,
                      const double assign_side_y )
{
    if ( std::fabs( assign_side_y ) < 0.5 )
    {
        return true;
    }
    if ( std::fabs( ball.y ) < 12.0 )
    {
        return true;
    }
    return ( ball.y >= 0.0 ) == ( assign_side_y >= 0.0 );
}

struct LeadPocketPick {
    rcsc::Vector2D slot = rcsc::Vector2D::INVALIDATED;
    const char * family = "fallback_v2";
    double dx = 0.0;
    double inward = 0.0;
    double score = -1.0e10;
    bool used_fallback_v2 = true;
    const char * forward_aligned = "unknown";
    double p9_to_target = -1.0;
    double u10_to_target = -1.0;
    double mark_dist = -1.0;
    bool backward_recycle_risk = false;
    bool pocket_forward_proxy = false;
    bool pocket_passable_proxy = false;
    char rejected_reasons[384];
};

void
appendReject( char * buf,
              const std::size_t cap,
              const char * token )
{
    if ( ! buf || ! token || token[0] == '\0' )
    {
        return;
    }
    const std::size_t len = std::strlen( buf );
    if ( len >= cap - 1 )
    {
        return;
    }
    if ( len > 0 )
    {
        std::strncat( buf, "|", cap - len - 1 );
    }
    std::strncat( buf, token, cap - std::strlen( buf ) - 1 );
}

bool
isDeepCenterLane( const char * lane )
{
    return lane && std::strcmp( lane, "center" ) == 0;
}

LeadPocketPick
selectLeadPocketSlot( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & ref,
                        const rcsc::Vector2D & u10_pos,
                        const rcsc::Vector2D & formation_target,
                        const OffensiveMoveSetting * setting,
                        const bool p9_carrier_wing,
                        const bool pass_to_p9_pred,
                        const bool early_build )
{
    LeadPocketPick pick;
    pick.rejected_reasons[0] = '\0';

    const double max_abs_y = setting->mP9U10MacroHalfSpaceMaxAbsY;
    const double min_mark = setting->mP9U10MacroHalfSpaceMinMarkDist;
    const double min_p9_pass = 8.0;
    const double max_p9_pass = 16.0;
    const double max_u10_move = 18.0;

    struct Spec {
        const char * family;
        double dx;
        double inward;
    };
    static const Spec kSpecs[] = {
        { "lead", 2.0, 8.0 }, { "lead", 2.0, 10.0 }, { "lead", 2.0, 12.0 },
        { "lead", 3.0, 8.0 }, { "lead", 3.0, 10.0 }, { "lead", 3.0, 12.0 },
        { "lead", 4.0, 8.0 }, { "lead", 4.0, 10.0 }, { "lead", 4.0, 12.0 },
        { "aligned", -1.0, 8.0 }, { "aligned", -1.0, 10.0 }, { "aligned", -1.0, 12.0 },
        { "aligned", 0.0, 8.0 }, { "aligned", 0.0, 10.0 }, { "aligned", 0.0, 12.0 },
        { "aligned", 1.0, 8.0 }, { "aligned", 1.0, 10.0 }, { "aligned", 1.0, 12.0 },
        { "conservative_aligned", 0.0, 6.0 }, { "conservative_aligned", 0.0, 8.0 },
        { "conservative_aligned", 2.0, 6.0 }, { "conservative_aligned", 2.0, 8.0 },
    };

    const double min_target_x = p9_carrier_wing
        ? ref.x - 1.0
        : ( pass_to_p9_pred && ref.x >= 38.0 ? ref.x : ref.x - 2.0 );

    LeadPocketPick best;
    best.score = -1.0e10;

    for ( std::size_t i = 0; i < sizeof( kSpecs ) / sizeof( kSpecs[0] ); ++i )
    {
        const Spec & sp = kSpecs[i];
        const double max_dx = effectiveMaxLeadDx( setting );
        const double min_dx = effectiveMinPocketDx( setting );
        if ( sp.dx > max_dx + 0.01 || sp.dx < min_dx - 0.01 )
        {
            continue;
        }
        if ( setting->mUseP9U10MacroHalfSpaceSupportStageLock
             && setting->mP9U10MacroHalfSpaceStageLockUseAlignedOnlyBeforeReach
             && ! bodyReachedForStageLock( setting, u10_pos, S_macro.ball_ref_target )
             && std::strcmp( sp.family, "lead" ) == 0 )
        {
            continue;
        }
        rcsc::Vector2D slot = computeMacroSlot( ref, sp.dx, sp.inward, max_abs_y );
        const char * lane = gameAnalysisAttackLaneFromPos( slot );

        if ( wm.offsideLineX() < 52.0 )
        {
            slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
        }

        if ( slot.x < min_target_x )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "backward_x" );
            continue;
        }
        if ( ref.x >= 42.0 && slot.x < ref.x && sp.dx >= 0.0 )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "deep_wing_not_lead" );
            continue;
        }
        if ( isWingLane( lane ) )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "wing_lane" );
            continue;
        }
        if ( ! isHalfSpaceOrCenter( lane ) || isDeepCenterLane( lane ) )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "not_half_space" );
            continue;
        }
        if ( std::strcmp( lane, "half_space" ) != 0 )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "not_half_space_lane" );
            continue;
        }
        if ( std::fabs( slot.y ) >= std::fabs( ref.y ) - 0.5 )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "not_inward" );
            continue;
        }

        const double p9_dist = ref.dist( slot );
        const double u10_dist = u10_pos.dist( slot );
        if ( p9_dist > max_p9_pass || p9_dist < min_p9_pass )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "p9_dist" );
            continue;
        }
        if ( u10_dist > max_u10_move )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "u10_dist" );
            continue;
        }

        const double mark = nearestOpponentToPoint( wm, slot );
        if ( mark >= 0.0 && mark < min_mark )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "target_marked" );
            continue;
        }

        const char * fwd = classifyForwardAligned( ref, slot );
        if ( std::strcmp( fwd, "backward" ) == 0 )
        {
            appendReject( pick.rejected_reasons, sizeof( pick.rejected_reasons ),
                          "backward" );
            continue;
        }

        double score = 0.0;
        score += 40.0;
        score += std::max( 0.0, 20.0 - std::fabs( p9_dist - 11.5 ) * 2.0 );
        if ( u10_dist <= 15.0 )
        {
            score += 25.0;
        }
        else
        {
            score += 10.0;
        }
        if ( mark >= min_mark )
        {
            score += 15.0;
        }
        if ( std::strcmp( fwd, "forward" ) == 0 )
        {
            score += 30.0;
        }
        else
        {
            score += 18.0;
        }
        if ( slot.x >= ref.x )
        {
            score += 12.0;
        }
        if ( p9_carrier_wing && slot.x >= ref.x - 1.0 )
        {
            score += 8.0;
        }
        if ( std::strcmp( sp.family, "lead" ) == 0 && ( pass_to_p9_pred || ref.x >= 40.0 ) )
        {
            score += 10.0;
        }
        if ( std::strcmp( sp.family, "conservative_aligned" ) == 0 && early_build )
        {
            score += 6.0;
        }
        if ( formation_target.isValid() )
        {
            score -= formation_target.dist( slot ) * 0.15;
        }

        if ( score > best.score )
        {
            best.slot = slot;
            best.family = sp.family;
            best.dx = sp.dx;
            best.inward = sp.inward;
            best.score = score;
            best.used_fallback_v2 = false;
            best.forward_aligned = fwd;
            best.p9_to_target = p9_dist;
            best.u10_to_target = u10_dist;
            best.mark_dist = mark;
            best.backward_recycle_risk = false;
            best.pocket_forward_proxy = std::strcmp( fwd, "backward" ) != 0
                && p9_dist <= 15.0;
            best.pocket_passable_proxy = best.pocket_forward_proxy
                && mark >= min_mark
                && p9_dist >= min_p9_pass
                && p9_dist <= 15.0;
        }
    }

    if ( best.slot.isValid() )
    {
        return best;
    }

    pick.slot = computeMacroSlot(
        ref,
        setting->mP9U10MacroHalfSpaceTargetDx,
        setting->mP9U10MacroHalfSpaceTargetInward,
        max_abs_y );
    const char * lane = gameAnalysisAttackLaneFromPos( pick.slot );
    if ( isWingLane( lane ) )
    {
        pick.slot = computeMacroSlot(
            ref,
            setting->mP9U10MacroHalfSpaceTargetDx,
            setting->mP9U10MacroHalfSpaceTargetInward + 4.0,
            max_abs_y );
    }
    if ( wm.offsideLineX() < 52.0 )
    {
        pick.slot.x = std::min( pick.slot.x, wm.offsideLineX() - 1.0 );
    }
    pick.family = "fallback_v2";
    pick.dx = setting->mP9U10MacroHalfSpaceTargetDx;
    pick.inward = setting->mP9U10MacroHalfSpaceTargetInward;
    pick.score = 0.0;
    pick.used_fallback_v2 = true;
    pick.forward_aligned = classifyForwardAligned( ref, pick.slot );
    pick.p9_to_target = ref.dist( pick.slot );
    pick.u10_to_target = u10_pos.dist( pick.slot );
    pick.mark_dist = nearestOpponentToPoint( wm, pick.slot );
    pick.backward_recycle_risk = std::strcmp( pick.forward_aligned, "backward" ) == 0;
    pick.pocket_forward_proxy = std::strcmp( pick.forward_aligned, "backward" ) != 0
        && pick.p9_to_target <= 15.0;
    pick.pocket_passable_proxy = safePassProxy( wm, ref, pick.slot, pick.mark_dist );
    return pick;
}

rcsc::Vector2D
computeMacroTarget( const rcsc::WorldModel & wm,
                    const rcsc::Vector2D & ref,
                    const rcsc::Vector2D & p9_pos,
                    const rcsc::Vector2D & ball,
                    const rcsc::Vector2D & u10_pos,
                    const rcsc::Vector2D & formation_target,
                    const OffensiveMoveSetting * setting,
                    const bool early_build,
                    P9U10MacroHalfSpaceDecision & decision )
{
    const bool lead_pocket = setting->mUseP9U10MacroHalfSpaceSupportLeadPocket;
    decision.lead_pocket_enabled = lead_pocket;
    decision.p9_carrier_wing_now = p9CarrierWingNow( wm, p9_pos );
    decision.pass_to_p9_predicted = passToP9Predicted(
        wm, ball, p9_pos, decision.p9_wide, early_build );

    if ( ! lead_pocket || ! ref.isValid() )
    {
        rcsc::Vector2D slot = computeMacroSlot(
            ref,
            setting->mP9U10MacroHalfSpaceTargetDx,
            setting->mP9U10MacroHalfSpaceTargetInward,
            setting->mP9U10MacroHalfSpaceMaxAbsY );
        const char * slot_lane = gameAnalysisAttackLaneFromPos( slot );
        if ( isWingLane( slot_lane ) )
        {
            slot = computeMacroSlot(
                ref,
                setting->mP9U10MacroHalfSpaceTargetDx,
                setting->mP9U10MacroHalfSpaceTargetInward + 4.0,
                setting->mP9U10MacroHalfSpaceMaxAbsY );
        }
        if ( wm.offsideLineX() < 52.0 )
        {
            slot.x = std::min( slot.x, wm.offsideLineX() - 1.0 );
        }
        return slot;
    }

    const LeadPocketPick pick = selectLeadPocketSlot(
        wm, ref, u10_pos, formation_target, setting,
        decision.p9_carrier_wing_now,
        decision.pass_to_p9_predicted,
        early_build );

    decision.slot_family = pick.family;
    decision.target_dx_relative_to_p9 = pick.dx;
    decision.target_inward_relative_to_p9 = pick.inward;
    decision.target_forward_aligned = pick.forward_aligned;
    decision.p9_to_target_dist = pick.p9_to_target;
    decision.u10_to_target_dist = pick.u10_to_target;
    decision.target_mark_dist = pick.mark_dist;
    decision.selected_slot_score = pick.score;
    S_last_rejected_slot_reasons[0] = '\0';
    std::strncpy( S_last_rejected_slot_reasons, pick.rejected_reasons,
                  sizeof( S_last_rejected_slot_reasons ) - 1 );
    S_last_rejected_slot_reasons[sizeof( S_last_rejected_slot_reasons ) - 1] = '\0';
    decision.rejected_slot_reasons = S_last_rejected_slot_reasons;
    decision.used_fallback_v2 = pick.used_fallback_v2;
    decision.backward_recycle_risk = pick.backward_recycle_risk;
    decision.pocket_forward_proxy = pick.pocket_forward_proxy;
    decision.pocket_passable_proxy = pick.pocket_passable_proxy;
    return pick.slot;
}

rcsc::Vector2D
resolveMacroSlot( const rcsc::WorldModel & wm,
                  const rcsc::Vector2D & p9_pos,
                  const rcsc::Vector2D & ball,
                  const rcsc::Vector2D & u10_pos,
                  const rcsc::Vector2D & formation_target,
                  const OffensiveMoveSetting * setting,
                  const bool early_build,
                  P9U10MacroHalfSpaceDecision & decision )
{
    decision.timing_sync_enabled
        = setting->mUseP9U10MacroHalfSpaceSupportTimingSync;
    decision.stage_lock_enabled
        = setting->mUseP9U10MacroHalfSpaceSupportStageLock;
    decision.p9_carrier_wing_now = p9CarrierWingNow( wm, p9_pos );
    decision.pass_to_p9_predicted = passToP9Predicted(
        wm, ball, p9_pos, decision.p9_wide, early_build );
    decision.p9_carrier_seen = decision.p9_carrier_wing_now;
    decision.pass_to_9_candidate_seen = decision.pass_to_p9_candidate_present;

    rcsc::Vector2D ref = p9_pos.isValid() ? p9_pos : ball;
    rcsc::Vector2D slot = rcsc::Vector2D::INVALIDATED;
    const bool two_stage = decision.timing_sync_enabled
        && setting->mP9U10MacroHalfSpaceTimingSyncUseTwoStageTarget;

    if ( two_stage )
    {
        const rcsc::Vector2D ball_ref_slot = computeBallRefEarlySlot(
            wm, ball, u10_pos, setting );
        rcsc::Vector2D p9_ref_slot = rcsc::Vector2D::INVALIDATED;
        if ( p9_pos.isValid() )
        {
            P9U10MacroHalfSpaceDecision p9_pick = decision;
            p9_ref_slot = computeMacroTarget(
                wm, p9_pos, p9_pos, ball, u10_pos, formation_target,
                setting, early_build, p9_pick );
            decision.lead_dx_used = p9_pick.target_dx_relative_to_p9;
        }
        decision.lead_dx_allowed = effectiveMaxLeadDx( setting );

        const rcsc::Vector2D current_target = S_macro.prev_target.isValid()
            ? S_macro.prev_target
            : ( S_macro.ball_ref_target.isValid()
                ? S_macro.ball_ref_target : ball_ref_slot );

        const bool switch_p9 = S_macro.switched_to_p9_ref
            || stageLockAllowsP9RefSwitch(
                wm, p9_pos, ball, u10_pos, setting,
                ball_ref_slot, p9_ref_slot, current_target, decision );

        if ( ! switch_p9
             && setting->mP9U10MacroHalfSpaceTimingSyncEarlyUseBallRef )
        {
            decision.target_source = "ball_ref";
            decision.stage = stageName( STAGE_EARLY_BALL_REF );
            slot = ball_ref_slot;
            S_macro.ball_ref_target = ball_ref_slot;
            if ( S_macro.ball_ref_start_cycle < 0 )
            {
                S_macro.ball_ref_start_cycle = wm.time().cycle();
            }
            if ( p9_pos.isValid() )
            {
                S_macro.p9_pos_at_ball_ref = p9_pos;
            }
            if ( ! S_macro.active || S_macro.stage == STAGE_NONE )
            {
                S_macro.stage = STAGE_EARLY_BALL_REF;
            }
        }
        else if ( switch_p9 && p9_pos.isValid() )
        {
            const bool first_switch = ! S_macro.switched_to_p9_ref;
            if ( first_switch )
            {
                S_macro.switched_to_p9_ref = true;
                decision.switched_to_p9_ref = true;
                if ( S_macro.first_reach_cycle >= 0
                     || S_macro.reached )
                {
                    decision.switched_after_reach = true;
                }
                else
                {
                    decision.switched_before_reach = true;
                }
                if ( decision.p9_carrier_wing_now )
                {
                    decision.switch_reason = "p9_carrier";
                }
                else if ( decision.p9_ref_switch_allowed )
                {
                    decision.switch_reason = "stage_lock_allowed";
                }
                else if ( decision.p9_wide )
                {
                    decision.switch_reason = "p9_wide";
                }
                else
                {
                    decision.switch_reason = "pass_to_p9_predicted";
                }
                S_macro.stage = STAGE_TRANSITION_TO_P9_REF;
                decision.stage = stageName( STAGE_TRANSITION_TO_P9_REF );
            }
            else
            {
                S_macro.stage = STAGE_P9_REF_POCKET;
                decision.stage = stageName( STAGE_P9_REF_POCKET );
            }
            decision.target_source = "p9_ref";
            slot = p9_ref_slot.isValid() ? p9_ref_slot : computeMacroTarget(
                wm, p9_pos, p9_pos, ball, u10_pos, formation_target,
                setting, early_build, decision );
            S_macro.p9_ref_candidate = slot;
        }
        else if ( setting->mP9U10MacroHalfSpaceTimingSyncEarlyUseBallRef )
        {
            decision.target_source = "ball_ref";
            decision.stage = stageName( STAGE_EARLY_BALL_REF );
            slot = ball_ref_slot;
            S_macro.ball_ref_target = ball_ref_slot;
            if ( S_macro.ball_ref_start_cycle < 0 )
            {
                S_macro.ball_ref_start_cycle = wm.time().cycle();
            }
            if ( ! S_macro.active || S_macro.stage == STAGE_NONE )
            {
                S_macro.stage = STAGE_EARLY_BALL_REF;
            }
        }
        else
        {
            decision.stage = stageName( STAGE_FALLBACK_V3 );
            slot = computeMacroTarget(
                wm, ref, p9_pos, ball, u10_pos, formation_target,
                setting, early_build, decision );
        }
    }
    else
    {
        decision.target_source = p9_pos.isValid() ? "p9_ref" : "ball_ref";
        slot = computeMacroTarget(
            wm, ref, p9_pos, ball, u10_pos, formation_target,
            setting, early_build, decision );
    }

    if ( decision.timing_sync_enabled
         && S_macro.prev_target.isValid()
         && slot.isValid() )
    {
        const bool transitioning = S_macro.stage == STAGE_TRANSITION_TO_P9_REF
            || ( decision.switched_to_p9_ref && decision.switched_before_reach );
        slot = smoothTargetMove(
            S_macro.prev_target,
            slot,
            effectiveTargetMovePerCycle( setting, transitioning ),
            decision.target_move_clamped,
            decision.target_smoothed );
    }
    if ( slot.isValid() )
    {
        S_macro.prev_target = slot;
    }

    if ( S_macro.active )
    {
        if ( S_macro.stage_start_cycle < 0 )
        {
            S_macro.stage_start_cycle = S_macro.assign_cycle;
        }
        decision.stage_age = wm.time().cycle() - S_macro.stage_start_cycle;
        if ( ! decision.stage || decision.stage[0] == '\0' )
        {
            decision.stage = stageName( S_macro.stage );
        }
        S_public.stage = decision.stage;
        S_public.stage_age = decision.stage_age;
        S_public.timing_sync_active = decision.timing_sync_enabled;
    }

    return slot;
}

void
fillLeadPocketAudit( P9U10MacroHalfSpaceDecision & decision,
                     const OffensiveMoveSetting * setting )
{
    decision.lead_pocket_enabled = setting->mUseP9U10MacroHalfSpaceSupportLeadPocket;
    if ( decision.target.isValid() && decision.p9_to_target_dist < 0.0 )
    {
        decision.target_mark_dist = decision.mark_dist_at_target;
    }
}

void
recordActiveCycle( const int cycle )
{
    if ( ! S_recent_active_cycles.empty()
         && S_recent_active_cycles.back() == cycle )
    {
        return;
    }
    S_recent_active_cycles.push_back( cycle );
    while ( static_cast< int >( S_recent_active_cycles.size() ) > kRecentActiveHistory )
    {
        S_recent_active_cycles.pop_front();
    }
    S_public.last_active_cycle = cycle;
}

void
resetAssignment()
{
    S_macro.active = false;
    S_macro.target = rcsc::Vector2D::INVALIDATED;
    S_macro.frozen_target = rcsc::Vector2D::INVALIDATED;
    S_macro.original_target = rcsc::Vector2D::INVALIDATED;
    S_macro.prev_target = rcsc::Vector2D::INVALIDATED;
    S_macro.possession_lost_streak = 0;
    S_macro.ball_x_low_streak = 0;
    S_macro.ball_side_incompat_streak = 0;
    S_macro.last_gap_to_target = -1.0;
    S_macro.prev_gap_to_target = -1.0;
    S_macro.switched_to_p9_ref = false;
    S_macro.stage = STAGE_NONE;
    S_macro.stage_start_cycle = -1;
    S_macro.ball_ref_start_cycle = -1;
    S_macro.first_reach_cycle = -1;
    S_macro.ball_ref_target = rcsc::Vector2D::INVALIDATED;
    S_macro.p9_ref_candidate = rcsc::Vector2D::INVALIDATED;
    S_macro.p9_pos_at_ball_ref = rcsc::Vector2D::INVALIDATED;
    S_public.active = false;
    S_public.target = rcsc::Vector2D::INVALIDATED;
    S_public.reached = false;
    S_public.cycles_to_reach = -1;
    S_public.assignment_id = 0;
    S_public.stage = "";
    S_public.stage_age = 0;
    S_public.timing_sync_active = false;
}

rcsc::Vector2D
limitMoveDist( const rcsc::WorldModel & wm,
               const rcsc::Vector2D & slot,
               const double max_move,
               double & gap_out )
{
    gap_out = wm.self().pos().dist( slot );
    if ( gap_out <= max_move )
    {
        return slot;
    }
    const double ratio = max_move / gap_out;
    rcsc::Vector2D limited(
        wm.self().pos().x + ( slot.x - wm.self().pos().x ) * ratio,
        wm.self().pos().y + ( slot.y - wm.self().pos().y ) * ratio );
    gap_out = wm.self().pos().dist( limited );
    return clampField( limited );
}

void
fillReachStableAudit( P9U10MacroHalfSpaceDecision & decision,
                      const OffensiveMoveSetting * setting,
                      const int age )
{
    decision.reach_stable_enabled = true;
    decision.assignment_id = S_macro.assignment_id;
    decision.assignment_age = age;
    decision.hold_min_cycles = effectiveHoldMin( setting );
    decision.max_hold_cycles = effectiveMaxHold( setting );
    decision.freeze_cycles = effectiveFreezeCycles( setting );
    decision.hold_active = age < effectiveHoldMin( setting );
    decision.hold_remaining = std::max(
        0, effectiveHoldMin( setting ) - age );
    decision.freeze_active = decision.timing_sync_enabled
        && age < effectiveFreezeCycles( setting );
    decision.target_original = S_macro.original_target;
    decision.target_current = decision.target;
    if ( decision.target_original.isValid() && decision.target.isValid() )
    {
        decision.target_move_dist = decision.target_original.dist( decision.target );
    }
    decision.possession_grace_active = S_macro.possession_lost_streak > 0
        && S_macro.possession_lost_streak
           < effectivePossessionGrace( setting );
    decision.possession_grace_age = S_macro.possession_lost_streak;
    decision.ball_x_grace_active = S_macro.ball_x_low_streak > 0
        && S_macro.ball_x_low_streak
           < effectiveBallSideGrace( setting );
    decision.ball_x_grace_age = S_macro.ball_x_low_streak;
    if ( ! decision.stage || decision.stage[0] == '\0' )
    {
        decision.stage = stageName( S_macro.stage );
    }
    if ( S_macro.stage_start_cycle >= 0 && decision.stage_age == 0 )
    {
        decision.stage_age = age;
    }
}

void
finalizeApply( const rcsc::WorldModel & wm,
               P9U10MacroHalfSpaceDecision & decision,
               const rcsc::Vector2D & slot,
               const rcsc::Vector2D & p9_pos,
               const rcsc::Vector2D & formation_target,
               const OffensiveMoveSetting * setting,
               const bool reach_stable )
{
    decision.target = slot;
    decision.apply = true;
    decision.trigger_matched = true;

    const int age = S_macro.active
        ? wm.time().cycle() - S_macro.assign_cycle : 0;

    if ( ! S_macro.active
         || S_macro.target.dist( slot ) > 2.0 )
    {
        S_macro.active = true;
        S_macro.assignment_id = S_next_assignment_id++;
        S_macro.target = slot;
        S_macro.frozen_target = slot;
        S_macro.original_target = slot;
        S_macro.home_at_assign = formation_target;
        S_macro.assign_cycle = wm.time().cycle();
        S_macro.reached = false;
        S_macro.cycles_to_reach = -1;
        S_macro.possession_lost_streak = 0;
        S_macro.ball_x_low_streak = 0;
        S_macro.ball_side_incompat_streak = 0;
        S_macro.last_gap_to_target = -1.0;
        S_macro.prev_gap_to_target = -1.0;
        S_macro.prev_target = slot;
        S_macro.switched_to_p9_ref = false;
        S_macro.stage = STAGE_NONE;
        S_macro.stage_start_cycle = wm.time().cycle();
        S_macro.ball_ref_start_cycle = -1;
        S_macro.first_reach_cycle = -1;
        S_macro.ball_ref_target = rcsc::Vector2D::INVALIDATED;
        S_macro.p9_ref_candidate = rcsc::Vector2D::INVALIDATED;
        S_macro.p9_pos_at_ball_ref = rcsc::Vector2D::INVALIDATED;
        if ( p9_pos.isValid() )
        {
            S_macro.assign_side_y = p9_pos.y;
        }
        S_public.active = true;
        S_public.anchor_cycle = wm.time().cycle();
        S_public.target = slot;
        S_public.reached = false;
        S_public.cycles_to_reach = -1;
        S_public.logged_followup_horizons = 0;
        S_public.assignment_id = S_macro.assignment_id;
    }
    else
    {
        S_macro.target = slot;
        S_public.target = slot;
    }

    recordActiveCycle( wm.time().cycle() );

    const double gap = wm.self().pos().dist( slot );
    S_macro.prev_gap_to_target = S_macro.last_gap_to_target;
    S_macro.last_gap_to_target = gap;

    if ( wm.self().pos().dist( slot ) <= kReachSlotDist )
    {
        decision.reached_slot = true;
        if ( ! S_macro.reached )
        {
            S_macro.reached = true;
            S_macro.cycles_to_reach = wm.time().cycle() - S_macro.assign_cycle;
            S_public.reached = true;
            S_public.cycles_to_reach = S_macro.cycles_to_reach;
            if ( S_macro.first_reach_cycle < 0 )
            {
                S_macro.first_reach_cycle = wm.time().cycle();
            }
        }
    }

    if ( setting->mUseP9U10MacroHalfSpaceSupportStageLock
         && S_macro.first_reach_cycle < 0 )
    {
        const rcsc::Vector2D reach_ref = S_macro.ball_ref_target.isValid()
            ? S_macro.ball_ref_target : slot;
        if ( bodyReachedForStageLock( setting, wm.self().pos(), reach_ref ) )
        {
            S_macro.first_reach_cycle = wm.time().cycle();
        }
    }
    decision.first_reach_cycle = S_macro.first_reach_cycle;

    fillBodyPocketAudit( wm, decision, p9_pos, wm.self().pos(), setting );

    if ( reach_stable )
    {
        fillReachStableAudit(
            decision, setting,
            wm.time().cycle() - S_macro.assign_cycle );
        const int age = wm.time().cycle() - S_macro.assign_cycle;
        decision.target_frozen = ( decision.hold_active
            && setting->mP9U10MacroHalfSpaceFreezeTargetDuringHold )
            || ( decision.timing_sync_enabled
                 && age < effectiveFreezeCycles( setting ) );
    }
    fillLeadPocketAudit( decision, setting );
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

P9U10MacroHalfSpaceDecision
evaluateP9U10MacroHalfSpaceSupport( const rcsc::WorldModel & wm,
                                      const rcsc::Vector2D & formation_target )
{
    P9U10MacroHalfSpaceDecision decision;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mUseP9U10MacroHalfSpaceSupport )
    {
        decision.skip_reason = "disabled";
        return decision;
    }
    if ( wm.self().unum() != 10 )
    {
        decision.skip_reason = "not_u10";
        return decision;
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        decision.skip_reason = "not_play_on";
        return decision;
    }

    const bool reach_stable = setting->mUseP9U10MacroHalfSpaceSupportReachStable;
    const bool timing_sync = setting->mUseP9U10MacroHalfSpaceSupportTimingSync;
    decision.timing_sync_enabled = timing_sync;
    const rcsc::Vector2D ball = wm.ball().pos();
    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    const rcsc::Vector2D p9_pos = p9 && p9->pos().isValid() ? p9->pos()
                                                             : rcsc::Vector2D::INVALIDATED;
    decision.p9_wide = p9WideAt( p9_pos );
    decision.ball_lane = gameAnalysisAttackLaneFromPos( ball );
    if ( p9_pos.isValid() )
    {
        decision.p9_lane = gameAnalysisAttackLaneFromPos( p9_pos );
    }

    if ( wm.self().isKickable() || wm.kickableTeammate() )
    {
        if ( wm.self().isKickable()
             || ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 10 ) )
        {
            if ( S_macro.active && reach_stable )
            {
                decision.released = true;
                decision.emergency_release = true;
                decision.final_release_reason = "u10_is_carrier";
                decision.release_reason = "u10_is_carrier";
                resetAssignment();
            }
            decision.skip_reason = "u10_is_carrier";
            return decision;
        }
    }

    const bool our_possession = hasOurPossession( wm );
    const int age = S_macro.active
        ? wm.time().cycle() - S_macro.assign_cycle : 0;
    const int hold_min = effectiveHoldMin( setting );
    const int max_hold = effectiveMaxHold( setting );
    const int poss_grace = effectivePossessionGrace( setting );
    const int ball_grace = effectiveBallSideGrace( setting );
    const bool hold_active = S_macro.active && age < hold_min;

    if ( S_macro.active && reach_stable )
    {
        if ( ! our_possession )
        {
            ++S_macro.possession_lost_streak;
        }
        else
        {
            S_macro.possession_lost_streak = 0;
        }
        if ( ball.x < 15.0 )
        {
            ++S_macro.ball_x_low_streak;
        }
        else
        {
            S_macro.ball_x_low_streak = 0;
        }
        if ( ! ballSideCompatible( ball, S_macro.assign_side_y ) )
        {
            ++S_macro.ball_side_incompat_streak;
        }
        else
        {
            S_macro.ball_side_incompat_streak = 0;
        }
    }

    // Emergency release while assignment active
    if ( S_macro.active && reach_stable )
    {
        const rcsc::Vector2D use_target = S_macro.frozen_target.isValid()
            ? S_macro.frozen_target : S_macro.target;
        const double mark_at_target = use_target.isValid()
            ? nearestOpponentToPoint( wm, use_target ) : -1.0;
        const double self_mark = nearestOpponentToPoint( wm, wm.self().pos() );
        const bool emergency = ballOppositeSide( ball, S_macro.assign_side_y )
            || ( mark_at_target >= 0.0
                 && mark_at_target < setting->mP9U10MacroHalfSpaceMinMarkDist - 1.0 )
            || ( self_mark >= 0.0 && self_mark < 2.0 && ball.x < 12.0 );
        if ( emergency )
        {
            decision.released = true;
            decision.emergency_release = true;
            decision.final_release_reason = ballOppositeSide( ball, S_macro.assign_side_y )
                ? "ball_opposite_side"
                : ( mark_at_target >= 0.0
                    && mark_at_target < setting->mP9U10MacroHalfSpaceMinMarkDist - 1.0 )
                    ? "target_dangerously_marked"
                    : "defensive_emergency";
            decision.release_reason = decision.final_release_reason;
            resetAssignment();
            decision.skip_reason = decision.final_release_reason;
            fillReachStableAudit( decision, setting, age );
            return decision;
        }
    }

    // Persist active assignment through grace/hold
    if ( S_macro.active && reach_stable
         && age <= max_hold )
    {
        rcsc::Vector2D slot = resolveMacroSlot(
            wm, p9_pos, ball, wm.self().pos(), formation_target,
            setting, decision.early_build_trigger, decision );

        const bool freeze = ( setting->mP9U10MacroHalfSpaceFreezeTargetDuringHold
                              && hold_active )
            || ( timing_sync && age < effectiveFreezeCycles( setting ) );
        if ( freeze && S_macro.frozen_target.isValid() )
        {
            slot = S_macro.frozen_target;
            decision.target_frozen = true;
        }
        else if ( ! hold_active && S_macro.frozen_target.isValid()
                  && slot.dist( S_macro.frozen_target ) > 2.0 )
        {
            const double blend = 0.35;
            slot.x = S_macro.frozen_target.x * ( 1.0 - blend ) + slot.x * blend;
            slot.y = S_macro.frozen_target.y * ( 1.0 - blend ) + slot.y * blend;
            slot = clampField( slot );
            S_macro.frozen_target = slot;
        }

        double gap = 0.0;
        slot = limitMoveDist(
            wm, slot, setting->mP9U10MacroHalfSpaceMaxMoveDist, gap );
        decision.u10_gap_to_slot = gap;

        const double reducing = setting->mP9U10MacroHalfSpaceKeepWhileReducingDistance
            && S_macro.prev_gap_to_target >= 0.0
            && gap < S_macro.prev_gap_to_target - 0.25;
        decision.keep_because_reducing_distance = reducing;

        bool want_release = false;
        const char * release_cause = "";

        if ( ! our_possession
             && S_macro.possession_lost_streak >= poss_grace )
        {
            want_release = true;
            release_cause = "defense_or_lost_possession";
        }
        if ( setting->mP9U10MacroHalfSpaceReleaseWhenDefense
             && ball.x < 15.0
             && S_macro.ball_x_low_streak >= ball_grace )
        {
            want_release = true;
            release_cause = "ball_defensive_third";
        }
        if ( timing_sync
             && S_macro.ball_side_incompat_streak >= ball_grace )
        {
            want_release = true;
            release_cause = "ball_opposite_side";
        }
        if ( setting->mP9U10MacroHalfSpaceReleaseWhenBallCentral
             && std::fabs( ball.y ) < 12.0
             && ! hold_active )
        {
            want_release = true;
            release_cause = "ball_central";
        }

        decision.release_blocked_by_hold = want_release
            && setting->mP9U10MacroHalfSpaceReleaseOnlyAfterHold
            && hold_active;
        decision.release_blocked_by_grace = want_release
            && ( ( ! our_possession
                   && S_macro.possession_lost_streak < poss_grace )
                 || ( ball.x < 15.0
                      && S_macro.ball_x_low_streak < ball_grace ) );
        decision.release_blocked_by_ball_side_grace = want_release
            && timing_sync
            && S_macro.ball_side_incompat_streak < ball_grace;
        decision.release_blocked_by_reducing_distance = want_release
            && reducing && hold_active;

        if ( want_release
             && ! decision.release_blocked_by_hold
             && ! decision.release_blocked_by_grace
             && ! decision.release_blocked_by_ball_side_grace
             && ! decision.release_blocked_by_reducing_distance )
        {
            decision.released = true;
            decision.final_release_reason = release_cause;
            decision.release_reason = release_cause;
            fillReachStableAudit( decision, setting, age );
            resetAssignment();
            decision.skip_reason = release_cause;
            return decision;
        }

        decision.target_source = p9_pos.isValid() ? "p9_ref" : "ball_ref";
        decision.target_lane = gameAnalysisAttackLaneFromPos( slot );
        decision.mark_dist_at_target = nearestOpponentToPoint( wm, slot );
        if ( p9_pos.isValid() )
        {
            decision.u10_dist_to_p9_before = wm.self().pos().dist( p9_pos );
            decision.u10_dist_to_p9_after_target = slot.dist( p9_pos );
        }
        decision.cycles_to_reach_est = gap / kU10Speed;
        decision.forward_or_aligned_support = passDirectionForwardOrAligned(
            p9_pos.isValid() ? p9_pos : ball, slot );
        decision.recycle_or_progressive = isHalfSpaceOrCenter( decision.target_lane )
            && decision.forward_or_aligned_support;
        decision.safe_pass_p9_to_u10_proxy = safePassProxy(
            wm, p9_pos, slot, decision.mark_dist_at_target );
        decision.target_move_dist_from_home = formation_target.isValid()
            ? formation_target.dist( slot ) : gap;
        decision.possession_status = our_possession ? "ours" : "lost";

        finalizeApply( wm, decision, slot, p9_pos, formation_target,
                       setting, reach_stable );
        return decision;
    }

    // --- New trigger path (V1 + early build) ---

    if ( setting->mP9U10MacroHalfSpaceRequirePossession && ! our_possession )
    {
        decision.skip_reason = "no_possession";
        decision.possession_status = "lost";
        if ( setting->mP9U10MacroHalfSpaceReleaseWhenDefense && ! reach_stable )
        {
            resetAssignment();
            decision.released = true;
            decision.release_reason = "defense_or_lost_possession";
        }
        return decision;
    }
    decision.possession_status = "ours";

    if ( setting->mP9U10MacroHalfSpaceReleaseWhenDefense
         && ball.x < 15.0 )
    {
        if ( ! reach_stable )
        {
            decision.skip_reason = "defensive_third";
            resetAssignment();
            decision.released = true;
            decision.release_reason = "ball_defensive_third";
            return decision;
        }
        decision.skip_reason = "defensive_third";
        return decision;
    }

    if ( setting->mP9U10MacroHalfSpaceReleaseWhenBallCentral
         && std::fabs( ball.y ) < 12.0
         && ! timing_sync )
    {
        if ( ! reach_stable )
        {
            decision.skip_reason = "ball_central";
            resetAssignment();
            decision.released = true;
            decision.release_reason = "ball_central";
            return decision;
        }
        decision.skip_reason = "ball_central";
        return decision;
    }

    bool early_build = false;
    if ( reach_stable
         && ball.x >= effectiveEarlyBuildMinBallX( setting )
         && ball.x <= setting->mP9U10MacroHalfSpaceMaxBallX )
    {
        if ( timingSyncEarlyTrigger(
                 wm, ball, p9_pos, our_possession, decision, setting ) )
        {
            early_build = true;
            decision.early_build_trigger = true;
            decision.early_build_ball_x = ball.x;
            decision.early_build_p9_wide = decision.p9_wide;
            decision.early_build_ball_side = ballOnSameSideAs( ball, p9_pos );
        }
        else
        {
            const bool p9_ok = decision.p9_wide
                || ( ! setting->mP9U10MacroHalfSpaceEarlyBuildRequireP9Wide
                     && p9ApproachingWide(
                         p9_pos, setting->mP9U10MacroHalfSpaceMinAbsBallY ) )
                || ( setting->mP9U10MacroHalfSpaceEarlyBuildRequireP9Wide
                     && p9ApproachingWide(
                         p9_pos, setting->mP9U10MacroHalfSpaceMinAbsBallY ) );
            const bool ball_side_ok = ! setting->mP9U10MacroHalfSpaceEarlyBuildRequireBallSide
                || ballOnSameSideAs( ball, p9_pos );
            if ( p9_ok && ball_side_ok && our_possession )
            {
                early_build = true;
                decision.early_build_trigger = true;
                decision.early_build_ball_x = ball.x;
                decision.early_build_p9_wide = decision.p9_wide;
                decision.early_build_ball_side = ballOnSameSideAs( ball, p9_pos );
                if ( ! decision.early_trigger_reason
                     || decision.early_trigger_reason[0] == '\0' )
                {
                    decision.early_trigger_reason = "reach_stable_early_build";
                }
            }
        }
    }

    if ( timing_sync && ! early_build && ! S_macro.active )
    {
        if ( timingSyncEarlyTrigger(
                 wm, ball, p9_pos, our_possession, decision, setting ) )
        {
            early_build = true;
            decision.early_build_trigger = true;
            decision.early_build_ball_x = ball.x;
            decision.early_build_p9_wide = decision.p9_wide;
            decision.early_build_ball_side = ballOnSameSideAs( ball, p9_pos );
        }
    }

    if ( ! early_build && timing_sync && ! S_macro.active )
    {
        decision.skip_reason = "no_early_trigger";
        return decision;
    }

    if ( ! early_build )
    {
        if ( ball.x < setting->mP9U10MacroHalfSpaceMinBallX
             || ball.x > setting->mP9U10MacroHalfSpaceMaxBallX )
        {
            decision.skip_reason = "ball_x_out_of_range";
            return decision;
        }
        if ( std::fabs( ball.y ) < setting->mP9U10MacroHalfSpaceMinAbsBallY
             && ! decision.p9_wide )
        {
            decision.skip_reason = "ball_not_wing_side";
            return decision;
        }

        if ( setting->mP9U10MacroHalfSpaceRequireOffensiveThirdOrBuild
             && ball.x < 30.0
             && ! decision.p9_wide )
        {
            decision.skip_reason = "not_offensive_build";
            return decision;
        }

        if ( setting->mP9U10MacroHalfSpaceRequireP9Wide && ! decision.p9_wide )
        {
            if ( ! p9_pos.isValid()
                 || std::fabs( p9_pos.y ) < setting->mP9U10MacroHalfSpaceMinAbsBallY )
            {
                decision.skip_reason = "p9_not_wide";
                return decision;
            }
        }
    }

    const double self_mark = nearestOpponentToPoint( wm, wm.self().pos() );
    if ( self_mark >= 0.0 && self_mark < 2.5 && ball.x < 20.0 )
    {
        decision.skip_reason = "u10_defensive_pressure";
        return decision;
    }

    rcsc::Vector2D slot = resolveMacroSlot(
        wm, p9_pos, ball, wm.self().pos(), formation_target,
        setting, early_build, decision );
    decision.target_lane = gameAnalysisAttackLaneFromPos( slot );

    double gap = 0.0;
    slot = limitMoveDist(
        wm, slot, setting->mP9U10MacroHalfSpaceMaxMoveDist, gap );
    decision.u10_gap_to_slot = gap;
    decision.target_move_dist_from_home = formation_target.isValid()
        ? formation_target.dist( slot ) : gap;
    if ( gap >= setting->mP9U10MacroHalfSpaceMaxMoveDist - 0.1 )
    {
        decision.move_dist_risk = true;
    }

    const double mark = nearestOpponentToPoint( wm, slot );
    decision.mark_dist_at_target = mark;
    if ( mark >= 0.0 && mark < setting->mP9U10MacroHalfSpaceMinMarkDist )
    {
        decision.skip_reason = "slot_marked";
        decision.trigger_matched = true;
        return decision;
    }

    if ( p9_pos.isValid() )
    {
        decision.u10_dist_to_p9_before = wm.self().pos().dist( p9_pos );
        decision.u10_dist_to_p9_after_target = slot.dist( p9_pos );
    }
    decision.cycles_to_reach_est = gap / kU10Speed;
    decision.forward_or_aligned_support = passDirectionForwardOrAligned(
        p9_pos.isValid() ? p9_pos : ball, slot );
    decision.recycle_or_progressive = isHalfSpaceOrCenter( decision.target_lane )
        && decision.forward_or_aligned_support;
    decision.safe_pass_p9_to_u10_proxy = safePassProxy( wm, p9_pos, slot, mark );

    finalizeApply( wm, decision, slot, p9_pos, formation_target,
                   setting, reach_stable );
    return decision;
}

void
logP9U10MacroHalfSpaceSupportAudit( const rcsc::WorldModel & wm,
                                    const rcsc::Vector2D & formation_target,
                                    const P9U10MacroHalfSpaceDecision & decision,
                                    const rcsc::Vector2D & ball_pos,
                                    const rcsc::Vector2D & p9_pos )
{
    (void)formation_target;
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }
    const bool quiet = decision.skip_reason
        && std::strcmp( decision.skip_reason, "disabled" ) == 0;
    if ( quiet )
    {
        return;
    }
    if ( ! decision.trigger_matched && ! decision.apply && ! decision.released
         && decision.skip_reason
         && ( std::strcmp( decision.skip_reason, "ball_x_out_of_range" ) == 0
              || std::strcmp( decision.skip_reason, "ball_not_wing_side" ) == 0
              || std::strcmp( decision.skip_reason, "p9_not_wide" ) == 0
              || std::strcmp( decision.skip_reason, "not_offensive_build" ) == 0
              || std::strcmp( decision.skip_reason, "defensive_third" ) == 0 ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_u10_macro_half_space_support_audit" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( 10 );
    writer.Key( "trigger_matched" );
    writer.Bool( decision.trigger_matched );
    if ( decision.skip_reason && decision.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( decision.skip_reason );
    }
    if ( ball_pos.isValid() )
    {
        writeVec2( writer, "ball_pos", ball_pos );
    }
    if ( p9_pos.isValid() )
    {
        writeVec2( writer, "p9_pos", p9_pos );
    }
    writeVec2( writer, "u10_pos", wm.self().pos() );
    if ( decision.target.isValid() )
    {
        writeVec2( writer, "target_pos", decision.target );
    }
    writer.Key( "target_source" );
    writer.String( decision.target_source && decision.target_source[0] != '\0'
                   ? decision.target_source : "home_fallback" );
    if ( decision.ball_lane && decision.ball_lane[0] != '\0' )
    {
        writer.Key( "ball_lane" );
        writer.String( decision.ball_lane );
    }
    if ( decision.p9_lane && decision.p9_lane[0] != '\0' )
    {
        writer.Key( "p9_lane" );
        writer.String( decision.p9_lane );
    }
    if ( decision.target_lane && decision.target_lane[0] != '\0' )
    {
        writer.Key( "target_lane" );
        writer.String( decision.target_lane );
    }
    writer.Key( "u10_dist_to_p9_before" );
    writer.Double( decision.u10_dist_to_p9_before );
    writer.Key( "u10_dist_to_p9_after_target" );
    writer.Double( decision.u10_dist_to_p9_after_target );
    writer.Key( "u10_gap_to_slot" );
    writer.Double( decision.u10_gap_to_slot );
    writer.Key( "target_move_dist_from_home" );
    writer.Double( decision.target_move_dist_from_home );
    writer.Key( "mark_dist_at_target" );
    writer.Double( decision.mark_dist_at_target );
    if ( decision.possession_status && decision.possession_status[0] != '\0' )
    {
        writer.Key( "possession_status" );
        writer.String( decision.possession_status );
    }
    writer.Key( "p9_wide" );
    writer.Bool( decision.p9_wide );
    writer.Key( "pass_to_p9_candidate_present" );
    writer.Bool( decision.pass_to_p9_candidate_present );
    writer.Key( "pass_to_p9_selected" );
    writer.Bool( decision.pass_to_p9_selected );
    writer.Key( "safe_pass_p9_to_u10_proxy" );
    writer.Bool( decision.safe_pass_p9_to_u10_proxy );
    writer.Key( "forward_or_aligned_support" );
    writer.Bool( decision.forward_or_aligned_support );
    writer.Key( "recycle_or_progressive" );
    writer.Bool( decision.recycle_or_progressive );
    writer.Key( "reached_slot" );
    writer.Bool( decision.reached_slot );
    writer.Key( "cycles_to_reach_est" );
    writer.Double( decision.cycles_to_reach_est );
    writer.Key( "released" );
    writer.Bool( decision.released );
    if ( decision.release_reason && decision.release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( decision.release_reason );
    }
    writer.Key( "move_dist_risk" );
    writer.Bool( decision.move_dist_risk );

    writer.Key( "reach_stable_enabled" );
    writer.Bool( decision.reach_stable_enabled );
    writer.Key( "assignment_id" );
    writer.Int( decision.assignment_id );
    writer.Key( "assignment_age" );
    writer.Int( decision.assignment_age );
    writer.Key( "hold_min_cycles" );
    writer.Int( decision.hold_min_cycles );
    writer.Key( "hold_active" );
    writer.Bool( decision.hold_active );
    writer.Key( "hold_remaining" );
    writer.Int( decision.hold_remaining );
    writer.Key( "target_frozen" );
    writer.Bool( decision.target_frozen );
    if ( decision.target_original.isValid() )
    {
        writeVec2( writer, "target_original", decision.target_original );
    }
    if ( decision.target_current.isValid() )
    {
        writeVec2( writer, "target_current", decision.target_current );
    }
    writer.Key( "target_move_dist" );
    writer.Double( decision.target_move_dist );
    writer.Key( "possession_grace_active" );
    writer.Bool( decision.possession_grace_active );
    writer.Key( "possession_grace_age" );
    writer.Int( decision.possession_grace_age );
    writer.Key( "ball_x_grace_active" );
    writer.Bool( decision.ball_x_grace_active );
    writer.Key( "ball_x_grace_age" );
    writer.Int( decision.ball_x_grace_age );
    writer.Key( "keep_because_reducing_distance" );
    writer.Bool( decision.keep_because_reducing_distance );
    writer.Key( "release_blocked_by_hold" );
    writer.Bool( decision.release_blocked_by_hold );
    writer.Key( "release_blocked_by_grace" );
    writer.Bool( decision.release_blocked_by_grace );
    writer.Key( "release_blocked_by_reducing_distance" );
    writer.Bool( decision.release_blocked_by_reducing_distance );
    if ( decision.final_release_reason && decision.final_release_reason[0] != '\0' )
    {
        writer.Key( "final_release_reason" );
        writer.String( decision.final_release_reason );
    }
    writer.Key( "early_build_trigger" );
    writer.Bool( decision.early_build_trigger );
    writer.Key( "early_build_ball_x" );
    writer.Double( decision.early_build_ball_x );
    writer.Key( "early_build_p9_wide" );
    writer.Bool( decision.early_build_p9_wide );
    writer.Key( "early_build_ball_side" );
    writer.Bool( decision.early_build_ball_side );
    writer.Key( "emergency_release" );
    writer.Bool( decision.emergency_release );

    writer.Key( "lead_pocket_enabled" );
    writer.Bool( decision.lead_pocket_enabled );
    if ( decision.slot_family && decision.slot_family[0] != '\0' )
    {
        writer.Key( "slot_family" );
        writer.String( decision.slot_family );
    }
    writer.Key( "p9_carrier_wing_now" );
    writer.Bool( decision.p9_carrier_wing_now );
    writer.Key( "pass_to_p9_predicted" );
    writer.Bool( decision.pass_to_p9_predicted );
    writer.Key( "target_dx_relative_to_p9" );
    writer.Double( decision.target_dx_relative_to_p9 );
    writer.Key( "target_inward_relative_to_p9" );
    writer.Double( decision.target_inward_relative_to_p9 );
    if ( decision.target_forward_aligned && decision.target_forward_aligned[0] != '\0' )
    {
        writer.Key( "target_forward_aligned" );
        writer.String( decision.target_forward_aligned );
    }
    writer.Key( "p9_to_target_dist" );
    writer.Double( decision.p9_to_target_dist );
    writer.Key( "u10_to_target_dist" );
    writer.Double( decision.u10_to_target_dist );
    writer.Key( "target_mark_dist" );
    writer.Double( decision.target_mark_dist >= 0.0
                   ? decision.target_mark_dist : decision.mark_dist_at_target );
    writer.Key( "selected_slot_score" );
    writer.Double( decision.selected_slot_score );
    if ( decision.rejected_slot_reasons && decision.rejected_slot_reasons[0] != '\0' )
    {
        writer.Key( "rejected_slot_reasons" );
        writer.String( decision.rejected_slot_reasons );
    }
    writer.Key( "used_fallback_v2" );
    writer.Bool( decision.used_fallback_v2 );
    writer.Key( "backward_recycle_risk" );
    writer.Bool( decision.backward_recycle_risk );
    writer.Key( "pocket_forward_proxy" );
    writer.Bool( decision.pocket_forward_proxy );
    writer.Key( "pocket_passable_proxy" );
    writer.Bool( decision.pocket_passable_proxy );

    writer.Key( "timing_sync_enabled" );
    writer.Bool( decision.timing_sync_enabled );
    if ( decision.stage && decision.stage[0] != '\0' )
    {
        writer.Key( "stage" );
        writer.String( decision.stage );
    }
    writer.Key( "stage_age" );
    writer.Int( decision.stage_age );
    writer.Key( "max_hold_cycles" );
    writer.Int( decision.max_hold_cycles );
    writer.Key( "freeze_cycles" );
    writer.Int( decision.freeze_cycles );
    writer.Key( "freeze_active" );
    writer.Bool( decision.freeze_active );
    writer.Key( "target_smoothed" );
    writer.Bool( decision.target_smoothed );
    writer.Key( "target_move_clamped" );
    writer.Bool( decision.target_move_clamped );
    if ( decision.early_trigger_reason && decision.early_trigger_reason[0] != '\0' )
    {
        writer.Key( "early_trigger_reason" );
        writer.String( decision.early_trigger_reason );
    }
    writer.Key( "early_trigger_ball_x" );
    writer.Double( decision.early_build_ball_x );
    if ( decision.early_trigger_ball_side && decision.early_trigger_ball_side[0] != '\0' )
    {
        writer.Key( "early_trigger_ball_side" );
        writer.String( decision.early_trigger_ball_side );
    }
    else if ( decision.early_build_ball_side )
    {
        writer.Key( "early_trigger_ball_side" );
        writer.String( "compatible" );
    }
    writer.Key( "early_trigger_p9_wide" );
    writer.Bool( decision.early_build_p9_wide );
    writer.Key( "pass_to_9_candidate_seen" );
    writer.Bool( decision.pass_to_9_candidate_seen );
    writer.Key( "p9_carrier_seen" );
    writer.Bool( decision.p9_carrier_seen );
    writer.Key( "switched_to_p9_ref" );
    writer.Bool( decision.switched_to_p9_ref );
    if ( decision.switch_reason && decision.switch_reason[0] != '\0' )
    {
        writer.Key( "switch_reason" );
        writer.String( decision.switch_reason );
    }
    writer.Key( "release_blocked_by_ball_side_grace" );
    writer.Bool( decision.release_blocked_by_ball_side_grace );
    writer.Key( "carrier_without_assignment_marker" );
    writer.Bool( decision.carrier_without_assignment_marker );

    writer.Key( "stage_lock_enabled" );
    writer.Bool( decision.stage_lock_enabled );
    writer.Key( "stage_lock_active" );
    writer.Bool( decision.stage_lock_active );
    writer.Key( "ball_ref_age" );
    writer.Int( decision.ball_ref_age );
    writer.Key( "p9_ref_switch_allowed" );
    writer.Bool( decision.p9_ref_switch_allowed );
    writer.Key( "p9_ref_switch_blocked" );
    writer.Bool( decision.p9_ref_switch_blocked );
    if ( decision.switch_block_reason && decision.switch_block_reason[0] != '\0' )
    {
        writer.Key( "switch_block_reason" );
        writer.String( decision.switch_block_reason );
    }
    if ( decision.ball_ref_target.isValid() )
    {
        writeVec2( writer, "ball_ref_target", decision.ball_ref_target );
    }
    if ( decision.p9_ref_candidate_target.isValid() )
    {
        writeVec2( writer, "p9_ref_candidate_target", decision.p9_ref_candidate_target );
    }
    writer.Key( "target_jump_dist" );
    writer.Double( decision.target_jump_dist );
    writer.Key( "body_dist_to_ball_ref_target" );
    writer.Double( decision.body_dist_to_ball_ref_target );
    writer.Key( "body_dist_to_p9_ref_target" );
    writer.Double( decision.body_dist_to_p9_ref_target );
    writer.Key( "body_progress_to_target" );
    writer.Double( decision.body_progress_to_target );
    writer.Key( "body_progress_positive" );
    writer.Bool( decision.body_progress_positive );
    writer.Key( "first_reach_cycle" );
    writer.Int( decision.first_reach_cycle );
    writer.Key( "switched_after_reach" );
    writer.Bool( decision.switched_after_reach );
    writer.Key( "switched_before_reach" );
    writer.Bool( decision.switched_before_reach );
    writer.Key( "p9_runs_away_keep_ball_ref" );
    writer.Bool( decision.p9_runs_away_keep_ball_ref );
    writer.Key( "lead_dx_allowed" );
    writer.Double( decision.lead_dx_allowed );
    writer.Key( "lead_dx_used" );
    writer.Double( decision.lead_dx_used );
    writer.Key( "body_pocket_good" );
    writer.Bool( decision.body_pocket_good );
    writer.Key( "target_good_body_bad" );
    writer.Bool( decision.target_good_body_bad );
    writer.Key( "target_good_body_good" );
    writer.Bool( decision.target_good_body_good );

    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

const P9U10MacroHalfSpacePublicState *
p9U10MacroHalfSpacePublicState()
{
    return &S_public;
}

void
p9U10MacroHalfSpaceMarkFollowupLogged( int horizon )
{
    S_public.logged_followup_horizons |= ( 1U << horizon );
}

bool
p9U10MacroHalfSpaceWasActiveWithin( const int cycle, const int window )
{
    for ( std::deque< int >::const_iterator it = S_recent_active_cycles.begin();
          it != S_recent_active_cycles.end();
          ++it )
    {
        if ( *it <= cycle && cycle - *it <= window )
        {
            return true;
        }
    }
    return false;
}
