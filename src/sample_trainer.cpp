// -*-c++-*-

/*
 *Copyright:

 Copyright (C) Hidehisa AKIYAMA

 This code is free software; you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation; either version 3, or (at your option)
 any later version.

 This code is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with this code; see the file COPYING.  If not, write to
 the Free Software Foundation, 675 Mass Ave, Cambridge, MA 02139, USA.

 *EndCopyright:
 */

/////////////////////////////////////////////////////////////////////

#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "sample_trainer.h"

#include <rcsc/trainer/trainer_command.h>
#include <rcsc/trainer/trainer_config.h>
// #include <rcsc/coach/global_world_model.h>
// #include <rcsc/common/basic_client.h>
#include <rcsc/coach/coach_world_model.h>
#include <rcsc/common/abstract_client.h>
#include <rcsc/common/player_param.h>
#include <rcsc/common/player_type.h>
#include <rcsc/common/server_param.h>
#include <rcsc/param/param_map.h>
#include <rcsc/param/cmd_line_parser.h>
#include <rcsc/random.h>
#include <rcsc/types.h>

#include <chrono>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iostream>
#include <string>

using namespace rcsc;
using namespace std;

namespace {

const char * PV_TRAINER_SCENARIO_ENV = "PV_TRAINER_SCENARIO";
const char * PV_TRAINER_SCENARIO_SIDE_AWARE_SHOOT_RIGHT = "side_aware_shoot_right";
const char * PV_TRAINER_SCENARIO_FORCE_PLAY_ON = "force_play_on";
const char * PV_TRAINER_SCENARIO_SAFE_KICKOFF = "safe_kickoff";
const char * PV_TRAINER_SCENARIO_INSIDE30_BLOCKER_CENTER = "inside30_shoot_blocker_center";
const char * PV_TRAINER_SCENARIO_INSIDE17_CHAIN_SHOOT = "inside17_chain_shoot_center";
const char * PV_TRAINER_SCENARIO_PENALTY_QUICK_WIN = "penalty_quick_win";
const char * PV_TRAINER_SHOOT_CASE_ENV = "PV_TRAINER_SHOOT_CASE";
const char * PV_TRAINER_CARRIER_UNUM_ENV = "PV_TRAINER_CARRIER_UNUM";
const char * PV_TRAINER_CARRIER_DIST_ENV = "PV_TRAINER_CARRIER_DIST_TO_GOAL";
const char * PV_TRAINER_FIELD_BLOCKER_LAYOUT_ENV = "PV_TRAINER_FIELD_BLOCKER_LAYOUT";
const char * PV_TRAINER_META_PATH_ENV = "PV_TRAINER_META_PATH";
const char * PV_SAFE_KICKOFF_REFEREE_PROBE_ENV = "PV_SAFE_KICKOFF_REFEREE_PROBE";
const char * PV_SAFE_KICKOFF_PLAYON_TIMEOUT_ENV = "PV_SAFE_KICKOFF_PLAYON_TIMEOUT_CYCLES";

// Rinobot RIGHT: absolute stadium coords; player WM mirrors X (attack +X, goal +52.5).
const double ATTACK_GOAL_X = -52.5;

bool
trainerScenarioEquals( const char * expected )
{
    const char * scenario = std::getenv( PV_TRAINER_SCENARIO_ENV );
    return scenario && std::strcmp( scenario, expected ) == 0;
}

bool
isSideAwareShootRightScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_SIDE_AWARE_SHOOT_RIGHT );
}

bool
isForcePlayOnScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_FORCE_PLAY_ON );
}

bool
isSafeKickoffScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_SAFE_KICKOFF );
}

bool
safeKickoffRefereeProbeEnabled()
{
    const char * raw = std::getenv( PV_SAFE_KICKOFF_REFEREE_PROBE_ENV );
    return raw && ( std::strcmp( raw, "1" ) == 0
                    || std::strcmp( raw, "true" ) == 0
                    || std::strcmp( raw, "on" ) == 0 );
}

int
safeKickoffPlayOnTimeoutCycles()
{
    const char * raw = std::getenv( PV_SAFE_KICKOFF_PLAYON_TIMEOUT_ENV );
    if ( ! raw || ! *raw )
    {
        return 800;
    }
    const int v = std::atoi( raw );
    return v > 0 ? v : 800;
}

const char *
gameModeTypeName( const GameMode::Type type )
{
    switch ( type )
    {
    case GameMode::BeforeKickOff: return "before_kick_off";
    case GameMode::TimeOver: return "time_over";
    case GameMode::PlayOn: return "play_on";
    case GameMode::KickOff_: return "kick_off";
    case GameMode::KickIn_: return "kick_in";
    case GameMode::FreeKick_: return "free_kick";
    case GameMode::CornerKick_: return "corner_kick";
    case GameMode::GoalKick_: return "goal_kick";
    case GameMode::AfterGoal_: return "after_goal";
    case GameMode::OffSide_: return "offside";
    default: return "other";
    }
}

std::string
gameModeLabel( const GameMode & mode )
{
    std::string label = gameModeTypeName( mode.type() );
    if ( mode.side() == LEFT )
    {
        label += "_l";
    }
    else if ( mode.side() == RIGHT )
    {
        label += "_r";
    }
    return label;
}

std::string
wallClockNowIso()
{
    using clock = std::chrono::system_clock;
    const auto now = clock::now();
    const std::time_t tt = clock::to_time_t( now );
    char buf[64];
    if ( std::strftime( buf, sizeof( buf ), "%Y-%m-%dT%H:%M:%S", std::localtime( &tt ) ) == 0 )
    {
        return "unknown";
    }
    return std::string( buf );
}

bool
isInside30ShootBlockerScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_INSIDE30_BLOCKER_CENTER );
}

bool
isInside17ChainShootScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_INSIDE17_CHAIN_SHOOT );
}

bool
isPenaltyQuickWinScenario()
{
    return trainerScenarioEquals( PV_TRAINER_SCENARIO_PENALTY_QUICK_WIN );
}

bool
isControlledShootScenario()
{
    return isInside30ShootBlockerScenario()
        || isInside17ChainShootScenario();
}

double
trainerCarrierDistToGoal( const double default_dist )
{
    const char * raw = std::getenv( PV_TRAINER_CARRIER_DIST_ENV );
    if ( raw && raw[0] != '\0' )
    {
        return std::atof( raw );
    }
    return default_dist;
}

int
trainerCarrierUnum()
{
    const char * raw = std::getenv( PV_TRAINER_CARRIER_UNUM_ENV );
    if ( ! raw || raw[0] == '\0' )
    {
        return 10;
    }
    return std::atoi( raw );
}

const char *
trainerShootCase()
{
    const char * raw = std::getenv( PV_TRAINER_SHOOT_CASE_ENV );
    return ( raw && raw[0] != '\0' ) ? raw : "open_goal_no_blockers";
}

// Returns layout kind after stripping optional _16m suffix.
std::string
trainerShootLayoutKind()
{
    std::string kind = trainerShootCase();
    const std::string suffix = "_16m";
    if ( kind.size() > suffix.size()
         && kind.compare( kind.size() - suffix.size(), suffix.size(), suffix ) == 0 )
    {
        kind.erase( kind.size() - suffix.size() );
    }
    if ( kind == "half_space" )
    {
        return "half_space_carrier";
    }
    if ( kind == "wing" )
    {
        return "wing_carrier";
    }
    return kind;
}

const int SCENARIO_MIN_START_CYCLE = 50;
const int SCENARIO_REAPPLY_CYCLES = 25;
const int SCENARIO_MIN_HOLD_CYCLES = 75;

}

/*-------------------------------------------------------------------*/
/*!

 */
SampleTrainer::SampleTrainer()
: TrainerAgent()
{

}

/*-------------------------------------------------------------------*/
/*!

 */
SampleTrainer::~SampleTrainer()
{

}

/*-------------------------------------------------------------------*/
/*!

 */
bool
SampleTrainer::initImpl( CmdLineParser & cmd_parser )
{
	bool result = TrainerAgent::initImpl( cmd_parser );

#if 0
	ParamMap my_params;

	std::string formation_conf;
	my_map.add()
        						( &conf_path, "fconf" )
								;

	cmd_parser.parse( my_params );
#endif

	if ( cmd_parser.failed() )
	{
		std::cerr << "coach: ***WARNING*** detected unsupported options: ";
		cmd_parser.print( std::cerr );
		std::cerr << std::endl;
	}

	if ( ! result )
	{
		return false;
	}

	return true;
}

/*-------------------------------------------------------------------*/
/*!

 */

double random_gen(double min,double max){
	srand(time(0));
	double rand_int = rand();
	double rand_yek = rand_int/(double)RAND_MAX;
	rand_yek*=(max-min) + min;
	return rand_yek;
}
void
SampleTrainer::applyPenaltyQuickWinLayout()
{
    doRecover();

    std::string our_team = world().teamNameRight();
    if ( our_team.empty() )
    {
        our_team = "Rinobot-Team";
    }

    const std::string opp_team = world().teamNameLeft();
    const Vector2D ball_pos( -42.5, 0.0 );
    const Vector2D kicker_pos( -41.0, 0.0 );
    const Vector2D goal_pos( -52.5, 0.0 );
    const AngleDeg body_angle = ( goal_pos - kicker_pos ).th();

    doMoveBall( ball_pos, Vector2D( 0.0, 0.0 ) );
    doMovePlayer( our_team, 11, kicker_pos, body_angle );

    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == 11 )
        {
            continue;
        }
        const double y = ( unum - 6 ) * 5.0;
        doMovePlayer( our_team, unum, Vector2D( -20.0, y ), body_angle );
    }

    if ( ! opp_team.empty() )
    {
        doMovePlayer( opp_team, 1, Vector2D( -51.5, 0.5 ), 90.0 );
        for ( int unum = 2; unum <= 11; ++unum )
        {
            const double y = ( unum - 6 ) * 5.0;
            doMovePlayer( opp_team, unum, Vector2D( -25.0, y ), 180.0 );
        }
    }

    doChangeMode( PM_PenaltySetup_Right );
    std::cout << "trainer: [penalty_quick_win] setup ball=(-42.5,0) kicker=11"
              << std::endl;
}

void
SampleTrainer::applySideAwareShootRightLayout()
{
	std::string our_team = world().teamNameRight();
	if ( our_team.empty() )
	{
		our_team = "Rinobot-Team";
	}

	const std::string opp_team = world().teamNameLeft();

	doRecover();
	doChangeMode( PM_PlayOn );

	const Vector2D ball_pos( -48.5, 0.0 );
	const Vector2D kicker_pos( -48.0, 0.0 );
	const Vector2D goal_pos( -52.5, 0.0 );
	const AngleDeg body_angle = ( goal_pos - kicker_pos ).th();

	doMoveBall( ball_pos, Vector2D( 0.0, 0.0 ) );
	doMovePlayer( our_team, 9, kicker_pos, body_angle );

	for ( int unum = 1; unum <= 11; ++unum )
	{
		if ( unum == 9 )
		{
			continue;
		}

		const double y = ( unum - 6 ) * 4.0;
		doMovePlayer( our_team, unum, Vector2D( -30.0, y ), 0.0 );
	}

	if ( ! opp_team.empty() )
	{
		for ( int unum = 1; unum <= 11; ++unum )
		{
			const double y = ( unum - 6 ) * 4.0;
			doMovePlayer( opp_team, unum, Vector2D( 40.0, y ), 180.0 );
		}
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::writeTrainerScenarioMeta( const char * scenario_name,
                                         const int scenario_start_cycle,
                                         const int cycle_since_start,
                                         const Vector2D & carrier_pos,
                                         const Vector2D & ball_pos,
                                         const char * opponent_layout ) const
{
    const char * meta_path = std::getenv( PV_TRAINER_META_PATH_ENV );
    if ( ! meta_path || meta_path[0] == '\0' )
    {
        return;
    }

    std::ofstream out( meta_path, std::ios::trunc );
    if ( ! out )
    {
        return;
    }

    const int carrier_unum = trainerCarrierUnum();
    const double dist_to_goal = std::fabs( carrier_pos.x - ATTACK_GOAL_X );
    out << "{\n"
        << "  \"scenario_name\": \"" << scenario_name << "\",\n"
        << "  \"trainer_case\": \"" << trainerShootCase() << "\",\n"
        << "  \"forced_carrier_unum\": " << carrier_unum << ",\n"
        << "  \"forced_dist_to_goal\": " << dist_to_goal << ",\n"
        << "  \"scenario_start_cycle\": " << scenario_start_cycle << ",\n"
        << "  \"cycle_since_scenario_start\": " << cycle_since_start << ",\n"
        << "  \"forced_carrier_pos\": {\"x\": " << carrier_pos.x
        << ", \"y\": " << carrier_pos.y << "},\n"
        << "  \"forced_ball_pos\": {\"x\": " << ball_pos.x
        << ", \"y\": " << ball_pos.y << "},\n"
        << "  \"forced_opponent_layout\": \"" << opponent_layout << "\"\n"
        << "}\n";
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::applyControlledShootLayout( const char * scenario_name,
                                           const double dist_to_goal )
{
    std::string our_team = world().teamNameRight();
    if ( our_team.empty() )
    {
        our_team = "Rinobot-Team";
    }

    const std::string opp_team = world().teamNameLeft();
    const int carrier_unum = trainerCarrierUnum();
    const std::string layout_kind = trainerShootLayoutKind();
    const char * blocker_layout = std::getenv( PV_TRAINER_FIELD_BLOCKER_LAYOUT_ENV );
    if ( ! blocker_layout || blocker_layout[0] == '\0' )
    {
        blocker_layout = "frontal";
    }

    double carrier_y = 0.0;
    std::string opponent_layout = trainerShootCase();

    if ( layout_kind == "half_space_carrier" )
    {
        carrier_y = 14.0;
    }
    else if ( layout_kind == "wing_carrier" )
    {
        carrier_y = 28.0;
    }

    const double carrier_x = ATTACK_GOAL_X + dist_to_goal;
    const Vector2D carrier_pos( carrier_x, carrier_y );
    const Vector2D ball_pos( carrier_x - 0.5, carrier_y );
    const Vector2D goal_pos( ATTACK_GOAL_X, 0.0 );
    const AngleDeg body_angle = ( goal_pos - carrier_pos ).th();
    const double field_block_x = carrier_x - 2.0;

    doRecover();
    doChangeMode( PM_PlayOn );
    doMoveBall( ball_pos, Vector2D( 0.0, 0.0 ) );

    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == carrier_unum )
        {
            continue;
        }
        const double y = ( unum - 6 ) * 5.0;
        doMovePlayer( our_team, unum, Vector2D( -5.0, y ), 0.0 );
    }

    doMovePlayer( our_team, carrier_unum, carrier_pos, body_angle );

    if ( opp_team.empty() )
    {
        return;
    }

    const Vector2D far_bench( 45.0, 0.0 );
    for ( int unum = 2; unum <= 11; ++unum )
    {
        const double y = ( unum - 6 ) * 6.0;
        doMovePlayer( opp_team, unum, Vector2D( far_bench.x, y ), 0.0 );
    }

    if ( layout_kind == "open_goal_no_blockers" )
    {
        doMovePlayer( opp_team, 1, Vector2D( -50.0, 9.0 ), 90.0 );
        opponent_layout = "open_goal_no_blockers";
    }
    else if ( layout_kind == "goalie_only" )
    {
        doMovePlayer( opp_team, 1, Vector2D( -50.5, 0.0 ), 0.0 );
        opponent_layout = "goalie_only";
    }
    else if ( layout_kind == "goalie_plus_one_field" )
    {
        doMovePlayer( opp_team, 1, Vector2D( -50.5, 0.0 ), 0.0 );
        Vector2D blocker_pos( field_block_x, 0.0 );
        if ( std::strcmp( blocker_layout, "diagonal" ) == 0 )
        {
            blocker_pos.assign( field_block_x - 1.0, 3.0 );
        }
        else if ( std::strcmp( blocker_layout, "lane_line" ) == 0 )
        {
            blocker_pos.assign( field_block_x + 1.0, 5.0 );
        }
        doMovePlayer( opp_team, 2, blocker_pos, 0.0 );
        opponent_layout = "goalie_plus_one_field";
    }
    else if ( layout_kind == "match_like_blockers" )
    {
        doMovePlayer( opp_team, 1, Vector2D( -50.5, 0.0 ), 0.0 );
        doMovePlayer( opp_team, 2, Vector2D( field_block_x, 1.2 ), 0.0 );
        doMovePlayer( opp_team, 6, Vector2D( field_block_x, -2.0 ), 0.0 );
        opponent_layout = "match_like_blockers";
    }
    else
    {
        doMovePlayer( opp_team, 1, Vector2D( -50.5, 0.0 ), 0.0 );
    }

    const int cycle = world().time().cycle();
    static int s_meta_start_cycle = -1;
    if ( s_meta_start_cycle < 0 )
    {
        s_meta_start_cycle = cycle;
    }
    writeTrainerScenarioMeta( scenario_name,
                              s_meta_start_cycle,
                              cycle - s_meta_start_cycle,
                              carrier_pos,
                              ball_pos,
                              opponent_layout.c_str() );
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::runControlledShootScenarioLoop( const char * scenario_log_tag,
                                               const double default_dist_to_goal )
{
    static int s_scenario_start_cycle = -1;
    static bool s_hold_period_complete = false;
    const int cycle = world().time().cycle();
    const double dist_to_goal = trainerCarrierDistToGoal( default_dist_to_goal );

    if ( s_scenario_start_cycle < 0
         && cycle >= SCENARIO_MIN_START_CYCLE )
    {
        std::cout << "trainer: [" << scenario_log_tag << "] START case="
                  << trainerShootCase()
                  << " carrier=" << trainerCarrierUnum()
                  << " dist_to_goal=" << dist_to_goal
                  << " cycle=" << cycle
                  << std::endl;
        applyControlledShootLayout( scenario_log_tag, dist_to_goal );
        s_scenario_start_cycle = cycle;
        return;
    }

    if ( s_scenario_start_cycle >= 0
         && ! s_hold_period_complete )
    {
        const int hold_elapsed = cycle - s_scenario_start_cycle;
        const bool in_reapply_window = hold_elapsed < SCENARIO_REAPPLY_CYCLES;
        const bool should_reapply = in_reapply_window
            || ( hold_elapsed % 5 == 0 );

        if ( should_reapply )
        {
            applyControlledShootLayout( scenario_log_tag, dist_to_goal );
        }

        if ( hold_elapsed >= SCENARIO_MIN_HOLD_CYCLES )
        {
            std::cout << "trainer: [" << scenario_log_tag << "] hold COMPLETE"
                      << " cycle=" << cycle
                      << " held=" << hold_elapsed
                      << std::endl;
            s_hold_period_complete = true;
        }
        return;
    }

    if ( s_scenario_start_cycle >= 0
         && cycle % 5 == 0 )
    {
        applyControlledShootLayout( scenario_log_tag, dist_to_goal );
    }
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::actionImpl()
{
	if ( world().teamNameLeft().empty() )
	{
		doTeamNames();
		return;
	}

	if ( isSafeKickoffScenario() )
	{
		// Full-match lifecycle controller:
		//   (start) once for first half, (start) once after real halftime for second half.
		// Official protocol: trainer (start) == monitor (dispstart) → Stadium::kickOff().
		// NEVER (change_mode play_on). Requires server::coach_w_referee=true.
		// With auto_mode=false the server returns to before_kick_off at half time and
		// waits for another kickOff(); TimeOver is the definitive end (no further start).
		enum class Epoch
		{
			PreMatch = 0,
			FirstHalf = 1,
			HalfTime = 2,
			SecondHalf = 3,
			Finished = 4
		};

		static Epoch s_epoch = Epoch::PreMatch;
		static int s_start_count = 0;
		static bool s_start_pending = false;
		static int s_pending_since_cycle = -1;
		static int s_last_start_cycle = -1;
		static std::string s_pending_reason;
		static std::string s_pending_prev_mode;
		static bool s_first_half_play_on = false;
		static bool s_second_half_play_on = false;
		static bool s_halftime_observed = false;
		static bool s_time_over_observed = false;
		static bool s_timed_out = false;
		static bool s_termination_config_checked = false;
		static bool s_termination_config_ok = false;
		static bool s_probe_sideline_done = false;
		static bool s_probe_endline_done = false;
		static bool s_kick_in_seen = false;
		static bool s_endline_restart_seen = false;
		static int s_first_cycle = -1;
		static int s_first_play_on_cycle = -1;
		static int s_probe_sideline_cycle = -1;
		static int s_probe_endline_cycle = -1;
		static int s_before_kickoff_stable = 0;
		static GameMode::Type s_last_type = GameMode::MODE_MAX;
		static SideID s_last_side = NEUTRAL;
		static const int kStartAckTimeoutCycles = 80;
		static const int kStartCooldownCycles = 20;
		static const int kBeforeKickOffReadyCycles = 3;

		const int cycle = world().time().cycle();
		const GameMode & mode = world().gameMode();
		const GameMode::Type type = mode.type();
		const SideID side = mode.side();
		const std::string label = gameModeLabel( mode );
		const bool probe = safeKickoffRefereeProbeEnabled();
		const int playon_timeout = safeKickoffPlayOnTimeoutCycles();
		const bool teams_ready = ! world().teamNameLeft().empty()
		    && ! world().teamNameRight().empty();

		auto epochName = []( Epoch e ) -> const char *
		{
			switch ( e )
			{
			case Epoch::PreMatch: return "pre_match";
			case Epoch::FirstHalf: return "first_half";
			case Epoch::HalfTime: return "half_time";
			case Epoch::SecondHalf: return "second_half";
			case Epoch::Finished: return "finished";
			}
			return "unknown";
		};

		if ( s_first_cycle < 0 )
		{
			s_first_cycle = cycle;
			std::cout << "trainer: [safe_kickoff] armed at cycle=" << cycle
			          << " wall=" << wallClockNowIso()
			          << " mode=" << label
			          << " probe=" << ( probe ? "on" : "off" )
			          << " playon_timeout_cycles=" << playon_timeout
			          << " lifecycle=full_match"
			          << " protocol=(start)  # monitor KickOff == (dispstart)"
			          << " expected_start_count=2"
			          << std::endl;
		}

		// Refuse to start if the server still has extras/penalties enabled.
		// Defaults in rcssserver are nr_extra_halfs=2, penalty_shoot_outs=true;
		// a draw then emits time_extended instead of regulation time_over.
		if ( ! s_termination_config_checked )
		{
			const ServerParam & SP = ServerParam::i();
			s_termination_config_checked = true;
			s_termination_config_ok = ( SP.nrExtraHalfs() == 0
			                           && ! SP.penaltyShootOuts()
			                           && ! SP.goldenGoal() );
			std::cout << "trainer: [safe_kickoff] termination_config"
			          << " nr_extra_halfs=" << SP.nrExtraHalfs()
			          << " penalty_shoot_outs="
			          << ( SP.penaltyShootOuts() ? "true" : "false" )
			          << " golden_goal=" << ( SP.goldenGoal() ? "true" : "false" )
			          << " ok=" << ( s_termination_config_ok ? "true" : "false" )
			          << " cycle=" << cycle
			          << std::endl;
			if ( ! s_termination_config_ok )
			{
				std::cout << "trainer: [safe_kickoff] FAIL configuration_not_applied"
				          << " refusing_(start)"
				          << " require nr_extra_halfs=0 penalty_shoot_outs=false golden_goal=false"
				          << std::endl;
			}
		}
		if ( ! s_termination_config_ok )
		{
			return;
		}

		if ( type != s_last_type || side != s_last_side )
		{
			std::cout << "trainer: [safe_kickoff] playmode_change cycle=" << cycle
			          << " wall=" << wallClockNowIso()
			          << " from=" << gameModeTypeName( s_last_type )
			          << ( s_last_side == LEFT ? "_l"
			               : s_last_side == RIGHT ? "_r" : "" )
			          << " to=" << label
			          << " epoch=" << epochName( s_epoch )
			          << " start_count=" << s_start_count
			          << std::endl;

			// Acknowledge a pending (start) when server leaves before_kick_off for kick_off.
			if ( s_start_pending
			     && s_last_type == GameMode::BeforeKickOff
			     && type == GameMode::KickOff_ )
			{
				std::cout << "trainer: [safe_kickoff] start_ack"
				          << " reason=" << s_pending_reason
				          << " ok=true"
				          << " cycle=" << cycle
				          << " wall=" << wallClockNowIso()
				          << " previous_mode=" << s_pending_prev_mode
				          << " posterior_mode=" << label
				          << " start_count=" << s_start_count
				          << " epoch=" << epochName( s_epoch )
				          << std::endl;
				s_start_pending = false;
				s_pending_since_cycle = -1;
				if ( s_pending_reason == "first_half_start" )
				{
					s_epoch = Epoch::FirstHalf;
				}
				else if ( s_pending_reason == "second_half_start" )
				{
					s_epoch = Epoch::SecondHalf;
				}
			}

			s_last_type = type;
			s_last_side = side;
		}

		if ( type == GameMode::TimeOver )
		{
			if ( ! s_time_over_observed )
			{
				s_time_over_observed = true;
				s_epoch = Epoch::Finished;
				std::cout << "trainer: [safe_kickoff] normal_time_over cycle=" << cycle
				          << " wall=" << wallClockNowIso()
				          << " start_count=" << s_start_count
				          << " first_half_play_on=" << ( s_first_half_play_on ? "true" : "false" )
				          << " second_half_play_on=" << ( s_second_half_play_on ? "true" : "false" )
				          << std::endl;
			}
			return;
		}

		// Real halftime: referee callHalfTime() → before_kick_off AFTER first-half play_on.
		// Not the same as match-end TimeOver. Goals use after_goal→kick_off, not before_kick_off.
		if ( type == GameMode::BeforeKickOff
		     && s_first_half_play_on
		     && s_epoch == Epoch::FirstHalf
		     && ! s_start_pending )
		{
			s_halftime_observed = true;
			s_epoch = Epoch::HalfTime;
			s_before_kickoff_stable = 0;
			std::cout << "trainer: [safe_kickoff] halftime_observed cycle=" << cycle
			          << " wall=" << wallClockNowIso()
			          << " mode=" << label
			          << " note=awaiting_second_half_start"
			          << std::endl;
		}

		if ( type == GameMode::BeforeKickOff )
		{
			++s_before_kickoff_stable;
		}
		else
		{
			s_before_kickoff_stable = 0;
		}

		if ( s_start_pending
		     && s_pending_since_cycle >= 0
		     && ( cycle - s_pending_since_cycle ) > kStartAckTimeoutCycles )
		{
			std::cout << "trainer: [safe_kickoff] FAIL start_ack_timeout"
			          << " reason=" << s_pending_reason
			          << " cycle=" << cycle
			          << " waited=" << ( cycle - s_pending_since_cycle )
			          << " mode=" << label
			          << " start_count=" << s_start_count
			          << std::endl;
			// Allow a single controlled retry for the same half only.
			s_start_pending = false;
			s_pending_since_cycle = -1;
			--s_start_count;
			if ( s_start_count < 0 )
			{
				s_start_count = 0;
			}
		}

		const bool may_start_first = ( s_epoch == Epoch::PreMatch )
		    && s_start_count == 0
		    && ! s_first_half_play_on;
		const bool may_start_second = ( s_epoch == Epoch::HalfTime )
		    && s_start_count == 1
		    && s_halftime_observed
		    && s_first_half_play_on
		    && ! s_second_half_play_on
		    && ! s_time_over_observed;
		const bool cooldown_ok = ( s_last_start_cycle < 0 )
		    || ( cycle - s_last_start_cycle ) >= kStartCooldownCycles;
		const bool restart_mode = ( type == GameMode::PlayOn
		                            || type == GameMode::KickIn_
		                            || type == GameMode::CornerKick_
		                            || type == GameMode::GoalKick_
		                            || type == GameMode::FreeKick_
		                            || type == GameMode::KickOff_
		                            || type == GameMode::AfterGoal_ );

		if ( ( may_start_first || may_start_second )
		     && ! s_start_pending
		     && ! s_time_over_observed
		     && s_epoch != Epoch::Finished
		     && teams_ready
		     && type == GameMode::BeforeKickOff
		     && ! restart_mode
		     && cooldown_ok
		     && s_before_kickoff_stable >= kBeforeKickOffReadyCycles
		     && s_start_count < 2 )
		{
			const char * reason = may_start_first ? "first_half_start" : "second_half_start";
			const std::string prev = label;
			const bool ok = doKickOff();
			++s_start_count;
			s_start_pending = true;
			s_pending_since_cycle = cycle;
			s_last_start_cycle = cycle;
			s_pending_reason = reason;
			s_pending_prev_mode = prev;
			std::cout << "trainer: [safe_kickoff] sent_command=(start)"
			          << " reason=" << reason
			          << " ok=" << ( ok ? "true" : "false" )
			          << " cycle=" << cycle
			          << " wall=" << wallClockNowIso()
			          << " previous_mode=" << prev
			          << " posterior_mode=pending_ack"
			          << " start_count=" << s_start_count
			          << " epoch=" << epochName( s_epoch )
			          << " note=never_change_mode_play_on"
			          << std::endl;
			return;
		}

		if ( type == GameMode::KickOff_
		     && s_epoch == Epoch::PreMatch
		     && s_start_count == 0 )
		{
			// auto_mode (or external kickoff) already active — do not force play_on.
			s_start_count = 1;
			s_epoch = Epoch::FirstHalf;
			std::cout << "trainer: [safe_kickoff] kick_off_already_active cycle="
			          << cycle
			          << " wall=" << wallClockNowIso()
			          << " mode=" << label
			          << " action=wait_for_natural_play_on"
			          << " start_count=" << s_start_count
			          << std::endl;
		}

		if ( type == GameMode::PlayOn )
		{
			if ( s_epoch == Epoch::FirstHalf || s_epoch == Epoch::PreMatch )
			{
				if ( ! s_first_half_play_on )
				{
					s_first_half_play_on = true;
					s_first_play_on_cycle = cycle;
					s_epoch = Epoch::FirstHalf;
					std::cout << "trainer: [safe_kickoff] first_play_on cycle=" << cycle
					          << " wall=" << wallClockNowIso()
					          << " start_count=" << s_start_count
					          << std::endl;
				}
			}
			else if ( s_epoch == Epoch::SecondHalf || s_epoch == Epoch::HalfTime )
			{
				if ( ! s_second_half_play_on )
				{
					s_second_half_play_on = true;
					s_epoch = Epoch::SecondHalf;
					std::cout << "trainer: [safe_kickoff] second_play_on cycle=" << cycle
					          << " wall=" << wallClockNowIso()
					          << " start_count=" << s_start_count
					          << std::endl;
				}
			}
		}

		if ( ! s_first_half_play_on
		     && ! s_timed_out
		     && s_first_cycle >= 0
		     && ( cycle - s_first_cycle ) > playon_timeout )
		{
			s_timed_out = true;
			std::cout << "trainer: [safe_kickoff] FAIL timeout_waiting_play_on"
			          << " cycle=" << cycle
			          << " wall=" << wallClockNowIso()
			          << " waited=" << ( cycle - s_first_cycle )
			          << " mode=" << label
			          << std::endl;
		}

		if ( type == GameMode::KickIn_ )
		{
			s_kick_in_seen = true;
		}
		if ( type == GameMode::CornerKick_ || type == GameMode::GoalKick_ )
		{
			s_endline_restart_seen = true;
		}

		if ( probe && s_first_half_play_on && s_epoch == Epoch::FirstHalf )
		{
			if ( ! s_probe_sideline_done
			     && type == GameMode::PlayOn
			     && cycle >= s_first_play_on_cycle + 20 )
			{
				const Vector2D oob( 0.0, 36.0 );
				const bool mok = doMoveBall( oob, Vector2D( 0.0, 0.0 ) );
				s_probe_sideline_done = true;
				s_probe_sideline_cycle = cycle;
				std::cout << "trainer: [safe_kickoff] probe_sideline"
				          << " command=(move (ball) 0 36)"
				          << " ok=" << ( mok ? "true" : "false" )
				          << " cycle=" << cycle
				          << " wall=" << wallClockNowIso()
				          << " expect=kick_in"
				          << std::endl;
				return;
			}

			if ( s_probe_sideline_done
			     && ! s_probe_endline_done
			     && s_kick_in_seen
			     && type == GameMode::PlayOn
			     && cycle >= s_probe_sideline_cycle + 30 )
			{
				const Vector2D oob( 53.5, 20.0 );
				const bool mok = doMoveBall( oob, Vector2D( 0.0, 0.0 ) );
				s_probe_endline_done = true;
				s_probe_endline_cycle = cycle;
				std::cout << "trainer: [safe_kickoff] probe_endline"
				          << " command=(move (ball) 53.5 20)"
				          << " ok=" << ( mok ? "true" : "false" )
				          << " cycle=" << cycle
				          << " wall=" << wallClockNowIso()
				          << " expect=goal_kick_or_corner"
				          << std::endl;
				return;
			}

			if ( s_probe_endline_done
			     && cycle == s_probe_endline_cycle + 200 )
			{
				std::cout << "trainer: [safe_kickoff] probe_summary"
				          << " kick_in_seen=" << ( s_kick_in_seen ? "true" : "false" )
				          << " endline_restart_seen="
				          << ( s_endline_restart_seen ? "true" : "false" )
				          << " first_play_on=" << s_first_play_on_cycle
				          << " cycle=" << cycle
				          << std::endl;
			}
		}

		return;
	}

	if ( isPenaltyQuickWinScenario() )
	{
		static int s_stage = 0;
		static int s_start_cycle = -1;
		const int cycle = world().time().cycle();

		if ( world().teamNameLeft().empty() )
		{
			doTeamNames();
			return;
		}

		if ( s_start_cycle < 0
		     && cycle >= 10 )
		{
			applyPenaltyQuickWinLayout();
			s_start_cycle = cycle;
			s_stage = 1;
			return;
		}

		if ( s_stage == 1
		     && cycle >= s_start_cycle + 8 )
		{
			doChangeMode( PM_PenaltyReady_Right );
			std::cout << "trainer: [penalty_quick_win] ready at cycle "
			          << cycle << std::endl;
			s_stage = 2;
			return;
		}

		if ( s_stage == 2
		     && cycle >= s_start_cycle + 16 )
		{
			doChangeMode( PM_PenaltyTaken_Right );
			std::cout << "trainer: [penalty_quick_win] taken at cycle "
			          << cycle << std::endl;
			s_stage = 3;
			return;
		}

		return;
	}

	if ( isForcePlayOnScenario() )
	{
		static bool s_force_play_on_done = false;
		const int cycle = world().time().cycle();

		if ( world().teamNameLeft().empty() )
		{
			doTeamNames();
			return;
		}

		if ( ! s_force_play_on_done
		     && cycle >= 50 )
		{
			doRecover();
			doChangeMode( PM_PlayOn );
			std::cout << "trainer: [force_play_on] play_on at cycle "
			          << cycle
			          << std::endl;
			s_force_play_on_done = true;
		}

		return;
	}

	if ( isSideAwareShootRightScenario() )
	{
		static int s_scenario_start_cycle = -1;
		static bool s_hold_period_complete = false;
		const int cycle = world().time().cycle();

		if ( s_scenario_start_cycle < 0
		     && cycle >= SCENARIO_MIN_START_CYCLE )
		{
			std::string our_team = world().teamNameRight();
			if ( our_team.empty() )
			{
				our_team = "Rinobot-Team";
			}

			std::cout << "trainer: [side_aware_shoot_right] scenario START at cycle "
			          << cycle
			          << " our_team=" << our_team
			          << " opp_team=" << world().teamNameLeft()
			          << " (hold " << SCENARIO_MIN_HOLD_CYCLES
			          << " cycles, re-apply " << SCENARIO_REAPPLY_CYCLES
			          << " cycles)"
			          << std::endl;

			applySideAwareShootRightLayout();

			std::cout << "trainer: [side_aware_shoot_right] ball=(-48.5, 0)"
			          << " player 9=(-48, 0) body_deg=180"
			          << " play_mode=play_on"
			          << std::endl;

			s_scenario_start_cycle = cycle;
			return;
		}

		if ( s_scenario_start_cycle >= 0
		     && ! s_hold_period_complete )
		{
			const int hold_elapsed = cycle - s_scenario_start_cycle;
			const bool in_reapply_window = hold_elapsed < SCENARIO_REAPPLY_CYCLES;
			const bool should_reapply = in_reapply_window
				|| ( hold_elapsed % 5 == 0 );

			if ( should_reapply )
			{
				applySideAwareShootRightLayout();

				if ( in_reapply_window
				     && ( hold_elapsed % 5 == 0
				          || hold_elapsed == SCENARIO_REAPPLY_CYCLES - 1 ) )
				{
					std::cout << "trainer: [side_aware_shoot_right] re-apply at cycle "
					          << cycle
					          << " (hold_elapsed=" << hold_elapsed
					          << "/" << SCENARIO_MIN_HOLD_CYCLES
					          << ")"
					          << std::endl;
				}
				else if ( ! in_reapply_window
				          && hold_elapsed % 5 == 0 )
				{
					std::cout << "trainer: [side_aware_shoot_right] maintain at cycle "
					          << cycle
					          << " (hold_elapsed=" << hold_elapsed
					          << "/" << SCENARIO_MIN_HOLD_CYCLES
					          << ")"
					          << std::endl;
				}
			}

			if ( hold_elapsed >= SCENARIO_MIN_HOLD_CYCLES )
			{
				std::cout << "trainer: [side_aware_shoot_right] hold period COMPLETE at cycle "
				          << cycle
				          << " (held " << hold_elapsed << " cycles)"
				          << std::endl;
				s_hold_period_complete = true;
			}

			return;
		}

        return;
    }

    if ( isInside17ChainShootScenario() )
    {
        runControlledShootScenarioLoop( PV_TRAINER_SCENARIO_INSIDE17_CHAIN_SHOOT,
                                          16.0 );
        return;
    }

    if ( isInside30ShootBlockerScenario() )
    {
        runControlledShootScenarioLoop( PV_TRAINER_SCENARIO_INSIDE30_BLOCKER_CENTER,
                                          27.0 );
        return;
    }

    srand(time(0));
	cout<<"****"<<world().time().cycle()<<endl;
	doChangeMode( PM_PlayOn );
	if(world().time().cycle()<100)
		return;
	static int state = 0;
	for(int i=1;i<11;i++){
		doMovePlayer( config().teamName(),
				i, // uniform number
				Vector2D(-52,i*2),
				0 );

	}
	for(int i=3;i<=11;i++){
		doMovePlayer( world().teamNameRight(),
				i, // uniform number
				Vector2D(52,i*2+20),
				0 );

	}
	doRecover();

	if(exist_opp_kickable()/* || world().gameMode().type()!=PM_PlayOn*/)
		state = 0;
	if(state==0){
		state = 1;
		Vector2D pos11(random_gen(-10,10),random_gen(-10,10));
		doMovePlayer( world().teamNameLeft(),
				11, // uniform number
				pos11,
				0 );
		Vector2D pos2 = Vector2D::polar2vector(random_gen(-10,20),(Vector2D(52,0)-pos11).th()) + pos11 + Vector2D(random_gen(-15,5),random_gen(-5,5));
		doMovePlayer( world().teamNameRight(),
				2, // uniform number
				Vector2D(10,0),
				0 );


		// move ball to center
		doMoveBall( pos11 + Vector2D( 0.5, 0.0 ),
				Vector2D( 0.0, 0.0 ) );
		// change playmode to play_on

	}

	doSay( "move player" );
	//////////////////////////////////////////////////////////////////
	// Add your code here.

	//    sampleAction();
	//recoverForever();
	//doSubstitute();
	//    doKeepaway();
}

/*-------------------------------------------------------------------*/
/*!

 */
#include <cmath>

void
SampleTrainer::sampleAction()
{
	// sample training to test a ball interception.

	static int ball_time_inter = 1000;
	static int xx = 0;
	if(world().existKickablePlayer()){
		xx =1;
		ball_time_inter = world().time().cycle();
	}
	if((ball_time_inter +3 < world().time().cycle() && xx==1)){
		xx=0;
		doMoveBall( Vector2D( 0.0, 0.0 ),
				Vector2D::polar2vector(3,90));
		Vector2D pos = Vector2D::polar2vector(20,90);
		pos += Vector2D(rand()/RAND_MAX*2-1,rand()/RAND_MAX*2-1);
		double angle = rand()/RAND_MAX*360 - 180;
		doMovePlayer( config().teamName(),
				2, // uniform number
				pos,
				angle );
	}
	if(world().ball().pos().y > 30){
		xx=0;
		doMoveBall( Vector2D( 0.0, 0.0 ),
				Vector2D::polar2vector(3,90));
		Vector2D pos = Vector2D::polar2vector(20,90);
		pos += Vector2D(rand()/RAND_MAX*2-1,rand()/RAND_MAX*2-1);
		double angle = rand()/RAND_MAX*360 - 180;
		doMovePlayer( config().teamName(),
				2, // uniform number
				pos,
				angle );
	}

	return;
	static int s_state = 0;
	static int s_wait_counter = 0;

	static Vector2D s_last_player_move_pos;

	if ( world().existKickablePlayer() )
	{
		s_state = 1;
	}

	switch ( s_state ) {
	case 0:
		// nothing to do
		break;
	case 1:
		// exist kickable left player

		// recover stamina
		doRecover();
		// move ball to center
		doMoveBall( Vector2D( 0.0, 0.0 ),
				Vector2D( 0.0, 0.0 ) );
		// change playmode to play_on
		doChangeMode( PM_PlayOn );
		{
			// move player to random point
			UniformReal uni01( 0.0, 1.0 );
			Vector2D move_pos
			= Vector2D::polar2vector( 15.0, //20.0,
					AngleDeg( 360.0 * uni01() ) );
			s_last_player_move_pos = move_pos;

			doMovePlayer( config().teamName(),
					1, // uniform number
					move_pos,
					move_pos.th() - 180.0 );
		}
		// change player type
		{
			static int type = 0;
			doChangePlayerType( world().teamNameLeft(), 1, type );
			type = ( type + 1 ) % PlayerParam::i().playerTypes();
		}

		doSay( "move player" );
		s_state = 2;
		std::cout << "trainer: actionImpl init episode." << std::endl;
		break;
	case 2:
		++s_wait_counter;
		if ( s_wait_counter > 3
				&& ! world().playersLeft().empty() )
		{
			// add velocity to the ball
			//UniformReal uni_spd( 2.7, 3.0 );
			//UniformReal uni_spd( 2.5, 3.0 );
			UniformReal uni_spd( 2.3, 2.7 );
			//UniformReal uni_ang( -50.0, 50.0 );
			UniformReal uni_ang( -10.0, 10.0 );
			Vector2D velocity
			= Vector2D::polar2vector( uni_spd(),
					s_last_player_move_pos.th()
					+ uni_ang() );
			doMoveBall( Vector2D( 0.0, 0.0 ),
					velocity );
			s_state = 0;
			s_wait_counter = 0;
			std::cout << "trainer: actionImpl start ball" << std::endl;
		}
		break;

	}
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::recoverForever()
{
	if ( world().playersLeft().empty() )
	{
		return;
	}

	if ( world().time().stopped() == 0
			&& world().time().cycle() % 50 == 0 )
	{
		// recover stamina
		doRecover();
	}
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::doSubstitute()
{
	static bool s_substitute = false;
	if ( ! s_substitute
			&& world().time().cycle() == 0
			&& world().time().stopped() >= 10 )
	{
		std::cerr << "trainer " << world().time() << " team name = "
				<< world().teamNameLeft()
				<< std::endl;

		if ( ! world().teamNameLeft().empty() )
		{
            UniformInt uni( 0, PlayerParam::i().ptMax() );
			doChangePlayerType( world().teamNameLeft(),
					1,
					uni() );

			s_substitute = true;
		}
	}

	if ( world().time().stopped() == 0
			&& world().time().cycle() % 100 == 1
			&& ! world().teamNameLeft().empty() )
	{
		static int type = 0;
		doChangePlayerType( world().teamNameLeft(), 1, type );
		type = ( type + 1 ) % PlayerParam::i().playerTypes();
	}
}

/*-------------------------------------------------------------------*/
/*!

 */
void
SampleTrainer::doKeepaway()
{
	if ( world().trainingTime() == world().time() )
	{
		std::cerr << "trainer: "
				<< world().time()
				<< " keepaway training time." << std::endl;
	}

}

bool SampleTrainer::exist_opp_kickable(){
	for(int i=1;i<=11;i++){
		const CoachPlayerObject * opp = world().teammate(i);
		if(opp!=NULL){
			const PlayerType * ptype = opp->playerTypePtr();
			if(opp->pos().dist(world().ball().pos()) < ptype->kickableArea())
				return true;
		}
	}
	return false;
}
