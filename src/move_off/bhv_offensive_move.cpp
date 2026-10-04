//
// Created by ashkan on 3/30/18.
//

#include "bhv_offensive_move.h"
#include "../strategy.h"
#include "bhv_unmark.h"
#include "bhv_unmark2019.h"
#include "bhv_scape.h"
#include "../bhv_basic_move.h"
#include "../sample_communication.h"
#include "bhv_unmark_voronoi.h"
#include "bhv_scape_voronoi.h"
#include "p9_half_space_support.h"
#include "p9_half_space_receive_pocket.h"
#include "p9_u10_macro_half_space_support.h"
#include "../setting.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_logger.h"
#include "../debug/v222_possession_trial.h"
#include "../neck/neck_decision.h"
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>
#include <rcsc/geom/voronoi_diagram.h>
#include "basic_actions/neck_turn_to_ball_or_scan.h"
#include "basic_actions/neck_turn_to_low_conf_teammate.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/player/debug_client.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/player_command.h>
#include <rcsc/player/action_effector.h>

#include <rcsc/common/logger.h>
#include <rcsc/common/server_param.h>
#include <rcsc/common/audio_memory.h>
#include "basic_actions/body_go_to_point.h"
#include "basic_actions/basic_actions.h"

#include <algorithm>
#include <cmath>
#include <string>
#include <cstdio>
#include <cstring>
#include <vector>


static bool low_stamina = false;

bhv_unmark bhv_unmarkes::best_last_unmark = bhv_unmark();
bhv_unmark_2019 bhv_unmarkes_2019::best_last_unmark = bhv_unmark_2019();
scape bhv_scape::last_new_scape = scape();

namespace {

const double V2_SUPPORT_NEAR_BALL_MAX_DIST = 2.5;
const double V2_SUPPORT_SAFE_FORWARD_PASS_MAX_DIST = 25.0;
const double V2_SUPPORT_SAFE_FORWARD_OPP_DIST = 3.5;
const double V2_SUPPORT_SAFE_BACKWARD_OPP_DIST = 3.0;
const double V2_SLOT_OCCUPIED_RADIUS = 3.0;
const char * V21_SUPPORT_VERSION = "v2_1_persistent_triangle";
const char * V22_SUPPORT_VERSION = "v2_2_reachable_triangle";
const char * V221_SUPPORT_VERSION = "v2_2_1_reachable_pocket_search";
const char * V222_SUPPORT_VERSION = "v2_2_2_region_aware_pocket";
const int V22_MIN_SAFE_FORWARD_OPTIONS = 2;
const int V22_MAX_CENTRAL_AHEAD_OPTIONS = 1;
// V2.2.1 pocket-search offsets (degrees / radial factors of primary offset).
const double V221_POCKET_ANGLES_DEG[] = { 0.0, 15.0, -15.0, 30.0, -30.0 };
const double V221_POCKET_RADIALS[] = { 1.0, 0.85, 0.70 };
const int V221_POCKET_ANGLE_COUNT = 5;
const int V221_POCKET_RADIAL_COUNT = 3;
// V2.2.2 runner-centered polar fractions (frozen from TREINO offline).
const double V222_REGION_RADIALS[] = { 0.95, 0.80, 0.65 };
const double V222_REGION_ANGLES_DEG[] = { 0.0, 15.0, -15.0, 30.0, -30.0 };
const int V222_REGION_RADIAL_COUNT = 3;
const int V222_REGION_ANGLE_COUNT = 5;
const int POCKET_SEARCH_CAND_CAP = 24;
const int V221_POCKET_CAND_CAP = 15; // legacy alias for V2.2.1 max

bool
v22SupportFeatureEnabled( const OffensiveMoveSetting * setting );

double
v2NearestOpponentToPoint( const rcsc::WorldModel & wm,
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
        const double dist = opp->pos().dist( point );
        if ( best < 0.0 || dist < best )
        {
            best = dist;
        }
    }
    return best;
}

bool
v2IsCentralOrHalfSpace( const rcsc::Vector2D & pos )
{
    const char * lane = gameAnalysisAttackLaneFromPos( pos );
    return std::strcmp( lane, "center" ) == 0
        || std::strcmp( lane, "half_space" ) == 0;
}

bool
v2IsForwardSupportCandidate( const int unum )
{
    return unum == 9 || unum == 10 || unum == 11;
}

struct V2SupportCarrier
{
    bool valid = false;
    int unum = 0;
    rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
};

V2SupportCarrier
v2DetectCarrier( const rcsc::WorldModel & wm )
{
    V2SupportCarrier carrier;
    if ( wm.self().isKickable() )
    {
        carrier.valid = true;
        carrier.unum = wm.self().unum();
        carrier.pos = wm.self().pos();
        return carrier;
    }

    if ( wm.kickableTeammate() )
    {
        const rcsc::PlayerObject * tm = wm.kickableTeammate();
        carrier.valid = true;
        carrier.unum = tm->unum();
        carrier.pos = tm->pos();
        return carrier;
    }

    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
    if ( tms.empty() || ! tms.front() || ! tms.front()->pos().isValid() )
    {
        return carrier;
    }

    double opp_dist = 1000.0;
    if ( ! wm.opponentsFromBall().empty() && wm.opponentsFromBall().front() )
    {
        opp_dist = wm.opponentsFromBall().front()->distFromBall();
    }

    if ( tms.front()->distFromBall() <= V2_SUPPORT_NEAR_BALL_MAX_DIST
         && tms.front()->distFromBall() + 0.3 < opp_dist )
    {
        carrier.valid = true;
        carrier.unum = tms.front()->unum();
        carrier.pos = tms.front()->pos();
    }

    return carrier;
}

bool
v2IsActiveReceiver( const rcsc::WorldModel & wm )
{
    if ( wm.interceptTable().firstTeammate()
         && wm.interceptTable().firstTeammate()->unum() == wm.self().unum() )
    {
        return true;
    }

    return wm.audioMemory().passTime() == wm.time()
        && ! wm.audioMemory().pass().empty()
        && wm.audioMemory().pass().front().receiver_ == wm.self().unum();
}

bool
v21TargetStillOnside( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & target )
{
    return ! rcsc::ServerParam::i().useOffside()
        || target.x <= wm.offsideLineX() - 1.0;
}

bool
v21TargetStillSafe( const rcsc::WorldModel & wm,
                    const rcsc::Vector2D & target )
{
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    return setting
        && v2NearestOpponentToPoint( wm, target )
           >= setting->mAdvancedSupportV2MinOpponentDistToSlot;
}

struct V2TriangleContext
{
    bool enabled = false;
    bool likely_possession = false;
    bool trigger = false;
    int carrier_unum = 0;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    const char * carrier_lane = "";
    int safe_forward_options = 0;
    int central_ahead_options = 0;
    int backward_options = 0;
    double small_forward_margin = 0.0;
    double forward_offset = 0.0;
    double max_safe_x = -1000.0;
    int eligible_forward_count = 0;
    int num_safe_ahead_slots = 0;
    const char * reason = "";
    const char * skip_reason = "";
    std::vector< int > selected_support_players;
    std::vector< std::string > slots_assigned;
};

struct V2Assignment
{
    bool candidate = false;
    bool applied = false;
    const char * support_version = V21_SUPPORT_VERSION;
    const char * support_slot = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool slot_safe = false;
    const char * skip_reason = "";
    bool assignment_created = false;
    bool assignment_active = false;
    bool assignment_released = false;
    const char * release_reason = "";
    int hold_cycle_index = -1;
    int hold_cycles = 0;
    double distance_to_assigned_target = -1.0;
    bool distance_decreased_since_assignment = false;
    bool overrode_unmark = false;
    bool overrode_scape = false;
    bool target_too_far = false;
    bool target_still_safe = false;
    bool target_still_onside = false;
    double nearest_opp_to_target = -1.0;
    bool target_is_ahead_of_carrier = false;
    bool target_is_half_space_or_center = false;
    bool target_is_reachable = false;
    bool target_onside = false;
    bool target_safe = false;
    const char * ideal_slot = nullptr;
    const char * ideal_slot_rejected_reason = nullptr;
    const char * selected_slot = nullptr;
    double max_assignment_distance = -1.0;
    bool pocket_attempted = false;
    bool pocket_selected = false;
    const char * pocket_rejected_reason = nullptr;
    const char * primary_pocket_rejected_reason = nullptr;
    double runner_carrier_distance = -1.0;
    bool runner_too_far_from_carrier = false;
    rcsc::Vector2D pocket_target = rcsc::Vector2D::INVALIDATED;
    double pocket_distance = -1.0;
    bool pocket_reduces_abs_y = false;
    bool pocket_improves_support_lane = false;
    // V2.2.1 / V2.2.2 pocket-search instrumentation (only filled when search runs).
    const char * pocket_origin_slot = nullptr;
    const char * pocket_search_version = nullptr;
    bool pocket_search_attempted = false;
    int pocket_search_candidates_generated = 0;
    int pocket_search_candidates_valid = 0;
    int pocket_search_selected_index = -1;
    double pocket_search_selected_angle_deg = 0.0;
    double pocket_search_selected_radial = 0.0;
    double pocket_search_dist_to_ideal = -1.0;
    int pocket_search_candidates_tested_until_selection = 0;
    struct PocketSearchCandLog
    {
        bool used = false;
        bool valid = false;
        int index = -1;
        double angle_deg = 0.0;
        double radial = 0.0;
        double dist_to_ideal = -1.0;
        double runner_target_dist = -1.0;
        double nearest_opp = -1.0;
        double nearest_teammate = -1.0;
        const char * reject_reason = nullptr;
        rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
    };
    PocketSearchCandLog pocket_search_cands[POCKET_SEARCH_CAND_CAP];
};

struct V21HeldAssignmentState
{
    bool active = false;
    int player_unum = 0;
    int assignment_cycle = -1;
    int hold_cycles = 0;
    int carrier_unum = 0;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    std::string support_slot;
    double initial_distance = -1.0;
    double min_distance = -1.0;
    bool distance_decreased = false;
};

struct V21HoldDecision
{
    bool has_state = false;
    bool apply = false;
    bool released = false;
    const char * release_reason = "";
    int hold_cycle_index = -1;
    int hold_cycles = 0;
    double distance_to_target = -1.0;
    bool distance_decreased = false;
    bool target_still_safe = false;
    bool target_still_onside = false;
};

V21HeldAssignmentState S_v21_held_assignment;

std::vector< int >
v2SupportPlayers( const rcsc::WorldModel & wm,
                  const int carrier_unum )
{
    std::vector< int > players;
    for ( int unum = 9; unum <= 11; ++unum )
    {
        if ( unum == carrier_unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        players.push_back( unum );
    }
    return players;
}

bool
v2SlotOccupiedByTeammate( const rcsc::WorldModel & wm,
                          const int self_unum,
                          const rcsc::Vector2D & slot )
{
    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == self_unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        if ( tm->pos().dist( slot ) <= V2_SLOT_OCCUPIED_RADIUS )
        {
            return true;
        }
    }
    return false;
}

rcsc::Vector2D
v2SlotTarget( const V2TriangleContext & ctx,
              const OffensiveMoveSetting * setting,
              const int runner_index,
              const char ** slot_name )
{
    const double cx = ctx.carrier_pos.x;
    const double cy = ctx.carrier_pos.y;
    const double margin = ctx.small_forward_margin;
    const double sgn = ( cy >= 0.0 ? 1.0 : -1.0 );
    double x = cx + margin;
    double y = setting->mAdvancedSupportV2CenterY;

    if ( runner_index == 0 )
    {
        if ( slot_name )
        {
            *slot_name = "same_side_half_space";
        }
        x = std::min( ctx.max_safe_x,
                      std::max( cx + margin,
                                cx + 0.8 * setting->mAdvancedSupportV2ForwardOffset ) );
        y = sgn * setting->mAdvancedSupportV2HalfSpaceY;
    }
    else
    {
        const bool use_center = std::fabs( cy ) > 15.0;
        if ( slot_name )
        {
            *slot_name = ( use_center
                           ? "central_support"
                           : "opposite_half_space_support" );
        }
        const double upper = ctx.max_safe_x - 0.5;
        x = std::min( upper,
                      std::max( cx + margin,
                                cx + 0.6 * setting->mAdvancedSupportV2ForwardOffset ) );
        y = ( use_center
              ? setting->mAdvancedSupportV2CenterY
              : -sgn * setting->mAdvancedSupportV2HalfSpaceY );
    }
    return rcsc::Vector2D( x, y );
}

V2TriangleContext
v2AnalyzeContext( const rcsc::WorldModel & wm )
{
    V2TriangleContext ctx;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mUseAdvancedOffensiveSupportV2 )
    {
        ctx.skip_reason = "disabled";
        return ctx;
    }
    ctx.enabled = true;
    ctx.small_forward_margin = setting->mAdvancedSupportV2SmallForwardMargin;
    ctx.forward_offset = setting->mAdvancedSupportV2ForwardOffset;

    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        ctx.skip_reason = "not_play_on";
        return ctx;
    }

    const V2SupportCarrier carrier = v2DetectCarrier( wm );
    if ( ! carrier.valid || ! carrier.pos.isValid() )
    {
        ctx.skip_reason = "no_likely_possession";
        return ctx;
    }

    ctx.likely_possession = true;
    ctx.carrier_unum = carrier.unum;
    ctx.carrier_pos = carrier.pos;
    ctx.carrier_lane = gameAnalysisAttackLaneFromPos( carrier.pos );

    if ( carrier.pos.x <= setting->mAdvancedSupportV2CarrierMinX )
    {
        ctx.skip_reason = "carrier_not_advanced";
        return ctx;
    }

    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == carrier.unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }

        const double x_diff = tm->pos().x - carrier.pos.x;
        const double pass_dist = tm->pos().dist( carrier.pos );
        const double opp_dist = v2NearestOpponentToPoint( wm, tm->pos() );
        const bool ahead = x_diff > 1.0;
        const bool central = v2IsCentralOrHalfSpace( tm->pos() );

        if ( ahead && central )
        {
            ++ctx.central_ahead_options;
        }
        if ( ahead
             && central
             && pass_dist <= V2_SUPPORT_SAFE_FORWARD_PASS_MAX_DIST
             && opp_dist >= V2_SUPPORT_SAFE_FORWARD_OPP_DIST )
        {
            ++ctx.safe_forward_options;
        }
        if ( x_diff < -1.0
             && pass_dist <= V2_SUPPORT_SAFE_FORWARD_PASS_MAX_DIST
             && opp_dist >= V2_SUPPORT_SAFE_BACKWARD_OPP_DIST )
        {
            ++ctx.backward_options;
        }
    }

    if ( ctx.safe_forward_options >= setting->mAdvancedSupportV2MinSafeForwardOptions
         && ctx.central_ahead_options > setting->mAdvancedSupportV2MaxCentralAheadOptions )
    {
        ctx.skip_reason = "support_already_sufficient";
        return ctx;
    }

    ctx.max_safe_x = std::min( setting->mAdvancedSupportV2MaxSafeX,
                               carrier.pos.x + setting->mAdvancedSupportV2ForwardOffset );
    if ( rcsc::ServerParam::i().useOffside() )
    {
        ctx.max_safe_x = std::min( ctx.max_safe_x, wm.offsideLineX() - 1.0 );
    }
    if ( ctx.max_safe_x <= carrier.pos.x + setting->mAdvancedSupportV2SmallForwardMargin )
    {
        ctx.skip_reason = "no_safe_ahead_slot";
        return ctx;
    }

    ctx.selected_support_players = v2SupportPlayers( wm, carrier.unum );
    ctx.eligible_forward_count = static_cast< int >( ctx.selected_support_players.size() );
    if ( ctx.selected_support_players.empty() )
    {
        ctx.skip_reason = "no_support_runners";
        return ctx;
    }

    for ( int i = 0; i < std::min( 2, ctx.eligible_forward_count ); ++i )
    {
        const char * slot_name = "";
        const rcsc::Vector2D slot = v2SlotTarget( ctx, setting, i, &slot_name );
        ctx.slots_assigned.push_back( slot_name ? slot_name : "unknown" );
        const double opp_dist = v2NearestOpponentToPoint( wm, slot );
        if ( opp_dist >= setting->mAdvancedSupportV2MinOpponentDistToSlot )
        {
            ++ctx.num_safe_ahead_slots;
        }
    }

    ctx.trigger = true;
    if ( ctx.safe_forward_options < setting->mAdvancedSupportV2MinSafeForwardOptions
         && ctx.central_ahead_options <= setting->mAdvancedSupportV2MaxCentralAheadOptions )
    {
        ctx.reason = "low_forward_and_central_support";
    }
    else if ( ctx.safe_forward_options < setting->mAdvancedSupportV2MinSafeForwardOptions )
    {
        ctx.reason = "low_forward_support";
    }
    else
    {
        ctx.reason = "low_central_support";
    }
    return ctx;
}

V2Assignment
v2EvaluateAssignment( const rcsc::WorldModel & wm,
                      const V2TriangleContext & ctx,
                      const rcsc::Vector2D & old_target )
{
    V2Assignment result;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    const int self_unum = wm.self().unum();

    if ( ! ctx.trigger )
    {
        result.skip_reason = ctx.skip_reason;
        return result;
    }
    if ( ! v2IsForwardSupportCandidate( self_unum ) )
    {
        result.skip_reason = "not_target_forward";
        return result;
    }
    if ( self_unum == ctx.carrier_unum )
    {
        result.skip_reason = "carrier_is_forward";
        return result;
    }
    if ( wm.self().isKickable() )
    {
        result.skip_reason = "self_kickable";
        return result;
    }
    if ( Strategy::i().tmLine( self_unum ) != PostLine::forward )
    {
        result.skip_reason = "not_forward_role";
        return result;
    }

    int runner_index = -1;
    for ( std::size_t i = 0; i < ctx.selected_support_players.size(); ++i )
    {
        if ( ctx.selected_support_players[i] == self_unum )
        {
            runner_index = static_cast< int >( i );
            break;
        }
    }
    if ( runner_index < 0 || runner_index > 1 )
    {
        result.skip_reason = "not_selected_runner";
        return result;
    }

    result.candidate = true;
    result.target = old_target;
    const char * slot_name = "";
    const rcsc::Vector2D slot = v2SlotTarget( ctx, setting, runner_index, &slot_name );
    result.support_slot = slot_name ? slot_name : "unknown";

    if ( ! slot.isValid() )
    {
        result.skip_reason = "invalid_slot";
        return result;
    }
    if ( v2SlotOccupiedByTeammate( wm, self_unum, slot ) )
    {
        result.skip_reason = "slot_occupied";
        return result;
    }

    result.nearest_opp_to_target = v2NearestOpponentToPoint( wm, slot );
    if ( result.nearest_opp_to_target < setting->mAdvancedSupportV2MinOpponentDistToSlot )
    {
        result.skip_reason = "opponent_too_close";
        return result;
    }

    result.target = slot;
    result.slot_safe = true;
    result.target_still_safe = true;
    result.target_still_onside = v21TargetStillOnside( wm, slot );
    result.distance_to_assigned_target = wm.self().pos().dist( slot );
    result.hold_cycles = std::max( 0, setting->mAdvancedSupportV2HoldCycles );
    result.hold_cycle_index = 0;
    if ( result.distance_to_assigned_target > setting->mAdvancedSupportV2MaxAssignmentDistance )
    {
        result.target_too_far = true;
        result.skip_reason = "target_too_far";
        return result;
    }
    result.applied = true;
    result.assignment_created = true;
    result.assignment_active = true;
    result.overrode_unmark = true;
    result.overrode_scape = true;
    result.target_is_ahead_of_carrier
        = slot.x > ctx.carrier_pos.x + setting->mAdvancedSupportV2SmallForwardMargin - 1.0e-6;
    result.target_is_half_space_or_center = v2IsCentralOrHalfSpace( slot );
    return result;
}

void
v21StoreAssignment( const rcsc::WorldModel & wm,
                    const V2TriangleContext & ctx,
                    const V2Assignment & result )
{
    S_v21_held_assignment.active = true;
    S_v21_held_assignment.player_unum = wm.self().unum();
    S_v21_held_assignment.assignment_cycle = wm.time().cycle();
    S_v21_held_assignment.hold_cycles = result.hold_cycles;
    S_v21_held_assignment.carrier_unum = ctx.carrier_unum;
    S_v21_held_assignment.carrier_pos = ctx.carrier_pos;
    S_v21_held_assignment.target = result.target;
    S_v21_held_assignment.support_slot = ( result.support_slot ? result.support_slot : "unknown" );
    S_v21_held_assignment.initial_distance = result.distance_to_assigned_target;
    S_v21_held_assignment.min_distance = result.distance_to_assigned_target;
    S_v21_held_assignment.distance_decreased = false;
}

V21HoldDecision
v21EvaluateHeldAssignment( const rcsc::WorldModel & wm,
                           const V2TriangleContext & ctx )
{
    V21HoldDecision decision;
    if ( ! S_v21_held_assignment.active
         || S_v21_held_assignment.player_unum != wm.self().unum()
         || ! S_v21_held_assignment.target.isValid() )
    {
        return decision;
    }

    decision.has_state = true;
    decision.hold_cycles = S_v21_held_assignment.hold_cycles;
    const int cycle_delta
        = static_cast< int >( wm.time().cycle() - S_v21_held_assignment.assignment_cycle );
    decision.hold_cycle_index
        = std::max( 0, cycle_delta );
    decision.distance_to_target
        = wm.self().pos().dist( S_v21_held_assignment.target );
    if ( S_v21_held_assignment.min_distance < 0.0
         || decision.distance_to_target < S_v21_held_assignment.min_distance )
    {
        S_v21_held_assignment.min_distance = decision.distance_to_target;
    }
    if ( S_v21_held_assignment.initial_distance >= 0.0
         && decision.distance_to_target + 0.2 < S_v21_held_assignment.initial_distance )
    {
        S_v21_held_assignment.distance_decreased = true;
    }
    decision.distance_decreased = S_v21_held_assignment.distance_decreased;
    decision.target_still_safe
        = v21TargetStillSafe( wm, S_v21_held_assignment.target );
    decision.target_still_onside
        = v21TargetStillOnside( wm, S_v21_held_assignment.target );

    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    const char * release_reason = nullptr;
    if ( ! v22SupportFeatureEnabled( setting ) )
    {
        release_reason = "disabled";
    }
    else if ( setting->mUseAdvancedOffensiveSupportV22
              && ctx.likely_possession
              && ( ctx.carrier_unum != S_v21_held_assignment.carrier_unum
                   || std::fabs( ctx.carrier_pos.x - S_v21_held_assignment.carrier_pos.x ) > 8.0 ) )
    {
        release_reason = "carrier_changed";
    }
    else if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        release_reason = "not_play_on";
    }
    else if ( ! ctx.likely_possession )
    {
        release_reason = "no_likely_possession";
    }
    else if ( setting->mAdvancedSupportV2ReleaseIfKickable
              && wm.self().isKickable() )
    {
        release_reason = "self_kickable";
    }
    else if ( v2IsActiveReceiver( wm ) )
    {
        release_reason = "active_receiver";
    }
    else if ( setting->mAdvancedSupportV2ReleaseIfUnsafe
              && ! decision.target_still_safe )
    {
        release_reason = "target_unsafe";
    }
    else if ( setting->mAdvancedSupportV2ReleaseIfOffsideRisk
              && ! decision.target_still_onside )
    {
        release_reason = "offside_risk";
    }
    else if ( decision.hold_cycle_index >= decision.hold_cycles )
    {
        release_reason = "expired";
    }

    if ( release_reason )
    {
        decision.released = true;
        decision.release_reason = release_reason;
        S_v21_held_assignment.active = false;
        return decision;
    }

    decision.apply = true;
    return decision;
}

void
v2WriteVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
             const char * key,
             const rcsc::Vector2D & pos )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( pos.x );
    writer.Key( "y" );
    writer.Double( pos.y );
    writer.EndObject();
}

void
v2LogSupportEvent( const rcsc::WorldModel & wm,
                   const V2TriangleContext & ctx,
                   const rcsc::Vector2D & old_target,
                   const V2Assignment & result )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_offensive_support" );
    writer.Key( "support_version" );
    writer.String( result.support_version );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    v2WriteVec2( writer, "carrier_pos", ctx.carrier_pos );
    writer.Key( "carrier_lane" );
    writer.String( ctx.carrier_lane && ctx.carrier_lane[0] != '\0' ? ctx.carrier_lane : "unknown" );
    v2WriteVec2( writer, "old_move_target", old_target );
    v2WriteVec2( writer, "new_move_target", result.target.isValid() ? result.target : old_target );
    writer.Key( "support_slot" );
    writer.String( result.support_slot && result.support_slot[0] != '\0' ? result.support_slot : "unknown" );
    writer.Key( "slot_safe" );
    writer.Bool( result.slot_safe );
    writer.Key( "applied" );
    writer.Bool( result.applied );
    writer.Key( "assignment_created" );
    writer.Bool( result.assignment_created );
    writer.Key( "assignment_active" );
    writer.Bool( result.assignment_active );
    writer.Key( "assignment_released" );
    writer.Bool( result.assignment_released );
    if ( result.release_reason && result.release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( result.release_reason );
    }
    writer.Key( "hold_cycle_index" );
    writer.Int( result.hold_cycle_index );
    writer.Key( "hold_cycles" );
    writer.Int( result.hold_cycles );
    writer.Key( "distance_to_assigned_target" );
    writer.Double( result.distance_to_assigned_target );
    writer.Key( "distance_decreased_since_assignment" );
    writer.Bool( result.distance_decreased_since_assignment );
    writer.Key( "overrode_unmark" );
    writer.Bool( result.overrode_unmark );
    writer.Key( "overrode_scape" );
    writer.Bool( result.overrode_scape );
    writer.Key( "target_too_far" );
    writer.Bool( result.target_too_far );
    writer.Key( "target_still_safe" );
    writer.Bool( result.target_still_safe );
    writer.Key( "target_still_onside" );
    writer.Bool( result.target_still_onside );
    if ( result.skip_reason && result.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( result.skip_reason );
    }
    writer.Key( "reason" );
    writer.String( ctx.reason && ctx.reason[0] != '\0' ? ctx.reason : "none" );
    writer.Key( "support_before" );
    writer.StartObject();
    writer.Key( "safe_forward_options" );
    writer.Int( ctx.safe_forward_options );
    writer.Key( "central_ahead_options" );
    writer.Int( ctx.central_ahead_options );
    writer.Key( "backward_options" );
    writer.Int( ctx.backward_options );
    writer.EndObject();
    writer.Key( "target_formula" );
    writer.StartObject();
    writer.Key( "small_forward_margin" );
    writer.Double( ctx.small_forward_margin );
    writer.Key( "forward_offset" );
    writer.Double( ctx.forward_offset );
    writer.Key( "max_safe_x" );
    writer.Double( ctx.max_safe_x );
    writer.EndObject();
    if ( result.nearest_opp_to_target >= 0.0 )
    {
        writer.Key( "nearest_opp_to_target" );
        writer.Double( result.nearest_opp_to_target );
    }
    writer.Key( "target_is_ahead_of_carrier" );
    writer.Bool( result.target_is_ahead_of_carrier );
    writer.Key( "target_is_half_space_or_center" );
    writer.Bool( result.target_is_half_space_or_center );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

void
v2LogSummaryEvent( const rcsc::WorldModel & wm,
                   const V2TriangleContext & ctx )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_offensive_support_summary" );
    writer.Key( "support_version" );
    writer.String( V21_SUPPORT_VERSION );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    v2WriteVec2( writer, "carrier_pos", ctx.carrier_pos );
    writer.Key( "selected_support_players" );
    writer.StartArray();
    for ( std::size_t i = 0; i < ctx.selected_support_players.size(); ++i )
    {
        writer.Int( ctx.selected_support_players[i] );
    }
    writer.EndArray();
    writer.Key( "slots_assigned" );
    writer.StartArray();
    for ( std::size_t i = 0; i < ctx.slots_assigned.size(); ++i )
    {
        writer.String( ctx.slots_assigned[i].c_str() );
    }
    writer.EndArray();
    writer.Key( "eligible_forward_count" );
    writer.Int( ctx.eligible_forward_count );
    writer.Key( "num_safe_ahead_slots" );
    writer.Int( ctx.num_safe_ahead_slots );
    writer.Key( "triangle_triggered" );
    writer.Bool( ctx.trigger );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

bool
v21ShouldLogActuation()
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    return ga
        && ga->mEnableGameAnalysisLog
        && ga->mLogAdvancedSupportActuation;
}

const char *
v21BodyCommandTypeName( const rcsc::PlayerCommand::Type type )
{
    switch ( type )
    {
    case rcsc::PlayerCommand::DASH:
        return "dash";
    case rcsc::PlayerCommand::TURN:
        return "turn";
    case rcsc::PlayerCommand::KICK:
        return "kick";
    case rcsc::PlayerCommand::TACKLE:
        return "tackle";
    case rcsc::PlayerCommand::CATCH:
        return "catch";
    case rcsc::PlayerCommand::MOVE:
        return "move";
    default:
        return "unknown";
    }
}

// Classify Body_GoToPoint outcome without changing its semantics:
// - execute() true  => a body command was queued (turn OR dash OR omni-dash)
// - execute() false => already within dist_thr (still queues dummy turn(0))
//                     OR power too small OR all paths failed (dummy turn(0))
// Distinguish via ActionEffector::lastBodyCommandType() + pre/post distance.
const char *
v21ClassifyActuationOutcome( const bool off_result,
                             const bool body_result,
                             const bool fallback_turn_called,
                             const double distance_before,
                             const double dist_thr,
                             const rcsc::PlayerCommand::Type queued_type )
{
    if ( fallback_turn_called )
    {
        return "fallback_turn";
    }
    if ( ( off_result || body_result )
         && queued_type == rcsc::PlayerCommand::DASH )
    {
        return "dash";
    }
    if ( ( off_result || body_result )
         && queued_type == rcsc::PlayerCommand::TURN )
    {
        return "turn";
    }
    if ( ! off_result
         && ! body_result
         && distance_before <= dist_thr + 1.0e-6 )
    {
        return "already_at_target";
    }
    if ( ! off_result && ! body_result )
    {
        return "goto_failure";
    }
    return "unknown";
}

void
v21LogActuationEvent( rcsc::PlayerAgent * agent,
                      const V2TriangleContext & ctx,
                      const rcsc::Vector2D & target,
                      const char * support_version,
                      const char * slot_type,
                      const int assignment_created_cycle,
                      const int assignment_age_cycles,
                      const bool held_assignment,
                      const bool assignment_created,
                      const double dash_power_calculated,
                      const double dist_thr,
                      const bool off_gotopoint_called,
                      const bool off_gotopoint_result,
                      const bool body_gotopoint_called,
                      const bool body_gotopoint_result,
                      const bool fallback_turn_called,
                      const char * selected_movement_module,
                      const char * release_reason )
{
    if ( ! v21ShouldLogActuation() || ! agent )
    {
        return;
    }

    const rcsc::WorldModel & wm = agent->world();
    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D self_vel = wm.self().vel();
    const double body_deg = wm.self().body().degree();
    const double dist_before = ( target.isValid() ? self_pos.dist( target ) : -1.0 );
    double angle_to_target = 0.0;
    double body_angle_error = 0.0;
    if ( target.isValid() )
    {
        angle_to_target = ( target - self_pos ).th().degree();
        body_angle_error = ( rcsc::AngleDeg( angle_to_target ) - wm.self().body() ).degree();
    }

    const rcsc::PlayerCommand::Type queued_type
        = agent->effector().lastBodyCommandType();
    const char * queued_name = v21BodyCommandTypeName( queued_type );
    double queued_dash_power = -1.0;
    double queued_turn_moment = 0.0;
    double queued_dash_dir = 0.0;
    if ( queued_type == rcsc::PlayerCommand::DASH )
    {
        agent->effector().getDashInfo( nullptr, &queued_dash_power );
    }
    else if ( queued_type == rcsc::PlayerCommand::TURN )
    {
        agent->effector().getTurnInfo( &queued_turn_moment, nullptr );
    }

    const char * outcome = v21ClassifyActuationOutcome( off_gotopoint_result,
                                                        body_gotopoint_result,
                                                        fallback_turn_called,
                                                        dist_before,
                                                        dist_thr,
                                                        queued_type );

    char assignment_id[64];
    std::snprintf( assignment_id, sizeof( assignment_id ),
                   "%d_%d",
                   wm.self().unum(),
                   assignment_created_cycle );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_support_actuation" );
    writer.Key( "match_id" );
    writer.String( "analyzer_fills_from_dir" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "stopped_cycle" );
    writer.Int( wm.time().stopped() );
    writer.Key( "support_version" );
    writer.String( support_version ? support_version : "" );
    writer.Key( "self_unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    writer.Key( "assignment_id" );
    writer.String( assignment_id );
    writer.Key( "assignment_created_cycle" );
    writer.Int( assignment_created_cycle );
    writer.Key( "assignment_age_cycles" );
    writer.Int( assignment_age_cycles );
    writer.Key( "held_assignment" );
    writer.Bool( held_assignment );
    writer.Key( "assignment_created" );
    writer.Bool( assignment_created );
    writer.Key( "slot_type" );
    writer.String( slot_type ? slot_type : "unknown" );
    writer.Key( "self_x" );
    writer.Double( self_pos.x );
    writer.Key( "self_y" );
    writer.Double( self_pos.y );
    writer.Key( "self_vel_x" );
    writer.Double( self_vel.x );
    writer.Key( "self_vel_y" );
    writer.Double( self_vel.y );
    writer.Key( "self_speed" );
    writer.Double( self_vel.r() );
    writer.Key( "self_body_angle" );
    writer.Double( body_deg );
    writer.Key( "ball_x" );
    writer.Double( wm.ball().pos().x );
    writer.Key( "ball_y" );
    writer.Double( wm.ball().pos().y );
    writer.Key( "carrier_x" );
    writer.Double( ctx.carrier_pos.isValid() ? ctx.carrier_pos.x : 0.0 );
    writer.Key( "carrier_y" );
    writer.Double( ctx.carrier_pos.isValid() ? ctx.carrier_pos.y : 0.0 );
    writer.Key( "target_x" );
    writer.Double( target.isValid() ? target.x : 0.0 );
    writer.Key( "target_y" );
    writer.Double( target.isValid() ? target.y : 0.0 );
    writer.Key( "distance_to_target_before" );
    writer.Double( dist_before );
    writer.Key( "angle_to_target" );
    writer.Double( angle_to_target );
    writer.Key( "body_angle_error" );
    writer.Double( body_angle_error );
    writer.Key( "ball_distance" );
    writer.Double( wm.ball().distFromSelf() );
    writer.Key( "teammate_step" );
    writer.Int( wm.interceptTable().teammateStep() );
    writer.Key( "opponent_step" );
    writer.Int( wm.interceptTable().opponentStep() );
    writer.Key( "self_step" );
    writer.Int( wm.interceptTable().selfStep() );
    writer.Key( "dash_power_calculated" );
    writer.Double( dash_power_calculated );
    writer.Key( "dist_thr" );
    writer.Double( dist_thr );
    writer.Key( "off_gotopoint_called" );
    writer.Bool( off_gotopoint_called );
    writer.Key( "off_gotopoint_result" );
    writer.Bool( off_gotopoint_result );
    writer.Key( "body_gotopoint_called" );
    writer.Bool( body_gotopoint_called );
    writer.Key( "body_gotopoint_result" );
    writer.Bool( body_gotopoint_result );
    writer.Key( "fallback_turn_called" );
    writer.Bool( fallback_turn_called );
    writer.Key( "selected_movement_module" );
    writer.String( selected_movement_module ? selected_movement_module : "" );
    writer.Key( "actuation_outcome" );
    writer.String( outcome );
    writer.Key( "likely_possession_valid" );
    writer.Bool( ctx.likely_possession );
    if ( ! ctx.likely_possession
         && ctx.skip_reason
         && ctx.skip_reason[0] != '\0' )
    {
        writer.Key( "likely_possession_failure_reason" );
        writer.String( ctx.skip_reason );
    }
    if ( release_reason && release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( release_reason );
    }
    writer.Key( "queued_body_command_type" );
    writer.String( queued_name );
    writer.Key( "queued_dash_power" );
    writer.Double( queued_dash_power );
    writer.Key( "queued_turn_moment" );
    writer.Double( queued_turn_moment );
    writer.Key( "queued_dash_direction" );
    writer.Double( queued_dash_dir );
    writer.Key( "body_gotopoint_semantics" );
    writer.String( "true_means_command_queued_turn_or_dash;_false_means_already_within_thr_or_failure_with_dummy_turn0" );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

double
v22Clamp( const double value,
          const double lo,
          const double hi )
{
    return std::max( lo, std::min( hi, value ) );
}

bool
v22SupportFeatureEnabled( const OffensiveMoveSetting * setting )
{
    return setting
        && ( setting->mUseAdvancedOffensiveSupportV22
             || setting->mUseAdvancedOffensiveSupportV2 );
}

bool
v22SlotNotWing( const rcsc::Vector2D & pos )
{
    const char * lane = gameAnalysisAttackLaneFromPos( pos );
    return std::strcmp( lane, "wing" ) != 0;
}

bool
v22InDefensiveEmergency( const rcsc::WorldModel & wm )
{
    if ( Strategy::i().tmLine( wm.self().unum() ) == PostLine::back )
    {
        return true;
    }
    const rcsc::Vector2D ball = wm.ball().pos();
    return ball.isValid() && ball.x < -15.0;
}

bool
v22CarrierAdvancedOrProgressing( const rcsc::WorldModel & wm,
                                  const rcsc::Vector2D & carrier_pos,
                                  const double min_x )
{
    if ( ! carrier_pos.isValid() || carrier_pos.x <= min_x )
    {
        return false;
    }
    if ( carrier_pos.x >= min_x + 4.0 )
    {
        return true;
    }
    const int mate_min = wm.interceptTable().teammateStep();
    const rcsc::Vector2D ball = wm.ball().inertiaPoint( mate_min );
    return ball.isValid() && carrier_pos.x >= ball.x - 4.0;
}

bool
v22ImprovesSupportPosition( const rcsc::Vector2D & self_pos,
                            const rcsc::Vector2D & slot,
                            const rcsc::Vector2D & carrier_pos )
{
    if ( slot.x > self_pos.x + 0.5 )
    {
        return true;
    }
    if ( v2IsCentralOrHalfSpace( slot ) && ! v2IsCentralOrHalfSpace( self_pos ) )
    {
        return true;
    }
    return slot.dist( carrier_pos ) + 0.5 < self_pos.dist( carrier_pos );
}

std::vector< int >
v22SupportPlayers( const rcsc::WorldModel & wm,
                   const int carrier_unum,
                   const bool use_third_runner )
{
    std::vector< int > players;
    if ( use_third_runner )
    {
        return v2SupportPlayers( wm, carrier_unum );
    }
    for ( int unum = 10; unum <= 11; ++unum )
    {
        if ( unum == carrier_unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        players.push_back( unum );
    }
    return players;
}

struct V22SlotCandidate
{
    const char * name = "";
    rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
    bool ideal_ahead = false;
};

std::vector< V22SlotCandidate >
v22BuildIdealSlotCandidates( const V2TriangleContext & ctx,
                             const OffensiveMoveSetting * setting )
{
    std::vector< V22SlotCandidate > candidates;
    const double cx = ctx.carrier_pos.x;
    const double cy = ctx.carrier_pos.y;
    const double margin = setting->mAdvancedSupportV22SmallForwardMargin;
    const double offset = setting->mAdvancedSupportV22ForwardOffset;
    const double max_x = ctx.max_safe_x;
    const double sgn = ( cy >= 0.0 ? 1.0 : -1.0 );
    const double hs = setting->mAdvancedSupportV22HalfSpaceY;
    const double center_y = setting->mAdvancedSupportV22CenterY;

    V22SlotCandidate same_side;
    same_side.name = "same_side_half_space_ahead";
    same_side.ideal_ahead = true;
    same_side.pos = rcsc::Vector2D(
        v22Clamp( cx + 0.7 * offset, cx + margin, max_x ),
        sgn * hs );
    candidates.push_back( same_side );

    V22SlotCandidate central;
    central.name = "central_ahead";
    central.ideal_ahead = true;
    central.pos = rcsc::Vector2D(
        v22Clamp( cx + 0.5 * offset, cx + margin, max_x ),
        center_y );
    candidates.push_back( central );

    V22SlotCandidate opposite;
    opposite.name = "opposite_half_space_ahead";
    opposite.ideal_ahead = true;
    opposite.pos = rcsc::Vector2D(
        v22Clamp( cx + 0.45 * offset, cx + margin, max_x ),
        -sgn * hs );
    candidates.push_back( opposite );
    return candidates;
}

double
v22PocketDesiredY( const OffensiveMoveSetting * setting,
                   const double carrier_y,
                   const char * ideal_slot_name )
{
    const double sgn = ( carrier_y >= 0.0 ? 1.0 : -1.0 );
    const double hs = setting->mAdvancedSupportV22HalfSpaceY;
    if ( ideal_slot_name
         && std::strcmp( ideal_slot_name, "central_ahead" ) == 0 )
    {
        return setting->mAdvancedSupportV22CenterY;
    }
    if ( ideal_slot_name
         && std::strcmp( ideal_slot_name, "opposite_half_space_ahead" ) == 0 )
    {
        return -sgn * hs;
    }
    return sgn * hs;
}

bool
v22PocketImprovesSupportLane( const rcsc::Vector2D & runner_pos,
                              const rcsc::Vector2D & pocket_pos )
{
    if ( ! pocket_pos.isValid() || ! v2IsCentralOrHalfSpace( pocket_pos ) )
    {
        return false;
    }
    if ( ! v2IsCentralOrHalfSpace( runner_pos ) )
    {
        return true;
    }
    const char * runner_lane = gameAnalysisAttackLaneFromPos( runner_pos );
    const char * pocket_lane = gameAnalysisAttackLaneFromPos( pocket_pos );
    if ( std::strcmp( runner_lane, "wing" ) == 0
         && std::strcmp( pocket_lane, "wing" ) != 0 )
    {
        return true;
    }
    return std::strcmp( pocket_lane, "center" ) == 0
        && std::strcmp( runner_lane, "center" ) != 0;
}

bool
v22IsSameSideHalfSpaceLane( const rcsc::Vector2D & pos,
                            const double carrier_y )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "half_space" ) != 0 )
    {
        return false;
    }
    const double sgn = ( carrier_y >= 0.0 ? 1.0 : -1.0 );
    return pos.y * sgn > 1.0e-6;
}

bool
v22IsCentralSupportLane( const rcsc::Vector2D & pos )
{
    return pos.isValid()
        && std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "center" ) == 0;
}

bool
v22IsOppositeHalfSpaceLane( const rcsc::Vector2D & pos,
                            const double carrier_y )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    if ( std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "half_space" ) != 0 )
    {
        return false;
    }
    const double sgn = ( carrier_y >= 0.0 ? 1.0 : -1.0 );
    return pos.y * sgn < -1.0e-6;
}

bool
v22PreservesIdealSlotSemantics( const char * ideal_slot_name,
                                const double carrier_y,
                                const rcsc::Vector2D & pos )
{
    if ( ! ideal_slot_name || ! pos.isValid() )
    {
        return false;
    }
    if ( std::strcmp( ideal_slot_name, "central_ahead" ) == 0 )
    {
        return v22IsCentralSupportLane( pos );
    }
    if ( std::strcmp( ideal_slot_name, "opposite_half_space_ahead" ) == 0 )
    {
        return v22IsOppositeHalfSpaceLane( pos, carrier_y );
    }
    // same_side_half_space_ahead (and any unrecognized ideal that uses same-side Y)
    return v22IsSameSideHalfSpaceLane( pos, carrier_y );
}

bool
v22InsidePitchSoft( const rcsc::Vector2D & pos )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    const double hx = rcsc::ServerParam::i().pitchHalfLength();
    const double hy = rcsc::ServerParam::i().pitchHalfWidth();
    return std::fabs( pos.x ) <= hx + 1.0e-6
        && std::fabs( pos.y ) <= hy + 1.0e-6;
}

rcsc::Vector2D
v22ComputePrimaryPocketPos( const V2TriangleContext & ctx,
                            const OffensiveMoveSetting * setting,
                            const rcsc::Vector2D & runner_pos,
                            const char * ideal_slot_name )
{
    const double cx = ctx.carrier_pos.x;
    const double cy = ctx.carrier_pos.y;
    const double rx = runner_pos.x;
    const double ry = runner_pos.y;
    const double blend = setting->mAdvancedSupportV22PocketCenterBlend;
    const double desired_y = v22PocketDesiredY( setting, cy, ideal_slot_name );
    const double new_y = ry * ( 1.0 - blend ) + desired_y * blend;
    double new_x = std::min( std::max( rx + setting->mAdvancedSupportV22PocketForwardStep,
                                         cx - 1.0 ),
                               cx + setting->mAdvancedSupportV22ForwardOffset );
    new_x = v22Clamp( new_x, rx, ctx.max_safe_x );
    return rcsc::Vector2D( new_x, new_y );
}

rcsc::Vector2D
v221RotateScaleOffset( const rcsc::Vector2D & offset,
                       const double angle_deg,
                       const double radial )
{
    const double rad = angle_deg * ( std::acos( -1.0 ) / 180.0 );
    const double c = std::cos( rad );
    const double s = std::sin( rad );
    return rcsc::Vector2D( ( offset.x * c - offset.y * s ) * radial,
                           ( offset.x * s + offset.y * c ) * radial );
}

void
v22AcceptReachablePocket( V2Assignment & result,
                          const rcsc::Vector2D & pocket,
                          const double opp_dist,
                          const char * support_slot_name,
                          const char * support_version )
{
    result.pocket_selected = true;
    result.pocket_rejected_reason = nullptr;
    result.support_slot = support_slot_name;
    result.selected_slot = support_slot_name;
    result.support_version = support_version;
    result.target = pocket;
    result.distance_to_assigned_target = result.pocket_distance;
    result.nearest_opp_to_target = opp_dist;
    result.slot_safe = true;
    result.target_safe = true;
    result.target_still_safe = true;
    result.target_onside = true;
    result.target_still_onside = true;
    result.target_is_reachable = true;
    result.target_is_ahead_of_carrier = false;
    result.target_is_half_space_or_center = true;
}

// Primary-pocket rejection vocabulary (unchanged for flag-false bit-compat).
const char *
v22RejectPrimaryReachablePocket( const rcsc::WorldModel & wm,
                                 const OffensiveMoveSetting * setting,
                                 const int self_unum,
                                 const rcsc::Vector2D & runner_pos,
                                 const rcsc::Vector2D & pocket,
                                 V2Assignment & result,
                                 double & out_opp_dist )
{
    out_opp_dist = -1.0;
    result.pocket_distance = runner_pos.dist( pocket );
    result.pocket_reduces_abs_y
        = std::fabs( pocket.y ) + 1.0e-6 < std::fabs( runner_pos.y );
    result.pocket_improves_support_lane
        = v22PocketImprovesSupportLane( runner_pos, pocket );

    if ( result.pocket_distance > setting->mAdvancedSupportV22PocketMaxAssignmentDistance + 1.0e-6 )
    {
        return "target_too_far";
    }
    if ( ! pocket.isValid() || ! v22SlotNotWing( pocket ) )
    {
        return "wing_lane";
    }
    if ( ! v2IsCentralOrHalfSpace( pocket ) )
    {
        return "not_center_or_half_space";
    }
    if ( v2SlotOccupiedByTeammate( wm, self_unum, pocket ) )
    {
        return "slot_occupied";
    }
    out_opp_dist = v2NearestOpponentToPoint( wm, pocket );
    if ( out_opp_dist < setting->mAdvancedSupportV22MinOpponentDistToSlot )
    {
        return "opponent_too_close";
    }
    if ( ! v21TargetStillOnside( wm, pocket ) )
    {
        return "offside_risk";
    }
    if ( ! result.pocket_reduces_abs_y && ! result.pocket_improves_support_lane )
    {
        return "no_lane_improvement";
    }
    return nullptr;
}

// Alternate-candidate rejection vocabulary (V2.2.1 analyzer funnel).
const char *
v221RejectAlternatePocket( const rcsc::WorldModel & wm,
                           const V2TriangleContext & ctx,
                           const OffensiveMoveSetting * setting,
                           const int self_unum,
                           const rcsc::Vector2D & runner_pos,
                           const char * ideal_slot_name,
                           const rcsc::Vector2D & cand,
                           double & out_opp_dist,
                           bool & out_reduces_abs_y,
                           bool & out_improves_lane )
{
    out_opp_dist = -1.0;
    out_reduces_abs_y = false;
    out_improves_lane = false;

    if ( ! v22InsidePitchSoft( cand ) )
    {
        return "outside_pitch";
    }
    const double runner_target = runner_pos.dist( cand );
    if ( runner_target > setting->mAdvancedSupportV22PocketMaxAssignmentDistance + 1.0e-6 )
    {
        return "runner_target_too_far";
    }
    if ( runner_pos.dist( ctx.carrier_pos )
         > setting->mAdvancedSupportV22MaxRunnerCarrierDistance + 1.0e-6 )
    {
        return "runner_carrier_too_far";
    }
    if ( ! v22PreservesIdealSlotSemantics( ideal_slot_name, ctx.carrier_pos.y, cand ) )
    {
        return "slot_semantics_violation";
    }
    if ( ! cand.isValid() || ! v22SlotNotWing( cand ) || ! v2IsCentralOrHalfSpace( cand ) )
    {
        return "slot_semantics_violation";
    }
    if ( v2SlotOccupiedByTeammate( wm, self_unum, cand ) )
    {
        return "teammate_congestion";
    }
    out_opp_dist = v2NearestOpponentToPoint( wm, cand );
    if ( out_opp_dist < setting->mAdvancedSupportV22MinOpponentDistToSlot )
    {
        return "opponent_too_close";
    }
    if ( ! v21TargetStillOnside( wm, cand ) )
    {
        return "offside_risk";
    }
    out_reduces_abs_y
        = std::fabs( cand.y ) + 1.0e-6 < std::fabs( runner_pos.y );
    out_improves_lane = v22PocketImprovesSupportLane( runner_pos, cand );
    if ( ! out_reduces_abs_y && ! out_improves_lane )
    {
        return "other";
    }
    // Existing primary path has no separate "target_unsafe"; keep hook unused.
    (void)setting;
    return nullptr;
}

double
v2NearestTeammateToPoint( const rcsc::WorldModel & wm,
                          const int self_unum,
                          const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == self_unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        const double dist = tm->pos().dist( point );
        if ( best < 0.0 || dist < best )
        {
            best = dist;
        }
    }
    return best;
}

bool
v222ShouldLogWorldModelShadow()
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    return ga
        && ga->mEnableGameAnalysisLog
        && ga->mLogAdvancedSupportV222WorldModelShadow;
}

const char *
v222CarrierDetectionSource( const rcsc::WorldModel & wm,
                            const int carrier_unum )
{
    if ( wm.self().isKickable() && wm.self().unum() == carrier_unum )
    {
        return "self_kickable";
    }
    if ( wm.kickableTeammate()
         && wm.kickableTeammate()->unum() == carrier_unum )
    {
        return "kickable_teammate";
    }
    return "near_ball_possession";
}

void
v222WritePerceivedPlayer( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                          const rcsc::AbstractPlayerObject * p,
                          const char * side,
                          const rcsc::Vector2D & runner_pos,
                          const rcsc::Vector2D & carrier_pos,
                          const rcsc::Vector2D & candidate_target )
{
    if ( ! p || p->unum() < 1 )
    {
        return;
    }
    writer.StartObject();
    writer.Key( "side" );
    writer.String( side ? side : "" );
    writer.Key( "unum" );
    writer.Int( p->unum() );
    v2WriteVec2( writer, "position", p->pos() );
    v2WriteVec2( writer, "velocity", p->vel() );
    writer.Key( "body" );
    writer.Double( p->body().degree() );
    writer.Key( "player_type_id" );
    writer.Int( p->playerTypePtr() ? p->playerTypePtr()->id() : -1 );
    writer.Key( "posCount" );
    writer.Int( p->posCount() );
    writer.Key( "velCount" );
    writer.Int( p->velCount() );
    writer.Key( "bodyCount" );
    writer.Int( p->bodyCount() );
    writer.Key( "ghost" );
    writer.Bool( p->isGhost() );
    writer.Key( "goalie" );
    writer.Bool( p->goalie() );
    writer.Key( "tackling" );
    writer.Bool( p->isTackling() );
    const double kickable_area
        = p->playerTypePtr() ? p->playerTypePtr()->kickableArea() : 1.085;
    writer.Key( "kickable" );
    writer.Bool( p->distFromBall() <= kickable_area + 1.0e-6 );
    if ( p->seenPos().isValid() )
    {
        v2WriteVec2( writer, "seen_position", p->seenPos() );
    }
    if ( runner_pos.isValid() && p->pos().isValid() )
    {
        writer.Key( "dist_to_runner" );
        writer.Double( p->pos().dist( runner_pos ) );
    }
    if ( carrier_pos.isValid() && p->pos().isValid() )
    {
        writer.Key( "dist_to_carrier" );
        writer.Double( p->pos().dist( carrier_pos ) );
    }
    if ( candidate_target.isValid() && p->pos().isValid() )
    {
        writer.Key( "dist_to_candidate_target" );
        writer.Double( p->pos().dist( candidate_target ) );
    }
    writer.EndObject();
}

// Logging-only. Never mutates assignment / target_point / agent state.
void
v222LogWorldModelShadowEvent( const rcsc::WorldModel & wm,
                              const V2TriangleContext & ctx,
                              const OffensiveMoveSetting * setting,
                              const int self_unum,
                              const rcsc::Vector2D & runner_pos,
                              const char * ideal_slot_name,
                              const rcsc::Vector2D & ideal_target,
                              const V2Assignment & search,
                              const char * mode,
                              const bool assignment_created,
                              const bool behavior_applied,
                              const rcsc::Vector2D & assignment_target,
                              const bool hold_state_created )
{
    if ( ! v222ShouldLogWorldModelShadow() )
    {
        return;
    }

    const bool selected = search.pocket_search_selected_index >= 0;
    const bool p9_shadow_selectable
        = ( ctx.carrier_unum == 9 ) && selected;
    const rcsc::Vector2D selected_target
        = selected ? search.pocket_target : rcsc::Vector2D::INVALIDATED;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "v222_worldmodel_shadow" );
    writer.Key( "schema_version" );
    writer.String( "v222_wm_shadow_v1" );
    writer.Key( "mode" );
    writer.String( mode ? mode : "" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "stopped_cycle" );
    writer.Int( wm.time().stopped() );
    writer.Key( "self_unum" );
    writer.Int( self_unum );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    writer.Key( "side" );
    writer.String( wm.ourSide() == rcsc::LEFT ? "left" : "right" );
    writer.Key( "playmode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    int score_us = 0;
    int score_them = 0;
    gameAnalysisScores( wm, score_us, score_them );
    writer.Key( "score_us" );
    writer.Int( score_us );
    writer.Key( "score_them" );
    writer.Int( score_them );
    writer.Key( "support_version" );
    writer.String( V222_SUPPORT_VERSION );
    writer.Key( "p9_shadow_selectable" );
    writer.Bool( p9_shadow_selectable );

    // Self / runner
    writer.Key( "self" );
    writer.StartObject();
    v2WriteVec2( writer, "position", wm.self().pos() );
    v2WriteVec2( writer, "velocity", wm.self().vel() );
    writer.Key( "body" );
    writer.Double( wm.self().body().degree() );
    writer.Key( "neck" );
    writer.Double( wm.self().neck().degree() );
    writer.Key( "stamina" );
    writer.Double( wm.self().stamina() );
    writer.Key( "effort" );
    writer.Double( wm.self().effort() );
    writer.Key( "recovery" );
    writer.Double( wm.self().recovery() );
    writer.Key( "player_type_id" );
    writer.Int( wm.self().playerType().id() );
    writer.Key( "posCount" );
    writer.Int( 0 );
    writer.Key( "velCount" );
    writer.Int( 0 );
    writer.Key( "bodyCount" );
    writer.Int( 0 );
    writer.Key( "ghost" );
    writer.Bool( false );
    writer.Key( "tackling" );
    writer.Bool( wm.self().isTackling() );
    writer.Key( "kickable" );
    writer.Bool( wm.self().isKickable() );
    writer.Key( "dist_from_ball" );
    writer.Double( wm.self().distFromBall() );
    writer.EndObject();

    // Carrier (perceived)
    writer.Key( "carrier" );
    writer.StartObject();
    writer.Key( "unum" );
    writer.Int( ctx.carrier_unum );
    v2WriteVec2( writer, "position", ctx.carrier_pos );
    writer.Key( "detection_source" );
    writer.String( v222CarrierDetectionSource( wm, ctx.carrier_unum ) );
    const rcsc::AbstractPlayerObject * carrier_obj
        = ( ctx.carrier_unum == self_unum )
          ? static_cast< const rcsc::AbstractPlayerObject * >( &wm.self() )
          : wm.ourPlayer( ctx.carrier_unum );
    if ( carrier_obj && carrier_obj->unum() > 0 )
    {
        v2WriteVec2( writer, "velocity", carrier_obj->vel() );
        writer.Key( "body" );
        writer.Double( carrier_obj->body().degree() );
        writer.Key( "player_type_id" );
        writer.Int( carrier_obj->playerTypePtr()
                    ? carrier_obj->playerTypePtr()->id() : -1 );
        writer.Key( "posCount" );
        writer.Int( carrier_obj->posCount() );
        writer.Key( "velCount" );
        writer.Int( carrier_obj->velCount() );
        writer.Key( "bodyCount" );
        writer.Int( carrier_obj->bodyCount() );
        writer.Key( "ghost" );
        writer.Bool( carrier_obj->isGhost() );
        const double carrier_kickable
            = carrier_obj->playerTypePtr()
              ? carrier_obj->playerTypePtr()->kickableArea()
              : 1.085;
        writer.Key( "kickable" );
        writer.Bool( carrier_obj->distFromBall() <= carrier_kickable + 1.0e-6 );
    }
    writer.EndObject();

    // Ball
    writer.Key( "ball" );
    writer.StartObject();
    v2WriteVec2( writer, "position", wm.ball().pos() );
    v2WriteVec2( writer, "velocity", wm.ball().vel() );
    writer.Key( "posCount" );
    writer.Int( wm.ball().posCount() );
    writer.Key( "velCount" );
    writer.Int( wm.ball().velCount() );
    writer.Key( "inertia_points" );
    writer.StartArray();
    for ( int step = 1; step <= 5; ++step )
    {
        const rcsc::Vector2D ip = wm.ball().inertiaPoint( step );
        writer.StartObject();
        writer.Key( "step" );
        writer.Int( step );
        v2WriteVec2( writer, "pos", ip );
        writer.EndObject();
    }
    writer.EndArray();
    writer.Key( "teammateStep" );
    writer.Int( wm.interceptTable().teammateStep() );
    writer.Key( "opponentStep" );
    writer.Int( wm.interceptTable().opponentStep() );
    writer.Key( "selfStep" );
    writer.Int( wm.interceptTable().selfStep() );
    writer.EndObject();

    writer.Key( "teammates" );
    writer.StartArray();
    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == self_unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        v222WritePerceivedPlayer( writer, tm, "our", runner_pos,
                                  ctx.carrier_pos, selected_target );
    }
    writer.EndArray();

    writer.Key( "opponents" );
    writer.StartArray();
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        v222WritePerceivedPlayer( writer, opp, "their", runner_pos,
                                  ctx.carrier_pos, selected_target );
    }
    writer.EndArray();

    // Context
    writer.Key( "context" );
    writer.StartObject();
    writer.Key( "offsideLineX" );
    writer.Double( wm.offsideLineX() );
    writer.Key( "defenseLineX" );
    writer.Double( wm.ourDefenseLineX() );
    writer.Key( "pitch_half_length" );
    writer.Double( rcsc::ServerParam::i().pitchHalfLength() );
    writer.Key( "pitch_half_width" );
    writer.Double( rcsc::ServerParam::i().pitchHalfWidth() );
    writer.Key( "max_safe_x" );
    writer.Double( ctx.max_safe_x );
    writer.Key( "min_opponent_dist_to_slot" );
    writer.Double( setting
                   ? setting->mAdvancedSupportV22MinOpponentDistToSlot
                   : 3.0 );
    writer.Key( "pocket_max_assignment_distance" );
    writer.Double( setting
                   ? setting->mAdvancedSupportV22PocketMaxAssignmentDistance
                   : 8.0 );
    writer.Key( "max_runner_carrier_distance" );
    writer.Double( setting
                   ? setting->mAdvancedSupportV22MaxRunnerCarrierDistance
                   : 18.0 );
    writer.Key( "v222_max_candidates" );
    writer.Int( setting
                ? setting->mAdvancedSupportV222RegionPocketMaxCandidates
                : 15 );
    const rcsc::Vector2D home = Strategy::i().getPosition( self_unum );
    v2WriteVec2( writer, "home_position", home );
    writer.Key( "role_line" );
    writer.String( Strategy::i().tmLine( self_unum ) == PostLine::forward
                   ? "forward" : "other" );
    writer.Key( "player_post" );
    writer.Int( static_cast< int >( Strategy::i().tmPost( self_unum ) ) );
    writer.EndObject();

    // Decision trace
    writer.Key( "decision" );
    writer.StartObject();
    writer.Key( "ideal_slot" );
    writer.String( ideal_slot_name ? ideal_slot_name : "" );
    v2WriteVec2( writer, "ideal_target", ideal_target );
    writer.Key( "ideal_rejection_reason" );
    writer.String( search.ideal_slot_rejected_reason
                   ? search.ideal_slot_rejected_reason
                   : ( ideal_slot_name ? "target_too_far" : "" ) );
    writer.Key( "primary_pocket_rejection_reason" );
    writer.String( search.primary_pocket_rejected_reason
                   ? search.primary_pocket_rejected_reason : "" );
    writer.Key( "f15_parameters" );
    writer.StartObject();
    writer.Key( "radials" );
    writer.StartArray();
    for ( int i = 0; i < V222_REGION_RADIAL_COUNT; ++i )
    {
        writer.Double( V222_REGION_RADIALS[i] );
    }
    writer.EndArray();
    writer.Key( "angles_deg" );
    writer.StartArray();
    for ( int i = 0; i < V222_REGION_ANGLE_COUNT; ++i )
    {
        writer.Double( V222_REGION_ANGLES_DEG[i] );
    }
    writer.EndArray();
    writer.Key( "max_candidates" );
    writer.Int( setting
                ? setting->mAdvancedSupportV222RegionPocketMaxCandidates
                : 15 );
    writer.Key( "centering" );
    writer.String( "runner" );
    writer.Key( "selection" );
    writer.String( "first_valid" );
    writer.EndObject();

    const double dx = ideal_target.x - runner_pos.x;
    const double dy = ideal_target.y - runner_pos.y;
    const double base_len = std::sqrt( dx * dx + dy * dy );
    const double base_ang_deg
        = ( base_len < 1.0e-9 )
          ? 0.0
          : ( std::atan2( dy, dx ) * 180.0 / std::acos( -1.0 ) );
    writer.Key( "base_direction_deg" );
    writer.Double( base_ang_deg );

    writer.Key( "candidates" );
    writer.StartArray();
    for ( int i = 0; i < search.pocket_search_candidates_generated; ++i )
    {
        const V2Assignment::PocketSearchCandLog & c
            = search.pocket_search_cands[i];
        if ( ! c.used )
        {
            continue;
        }
        writer.StartObject();
        writer.Key( "index" );
        writer.Int( c.index );
        writer.Key( "radial" );
        writer.Double( c.radial );
        writer.Key( "angle_deg" );
        writer.Double( c.angle_deg );
        v2WriteVec2( writer, "target", c.pos );
        writer.Key( "slot_origin" );
        writer.String( ideal_slot_name ? ideal_slot_name : "" );
        writer.Key( "semantic_classification" );
        writer.String( "reachable_half_space_pocket" );
        writer.Key( "runner_target_distance" );
        writer.Double( c.runner_target_dist );
        writer.Key( "runner_carrier_distance" );
        writer.Double( runner_pos.dist( ctx.carrier_pos ) );
        writer.Key( "nearest_opponent" );
        writer.Double( c.nearest_opp );
        writer.Key( "nearest_teammate" );
        writer.Double( c.nearest_teammate );
        writer.Key( "offside_margin" );
        writer.Double( wm.offsideLineX()
                       - ( c.pos.isValid() ? c.pos.x : 0.0 ) );
        writer.Key( "first_failure" );
        writer.String( c.reject_reason ? c.reject_reason : "" );
        writer.Key( "all_violations" );
        writer.StartArray();
        if ( c.reject_reason )
        {
            writer.String( c.reject_reason );
        }
        writer.EndArray();
        writer.Key( "valid" );
        writer.Bool( c.valid );
        writer.EndObject();
    }
    writer.EndArray();

    writer.Key( "selected_index" );
    writer.Int( search.pocket_search_selected_index );
    if ( selected_target.isValid() )
    {
        v2WriteVec2( writer, "selected_target", selected_target );
    }
    writer.Key( "selected_valid" );
    writer.Bool( selected );
    writer.Key( "search_result" );
    writer.String( selected ? "selected" : "no_valid_candidate" );
    writer.Key( "shadow_would_select" );
    writer.Bool( selected );
    if ( selected_target.isValid() )
    {
        v2WriteVec2( writer, "shadow_target", selected_target );
    }

    writer.Key( "assignment_created" );
    writer.Bool( assignment_created );
    writer.Key( "behavior_applied" );
    writer.Bool( behavior_applied );
    writer.Key( "hold_state_created" );
    writer.Bool( hold_state_created );
    if ( assignment_target.isValid() )
    {
        v2WriteVec2( writer, "assignment_target", assignment_target );
        writer.Key( "selected_equals_assignment_target" );
        writer.Bool( selected_target.isValid()
                     && selected_target.dist( assignment_target ) < 1.0e-6 );
    }
    // Explicit neutrality markers for control_shadow.
    writer.Key( "target_point_unchanged" );
    writer.Bool( std::strcmp( mode, "control_shadow" ) == 0 );
    writer.Key( "movement_owner_unchanged" );
    writer.Bool( std::strcmp( mode, "control_shadow" ) == 0 );
    writer.EndObject(); // decision

    writer.EndObject();
    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

// Pure / read-only WorldModel: fills pocket_search_* fields only.
// Does NOT call v22AcceptReachablePocket / does NOT set assignment applied.
bool
v222EvaluateRegionAwarePocketSearch( const rcsc::WorldModel & wm,
                                     const V2TriangleContext & ctx,
                                     const OffensiveMoveSetting * setting,
                                     const int self_unum,
                                     const rcsc::Vector2D & runner_pos,
                                     const char * ideal_slot_name,
                                     const rcsc::Vector2D & ideal_target,
                                     V2Assignment & result )
{
    result.pocket_search_attempted = true;
    result.pocket_search_version = V222_SUPPORT_VERSION;

    if ( ! ideal_target.isValid() || ! runner_pos.isValid() || ! setting )
    {
        return false;
    }

    const double reach = setting->mAdvancedSupportV22PocketMaxAssignmentDistance;
    const int max_cands
        = std::min( setting->mAdvancedSupportV222RegionPocketMaxCandidates,
                    POCKET_SEARCH_CAND_CAP );

    const double dx = ideal_target.x - runner_pos.x;
    const double dy = ideal_target.y - runner_pos.y;
    const double base_len = std::sqrt( dx * dx + dy * dy );
    const double base_ang_rad
        = ( base_len < 1.0e-9 ) ? 0.0 : std::atan2( dy, dx );
    const double pi = std::acos( -1.0 );

    const double pitch_hx = rcsc::ServerParam::i().pitchHalfLength();
    const double pitch_hy = rcsc::ServerParam::i().pitchHalfWidth();

    for ( int ir = 0; ir < V222_REGION_RADIAL_COUNT; ++ir )
    {
        for ( int ia = 0; ia < V222_REGION_ANGLE_COUNT; ++ia )
        {
            if ( result.pocket_search_candidates_generated >= max_cands )
            {
                break;
            }

            const double radial = V222_REGION_RADIALS[ir];
            const double angle_deg = V222_REGION_ANGLES_DEG[ia];
            const int idx = result.pocket_search_candidates_generated;
            const double ang = base_ang_rad + angle_deg * ( pi / 180.0 );
            const double r = reach * radial;
            double cx = runner_pos.x + r * std::cos( ang );
            double cy = runner_pos.y + r * std::sin( ang );
            cx = v22Clamp( cx, -pitch_hx, ctx.max_safe_x );
            cy = v22Clamp( cy, -pitch_hy, pitch_hy );
            const rcsc::Vector2D cand( cx, cy );

            V2Assignment::PocketSearchCandLog & clog
                = result.pocket_search_cands[idx];
            clog.used = true;
            clog.index = idx;
            clog.angle_deg = angle_deg;
            clog.radial = radial;
            clog.pos = cand;
            clog.runner_target_dist = runner_pos.dist( cand );
            clog.dist_to_ideal = cand.dist( ideal_target );
            clog.nearest_teammate
                = v2NearestTeammateToPoint( wm, self_unum, cand );

            double opp_dist = -1.0;
            bool reduces = false;
            bool improves = false;
            const char * rej
                = v221RejectAlternatePocket( wm,
                                             ctx,
                                             setting,
                                             self_unum,
                                             runner_pos,
                                             ideal_slot_name,
                                             cand,
                                             opp_dist,
                                             reduces,
                                             improves );
            clog.nearest_opp = opp_dist;
            ++result.pocket_search_candidates_generated;
            ++result.pocket_search_candidates_tested_until_selection;

            if ( rej )
            {
                clog.valid = false;
                clog.reject_reason = rej;
                continue;
            }

            clog.valid = true;
            clog.reject_reason = nullptr;
            ++result.pocket_search_candidates_valid;

            // First-valid early stop (frozen generation order).
            result.pocket_search_selected_index = idx;
            result.pocket_search_selected_angle_deg = angle_deg;
            result.pocket_search_selected_radial = radial;
            result.pocket_search_dist_to_ideal = clog.dist_to_ideal;
            result.pocket_target = cand;
            result.pocket_distance = clog.runner_target_dist;
            result.pocket_reduces_abs_y = reduces;
            result.pocket_improves_support_lane = improves;
            result.pocket_rejected_reason = nullptr;
            return true;
        }
        if ( result.pocket_search_candidates_generated >= max_cands )
        {
            break;
        }
    }

    return false;
}

// V2.2.2: runner-centered region-aware pocket search (first-valid in frozen order).
bool
v222TryRegionAwarePocketSearch( const rcsc::WorldModel & wm,
                                const V2TriangleContext & ctx,
                                const OffensiveMoveSetting * setting,
                                const int self_unum,
                                const rcsc::Vector2D & runner_pos,
                                const char * ideal_slot_name,
                                const rcsc::Vector2D & ideal_target,
                                V2Assignment & result )
{
    const bool found
        = v222EvaluateRegionAwarePocketSearch( wm,
                                               ctx,
                                               setting,
                                               self_unum,
                                               runner_pos,
                                               ideal_slot_name,
                                               ideal_target,
                                               result );
    if ( found )
    {
        const int sel = result.pocket_search_selected_index;
        const double opp_dist
            = ( sel >= 0 && sel < POCKET_SEARCH_CAND_CAP )
              ? result.pocket_search_cands[sel].nearest_opp
              : -1.0;
        v22AcceptReachablePocket( result,
                                  result.pocket_target,
                                  opp_dist,
                                  "reachable_half_space_pocket",
                                  V222_SUPPORT_VERSION );
    }

    if ( v222ShouldLogWorldModelShadow() )
    {
        v222LogWorldModelShadowEvent( wm,
                                      ctx,
                                      setting,
                                      self_unum,
                                      runner_pos,
                                      ideal_slot_name,
                                      ideal_target,
                                      result,
                                      "experiment_applied",
                                      found,
                                      found,
                                      found ? result.pocket_target
                                            : rcsc::Vector2D::INVALIDATED,
                                      found );
    }
    return found;
}

bool
v22TryReachablePocket( const rcsc::WorldModel & wm,
                       const V2TriangleContext & ctx,
                       const OffensiveMoveSetting * setting,
                       const int self_unum,
                       const rcsc::Vector2D & runner_pos,
                       const char * ideal_slot_name,
                       const rcsc::Vector2D & ideal_target,
                       V2Assignment & result )
{
    if ( ! setting || ! setting->mAdvancedSupportV22EnableReachablePocket )
    {
        result.pocket_rejected_reason = "disabled";
        return false;
    }

    result.pocket_attempted = true;
    result.pocket_origin_slot = ideal_slot_name;

    const rcsc::Vector2D pocket
        = v22ComputePrimaryPocketPos( ctx, setting, runner_pos, ideal_slot_name );
    result.pocket_target = pocket;

    double primary_opp_dist = -1.0;
    const char * primary_reject
        = v22RejectPrimaryReachablePocket( wm,
                                           setting,
                                           self_unum,
                                           runner_pos,
                                           pocket,
                                           result,
                                           primary_opp_dist );
    if ( ! primary_reject )
    {
        v22AcceptReachablePocket( result,
                                  pocket,
                                  primary_opp_dist,
                                  "reachable_half_space_pocket",
                                  V22_SUPPORT_VERSION );
        return true;
    }

    result.pocket_rejected_reason = primary_reject;
    result.primary_pocket_rejected_reason = primary_reject;

    // Possession-randomized trial: evaluate F15 always; apply only if TREATMENT
    // after ledger ENROLLED fsync. Mutually exclusive with always-on V222 flag.
    if ( setting->mUseV222PossessionRandomizedTrial )
    {
        std::string fail_reason;
        if ( ! V222PossessionTrial::configOkOrFailClosed( fail_reason ) )
        {
            V222PossessionTrial::logTrialEvent( wm,
                                                "fail_closed",
                                                nullptr,
                                                false,
                                                false );
            return false;
        }

        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        const double ball_dist_p9
            = ( p9 && p9->pos().isValid() && wm.ball().posValid() )
              ? p9->pos().dist( wm.ball().pos() )
              : 1.0e9;
        double nearest_opp_ball = 1.0e9;
        for ( int u = 1; u <= 11; ++u )
        {
            const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
            if ( ! opp || ! opp->pos().isValid() || ! wm.ball().posValid() )
            {
                continue;
            }
            nearest_opp_ball = std::min( nearest_opp_ball,
                                         opp->pos().dist( wm.ball().pos() ) );
        }
        const bool ball_nearer_opp
            = wm.ball().posValid() && ( nearest_opp_ball + 1.0e-6 < ball_dist_p9 );
        const bool play_on = ( wm.gameMode().type() == rcsc::GameMode::PlayOn );
        const bool time_over = ( wm.gameMode().type() == rcsc::GameMode::TimeOver );
        const bool half_boundary
            = ( wm.gameMode().type() == rcsc::GameMode::BeforeKickOff
                && wm.time().stopped() > 0 );
        const bool restart = ! play_on && ! time_over;

        V222PossessionTrial::onCycle( wm,
                                      play_on,
                                      ball_dist_p9,
                                      ball_nearer_opp,
                                      ctx.carrier_unum,
                                      half_boundary,
                                      time_over,
                                      restart );

        V2Assignment trial_search;
        trial_search.ideal_slot = ideal_slot_name;
        trial_search.ideal_slot_rejected_reason = result.ideal_slot_rejected_reason
            ? result.ideal_slot_rejected_reason
            : "target_too_far";
        trial_search.primary_pocket_rejected_reason = primary_reject;
        trial_search.pocket_origin_slot = ideal_slot_name;
        trial_search.pocket_attempted = true;
        trial_search.pocket_target = result.pocket_target;
        const bool found
            = v222EvaluateRegionAwarePocketSearch( wm,
                                                   ctx,
                                                   setting,
                                                   self_unum,
                                                   runner_pos,
                                                   ideal_slot_name,
                                                   ideal_target,
                                                   trial_search );

        const bool p9_selectable
            = found
              && ctx.carrier_unum == 9
              && play_on
              && trial_search.pocket_search_selected_index >= 0;

        if ( p9_selectable && V222PossessionTrial::canEnroll() )
        {
            const V222PossessionTrial::EnrollResult er
                = V222PossessionTrial::tryEnroll( wm,
                                                  self_unum,
                                                  trial_search.pocket_target );
            if ( er.failed_closed )
            {
                V222PossessionTrial::logTrialEvent( wm,
                                                    "enroll_fail_closed",
                                                    &er,
                                                    false,
                                                    false );
                return false;
            }
            if ( er.enrolled || er.already_enrolled_same_possession )
            {
                const bool treat
                    = ( er.assigned_arm == "TREATMENT_APPLY" );
                if ( treat )
                {
                    const int sel = trial_search.pocket_search_selected_index;
                    const double opp_dist
                        = ( sel >= 0 && sel < POCKET_SEARCH_CAND_CAP )
                          ? trial_search.pocket_search_cands[sel].nearest_opp
                          : -1.0;
                    // Copy search fields onto result then accept.
                    result = trial_search;
                    v22AcceptReachablePocket( result,
                                              trial_search.pocket_target,
                                              opp_dist,
                                              "reachable_half_space_pocket",
                                              V222_SUPPORT_VERSION );
                    V222PossessionTrial::markActualAction( "APPLY_ASSIGNMENT",
                                                           "COMPLIANT",
                                                           "" );
                    V222PossessionTrial::logTrialEvent( wm,
                                                        "treatment_apply",
                                                        &er,
                                                        true,
                                                        true );
                    if ( v222ShouldLogWorldModelShadow() )
                    {
                        v222LogWorldModelShadowEvent( wm,
                                                      ctx,
                                                      setting,
                                                      self_unum,
                                                      runner_pos,
                                                      ideal_slot_name,
                                                      ideal_target,
                                                      result,
                                                      "experiment_applied",
                                                      true,
                                                      true,
                                                      result.pocket_target,
                                                      true );
                    }
                    return true;
                }

                // CONTROL_SHADOW: log only; zero mutation.
                V222PossessionTrial::markActualAction( "SHADOW_ONLY",
                                                       "COMPLIANT",
                                                       "" );
                V222PossessionTrial::logTrialEvent( wm,
                                                    "control_shadow",
                                                    &er,
                                                    false,
                                                    false );
                if ( v222ShouldLogWorldModelShadow()
                     || V222PossessionTrial::loggingEnabled() )
                {
                    v222LogWorldModelShadowEvent( wm,
                                                  ctx,
                                                  setting,
                                                  self_unum,
                                                  runner_pos,
                                                  ideal_slot_name,
                                                  ideal_target,
                                                  trial_search,
                                                  "control_shadow",
                                                  false,
                                                  false,
                                                  rcsc::Vector2D::INVALIDATED,
                                                  false );
                }
                return false;
            }
        }
        else if ( p9_selectable )
        {
            V222PossessionTrial::logTrialEvent( wm,
                                                "eligible_but_not_enrollable",
                                                nullptr,
                                                false,
                                                false );
        }
        return false;
    }

    // V2.2.2 region-aware search (runner-centered). Mutually preferred over V2.2.1.
    if ( setting->mUseAdvancedOffensiveSupportV222RegionPocket )
    {
        return v222TryRegionAwarePocketSearch( wm,
                                               ctx,
                                               setting,
                                               self_unum,
                                               runner_pos,
                                               ideal_slot_name,
                                               ideal_target,
                                               result );
    }

    // Control shadow: evaluate F15 offline without applying assignment.
    // Must not mutate result.target / pocket_selected / applied state.
    if ( v222ShouldLogWorldModelShadow() )
    {
        V2Assignment shadow;
        shadow.ideal_slot = ideal_slot_name;
        shadow.ideal_slot_rejected_reason = result.ideal_slot_rejected_reason
            ? result.ideal_slot_rejected_reason
            : "target_too_far";
        shadow.primary_pocket_rejected_reason = primary_reject;
        shadow.pocket_origin_slot = ideal_slot_name;
        shadow.pocket_attempted = true;
        shadow.pocket_target = result.pocket_target;
        (void)v222EvaluateRegionAwarePocketSearch( wm,
                                                   ctx,
                                                   setting,
                                                   self_unum,
                                                   runner_pos,
                                                   ideal_slot_name,
                                                   ideal_target,
                                                   shadow );
        v222LogWorldModelShadowEvent( wm,
                                      ctx,
                                      setting,
                                      self_unum,
                                      runner_pos,
                                      ideal_slot_name,
                                      ideal_target,
                                      shadow,
                                      "control_shadow",
                                      /*assignment_created=*/false,
                                      /*behavior_applied=*/false,
                                      rcsc::Vector2D::INVALIDATED,
                                      /*hold_state_created=*/false );
    }

    // Flag-false: identical stop after primary rejection (V2.2+pocket control).
    if ( ! setting->mUseAdvancedOffensiveSupportV221PocketSearch )
    {
        return false;
    }

    result.pocket_search_attempted = true;
    result.pocket_search_version = V221_SUPPORT_VERSION;
    const rcsc::Vector2D primary_offset( pocket.x - runner_pos.x,
                                         pocket.y - runner_pos.y );
    const int max_cands
        = std::min( setting->mAdvancedSupportV221PocketSearchMaxCandidates,
                    V221_POCKET_CAND_CAP );

    int best_index = -1;
    double best_dist_ideal = 1.0e9;
    double best_runner_dist = 1.0e9;
    rcsc::Vector2D best_pos = rcsc::Vector2D::INVALIDATED;
    double best_opp = -1.0;
    double best_angle = 0.0;
    double best_radial = 0.0;
    bool best_reduces = false;
    bool best_improves = false;

    for ( int ir = 0; ir < V221_POCKET_RADIAL_COUNT; ++ir )
    {
        for ( int ia = 0; ia < V221_POCKET_ANGLE_COUNT; ++ia )
        {
            const double radial = V221_POCKET_RADIALS[ir];
            const double angle_deg = V221_POCKET_ANGLES_DEG[ia];
            // Skip exact primary (already evaluated).
            if ( std::fabs( radial - 1.0 ) < 1.0e-12
                 && std::fabs( angle_deg ) < 1.0e-12 )
            {
                continue;
            }
            if ( result.pocket_search_candidates_generated >= max_cands )
            {
                break;
            }

            const int idx = result.pocket_search_candidates_generated;
            rcsc::Vector2D cand
                = runner_pos + v221RotateScaleOffset( primary_offset,
                                                      angle_deg,
                                                      radial );
            // Preserve existing advance ceiling relative to runner / max_safe_x.
            cand = rcsc::Vector2D( v22Clamp( cand.x, runner_pos.x, ctx.max_safe_x ),
                                   cand.y );

            V2Assignment::PocketSearchCandLog & clog
                = result.pocket_search_cands[idx];
            clog.used = true;
            clog.index = idx;
            clog.angle_deg = angle_deg;
            clog.radial = radial;
            clog.pos = cand;
            clog.runner_target_dist = runner_pos.dist( cand );
            clog.dist_to_ideal
                = ( ideal_target.isValid()
                    ? cand.dist( ideal_target )
                    : -1.0 );
            clog.nearest_teammate
                = v2NearestTeammateToPoint( wm, self_unum, cand );

            double opp_dist = -1.0;
            bool reduces = false;
            bool improves = false;
            const char * rej
                = v221RejectAlternatePocket( wm,
                                             ctx,
                                             setting,
                                             self_unum,
                                             runner_pos,
                                             ideal_slot_name,
                                             cand,
                                             opp_dist,
                                             reduces,
                                             improves );
            clog.nearest_opp = opp_dist;
            ++result.pocket_search_candidates_generated;

            if ( rej )
            {
                clog.valid = false;
                clog.reject_reason = rej;
                continue;
            }

            clog.valid = true;
            clog.reject_reason = nullptr;
            ++result.pocket_search_candidates_valid;

            const double dist_ideal
                = ( ideal_target.isValid()
                    ? cand.dist( ideal_target )
                    : runner_pos.dist( cand ) );
            const double runner_dist = runner_pos.dist( cand );
            const bool better
                = ( best_index < 0 )
                || ( dist_ideal < best_dist_ideal - 1.0e-9 )
                || ( std::fabs( dist_ideal - best_dist_ideal ) <= 1.0e-9
                     && runner_dist < best_runner_dist - 1.0e-9 )
                || ( std::fabs( dist_ideal - best_dist_ideal ) <= 1.0e-9
                     && std::fabs( runner_dist - best_runner_dist ) <= 1.0e-9
                     && idx < best_index );
            if ( better )
            {
                best_index = idx;
                best_dist_ideal = dist_ideal;
                best_runner_dist = runner_dist;
                best_pos = cand;
                best_opp = opp_dist;
                best_angle = angle_deg;
                best_radial = radial;
                best_reduces = reduces;
                best_improves = improves;
            }
        }
        if ( result.pocket_search_candidates_generated >= max_cands )
        {
            break;
        }
    }

    result.pocket_search_candidates_tested_until_selection
        = result.pocket_search_candidates_generated;

    if ( best_index < 0 || ! best_pos.isValid() )
    {
        return false;
    }

    result.pocket_search_selected_index = best_index;
    result.pocket_search_selected_angle_deg = best_angle;
    result.pocket_search_selected_radial = best_radial;
    result.pocket_search_dist_to_ideal = best_dist_ideal;
    result.pocket_target = best_pos;
    result.pocket_distance = best_runner_dist;
    result.pocket_reduces_abs_y = best_reduces;
    result.pocket_improves_support_lane = best_improves;
    result.pocket_rejected_reason = nullptr;
    v22AcceptReachablePocket( result,
                              best_pos,
                              best_opp,
                              "reachable_half_space_pocket",
                              V221_SUPPORT_VERSION );
    return true;
}

bool
v22ShouldLogSupportEvent( const OffensiveMoveSetting * setting,
                          const V2Assignment & result )
{
    if ( result.applied
         || result.assignment_created
         || result.assignment_active
         || result.assignment_released )
    {
        return true;
    }
    if ( result.pocket_attempted )
    {
        return true;
    }
    if ( result.skip_reason
         && std::strcmp( result.skip_reason, "runner_too_far_from_carrier" ) == 0 )
    {
        return false;
    }
    if ( Setting::i()->mGameAnalysis
         && Setting::i()->mGameAnalysis->mGameAnalysisLogFullMode )
    {
        return true;
    }
    if ( result.ideal_slot_rejected_reason
         && result.ideal_slot_rejected_reason[0] != '\0'
         && setting
         && setting->mAdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate )
    {
        return result.pocket_attempted;
    }
    return false;
}

V2TriangleContext
v22AnalyzeContext( const rcsc::WorldModel & wm )
{
    V2TriangleContext ctx;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting || ! setting->mUseAdvancedOffensiveSupportV22 )
    {
        ctx.skip_reason = "disabled";
        return ctx;
    }
    ctx.enabled = true;
    ctx.small_forward_margin = setting->mAdvancedSupportV22SmallForwardMargin;
    ctx.forward_offset = setting->mAdvancedSupportV22ForwardOffset;

    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        ctx.skip_reason = "not_play_on";
        return ctx;
    }

    const V2SupportCarrier carrier = v2DetectCarrier( wm );
    if ( ! carrier.valid || ! carrier.pos.isValid() )
    {
        ctx.skip_reason = "no_likely_possession";
        return ctx;
    }

    ctx.likely_possession = true;
    ctx.carrier_unum = carrier.unum;
    ctx.carrier_pos = carrier.pos;
    ctx.carrier_lane = gameAnalysisAttackLaneFromPos( carrier.pos );

    if ( ! v22CarrierAdvancedOrProgressing( wm,
                                            carrier.pos,
                                            setting->mAdvancedSupportV22CarrierMinX ) )
    {
        ctx.skip_reason = "carrier_not_advanced";
        return ctx;
    }

    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == carrier.unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }

        const double x_diff = tm->pos().x - carrier.pos.x;
        const double pass_dist = tm->pos().dist( carrier.pos );
        const double opp_dist = v2NearestOpponentToPoint( wm, tm->pos() );
        const bool ahead = x_diff > 1.0;
        const bool central = v2IsCentralOrHalfSpace( tm->pos() );

        if ( ahead && central )
        {
            ++ctx.central_ahead_options;
        }
        if ( ahead
             && central
             && pass_dist <= V2_SUPPORT_SAFE_FORWARD_PASS_MAX_DIST
             && opp_dist >= V2_SUPPORT_SAFE_FORWARD_OPP_DIST )
        {
            ++ctx.safe_forward_options;
        }
        if ( x_diff < -1.0
             && pass_dist <= V2_SUPPORT_SAFE_FORWARD_PASS_MAX_DIST
             && opp_dist >= V2_SUPPORT_SAFE_BACKWARD_OPP_DIST )
        {
            ++ctx.backward_options;
        }
    }

    if ( ctx.safe_forward_options >= V22_MIN_SAFE_FORWARD_OPTIONS
         && ctx.central_ahead_options > V22_MAX_CENTRAL_AHEAD_OPTIONS )
    {
        ctx.skip_reason = "support_already_sufficient";
        return ctx;
    }

    ctx.max_safe_x = std::min( setting->mAdvancedSupportV22MaxSafeX,
                               carrier.pos.x + setting->mAdvancedSupportV22ForwardOffset );
    if ( rcsc::ServerParam::i().useOffside() )
    {
        ctx.max_safe_x = std::min( ctx.max_safe_x, wm.offsideLineX() - 1.0 );
    }
    if ( ctx.max_safe_x <= carrier.pos.x + setting->mAdvancedSupportV22SmallForwardMargin )
    {
        ctx.skip_reason = "no_safe_ahead_slot";
        return ctx;
    }

    ctx.selected_support_players
        = v22SupportPlayers( wm,
                             carrier.unum,
                             setting->mAdvancedSupportV22UseThirdRunner );
    ctx.eligible_forward_count = static_cast< int >( ctx.selected_support_players.size() );
    if ( ctx.selected_support_players.empty() )
    {
        ctx.skip_reason = "no_support_runners";
        return ctx;
    }

    const std::vector< V22SlotCandidate > preview
        = v22BuildIdealSlotCandidates( ctx, setting );
    for ( std::size_t i = 0; i < preview.size(); ++i )
    {
        if ( ! preview[i].ideal_ahead )
        {
            continue;
        }
        ctx.slots_assigned.push_back( preview[i].name );
        const double opp_dist = v2NearestOpponentToPoint( wm, preview[i].pos );
        if ( opp_dist >= setting->mAdvancedSupportV22MinOpponentDistToSlot )
        {
            ++ctx.num_safe_ahead_slots;
        }
    }

    ctx.trigger = true;
    if ( ctx.safe_forward_options < V22_MIN_SAFE_FORWARD_OPTIONS
         && ctx.central_ahead_options <= V22_MAX_CENTRAL_AHEAD_OPTIONS )
    {
        ctx.reason = "low_forward_and_central_support";
    }
    else if ( ctx.safe_forward_options < V22_MIN_SAFE_FORWARD_OPTIONS )
    {
        ctx.reason = "low_forward_support";
    }
    else
    {
        ctx.reason = "low_central_support";
    }
    return ctx;
}

V2Assignment
v22EvaluateAssignment( const rcsc::WorldModel & wm,
                       const V2TriangleContext & ctx,
                       const rcsc::Vector2D & old_target )
{
    V2Assignment result;
    result.support_version = V22_SUPPORT_VERSION;
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    const int self_unum = wm.self().unum();
    const rcsc::Vector2D self_pos = wm.self().pos();

    if ( ! ctx.trigger )
    {
        result.skip_reason = ctx.skip_reason;
        return result;
    }
    if ( self_unum != 10 && self_unum != 11
         && ! ( setting && setting->mAdvancedSupportV22UseThirdRunner
                && v2IsForwardSupportCandidate( self_unum ) ) )
    {
        result.skip_reason = "not_target_forward";
        return result;
    }
    if ( self_unum == ctx.carrier_unum )
    {
        result.skip_reason = "carrier_is_forward";
        return result;
    }
    if ( wm.self().isKickable() )
    {
        result.skip_reason = "self_kickable";
        return result;
    }
    if ( Strategy::i().tmLine( self_unum ) != PostLine::forward )
    {
        result.skip_reason = "not_forward_role";
        return result;
    }
    if ( v22InDefensiveEmergency( wm ) )
    {
        result.skip_reason = "defensive_emergency";
        return result;
    }

    bool selected_runner = false;
    for ( std::size_t i = 0; i < ctx.selected_support_players.size(); ++i )
    {
        if ( ctx.selected_support_players[i] == self_unum )
        {
            selected_runner = true;
            break;
        }
    }
    if ( ! selected_runner )
    {
        result.skip_reason = "not_selected_runner";
        return result;
    }

    result.runner_carrier_distance = self_pos.dist( ctx.carrier_pos );
    if ( result.runner_carrier_distance
         > setting->mAdvancedSupportV22MaxRunnerCarrierDistance + 1.0e-6 )
    {
        result.runner_too_far_from_carrier = true;
        result.skip_reason = "runner_too_far_from_carrier";
        return result;
    }

    result.candidate = true;
    result.target = old_target;
    result.max_assignment_distance = setting->mAdvancedSupportV22MaxAssignmentDistance;

    const std::vector< V22SlotCandidate > candidates
        = v22BuildIdealSlotCandidates( ctx, setting );

    const char * best_ideal_name = nullptr;
    rcsc::Vector2D best_ideal_pos = rcsc::Vector2D::INVALIDATED;
    double best_ideal_dist = 1.0e9;
    for ( std::size_t i = 0; i < candidates.size(); ++i )
    {
        if ( ! candidates[i].ideal_ahead || ! candidates[i].pos.isValid() )
        {
            continue;
        }
        const double dist = self_pos.dist( candidates[i].pos );
        if ( dist < best_ideal_dist )
        {
            best_ideal_dist = dist;
            best_ideal_name = candidates[i].name;
            best_ideal_pos = candidates[i].pos;
        }
    }
    result.ideal_slot = best_ideal_name;

    const char * chosen_name = nullptr;
    rcsc::Vector2D chosen_pos = rcsc::Vector2D::INVALIDATED;
    double chosen_dist = 1.0e9;

    for ( std::size_t i = 0; i < candidates.size(); ++i )
    {
        const V22SlotCandidate & cand = candidates[i];
        if ( ! cand.pos.isValid() || ! v22SlotNotWing( cand.pos ) )
        {
            continue;
        }
        if ( ! v2IsCentralOrHalfSpace( cand.pos ) )
        {
            continue;
        }

        const double dist = self_pos.dist( cand.pos );
        if ( dist > setting->mAdvancedSupportV22MaxAssignmentDistance + 1.0e-6 )
        {
            continue;
        }
        if ( v2SlotOccupiedByTeammate( wm, self_unum, cand.pos ) )
        {
            continue;
        }
        const double opp_dist = v2NearestOpponentToPoint( wm, cand.pos );
        if ( opp_dist < setting->mAdvancedSupportV22MinOpponentDistToSlot )
        {
            continue;
        }
        if ( ! v21TargetStillOnside( wm, cand.pos ) )
        {
            continue;
        }
        if ( ! v22ImprovesSupportPosition( self_pos, cand.pos, ctx.carrier_pos ) )
        {
            continue;
        }

        if ( dist < chosen_dist - 1.0e-6 )
        {
            chosen_dist = dist;
            chosen_name = cand.name;
            chosen_pos = cand.pos;
        }
    }

    const bool ideal_too_far
        = best_ideal_name
        && best_ideal_dist > setting->mAdvancedSupportV22MaxAssignmentDistance + 1.0e-6;

    if ( ! chosen_pos.isValid() && ideal_too_far )
    {
        result.ideal_slot_rejected_reason = "target_too_far";
        result.target_too_far = true;
        if ( v22TryReachablePocket( wm,
                                    ctx,
                                    setting,
                                    self_unum,
                                    self_pos,
                                    best_ideal_name,
                                    best_ideal_pos,
                                    result ) )
        {
            chosen_pos = result.target;
            chosen_name = result.support_slot;
            chosen_dist = result.distance_to_assigned_target;
        }
    }

    if ( ! chosen_pos.isValid() )
    {
        result.skip_reason = "no_reachable_slot";
        return result;
    }

    if ( best_ideal_name
         && chosen_name
         && std::strcmp( best_ideal_name, chosen_name ) != 0
         && ideal_too_far )
    {
        result.ideal_slot_rejected_reason = "target_too_far";
    }

    if ( result.pocket_selected )
    {
        result.support_slot = chosen_name;
        result.selected_slot = chosen_name;
    }
    else
    {
        result.support_slot = chosen_name;
        result.selected_slot = chosen_name;
        result.target = chosen_pos;
        result.distance_to_assigned_target = chosen_dist;
        result.nearest_opp_to_target = v2NearestOpponentToPoint( wm, chosen_pos );
        result.slot_safe = true;
        result.target_safe = true;
        result.target_still_safe = true;
        result.target_onside = v21TargetStillOnside( wm, chosen_pos );
        result.target_still_onside = result.target_onside;
        result.target_is_reachable = true;
        result.target_is_ahead_of_carrier
            = chosen_pos.x > ctx.carrier_pos.x + setting->mAdvancedSupportV22SmallForwardMargin - 1.0e-6;
        result.target_is_half_space_or_center = v2IsCentralOrHalfSpace( chosen_pos );
    }
    result.hold_cycles = std::max( 0, setting->mAdvancedSupportV22HoldCycles );
    result.hold_cycle_index = 0;
    result.applied = true;
    result.assignment_created = true;
    result.assignment_active = true;
    result.overrode_unmark = true;
    result.overrode_scape = true;
    return result;
}

void
v22LogSupportEvent( const rcsc::WorldModel & wm,
                    const V2TriangleContext & ctx,
                    const rcsc::Vector2D & old_target,
                    const V2Assignment & result )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! v22ShouldLogSupportEvent( setting, result ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_offensive_support" );
    writer.Key( "support_version" );
    writer.String( result.support_version );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    v2WriteVec2( writer, "carrier_pos", ctx.carrier_pos );
    v2WriteVec2( writer, "player_pos", wm.self().pos() );
    writer.Key( "selected_slot" );
    writer.String( result.selected_slot && result.selected_slot[0] != '\0'
                   ? result.selected_slot
                   : ( result.support_slot ? result.support_slot : "unknown" ) );
    writer.Key( "ideal_slot" );
    writer.String( result.ideal_slot && result.ideal_slot[0] != '\0'
                   ? result.ideal_slot
                   : "none" );
    if ( result.ideal_slot_rejected_reason && result.ideal_slot_rejected_reason[0] != '\0' )
    {
        writer.Key( "ideal_slot_rejected_reason" );
        writer.String( result.ideal_slot_rejected_reason );
    }
    writer.Key( "pocket_attempted" );
    writer.Bool( result.pocket_attempted );
    writer.Key( "pocket_selected" );
    writer.Bool( result.pocket_selected );
    if ( result.pocket_rejected_reason && result.pocket_rejected_reason[0] != '\0' )
    {
        writer.Key( "pocket_rejected_reason" );
        writer.String( result.pocket_rejected_reason );
    }
    if ( result.primary_pocket_rejected_reason
         && result.primary_pocket_rejected_reason[0] != '\0' )
    {
        writer.Key( "primary_pocket_rejected_reason" );
        writer.String( result.primary_pocket_rejected_reason );
    }
    writer.Key( "runner_carrier_distance" );
    writer.Double( result.runner_carrier_distance );
    writer.Key( "runner_too_far_from_carrier" );
    writer.Bool( result.runner_too_far_from_carrier );
    if ( result.pocket_target.isValid() )
    {
        v2WriteVec2( writer, "pocket_target", result.pocket_target );
    }
    if ( result.pocket_distance >= 0.0 )
    {
        writer.Key( "pocket_distance" );
        writer.Double( result.pocket_distance );
    }
    writer.Key( "pocket_reduces_abs_y" );
    writer.Bool( result.pocket_reduces_abs_y );
    writer.Key( "pocket_improves_support_lane" );
    writer.Bool( result.pocket_improves_support_lane );
    if ( result.pocket_search_attempted )
    {
        writer.Key( "pocket_origin_slot" );
        writer.String( result.pocket_origin_slot && result.pocket_origin_slot[0] != '\0'
                       ? result.pocket_origin_slot
                       : "none" );
        writer.Key( "search_version" );
        writer.String( result.pocket_search_version && result.pocket_search_version[0] != '\0'
                       ? result.pocket_search_version
                       : "unknown" );
        writer.Key( "pocket_search_version" );
        writer.String( result.pocket_search_version && result.pocket_search_version[0] != '\0'
                       ? result.pocket_search_version
                       : "unknown" );
        writer.Key( "pocket_search_attempted" );
        writer.Bool( true );
        writer.Key( "pocket_search_candidates_generated" );
        writer.Int( result.pocket_search_candidates_generated );
        writer.Key( "pocket_search_candidates_valid" );
        writer.Int( result.pocket_search_candidates_valid );
        writer.Key( "pocket_search_selected_index" );
        writer.Int( result.pocket_search_selected_index );
        writer.Key( "pocket_search_selected_angle_deg" );
        writer.Double( result.pocket_search_selected_angle_deg );
        writer.Key( "pocket_search_selected_radial" );
        writer.Double( result.pocket_search_selected_radial );
        writer.Key( "pocket_search_dist_to_ideal" );
        writer.Double( result.pocket_search_dist_to_ideal );
        writer.Key( "pocket_search_candidates_tested_until_selection" );
        writer.Int( result.pocket_search_candidates_tested_until_selection );
        writer.Key( "pocket_search_result" );
        writer.String( result.pocket_search_selected_index >= 0
                       ? "selected"
                       : "no_valid_candidate" );
        writer.Key( "pocket_search_candidates" );
        writer.StartArray();
        for ( int i = 0; i < POCKET_SEARCH_CAND_CAP; ++i )
        {
            const V2Assignment::PocketSearchCandLog & c
                = result.pocket_search_cands[i];
            if ( ! c.used )
            {
                continue;
            }
            writer.StartObject();
            writer.Key( "index" );
            writer.Int( c.index );
            writer.Key( "angle_deg" );
            writer.Double( c.angle_deg );
            writer.Key( "radial" );
            writer.Double( c.radial );
            writer.Key( "radial_fraction" );
            writer.Double( c.radial );
            writer.Key( "angular_offset" );
            writer.Double( c.angle_deg );
            writer.Key( "valid" );
            writer.Bool( c.valid );
            if ( c.reject_reason && c.reject_reason[0] != '\0' )
            {
                writer.Key( "reject_reason" );
                writer.String( c.reject_reason );
                writer.Key( "first_failure" );
                writer.String( c.reject_reason );
            }
            writer.Key( "dist_to_ideal" );
            writer.Double( c.dist_to_ideal );
            writer.Key( "ideal_distance" );
            writer.Double( c.dist_to_ideal );
            writer.Key( "runner_target_dist" );
            writer.Double( c.runner_target_dist );
            writer.Key( "runner_distance" );
            writer.Double( c.runner_target_dist );
            writer.Key( "nearest_opp" );
            writer.Double( c.nearest_opp );
            writer.Key( "opponent_nearest_distance" );
            writer.Double( c.nearest_opp );
            writer.Key( "nearest_teammate" );
            writer.Double( c.nearest_teammate );
            writer.Key( "teammate_nearest_distance" );
            writer.Double( c.nearest_teammate );
            if ( c.pos.isValid() )
            {
                v2WriteVec2( writer, "pos", c.pos );
                v2WriteVec2( writer, "target", c.pos );
            }
            writer.Key( "origin_slot" );
            writer.String( result.pocket_origin_slot && result.pocket_origin_slot[0] != '\0'
                           ? result.pocket_origin_slot
                           : "none" );
            writer.EndObject();
        }
        writer.EndArray();
    }
    v2WriteVec2( writer, "assigned_target",
                 result.target.isValid() ? result.target : old_target );
    writer.Key( "distance_to_target_at_assignment" );
    writer.Double( result.distance_to_assigned_target );
    writer.Key( "max_assignment_distance" );
    writer.Double( result.max_assignment_distance );
    writer.Key( "target_is_ahead_of_carrier" );
    writer.Bool( result.target_is_ahead_of_carrier );
    writer.Key( "target_is_half_space_or_center" );
    writer.Bool( result.target_is_half_space_or_center );
    writer.Key( "target_is_reachable" );
    writer.Bool( result.target_is_reachable );
    writer.Key( "target_safe" );
    writer.Bool( result.target_safe );
    writer.Key( "target_onside" );
    writer.Bool( result.target_onside );
    writer.Key( "assignment_created" );
    writer.Bool( result.assignment_created );
    writer.Key( "assignment_active" );
    writer.Bool( result.assignment_active );
    writer.Key( "assignment_released" );
    writer.Bool( result.assignment_released );
    if ( result.release_reason && result.release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( result.release_reason );
    }
    writer.Key( "hold_cycle_index" );
    writer.Int( result.hold_cycle_index );
    writer.Key( "overrode_unmark" );
    writer.Bool( result.overrode_unmark );
    writer.Key( "overrode_scape" );
    writer.Bool( result.overrode_scape );
    writer.Key( "distance_to_assigned_target" );
    writer.Double( result.distance_to_assigned_target );
    writer.Key( "target_too_far" );
    writer.Bool( result.target_too_far );
    if ( result.skip_reason && result.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( result.skip_reason );
    }
    writer.Key( "applied" );
    writer.Bool( result.applied );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

void
v22LogSummaryEvent( const rcsc::WorldModel & wm,
                    const V2TriangleContext & ctx )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_offensive_support_summary" );
    writer.Key( "support_version" );
    writer.String( V22_SUPPORT_VERSION );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "carrier_unum" );
    writer.Int( ctx.carrier_unum );
    v2WriteVec2( writer, "carrier_pos", ctx.carrier_pos );
    writer.Key( "selected_support_players" );
    writer.StartArray();
    for ( std::size_t i = 0; i < ctx.selected_support_players.size(); ++i )
    {
        writer.Int( ctx.selected_support_players[i] );
    }
    writer.EndArray();
    writer.Key( "slots_assigned" );
    writer.StartArray();
    for ( std::size_t i = 0; i < ctx.slots_assigned.size(); ++i )
    {
        writer.String( ctx.slots_assigned[i].c_str() );
    }
    writer.EndArray();
    writer.Key( "eligible_forward_count" );
    writer.Int( ctx.eligible_forward_count );
    writer.Key( "num_safe_ahead_slots" );
    writer.Int( ctx.num_safe_ahead_slots );
    writer.Key( "triangle_triggered" );
    writer.Bool( ctx.trigger );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

}

bool is_anti_offense(const WorldModel &wm) {
    std::vector<double> oppx;
    for (int i = 1; i <= 11; i++) {
        const AbstractPlayerObject *opp = wm.theirPlayer(i);
        if (opp == NULL || opp->unum() < 1)
            continue;
        oppx.push_back(opp->pos().x);
    }
    int size = oppx.size();
    for (int i = 0; i < size; i++) {
        for (int j = i; j < size; j++) {
            if (oppx[i] > oppx[j]) {
                double tmp = oppx[i];
                oppx[i] = oppx[j];
                oppx[j] = tmp;
            }
        }
    }
    int number_in_off = std::min(6, size);
    double sum_x = 0;
    for (int i = 0; i < number_in_off; i++) {
        sum_x += oppx[i];
    }
    double avg_x = sum_x / (double) number_in_off;
    Vector2D ball_pos = wm.ball().pos();
    if (avg_x < ball_pos.x - 25)
        return true;
    return false;
}


bool pimentao_verde_offensive_move::execute(rcsc::PlayerAgent *agent, Bhv_BasicMove *bhv_basicMove) {

    const WorldModel &wm = agent->world();
    basicMove = bhv_basicMove;
#ifdef debug_unmark
    dlog.addText(Logger::POSITIONING,"start off>>%d",wm.time().cycle());

    dlog.addText(Logger::POSITIONING,"last static:farar:%d,lastscape:%d,havehard:%s,unmarking:%s,time:%d,static tar:%.2f,%.2f",
                 farar,last_target_set_scape,(have_hardunmark?"true":"false"),(unmarking?"true":"false"),startTime,staticTarget.x,staticTarget.y);
#endif

    Vector2D target_point = Strategy::i().getPosition(wm.self().unum());

    Vector2D centerGoalPos(52, 0);
    const int self_min = wm.interceptTable().selfStep();
    const int mate_min = wm.interceptTable().teammateStep();
    const int opp_min = wm.interceptTable().opponentStep();
    const Vector2D ballPos = wm.ball().inertiaPoint(mate_min);
    const OffensiveMoveSetting * off_move_setting = Setting::i()->mOffensiveMove;
    const bool use_v22_support
        = off_move_setting && off_move_setting->mUseAdvancedOffensiveSupportV22;
    const V2TriangleContext v2_ctx
        = use_v22_support ? v22AnalyzeContext( wm ) : v2AnalyzeContext( wm );
    const bool v2_summary_emitter
        = v2_ctx.trigger
        && ! v2_ctx.selected_support_players.empty()
        && wm.self().unum() == v2_ctx.selected_support_players.front();
    const char * support_movement_version
        = use_v22_support ? V22_SUPPORT_VERSION : V21_SUPPORT_VERSION;

    //Broker Offside
    if ( Setting::i()->mOffensiveMove->mIs9BrokeOffside
         && Strategy::i().tmPost(wm.self().unum()) == PlayerPost::pp_lf
         && Strategy::i().get_formation_type() == FormationType::HeliosFra)
    {
        if ( wm.ball().inertiaPoint(mate_min).x > -25
             && target_point.x < 40 ){
            target_point.x = wm.offsideLineX() + 5;
            gameAnalysisNoteMovementDecision( wm,
                                              "offside_recovery",
                                              target_point,
                                              "broke_offside_probe" );
            Body_GoToPoint(target_point, 3, 100).execute(agent);
            NeckDecisionWithBall().setNeck(agent, NeckDecisionType::offensive_move);
            dlog.addText(Logger::ACTION, "Go to offside to Broke it");
            agent->debugClient().addMessage("BrokeOffside");
            return true;
        }
    }

    if (Strategy::i().tmLine(wm.self().unum()) == PostLine::back) {
        if (wm.self().stamina() < 4000 && !low_stamina) {
            low_stamina = true;
        } else if (low_stamina && wm.self().stamina() > 6000) {
            low_stamina = false;
        }
    }
    if (Strategy::i().tmLine(wm.self().unum()) == PostLine::half) {
        if (wm.self().stamina() < 3000 && !low_stamina) {
            low_stamina = true;
        } else if (low_stamina && wm.self().stamina() > 5000) {
            low_stamina = false;
        }
    }
    if (Strategy::i().tmLine(wm.self().unum()) == PostLine::forward) {
        if (wm.self().stamina() < 3000 && !low_stamina) {
            low_stamina = true;
        } else if (low_stamina && wm.self().stamina() > 5000) {
            low_stamina = false;
        }
    }
    if (!FieldAnalyzer::isFRA(wm) && BackFromOffside(agent)) {
        const V2Assignment offside_result = use_v22_support
            ? v22EvaluateAssignment( wm, v2_ctx, target_point )
            : v2EvaluateAssignment( wm, v2_ctx, target_point );
        if ( v2_summary_emitter ) {
            if ( use_v22_support ) {
                v22LogSummaryEvent( wm, v2_ctx );
            } else {
                v2LogSummaryEvent( wm, v2_ctx );
            }
        }
        if ( offside_result.candidate ) {
            V2Assignment log_result = offside_result;
            log_result.applied = false;
            log_result.slot_safe = false;
            log_result.skip_reason = "offside_recovery";
            log_result.target = target_point;
            log_result.target_is_ahead_of_carrier = false;
            log_result.target_is_half_space_or_center = false;
            if ( use_v22_support ) {
                v22LogSupportEvent( wm, v2_ctx, target_point, log_result );
            } else {
                v2LogSupportEvent( wm, v2_ctx, target_point, log_result );
            }
        }
        SampleCommunication().sayUnmark(agent);
        agent->debugClient().addMessage(" back offsie");
        return true;
    }

    bool p9_support_applied = false;
    P9HalfSpaceSupportDecision p9_support_decision;
    int p9_carrier_unum = 0;
    rcsc::Vector2D p9_carrier_pos = rcsc::Vector2D::INVALIDATED;
    if ( off_move_setting && off_move_setting->mUseP9HalfSpaceReceivePocket
         && wm.self().unum() == 9 )
    {
        P9HalfSpaceReceivePocketDecision pocket_decision =
            evaluateP9HalfSpaceReceivePocket( wm, target_point );
        if ( pocket_decision.apply && pocket_decision.target.isValid() )
        {
            target_point = pocket_decision.target;
            p9_support_applied = true;
            gameAnalysisNoteMovementDecision( wm,
                                              "p9_half_space_receive_pocket",
                                              target_point,
                                              pocket_decision.target_lane );
            agent->debugClient().addMessage( "P9HsRecvPocket" );
        }
        const bool quiet_skip = pocket_decision.skip_reason
            && ( std::strcmp( pocket_decision.skip_reason, "p9_not_wide_enough" ) == 0
                 || std::strcmp( pocket_decision.skip_reason, "ball_x_out_of_range" ) == 0 );
        if ( pocket_decision.apply
             || pocket_decision.trigger_matched
             || pocket_decision.assignment_created
             || pocket_decision.released
             || ( pocket_decision.skip_reason && ! quiet_skip ) )
        {
            logP9HalfSpaceReceivePocketAudit( wm,
                                              Strategy::i().getPosition( wm.self().unum() ),
                                              pocket_decision,
                                              wm.ball().pos() );
        }
    }
    else if ( off_move_setting && off_move_setting->mUseP9U11ShortEscapeSupport
         && wm.self().unum() == 11 )
    {
        p9_support_decision = evaluateP9U11ShortEscape( wm, target_point );
        if ( p9_support_decision.apply && p9_support_decision.target.isValid() )
        {
            target_point = p9_support_decision.target;
            p9_support_applied = true;
            gameAnalysisNoteMovementDecision( wm,
                                              "p9_u11_short_escape",
                                              target_point,
                                              p9_support_decision.support_slot );
            agent->debugClient().addMessage( "P9U11Esc" );
        }
        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        rcsc::Vector2D ball_pos = wm.ball().pos();
        rcsc::Vector2D p9_pos = p9 && p9->pos().isValid() ? p9->pos() : rcsc::Vector2D::INVALIDATED;
        const bool quiet_skip = p9_support_decision.skip_reason
            && std::strcmp( p9_support_decision.skip_reason, "trigger_not_met" ) == 0;
        if ( p9_support_applied
             || p9_support_decision.assignment_created
             || p9_support_decision.assignment_released
             || p9_support_decision.hold_window_expired
             || p9_support_decision.trigger_fired
             || p9_support_decision.handoff_extended_this_cycle
             || p9_support_decision.target_marked_release_suppressed
             || ( p9_support_decision.skip_reason && ! quiet_skip ) )
        {
            logP9U11ShortEscapeEvent( wm,
                                      Strategy::i().getPosition( wm.self().unum() ),
                                      p9_support_decision,
                                      ball_pos,
                                      p9_pos,
                                      wm.self().pos(),
                                      false,
                                      false );
        }
    }
    else if ( off_move_setting && off_move_setting->mUseP9U10MacroHalfSpaceSupport
         && wm.self().unum() == 10 )
    {
        P9U10MacroHalfSpaceDecision macro_decision =
            evaluateP9U10MacroHalfSpaceSupport( wm, target_point );
        if ( macro_decision.apply && macro_decision.target.isValid() )
        {
            target_point = macro_decision.target;
            p9_support_applied = true;
            gameAnalysisNoteMovementDecision( wm,
                                              "p9_u10_macro_half_space",
                                              target_point,
                                              "u10_half_space" );
            agent->debugClient().addMessage( "P9U10MacroHS" );
        }
        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        rcsc::Vector2D ball_pos = wm.ball().pos();
        rcsc::Vector2D p9_pos = p9 && p9->pos().isValid() ? p9->pos()
                                                          : rcsc::Vector2D::INVALIDATED;
        const bool quiet_skip = macro_decision.skip_reason
            && ( std::strcmp( macro_decision.skip_reason, "ball_x_out_of_range" ) == 0
                 || std::strcmp( macro_decision.skip_reason, "ball_not_wing_side" ) == 0
                 || std::strcmp( macro_decision.skip_reason, "p9_not_wide" ) == 0
                 || std::strcmp( macro_decision.skip_reason, "not_offensive_build" ) == 0 );
        if ( macro_decision.apply
             || macro_decision.trigger_matched
             || macro_decision.released
             || ( macro_decision.skip_reason && ! quiet_skip ) )
        {
            logP9U10MacroHalfSpaceSupportAudit( wm,
                                               Strategy::i().getPosition( wm.self().unum() ),
                                               macro_decision,
                                               ball_pos,
                                               p9_pos );
        }
    }
    else if ( off_move_setting && off_move_setting->mUseP9HalfSpaceSupportPreSupportU10
         && wm.self().unum() == 10 )
    {
        p9_support_decision = evaluateP9PreSupportU10( wm, target_point );
        if ( p9_support_decision.apply && p9_support_decision.target.isValid() )
        {
            target_point = p9_support_decision.target;
            p9_support_applied = true;
            gameAnalysisNoteMovementDecision( wm,
                                              "p9_presupport_u10",
                                              target_point,
                                              p9_support_decision.support_slot );
            agent->debugClient().addMessage( "P9PreSupU10" );
        }
        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        rcsc::Vector2D ball_pos = wm.ball().pos();
        rcsc::Vector2D p9_pos = p9 && p9->pos().isValid() ? p9->pos() : rcsc::Vector2D::INVALIDATED;
        const bool quiet_skip = p9_support_decision.skip_reason
            && std::strcmp( p9_support_decision.skip_reason, "trigger_not_met" ) == 0;
        if ( p9_support_applied
             || p9_support_decision.assignment_created
             || p9_support_decision.assignment_released
             || p9_support_decision.hold_window_expired
             || p9_support_decision.trigger_fired
             || p9_support_decision.handoff_extended_this_cycle
             || p9_support_decision.target_marked_release_suppressed
             || ( p9_support_decision.skip_reason && ! quiet_skip ) )
        {
            logP9PreSupportU10Event( wm,
                                     Strategy::i().getPosition( wm.self().unum() ),
                                     p9_support_decision,
                                     ball_pos,
                                     p9_pos,
                                     wm.self().pos(),
                                     false,
                                     ! p9_support_applied
                                     && p9_support_decision.skip_reason
                                     && std::strcmp( p9_support_decision.skip_reason,
                                                     "formation_already_good" ) == 0 );
        }
    }
    else if ( off_move_setting && off_move_setting->mUseP9HalfSpaceSupport
         && ( wm.self().unum() == 10 || wm.self().unum() == 11 ) )
    {
        p9_support_decision = evaluateP9HalfSpaceSupport( wm, target_point );
        if ( p9_support_decision.apply && p9_support_decision.target.isValid() )
        {
            target_point = p9_support_decision.target;
            p9_support_applied = true;
            gameAnalysisNoteMovementDecision( wm,
                                              "p9_half_space_support",
                                              target_point,
                                              p9_support_decision.support_slot );
            agent->debugClient().addMessage( "P9HalfSpaceSup" );
            dlog.addText( Logger::POSITIONING,
                          "p9 half-space support slot=%s target=(%.2f %.2f)",
                          p9_support_decision.support_slot,
                          target_point.x,
                          target_point.y );
        }
        if ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 )
        {
            p9_carrier_unum = 9;
            p9_carrier_pos = wm.kickableTeammate()->pos();
        }
        else if ( wm.self().unum() == 9 && wm.self().isKickable() )
        {
            p9_carrier_unum = 9;
            p9_carrier_pos = wm.self().pos();
        }
        const bool quiet_skip = p9_support_decision.skip_reason
            && ( std::strcmp( p9_support_decision.skip_reason, "p9_not_carrier" ) == 0
                 || std::strcmp( p9_support_decision.skip_reason, "disabled" ) == 0 );
        if ( p9_support_applied
             || p9_support_decision.assignment_created
             || p9_support_decision.hold_window_expired
             || ( p9_support_decision.skip_reason && ! quiet_skip
                  && std::strcmp( p9_support_decision.skip_reason, "not_u10_u11" ) != 0 ) )
        {
            logP9HalfSpaceSupportEvent( wm,
                                        Strategy::i().getPosition( wm.self().unum() ),
                                        p9_support_decision,
                                        p9_carrier_unum,
                                        p9_carrier_pos,
                                        false,
                                        ! p9_support_applied
                                        && p9_support_decision.skip_reason
                                        && std::strcmp( p9_support_decision.skip_reason,
                                                        "formation_already_good" ) == 0 );
        }
    }

    bool v21_hold_applied = false;
    bool v21_hold_released = false;
    const V21HoldDecision v21_hold = v21EvaluateHeldAssignment( wm, v2_ctx );
    if ( v21_hold.has_state && v21_hold.released )
    {
        V2Assignment released_result;
        released_result.candidate = true;
        released_result.support_slot = S_v21_held_assignment.support_slot.c_str();
        released_result.target = S_v21_held_assignment.target;
        released_result.assignment_released = true;
        released_result.release_reason = v21_hold.release_reason;
        released_result.hold_cycle_index = v21_hold.hold_cycle_index;
        released_result.hold_cycles = v21_hold.hold_cycles;
        released_result.distance_to_assigned_target = v21_hold.distance_to_target;
        released_result.distance_decreased_since_assignment = v21_hold.distance_decreased;
        released_result.target_still_safe = v21_hold.target_still_safe;
        released_result.target_still_onside = v21_hold.target_still_onside;
        released_result.support_version = support_movement_version;
        if ( use_v22_support ) {
            v22LogSupportEvent( wm, v2_ctx, target_point, released_result );
        } else {
            v2LogSupportEvent( wm, v2_ctx, target_point, released_result );
        }
        gameAnalysisUpdateSupportAssignmentTrace( wm,
                                                 false,
                                                 true,
                                                 v21_hold.release_reason,
                                                 v21_hold.hold_cycle_index,
                                                 v21_hold.hold_cycles,
                                                 false,
                                                 false,
                                                 false,
                                                 v21_hold.target_still_safe,
                                                 v21_hold.target_still_onside );
        // Log actuation snapshot on release before unmark/scape may take over.
        {
            V2TriangleContext release_ctx = v2_ctx;
            release_ctx.carrier_unum = S_v21_held_assignment.carrier_unum;
            release_ctx.carrier_pos = S_v21_held_assignment.carrier_pos;
            if ( v21_hold.release_reason
                 && std::strcmp( v21_hold.release_reason, "no_likely_possession" ) == 0 )
            {
                release_ctx.likely_possession = false;
                release_ctx.skip_reason = "no_likely_possession";
            }
            v21LogActuationEvent( agent,
                                  release_ctx,
                                  S_v21_held_assignment.target,
                                  support_movement_version,
                                  S_v21_held_assignment.support_slot.c_str(),
                                  S_v21_held_assignment.assignment_cycle,
                                  v21_hold.hold_cycle_index,
                                  false,
                                  false,
                                  -1.0,
                                  -1.0,
                                  false,
                                  false,
                                  false,
                                  false,
                                  false,
                                  "release_before_next_module",
                                  v21_hold.release_reason );
        }
        v21_hold_released = true;
    }
    else if ( v21_hold.has_state && v21_hold.apply )
    {
        V2Assignment hold_result;
        hold_result.candidate = true;
        hold_result.applied = true;
        hold_result.assignment_active = true;
        hold_result.support_version = support_movement_version;
        hold_result.support_slot = S_v21_held_assignment.support_slot.c_str();
        hold_result.selected_slot = hold_result.support_slot;
        hold_result.target = S_v21_held_assignment.target;
        hold_result.slot_safe = v21_hold.target_still_safe;
        hold_result.target_safe = v21_hold.target_still_safe;
        hold_result.hold_cycle_index = v21_hold.hold_cycle_index;
        hold_result.hold_cycles = v21_hold.hold_cycles;
        hold_result.distance_to_assigned_target = v21_hold.distance_to_target;
        hold_result.distance_decreased_since_assignment = v21_hold.distance_decreased;
        hold_result.overrode_unmark = true;
        hold_result.overrode_scape = true;
        hold_result.target_still_safe = v21_hold.target_still_safe;
        hold_result.target_still_onside = v21_hold.target_still_onside;
        hold_result.target_onside = v21_hold.target_still_onside;
        hold_result.target_is_reachable = true;
        hold_result.target_is_ahead_of_carrier
            = hold_result.target.x > v2_ctx.carrier_pos.x + 1.0e-6;
        hold_result.target_is_half_space_or_center
            = v2IsCentralOrHalfSpace( hold_result.target );
        hold_result.nearest_opp_to_target
            = v2NearestOpponentToPoint( wm, hold_result.target );
        if ( use_v22_support ) {
            v22LogSupportEvent( wm, v2_ctx, target_point, hold_result );
        } else {
            v2LogSupportEvent( wm, v2_ctx, target_point, hold_result );
        }
        gameAnalysisUpdateSupportAssignmentTrace( wm,
                                                 true,
                                                 false,
                                                 "",
                                                 v21_hold.hold_cycle_index,
                                                 v21_hold.hold_cycles,
                                                 true,
                                                 true,
                                                 false,
                                                 v21_hold.target_still_safe,
                                                 v21_hold.target_still_onside );
        target_point = hold_result.target;
        v21_hold_applied = true;
        dlog.addText( Logger::POSITIONING,
                      "advanced support v2.1 hold slot=%s target=(%.2f %.2f) hold=%d/%d",
                      hold_result.support_slot,
                      target_point.x,
                      target_point.y,
                      hold_result.hold_cycle_index,
                      hold_result.hold_cycles );
        agent->debugClient().addMessage( "AdvSupV21Hold" );
    }

    V2Assignment v2_result;
    if ( ! v21_hold_applied && ! v21_hold_released )
    {
        v2_result = use_v22_support
            ? v22EvaluateAssignment( wm, v2_ctx, target_point )
            : v2EvaluateAssignment( wm, v2_ctx, target_point );
        if ( v2_summary_emitter ) {
            if ( use_v22_support ) {
                v22LogSummaryEvent( wm, v2_ctx );
            } else {
                v2LogSummaryEvent( wm, v2_ctx );
            }
        }
        if ( v2_result.candidate ) {
            if ( use_v22_support ) {
                v22LogSupportEvent( wm, v2_ctx, target_point, v2_result );
            } else {
                v2LogSupportEvent( wm, v2_ctx, target_point, v2_result );
            }
        }
        if ( v2_result.applied ) {
            v21StoreAssignment( wm, v2_ctx, v2_result );
            gameAnalysisActivateSupportAssignmentTrace( wm,
                                                        v2_result.target,
                                                        v2_result.support_slot,
                                                        v2_ctx.carrier_unum,
                                                        v2_ctx.carrier_pos,
                                                        v2_result.support_version,
                                                        v2_result.hold_cycles );
            gameAnalysisUpdateSupportAssignmentTrace( wm,
                                                     true,
                                                     false,
                                                     "",
                                                     0,
                                                     v2_result.hold_cycles,
                                                     true,
                                                     true,
                                                     v2_result.target_too_far,
                                                     v2_result.target_still_safe,
                                                     v2_result.target_still_onside );
            target_point = v2_result.target;
            dlog.addText( Logger::POSITIONING,
                          "advanced support %s create slot=%s target=(%.2f %.2f)",
                          use_v22_support ? "v2.2" : "v2.1",
                          v2_result.support_slot,
                          target_point.x,
                          target_point.y );
            agent->debugClient().addMessage( use_v22_support ? "AdvSupV22" : "AdvSupV21" );
        }
    }

    const bool support_assignment_applied = v21_hold_applied || v2_result.applied || p9_support_applied;
    bool unmark_or_scape = ! support_assignment_applied;
    if(!v2_result.applied
       && ballPos.x > target_point.x + 20
       && ballPos.x > 10
       && Strategy::i().tmLine(wm.self().unum()) == PostLine::back)
        unmark_or_scape = false;

    if(unmark_or_scape)
        if (!low_stamina || (ballPos.x > 35 && wm.self().stamina() > 3000)) {
            if ( off_move_setting && off_move_setting->mUseP9HalfSpaceSupport
                 && ( wm.self().unum() == 10 || wm.self().unum() == 11 )
                 && p9HalfSpaceSupportHadActiveAssignment( wm ) )
            {
                p9HalfSpaceSupportNoteUnmarkOverride( wm );
                logP9HalfSpaceSupportEvent( wm,
                                            Strategy::i().getPosition( wm.self().unum() ),
                                            p9_support_decision,
                                            p9_carrier_unum,
                                            p9_carrier_pos,
                                            true,
                                            false );
            }
            if(bhv_scape::can_scape(wm)){
                if(bhv_scape_voronoi().execute(agent)){
                    dlog.addText(Logger::POSITIONING, "voro scape is running");
                    return true;
                }
                if (pers_scap(agent)) {
//                    SampleCommunication().sayUnmark(agent);
                    dlog.addText(Logger::POSITIONING, "pers scape is running");
                    return true;
                }

//                if (bhv_scape().execute(agent)) {
//                    dlog.addText(Logger::POSITIONING, "scape is running");
//                    SampleCommunication().sayUnmark(agent);
//                    return true;
//                }
            }
            bool amIneartm = true;
            for (int t = 1; t <= 11; t++) {
                if (t == wm.interceptTable().firstTeammate()->unum())
                    continue;
                if (t == wm.self().unum())
                    continue;
                const AbstractPlayerObject *tm = wm.ourPlayer(t);
                if (tm == NULL || tm->unum() <= 0)
                    continue;
                if (tm->pos().dist(wm.ball().inertiaPoint(mate_min)) <
                        wm.self().pos().dist(wm.ball().inertiaPoint(mate_min))) {
                    amIneartm = false;
                }
            }
            for (auto & u: Setting::i()->mOffensiveMove->mUnmarkingAlgorithms){
                if (u == "main"){
                    if (bhv_unmarkes().execute(agent)) {
                        return true;
                    }
                }else if (u == "2019"){
                    if (bhv_unmarkes_2019().execute(agent)) {
                        return true;
                    }
                }else if (u == "voronoi"){
                    if (bhv_unmark_voronoi().execute(agent)) {
                        return true;
                    }
                }
            }
//            if (FieldAnalyzer::isYushan(wm)
//                || FieldAnalyzer::isMT(wm)
//                || FieldAnalyzer::isHelius(wm)
//                || FieldAnalyzer::isOxsy(wm))
//            {
//                if (bhv_unmarkes().execute(agent)) {
//                    return true;
//                }
//            }
//            else
//            {
//                if (bhv_unmarkes_2019().execute(agent)) {
//                    return true;
//                }
//            }
//            if (bhv_unmark_voronoi().execute(agent)) {
//                return true;
//            }
        }

    /*--------------------------------------------------------*/
    // chase ball

    if(wm.ball().pos().isValid())
        if (Vector2D::polar2vector(0.7, (target_point - wm.self().pos()).th()).dist(
                    wm.ball().inertiaPoint(1)) < 1) {
            target_point = Vector2D::polar2vector(2.0,
                                                  (target_point - wm.self().pos()).th().degree() + 90);
        }
    double dash_power = Strategy::getNormalDashPower(wm);
    //	if(low_stamina)
    //		dash_power *=(2.0 / 3.0);


    double stamina = wm.self().stamina();
    Vector2D ball = wm.ball().inertiaPoint(mate_min);
    Vector2D self_pos = wm.self().pos();

    if (Strategy::i().tmLine(wm.self().unum()) == PostLine::forward) {
        if (self_pos.dist(target_point) > 2) {
            if (stamina > 4000 && ball.x > 20) {
                dash_power = 100;
            } else if (stamina > 3000 && ball.x > 30) {
                dash_power = 100;
            }
        }
    } else if (Strategy::i().tmLine(wm.self().unum()) == PostLine::half) {
        if (self_pos.dist(target_point) > 2) {
            if (stamina > 4500 && ball.x > 20) {
                dash_power = 100;
            } else if (stamina > 3500 && ball.x > 30) {
                dash_power = 100;
            } else if (stamina > 4500 && ball.x > -25) {
                if (is_anti_offense(wm))
                    dash_power = 100;
            }
        }
    }

    double dist_thr = wm.ball().distFromSelf() * 0.1;
    if(Strategy::i().tmLine(wm.self().unum()) == PostLine::back)
        dist_thr = wm.ball().distFromSelf() * 0.3;
    if (dist_thr < 1.0)
        dist_thr = 1.0;

    if(ballPos.x > target_point.x + 20 && ballPos.x > 20 && Strategy::i().tmLine(wm.self().unum()) == PostLine::back)
        dash_power = dash_power / 3.0 * 2.0;

    dlog.addText(Logger::TEAM,
                 __FILE__": Bhv_BasicMove target=(%.1f %.1f) dist_thr=%.2f", target_point.x,
                 target_point.y, dist_thr);

    agent->debugClient().addMessage("BasicMoveoff%.0f", dash_power);
    agent->debugClient().setTarget(target_point);
    agent->debugClient().addCircle(target_point, dist_thr);
    gameAnalysisNoteMovementDecision( wm,
                                      ( support_assignment_applied
                                        ? support_movement_version
                                        : "formation_home" ),
                                      target_point,
                                      ( support_assignment_applied
                                        ? ( v21_hold_applied
                                            ? S_v21_held_assignment.support_slot.c_str()
                                            : v2_result.support_slot )
                                        : "offensive_home_target" ) );

    bool off_gotopoint_called = false;
    bool off_gotopoint_result = false;
    bool body_gotopoint_called = false;
    bool body_gotopoint_result = false;
    bool fallback_turn_called = false;

    // Preserve original call order/semantics exactly; only observe results.
    off_gotopoint_called = true;
    if ( off_gotopoint( agent, target_point, dist_thr, dash_power ) )
    {
        off_gotopoint_result = true;
    }
    else
    {
        off_gotopoint_result = false;
        body_gotopoint_called = true;
        if ( ! Body_GoToPoint( target_point, dist_thr, dash_power ).execute( agent ) )
        {
            body_gotopoint_result = false;
            fallback_turn_called = true;
            agent->doTurn( 0.0 );
        }
        else
        {
            body_gotopoint_result = true;
        }
    }

    if ( support_assignment_applied )
    {
        const bool held = v21_hold_applied;
        const int created_cycle = ( S_v21_held_assignment.assignment_cycle >= 0
                                    ? S_v21_held_assignment.assignment_cycle
                                    : ( v2_result.assignment_created
                                        ? wm.time().cycle()
                                        : -1 ) );
        const int age = ( created_cycle >= 0
                          ? std::max( 0, static_cast< int >( wm.time().cycle() - created_cycle ) )
                          : -1 );
        const char * slot = ( held
                              ? S_v21_held_assignment.support_slot.c_str()
                              : ( v2_result.support_slot
                                  ? v2_result.support_slot
                                  : "unknown" ) );
        V2TriangleContext act_ctx = v2_ctx;
        if ( held )
        {
            act_ctx.carrier_unum = S_v21_held_assignment.carrier_unum;
            act_ctx.carrier_pos = S_v21_held_assignment.carrier_pos;
        }
        const rcsc::Vector2D act_target
            = held
              ? S_v21_held_assignment.target
              : ( v2_result.target.isValid() ? v2_result.target : target_point );
        v21LogActuationEvent( agent,
                              act_ctx,
                              act_target,
                              support_movement_version,
                              slot,
                              created_cycle,
                              age,
                              held,
                              v2_result.assignment_created,
                              dash_power,
                              dist_thr,
                              off_gotopoint_called,
                              off_gotopoint_result,
                              body_gotopoint_called,
                              body_gotopoint_result,
                              fallback_turn_called,
                              support_movement_version,
                              "" );
    }

    NeckDecisionWithBall().setNeck(agent, NeckDecisionType::offensive_move);
    SampleCommunication().sayUnmark(agent);
    return true;
}
//scape

bool pimentao_verde_offensive_move::pers_scap(PlayerAgent *agent) {

    const WorldModel &wm = agent->world();
    const int self_min = wm.interceptTable().selfStep();
    const int mate_min = wm.interceptTable().teammateStep();
    const int opp_min = wm.interceptTable().opponentStep();
    Vector2D ball = wm.ball().inertiaPoint(wm.interceptTable().teammateStep());
    Vector2D me = wm.self().pos();
    int num = wm.self().unum();
    double max_x = std::max(wm.offsideLineX(), wm.ball().inertiaPoint(mate_min).x);

    if (num == 9
            || (wm.interceptTable().firstTeammate() != NULL
                && (wm.interceptTable().firstTeammate()->unum() == 9 || wm.interceptTable().firstTeammate()->unum() == 7)
                && wm.self().unum() == 11))
    {
    }else
        return false;
//    return false;
    Vector2D homePos = Strategy::i().getPosition(num);
    if (wm.self().unum() > 8 && ball.x < 30 && ball.x > -10 && me.dist(homePos) < 8 &&
            wm.self().pos().x < max_x - 0.5 &&
            homePos.x > max_x - 8.0 &&
            wm.self().body().abs() < 20.0 &&
            mate_min < opp_min && self_min > mate_min && wm.self().stamina() > 5000 && me.absY() < 33) {
        gameAnalysisNoteMovementDecision( wm,
                                          "scape",
                                          Vector2D( me.x + 1.0, me.y ),
                                          "pers_scap_dash" );
        agent->doDash(100, 0.0);
        agent->setNeckAction(new Neck_TurnToBallOrScan(0));
        agent->debugClient().addMessage("pers scape dash");
        return true;
    }

    double minStamina = (num >= 9) ? 4000 : 5000;
    double minYdiff = 5;

    if (max_x > 30) minYdiff = 4;
    else if (max_x > 25) minYdiff = 5;
    else if (max_x > 15) minYdiff = 6;
    else if (max_x > 10) minYdiff = 8;
    else minYdiff = 10;


    Vector2D new_target = me + Vector2D(10.0, 0.0);
    if (mate_min >= 1){
        new_target.x = std::min(new_target.x, max_x - 0.3);
    }
    if (num > 8 && mate_min < opp_min && ball.x > -30.0 && ball.x + 33 > max_x &&
            homePos.x < 36.0 && wm.self().stamina() > minStamina && homePos.x > -10 &&
            fabs(me.y - homePos.y) < minYdiff &&
            me.x < max_x - 1.3 && me.absY() < 33) {
        gameAnalysisNoteMovementDecision( wm, "scape", new_target, "pers_scap_goto" );

        if (!Body_GoToPoint(new_target,
                            0.5, ServerParam::i().maxDashPower()).execute(agent))
            Body_TurnToPoint(Vector2D(me.x + 10.0, me.y)).execute(agent);

        if (wm.kickableOpponent()
                && wm.ball().distFromSelf() < 12.0)
            agent->setNeckAction(new Neck_TurnToBall());
        else
            agent->setNeckAction(new Neck_TurnToBallOrScan(0));
        agent->debugClient().addMessage("pers scape goto");
        return true;

    }
    return false;

}

//back from offside
bool pimentao_verde_offensive_move::BackFromOffside(PlayerAgent *agent) {
    const WorldModel &wm = agent->world();
    const Vector2D homePos = Strategy::i().getPosition(wm.self().unum());

    Vector2D self_pos = wm.self().pos();
    const int self_min = wm.interceptTable().selfStep();
    const int mate_min = wm.interceptTable().teammateStep();
    const int opp_min = wm.interceptTable().opponentStep();

    double max_x = std::max(wm.offsideLineX(), wm.ball().inertiaPoint(mate_min).x);

    Vector2D ball = wm.ball().inertiaPoint(
                std::min(self_min, std::min(mate_min, opp_min)));
    agent->debugClient().addMessage("check GBO o%.1fspx%.1fhpx%.1fb%.1f", max_x, self_pos.x, homePos.x, wm.self().body().abs());
    if ((Strategy::i().tmLine(wm.self().unum()) == PostLine::forward)
            && wm.self().pos().x > max_x - 0.6
            && wm.self().pos().x < max_x + 3.0
            && homePos.x > max_x - 4
            && wm.self().body().abs() < 20.0 && mate_min < opp_min
            && self_min > mate_min) {
        gameAnalysisNoteMovementDecision( wm,
                                          "offside_recovery",
                                          Vector2D( self_pos.x - 1.0, self_pos.y ),
                                          "back_from_offside_dash" );
        agent->doDash(100, 180.0);
        if (wm.kickableOpponent() && wm.ball().distFromSelf() < 18.0)
            agent->setNeckAction(new Neck_TurnToBall());
        else
            agent->setNeckAction(new Neck_TurnToBallOrScan(0));
        agent->debugClient().addMessage("back dash");
        return true;
    }

    if (self_pos.x > max_x - 0.6
            && (wm.self().stamina() > 4000 || (mate_min < opp_min))) {
        gameAnalysisNoteMovementDecision( wm,
                                          "offside_recovery",
                                          Vector2D( self_pos.x - 10.0, self_pos.y ),
                                          "back_from_offside_goto" );
        if (off_gotopoint(agent, Vector2D(self_pos.x - 10.0, self_pos.y), 0.5, ServerParam::i().maxDashPower())) {

        } else {
            Body_GoToPoint(Vector2D(self_pos.x - 10.0, self_pos.y), 0.5,
                           ServerParam::i().maxDashPower()).execute(agent);
        }
        NeckDecisionWithBall().setNeck(agent, NeckDecisionType::offensive_move);
        agent->debugClient().addMessage("back goto");
        return true;
    }
    return false;
}


bool pimentao_verde_offensive_move::off_gotopoint(PlayerAgent *agent, Vector2D target, double distthr, double power) {
    const WorldModel &wm = agent->world();
    Vector2D self_pos = wm.self().pos();
    Vector2D tmp = target;
    double mindist = 100;
    int min_unum = 0;
    for (int i = 1; i <= 11; i++) {
        if (i == wm.self().unum())
            continue;
        const AbstractPlayerObject *tm = wm.ourPlayer(i);
        if (tm != NULL && tm->unum() > 0) {
            double dist = tm->pos().dist(self_pos);
            if (dist < mindist) {
                mindist = dist;
                min_unum = i;
            }
        }
    }
    if (mindist < 5 && wm.interceptTable().teammateStep() < 4) {
        Line2D move_line = Line2D(self_pos, target);
        const AbstractPlayerObject *near_tm = wm.ourPlayer(min_unum);
        Vector2D new_target;
        if (move_line.dist(near_tm->pos()) < 4) {
            AngleDeg move_angle = (target - self_pos).th();
            AngleDeg tm_angle = (near_tm->pos() - self_pos).th();
            double dif_angle = (move_angle - tm_angle).abs();
            if (dif_angle > 180)
                dif_angle = 360 - dif_angle;
            if (dif_angle < 80.0) {
                if (move_line.dist(near_tm->pos()) > 2) {
                    Vector2D proj = move_line.projection(near_tm->pos());
                    Vector2D bordar = proj - near_tm->pos();
                    new_target = near_tm->pos() + bordar + bordar;
                } else {
                    Vector2D proj = move_line.projection(near_tm->pos());
                    Vector2D bordar = proj - near_tm->pos();
                    new_target = proj + Vector2D::polar2vector(3.0, bordar.th()) + proj;
                }
                if (new_target.absX() < 52.5 && new_target.absY() < 34) {
                    target = new_target;
                    agent->debugClient().addMessage("change tar from(%.1f,%.1f) to (%.1f,%.1f)", tmp.x, tmp.y, target.x,
                                                    target.y);
                    agent->debugClient().setTarget(target);
                }
            }
        }

    }
    return Body_GoToPoint(target, distthr, power).execute(agent);
}

