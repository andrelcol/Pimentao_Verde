#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/common/audio_memory.h>
#include <rcsc/game_mode.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <string>

namespace {

struct MovementDecisionTrace {
    int cycle = -1;
    bool noted = false;
    std::string module;
    std::string reason;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
};

struct SupportAssignmentTrace {
    bool active = false;
    int player_unum = 0;
    int assignment_cycle = -1;
    int expire_cycle = -1;
    int last_logged_cycle = -1;
    int carrier_unum = 0;
    int hold_cycles = 0;
    int hold_cycle_index = -1;
    rcsc::Vector2D carrier_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D assigned_target = rcsc::Vector2D::INVALIDATED;
    std::string support_version;
    std::string support_slot;
    std::string release_reason;
    double initial_distance = -1.0;
    double min_distance = -1.0;
    bool distance_decreased = false;
    bool assignment_created_pending = false;
    bool assignment_active_now = false;
    bool assignment_released_now = false;
    bool overrode_unmark = false;
    bool overrode_scape = false;
    bool target_too_far = false;
    bool target_still_safe = false;
    bool target_still_onside = false;
};

MovementDecisionTrace S_movement_trace;
SupportAssignmentTrace S_support_trace;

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
        const double dist = opp->pos().dist( point );
        if ( best < 0.0 || dist < best )
        {
            best = dist;
        }
    }
    return best;
}

bool
supportTargetStillSafe( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & target,
                        const double nearest_opp_dist )
{
    const OffensiveMoveSetting * setting = Setting::i()->mOffensiveMove;
    if ( ! setting )
    {
        return false;
    }
    if ( rcsc::ServerParam::i().useOffside()
         && target.x > wm.offsideLineX() - 1.0 )
    {
        return false;
    }
    return nearest_opp_dist >= setting->mAdvancedSupportV2MinOpponentDistToSlot;
}

bool
isActiveReceiver( const rcsc::WorldModel & wm )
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

void
writeVec2OrInvalid( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                    const char * key,
                    const rcsc::Vector2D & pos )
{
    if ( pos.isValid() )
    {
        writer.Key( key );
        writer.StartObject();
        writer.Key( "x" );
        writer.Double( pos.x );
        writer.Key( "y" );
        writer.Double( pos.y );
        writer.EndObject();
        return;
    }

    writer.Key( key );
    writer.StartObject();
    writer.Key( "valid" );
    writer.Bool( false );
    writer.EndObject();
}

} // namespace

std::string
gameAnalysisPlayModeString( const rcsc::GameMode & mode )
{
    switch ( mode.type() )
    {
    case rcsc::GameMode::BeforeKickOff: return "before_kick_off";
    case rcsc::GameMode::TimeOver: return "time_over";
    case rcsc::GameMode::PlayOn: return "play_on";
    case rcsc::GameMode::KickOff_: return "kick_off";
    case rcsc::GameMode::KickIn_: return "kick_in";
    case rcsc::GameMode::FreeKick_: return "free_kick";
    case rcsc::GameMode::CornerKick_: return "corner_kick";
    case rcsc::GameMode::GoalKick_: return "goal_kick";
    case rcsc::GameMode::AfterGoal_: return "after_goal";
    case rcsc::GameMode::OffSide_: return "offside";
    case rcsc::GameMode::PenaltyKick_: return "penalty_kick";
    case rcsc::GameMode::FirstHalfOver: return "first_half_over";
    case rcsc::GameMode::Pause: return "pause";
    case rcsc::GameMode::Human: return "human";
    case rcsc::GameMode::FoulCharge_: return "foul_charge";
    case rcsc::GameMode::FoulPush_: return "foul_push";
    case rcsc::GameMode::FoulMultipleAttacker_: return "foul_multiple_attacker";
    case rcsc::GameMode::FoulBallOut_: return "foul_ball_out";
    case rcsc::GameMode::BackPass_: return "back_pass";
    case rcsc::GameMode::FreeKickFault_: return "free_kick_fault";
    case rcsc::GameMode::CatchFault_: return "catch_fault";
    case rcsc::GameMode::IndFreeKick_: return "indirect_free_kick";
    case rcsc::GameMode::PenaltySetup_: return "penalty_setup";
    case rcsc::GameMode::PenaltyReady_: return "penalty_ready";
    case rcsc::GameMode::PenaltyTaken_: return "penalty_taken";
    case rcsc::GameMode::PenaltyMiss_: return "penalty_miss";
    case rcsc::GameMode::PenaltyScore_: return "penalty_score";
    case rcsc::GameMode::IllegalDefense_: return "illegal_defense";
    case rcsc::GameMode::PenaltyOnfield_: return "penalty_onfield";
    case rcsc::GameMode::PenaltyFoul_: return "penalty_foul";
    case rcsc::GameMode::GoalieCatch_: return "goalie_catch";
    case rcsc::GameMode::ExtendHalf: return "extend_half";
    default: return "unknown";
    }
}

GameAnalysisFieldZone
gameAnalysisFieldZone( const rcsc::WorldModel & wm )
{
    // Team-centric WorldModel: both LEFT and RIGHT attack +X (librcsc mirrors stadium for RIGHT).
    const double third = rcsc::ServerParam::i().pitchHalfLength() / 3.0;
    const double ball_x = wm.ball().pos().x;

    if ( ball_x < -third )
    {
        return GameAnalysisFieldZone::defensive_third;
    }
    if ( ball_x > third )
    {
        return GameAnalysisFieldZone::attacking_third;
    }
    return GameAnalysisFieldZone::middle_third;
}

std::string
gameAnalysisFieldZoneString( GameAnalysisFieldZone zone )
{
    switch ( zone )
    {
    case GameAnalysisFieldZone::defensive_third: return "defensive_third";
    case GameAnalysisFieldZone::middle_third: return "middle_third";
    case GameAnalysisFieldZone::attacking_third: return "attacking_third";
    default: return "unknown";
    }
}

bool
gameAnalysisPositionValid( const rcsc::Vector2D & pos )
{
    return pos.isValid();
}

bool
gameAnalysisIsFinalThird( const rcsc::WorldModel & wm )
{
    // Internal/team frame: attacking final third is ball.x > +pitch/3 for both sides.
    const double third = rcsc::ServerParam::i().pitchHalfLength() / 3.0;
    return wm.ball().pos().x > third;
}

const char *
gameAnalysisWorldModelFrame()
{
    return "team_attack_plus_x";
}

double
gameAnalysisDistToGoal( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & pos )
{
    return pos.dist( rcsc::ServerParam::i().theirTeamGoalPos() );
}

const char *
gameAnalysisAttackLane( double y )
{
    const double ay = std::fabs( y );
    if ( ay < 10.0 )
    {
        return "center";
    }
    if ( ay < 20.0 )
    {
        return "half_space";
    }
    return "wing";
}

const char *
gameAnalysisAttackLaneFromPos( const rcsc::Vector2D & pos )
{
    if ( ! gameAnalysisPositionValid( pos ) )
    {
        return "unknown";
    }
    return gameAnalysisAttackLane( pos.y );
}

void
gameAnalysisScores( const rcsc::WorldModel & wm,
                    int & our_score,
                    int & their_score )
{
    const int left = wm.gameMode().scoreLeft();
    const int right = wm.gameMode().scoreRight();

    if ( wm.ourSide() == rcsc::LEFT )
    {
        our_score = left;
        their_score = right;
    }
    else
    {
        our_score = right;
        their_score = left;
    }
}

void
gameAnalysisResetMovementTrace( const rcsc::WorldModel & wm )
{
    S_movement_trace.cycle = wm.time().cycle();
    S_movement_trace.noted = false;
    S_movement_trace.module.clear();
    S_movement_trace.reason.clear();
    S_movement_trace.target = rcsc::Vector2D::INVALIDATED;
    if ( S_support_trace.active )
    {
        S_support_trace.assignment_active_now = false;
        S_support_trace.assignment_released_now = false;
        S_support_trace.release_reason.clear();
        S_support_trace.overrode_unmark = false;
        S_support_trace.overrode_scape = false;
        S_support_trace.target_too_far = false;
        S_support_trace.hold_cycle_index = wm.time().cycle() - S_support_trace.assignment_cycle;
    }
}

void
gameAnalysisNoteMovementDecision( const rcsc::WorldModel & wm,
                                  const char * module,
                                  const rcsc::Vector2D & target,
                                  const char * reason )
{
    if ( S_movement_trace.cycle != wm.time().cycle() )
    {
        gameAnalysisResetMovementTrace( wm );
    }

    S_movement_trace.noted = true;
    S_movement_trace.module = ( module ? module : "unknown" );
    S_movement_trace.reason = ( reason ? reason : "" );
    S_movement_trace.target = target;
}

void
gameAnalysisActivateSupportAssignmentTrace( const rcsc::WorldModel & wm,
                                            const rcsc::Vector2D & assigned_target,
                                            const char * support_slot,
                                            int carrier_unum,
                                            const rcsc::Vector2D & carrier_pos,
                                            const char * support_version,
                                            int hold_cycles )
{
    S_support_trace.active = true;
    S_support_trace.player_unum = wm.self().unum();
    S_support_trace.assignment_cycle = wm.time().cycle();
    S_support_trace.expire_cycle = wm.time().cycle() + 15;
    S_support_trace.last_logged_cycle = -1;
    S_support_trace.carrier_unum = carrier_unum;
    S_support_trace.hold_cycles = hold_cycles;
    S_support_trace.hold_cycle_index = 0;
    S_support_trace.carrier_pos = carrier_pos;
    S_support_trace.assigned_target = assigned_target;
    S_support_trace.support_version = ( support_version ? support_version : "v2_triangle" );
    S_support_trace.support_slot = ( support_slot ? support_slot : "unknown" );
    S_support_trace.release_reason.clear();
    S_support_trace.initial_distance = wm.self().pos().dist( assigned_target );
    S_support_trace.min_distance = S_support_trace.initial_distance;
    S_support_trace.distance_decreased = false;
    S_support_trace.assignment_created_pending = true;
    S_support_trace.assignment_active_now = true;
    S_support_trace.assignment_released_now = false;
    S_support_trace.overrode_unmark = true;
    S_support_trace.overrode_scape = true;
    S_support_trace.target_too_far = false;
    S_support_trace.target_still_safe = true;
    S_support_trace.target_still_onside = true;
}

void
gameAnalysisUpdateSupportAssignmentTrace( const rcsc::WorldModel & wm,
                                          bool assignment_active,
                                          bool assignment_released,
                                          const char * release_reason,
                                          int hold_cycle_index,
                                          int hold_cycles,
                                          bool overrode_unmark,
                                          bool overrode_scape,
                                          bool target_too_far,
                                          bool target_still_safe,
                                          bool target_still_onside )
{
    if ( ! S_support_trace.active
         || S_support_trace.player_unum != wm.self().unum() )
    {
        return;
    }

    S_support_trace.assignment_active_now = assignment_active;
    S_support_trace.assignment_released_now = assignment_released;
    S_support_trace.release_reason = ( release_reason ? release_reason : "" );
    S_support_trace.hold_cycle_index = hold_cycle_index;
    S_support_trace.hold_cycles = hold_cycles;
    S_support_trace.overrode_unmark = overrode_unmark;
    S_support_trace.overrode_scape = overrode_scape;
    S_support_trace.target_too_far = target_too_far;
    S_support_trace.target_still_safe = target_still_safe;
    S_support_trace.target_still_onside = target_still_onside;
}

void
gameAnalysisFinalizeSupportAssignmentTrace( const rcsc::WorldModel & wm )
{
    if ( ! S_support_trace.active
         || S_support_trace.player_unum != wm.self().unum()
         || S_support_trace.last_logged_cycle == wm.time().cycle() )
    {
        return;
    }

    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const double current_dist
        = wm.self().pos().dist( S_support_trace.assigned_target );
    if ( S_support_trace.min_distance < 0.0
         || current_dist < S_support_trace.min_distance )
    {
        S_support_trace.min_distance = current_dist;
    }
    if ( current_dist + 0.2 < S_support_trace.initial_distance )
    {
        S_support_trace.distance_decreased = true;
    }

    const bool kickable = wm.self().isKickable();
    const bool active_receiver = isActiveReceiver( wm );
    const double nearest_opp_to_target
        = nearestOpponentToPoint( wm, S_support_trace.assigned_target );
    const bool target_still_safe
        = supportTargetStillSafe( wm,
                                  S_support_trace.assigned_target,
                                  nearest_opp_to_target );

    const char * module
        = ( S_movement_trace.noted
            ? S_movement_trace.module.c_str()
            : "unknown" );
    const char * reason
        = ( S_movement_trace.noted
            ? S_movement_trace.reason.c_str()
            : "" );
    const bool v2_active = std::strcmp( module, "v2_triangle" ) == 0
        || std::strcmp( module, "v2_1_persistent_triangle" ) == 0
        || std::strcmp( module, "v2_2_reachable_triangle" ) == 0;
    const bool overridden
        = wm.time().cycle() > S_support_trace.assignment_cycle
          && ! v2_active
          && std::strcmp( module, "unknown" ) != 0;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "advanced_offensive_support_persistence" );
    writer.Key( "support_version" );
    writer.String( S_support_trace.support_version.c_str() );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "assignment_cycle" );
    writer.Int( S_support_trace.assignment_cycle );
    writer.Key( "lead_cycles" );
    writer.Int( wm.time().cycle() - S_support_trace.assignment_cycle );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "carrier_unum" );
    writer.Int( S_support_trace.carrier_unum );
    writeVec2OrInvalid( writer, "carrier_pos", S_support_trace.carrier_pos );
    writeVec2OrInvalid( writer, "assigned_target", S_support_trace.assigned_target );
    writer.Key( "support_slot" );
    writer.String( S_support_trace.support_slot.c_str() );
    writer.Key( "assignment_created" );
    writer.Bool( S_support_trace.assignment_created_pending );
    writer.Key( "assignment_active" );
    writer.Bool( S_support_trace.assignment_active_now );
    writer.Key( "assignment_released" );
    writer.Bool( S_support_trace.assignment_released_now );
    if ( ! S_support_trace.release_reason.empty() )
    {
        writer.Key( "release_reason" );
        writer.String( S_support_trace.release_reason.c_str() );
    }
    writer.Key( "hold_cycle_index" );
    writer.Int( S_support_trace.hold_cycle_index );
    writer.Key( "hold_cycles" );
    writer.Int( S_support_trace.hold_cycles );
    writeVec2OrInvalid( writer, "current_pos", wm.self().pos() );
    writer.Key( "distance_to_assigned_target" );
    writer.Double( current_dist );
    writer.Key( "initial_distance_to_target" );
    writer.Double( S_support_trace.initial_distance );
    writer.Key( "min_distance_to_target_so_far" );
    writer.Double( S_support_trace.min_distance );
    writer.Key( "distance_decreased_since_assignment" );
    writer.Bool( S_support_trace.distance_decreased );
    writer.Key( "overrode_unmark" );
    writer.Bool( S_support_trace.overrode_unmark );
    writer.Key( "overrode_scape" );
    writer.Bool( S_support_trace.overrode_scape );
    writer.Key( "target_too_far" );
    writer.Bool( S_support_trace.target_too_far );
    writer.Key( "body_angle_deg" );
    writer.Double( wm.self().body().degree() );
    writer.Key( "neck_angle_deg" );
    writer.Double( wm.self().neck().degree() );
    writeVec2OrInvalid( writer,
                        "current_move_target",
                        ( S_movement_trace.noted
                          ? S_movement_trace.target
                          : rcsc::Vector2D::INVALIDATED ) );
    writer.Key( "behavior_module" );
    writer.String( module );
    writer.Key( "v2_assignment_still_active" );
    writer.Bool( v2_active );
    writer.Key( "another_behavior_overrode_it" );
    writer.Bool( overridden );
    if ( overridden )
    {
        writer.Key( "override_reason" );
        writer.String( ( reason && reason[0] != '\0' ) ? reason : module );
    }
    else if ( reason && reason[0] != '\0' )
    {
        writer.Key( "module_reason" );
        writer.String( reason );
    }
    writer.Key( "kickable" );
    writer.Bool( kickable );
    writer.Key( "became_active_receiver" );
    writer.Bool( active_receiver );
    writer.Key( "entered_offside_recovery" );
    writer.Bool( std::strcmp( module, "offside_recovery" ) == 0 );
    writer.Key( "nearest_opp_to_assigned_target" );
    writer.Double( nearest_opp_to_target );
    writer.Key( "offside_line_x" );
    writer.Double( wm.offsideLineX() );
    writer.Key( "target_still_safe" );
    writer.Bool( S_support_trace.target_still_safe || target_still_safe );
    writer.Key( "target_still_onside" );
    writer.Bool( S_support_trace.target_still_onside );
    writer.Key( "target_abandoned_before_reaching" );
    writer.Bool( overridden && current_dist > 2.0 );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
    S_support_trace.last_logged_cycle = wm.time().cycle();
    S_support_trace.assignment_created_pending = false;
    S_support_trace.assignment_released_now = false;

    if ( wm.time().cycle() >= S_support_trace.expire_cycle
         || kickable
         || active_receiver )
    {
        S_support_trace.active = false;
    }
}
