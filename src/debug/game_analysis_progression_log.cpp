#include "game_analysis_progression_log.h"

#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <deque>
#include <map>

namespace {

const int PROGRESSION_INTERVAL = 8;
const double CARRIER_MIN_X = 20.0;
const double MARKED_OPP_DIST = 3.0;
const double UNMARKED_OPP_DIST = 5.0;
const double PRESSURE_OPP_DIST = 6.0;
const double DANGER_ZONE_GOAL_DIST = 30.0;
const double MAX_PASS_DIST = 30.0;
const int MAX_PASS_OPTIONS_PER_SNAPSHOT = 8;
const int POSSESSION_NET_X_WINDOW = 12;

struct PossessionCarrier {
    bool valid = false;
    bool kickable_by_us = false;
    int unum = 0;
    rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
    const char * reason = "";
};

struct DefensiveLineInfo {
    double line_x = -1000.0;
    int between_ball_and_goal = 0;
    int behind_ball = 0;
    int compact_band = 0;
    int presser_unum = 0;
    double presser_dist = -1.0;
    rcsc::Vector2D presser_pos = rcsc::Vector2D::INVALIDATED;
};

struct PossessionSequenceState {
    bool active = false;
    int start_cycle = -1;
    int end_cycle = -1;
    int carrier_unum = 0;
    int pass_count = 0;
    int forward_passes = 0;
    int backward_passes = 0;
    int lateral_passes = 0;
    double start_carrier_x = 0.0;
    double last_carrier_x = 0.0;
    int line_break_option_cycles = 0;
    int line_break_option_count = 0;
    int safe_pass_cycles = 0;
    bool had_line_break_option = false;
    bool line_break_chosen = false;
    bool ended_with_loss = false;
    int loss_opponent_unum = 0;
    bool midfield_presser_recovery = false;
    std::deque< double > carrier_x_samples;
};

PossessionSequenceState S_possession;
std::map< int, rcsc::Vector2D > S_last_tm_pos;
int S_last_progression_cycle = -1000;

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

bool
appendProgressionLine( const char * json_line )
{
    return GameAnalysisLogger::i().appendProgressionAnalysisLine( json_line );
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

const char *
classifyPassDirection( const double dx )
{
    if ( dx > 1.0 )
    {
        return "forward";
    }
    if ( dx < -1.0 )
    {
        return "backward";
    }
    return "lateral";
}

bool
isCentralOrHalfSpaceLane( const char * lane )
{
    return lane
        && ( std::strcmp( lane, "center" ) == 0
             || std::strcmp( lane, "half_space" ) == 0 );
}

PossessionCarrier
detectPossessionCarrier( const rcsc::WorldModel & wm )
{
    PossessionCarrier carrier;
    const rcsc::Vector2D ball_pos = wm.ball().pos();

    if ( wm.self().isKickable() )
    {
        carrier.valid = true;
        carrier.kickable_by_us = true;
        carrier.unum = wm.self().unum();
        carrier.pos = wm.self().pos();
        carrier.reason = "self_kickable";
        return carrier;
    }

    if ( wm.kickableTeammate() )
    {
        const rcsc::PlayerObject * tm = wm.kickableTeammate();
        carrier.valid = true;
        carrier.kickable_by_us = true;
        carrier.unum = tm->unum();
        carrier.pos = tm->pos();
        carrier.reason = "teammate_kickable";
        return carrier;
    }

    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromBall();
    if ( tms.empty() || ! tms.front() || ! tms.front()->pos().isValid() )
    {
        return carrier;
    }

    const double tm_dist = tms.front()->distFromBall();
    double opp_dist = 1000.0;
    if ( ! wm.opponentsFromBall().empty() && wm.opponentsFromBall().front() )
    {
        opp_dist = wm.opponentsFromBall().front()->distFromBall();
    }

    if ( tm_dist <= 2.5 && tm_dist + 0.3 < opp_dist )
    {
        carrier.valid = true;
        carrier.unum = tms.front()->unum();
        carrier.pos = tms.front()->pos();
        carrier.reason = "nearest_teammate_controls_ball";
    }
    return carrier;
}

bool
shouldAnalyzeProgression( const rcsc::WorldModel & wm,
                          const PossessionCarrier & carrier )
{
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    if ( ! carrier.valid || ! carrier.pos.isValid() )
    {
        return false;
    }
    if ( carrier.unum == 9 || carrier.unum == 10 || carrier.unum == 11 )
    {
        return true;
    }
    if ( carrier.pos.x > CARRIER_MIN_X )
    {
        return true;
    }
    return gameAnalysisFieldZone( wm ) == GameAnalysisFieldZone::attacking_third;
}

bool
shouldSnapshotThisCycle( const rcsc::WorldModel & wm,
                         const PossessionCarrier & carrier )
{
    if ( carrier.kickable_by_us )
    {
        return true;
    }
    return ( wm.time().cycle() % PROGRESSION_INTERVAL ) == 0;
}

DefensiveLineInfo
analyzeDefensiveLine( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & carrier_pos )
{
    DefensiveLineInfo info;
    std::vector< double > ahead_xs;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || ! opp->pos().isValid() )
        {
            continue;
        }
        const rcsc::Vector2D & pos = opp->pos();
        if ( pos.x > carrier_pos.x - 1.0 )
        {
            ++info.between_ball_and_goal;
            if ( pos.x > carrier_pos.x + 1.0 )
            {
                ahead_xs.push_back( pos.x );
            }
        }
        else
        {
            ++info.behind_ball;
        }

        const double press_band = std::fabs( pos.x - carrier_pos.x );
        if ( press_band <= 8.0 )
        {
            const double d = pos.dist( carrier_pos );
            if ( info.presser_dist < 0.0 || d < info.presser_dist )
            {
                info.presser_dist = d;
                info.presser_unum = unum;
                info.presser_pos = pos;
            }
        }
    }

    if ( ! ahead_xs.empty() )
    {
        std::sort( ahead_xs.begin(), ahead_xs.end() );
        const std::size_t line_index = std::min( std::size_t( 3 ), ahead_xs.size() - 1 );
        info.line_x = ahead_xs[line_index];
        const double band_lo = info.line_x;
        const double band_hi = info.line_x + 8.0;
        for ( int unum = 1; unum <= 11; ++unum )
        {
            const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
            if ( ! opp || ! opp->pos().isValid() )
            {
                continue;
            }
            if ( opp->pos().x >= band_lo && opp->pos().x <= band_hi )
            {
                ++info.compact_band;
            }
        }
    }
    return info;
}

bool
receiverOnside( const rcsc::WorldModel & wm,
                const rcsc::Vector2D & pos )
{
    if ( ! rcsc::ServerParam::i().useOffside() )
    {
        return true;
    }
    return pos.x < wm.offsideLineX() - 0.5;
}

void
finalizePossessionSequence( const rcsc::WorldModel & wm,
                            const char * end_reason )
{
    if ( ! S_possession.active )
    {
        return;
    }

    S_possession.end_cycle = wm.time().cycle();
    double net_x = 0.0;
    if ( ! S_possession.carrier_x_samples.empty() )
    {
        net_x = S_possession.carrier_x_samples.back()
            - S_possession.carrier_x_samples.front();
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "possession_sequence_summary" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "start_cycle" );
    writer.Int( S_possession.start_cycle );
    writer.Key( "end_cycle" );
    writer.Int( S_possession.end_cycle );
    writer.Key( "duration_cycles" );
    writer.Int( S_possession.end_cycle - S_possession.start_cycle );
    writer.Key( "end_reason" );
    writer.String( end_reason ? end_reason : "unknown" );
    writer.Key( "carrier_unum" );
    writer.Int( S_possession.carrier_unum );
    writer.Key( "pass_count" );
    writer.Int( S_possession.pass_count );
    writer.Key( "forward_passes" );
    writer.Int( S_possession.forward_passes );
    writer.Key( "backward_passes" );
    writer.Int( S_possession.backward_passes );
    writer.Key( "lateral_passes" );
    writer.Int( S_possession.lateral_passes );
    writer.Key( "net_x_progress" );
    writer.Double( net_x );
    writer.Key( "no_net_progress" );
    writer.Bool( net_x < 2.0 && S_possession.pass_count >= 2 );
    writer.Key( "backward_or_lateral_dominant" );
    writer.Bool( S_possession.backward_passes + S_possession.lateral_passes
                 > S_possession.forward_passes );
    writer.Key( "had_line_break_option" );
    writer.Bool( S_possession.had_line_break_option );
    writer.Key( "line_break_option_count" );
    writer.Int( S_possession.line_break_option_count );
    writer.Key( "line_break_chosen" );
    writer.Bool( S_possession.line_break_chosen );
    writer.Key( "ended_with_loss" );
    writer.Bool( S_possession.ended_with_loss );
    writer.Key( "loss_opponent_unum" );
    writer.Int( S_possession.loss_opponent_unum );
    writer.Key( "midfield_presser_recovery" );
    writer.Bool( S_possession.midfield_presser_recovery );
    writer.EndObject();

    appendProgressionLine( buffer.GetString() );
    S_possession = PossessionSequenceState();
}

void
updatePossessionSequence( const rcsc::WorldModel & wm,
                          const PossessionCarrier & carrier,
                          const DefensiveLineInfo & line,
                          int line_break_options,
                          bool kickable_pass_this_cycle )
{
    const bool opp_controls
        = ! wm.opponentsFromBall().empty()
        && wm.opponentsFromBall().front()
        && wm.teammatesFromBall().empty();
    const bool opp_closer
        = ! wm.opponentsFromBall().empty()
        && wm.opponentsFromBall().front()
        && ! wm.teammatesFromBall().empty()
        && wm.teammatesFromBall().front()
        && wm.opponentsFromBall().front()->distFromBall()
               + 0.2 < wm.teammatesFromBall().front()->distFromBall();

    if ( opp_controls || opp_closer )
    {
        if ( S_possession.active )
        {
            S_possession.ended_with_loss = true;
            if ( wm.opponentsFromBall().front() )
            {
                S_possession.loss_opponent_unum
                    = wm.opponentsFromBall().front()->unum();
            }
            if ( line.presser_dist >= 0.0 && line.presser_dist <= 4.0 )
            {
                S_possession.midfield_presser_recovery = true;
            }
            finalizePossessionSequence( wm, "ball_lost" );
        }
        return;
    }

    if ( ! carrier.valid )
    {
        if ( S_possession.active )
        {
            finalizePossessionSequence( wm, "no_carrier" );
        }
        return;
    }

    if ( S_possession.active
         && S_possession.carrier_unum != carrier.unum )
    {
        finalizePossessionSequence( wm, "carrier_changed" );
    }

    if ( ! S_possession.active )
    {
        S_possession.active = true;
        S_possession.start_cycle = wm.time().cycle();
        S_possession.carrier_unum = carrier.unum;
        S_possession.start_carrier_x = carrier.pos.x;
        S_possession.last_carrier_x = carrier.pos.x;
        S_possession.carrier_x_samples.clear();
    }

    S_possession.last_carrier_x = carrier.pos.x;
    S_possession.carrier_x_samples.push_back( carrier.pos.x );
    if ( static_cast< int >( S_possession.carrier_x_samples.size() )
         > POSSESSION_NET_X_WINDOW )
    {
        S_possession.carrier_x_samples.pop_front();
    }

    if ( line_break_options > 0 )
    {
        S_possession.had_line_break_option = true;
        S_possession.line_break_option_count += line_break_options;
        ++S_possession.line_break_option_cycles;
    }
    if ( kickable_pass_this_cycle )
    {
        ++S_possession.pass_count;
    }
}

void
writeOffensiveProgressionSnapshot( const rcsc::WorldModel & wm,
                                     const PossessionCarrier & carrier,
                                     const DefensiveLineInfo & line )
{
    const char * carrier_lane = gameAnalysisAttackLaneFromPos( carrier.pos );
    const double carrier_dist_goal = gameAnalysisDistToGoal( wm, carrier.pos );
    const double nearest_opp = nearestOpponentToPoint( wm, carrier.pos );
    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );

    int line_break_count = 0;
    int forward_option_count = 0;
    int between_lines_count = 0;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "offensive_progression_snapshot" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "ball_carrier_unum" );
    writer.Int( carrier.unum );
    writeVec2( writer, "ball_carrier_pos", carrier.pos );
    writer.Key( "ball_carrier_lane" );
    writer.String( carrier_lane );
    writer.Key( "ball_carrier_dist_to_goal" );
    writer.Double( carrier_dist_goal );
    writer.Key( "nearest_opponent_dist" );
    writer.Double( nearest_opp );
    writer.Key( "kickable_by_us" );
    writer.Bool( carrier.kickable_by_us );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
    writer.Key( "opponent_defensive_line_x" );
    writer.Double( line.line_x );
    writer.Key( "opponents_between_ball_and_goal" );
    writer.Int( line.between_ball_and_goal );
    writer.Key( "opponents_behind_ball" );
    writer.Int( line.behind_ball );
    writer.Key( "opponents_in_compact_x_band" );
    writer.Int( line.compact_band );
    writer.Key( "nearest_presser_unum" );
    writer.Int( line.presser_unum );
    writer.Key( "nearest_presser_dist" );
    writer.Double( line.presser_dist );
    if ( line.presser_pos.isValid() )
    {
        writeVec2( writer, "nearest_presser_pos", line.presser_pos );
    }

    writer.Key( "pass_options" );
    writer.StartArray();
    int logged_pass_options = 0;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == carrier.unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || ! tm->pos().isValid() )
        {
            continue;
        }
        const rcsc::Vector2D & pos = tm->pos();
        const double dx = pos.x - carrier.pos.x;
        const char * lane = gameAnalysisAttackLaneFromPos( pos );
        const double opp_dist = nearestOpponentToPoint( wm, pos );
        const char * direction = classifyPassDirection( dx );
        const bool ahead = dx > 1.0;
        const bool between_lines
            = line.line_x > -500.0
            && pos.x > carrier.pos.x + 1.5
            && pos.x < line.line_x - 0.5;
        const bool behind_line_onside
            = line.line_x > -500.0
            && pos.x >= line.line_x - 0.5
            && receiverOnside( wm, pos );
        const bool marked = opp_dist >= 0.0 && opp_dist < MARKED_OPP_DIST;
        const bool unmarked = opp_dist >= UNMARKED_OPP_DIST;
        const bool breaks_line
            = line.line_x > -500.0 && pos.x > line.line_x + 0.5;
        const double dist_goal = gameAnalysisDistToGoal( wm, pos );
        const bool danger_zone = dist_goal <= DANGER_ZONE_GOAL_DIST;
        const double pass_dist = carrier.pos.dist( pos );
        if ( pass_dist > MAX_PASS_DIST )
        {
            continue;
        }

        if ( breaks_line )
        {
            ++line_break_count;
        }
        if ( ahead && isCentralOrHalfSpaceLane( lane ) )
        {
            ++forward_option_count;
        }
        if ( between_lines && unmarked )
        {
            ++between_lines_count;
        }

        if ( logged_pass_options >= MAX_PASS_OPTIONS_PER_SNAPSHOT )
        {
            continue;
        }
        ++logged_pass_options;

        writer.StartObject();
        writer.Key( "receiver_unum" );
        writer.Int( unum );
        writeVec2( writer, "receiver_pos", pos );
        writer.Key( "receiver_lane" );
        writer.String( lane );
        writer.Key( "receiver_ahead_of_carrier" );
        writer.Bool( ahead );
        writer.Key( "receiver_between_lines" );
        writer.Bool( between_lines );
        writer.Key( "receiver_behind_line_onside" );
        writer.Bool( behind_line_onside );
        writer.Key( "receiver_marked" );
        writer.Bool( marked );
        writer.Key( "receiver_unmarked" );
        writer.Bool( unmarked );
        writer.Key( "nearest_opponent_dist" );
        writer.Double( opp_dist );
        writer.Key( "pass_direction" );
        writer.String( direction );
        writer.Key( "pass_breaks_line" );
        writer.Bool( breaks_line );
        writer.Key( "pass_enters_danger_zone" );
        writer.Bool( danger_zone && ahead );
        writer.Key( "pass_within_30m_of_goal" );
        writer.Bool( dist_goal <= 30.0 );
        writer.Key( "pass_distance" );
        writer.Double( pass_dist );
        writer.EndObject();

        if ( breaks_line || ( between_lines && unmarked ) )
        {
            rapidjson::StringBuffer opt_buf;
            rapidjson::Writer< rapidjson::StringBuffer > opt_writer( opt_buf );
            opt_writer.StartObject();
            opt_writer.Key( "type" );
            opt_writer.String( "line_break_pass_option" );
            opt_writer.Key( "cycle" );
            opt_writer.Int( wm.time().cycle() );
            opt_writer.Key( "carrier_unum" );
            opt_writer.Int( carrier.unum );
            opt_writer.Key( "receiver_unum" );
            opt_writer.Int( unum );
            writeVec2( opt_writer, "receiver_pos", pos );
            opt_writer.Key( "pass_breaks_line" );
            opt_writer.Bool( breaks_line );
            opt_writer.Key( "receiver_between_lines" );
            opt_writer.Bool( between_lines );
            opt_writer.Key( "receiver_unmarked" );
            opt_writer.Bool( unmarked );
            opt_writer.Key( "pass_direction" );
            opt_writer.String( direction );
            opt_writer.EndObject();
            appendProgressionLine( opt_buf.GetString() );
        }
    }
    writer.EndArray();

    writer.Key( "line_break_pass_option_count" );
    writer.Int( line_break_count );
    writer.Key( "forward_central_option_count" );
    writer.Int( forward_option_count );
    writer.Key( "between_lines_unmarked_count" );
    writer.Int( between_lines_count );

    writer.Key( "future_runners" );
    writer.StartArray();
    for ( int unum = 6; unum <= 11; ++unum )
    {
        if ( unum == carrier.unum )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || ! tm->pos().isValid() )
        {
            continue;
        }
        const rcsc::Vector2D pos = tm->pos();
        const rcsc::Vector2D vel = tm->vel();
        const char * lane = gameAnalysisAttackLaneFromPos( pos );
        const double opp_dist = nearestOpponentToPoint( wm, pos );
        const bool ahead = pos.x > carrier.pos.x + 0.5;
        const bool toward_center
            = std::fabs( vel.y ) > 0.05
            && ( ( pos.y > 0.0 && vel.y < 0.0 )
                 || ( pos.y < 0.0 && vel.y > 0.0 ) );
        const bool behind_defenders
            = line.line_x > -500.0 && pos.x > line.line_x + 0.5;
        const bool marked = opp_dist >= 0.0 && opp_dist < MARKED_OPP_DIST;
        rcsc::Vector2D last_pos = pos;
        std::map< int, rcsc::Vector2D >::const_iterator it = S_last_tm_pos.find( unum );
        if ( it != S_last_tm_pos.end() && it->second.isValid() )
        {
            last_pos = it->second;
        }
        const bool moving_ahead = pos.x > last_pos.x + 0.3 || vel.x > 0.15;
        const bool likely_future_target
            = ahead && isCentralOrHalfSpaceLane( lane ) && ! marked
            && ( moving_ahead || toward_center || behind_defenders );

        writer.StartObject();
        writer.Key( "unum" );
        writer.Int( unum );
        writeVec2( writer, "pos", pos );
        writeVec2( writer, "vel", vel );
        writer.Key( "lane" );
        writer.String( lane );
        writer.Key( "moving_ahead_of_carrier" );
        writer.Bool( moving_ahead && ahead );
        writer.Key( "moving_toward_center_or_half_space" );
        writer.Bool( toward_center || isCentralOrHalfSpaceLane( lane ) );
        writer.Key( "moving_behind_defenders" );
        writer.Bool( behind_defenders );
        writer.Key( "likely_future_pass_target" );
        writer.Bool( likely_future_target );
        writer.Key( "marked" );
        writer.Bool( marked );
        writer.Key( "nearest_opponent_dist" );
        writer.Double( opp_dist );
        writer.EndObject();

        S_last_tm_pos[unum] = pos;
    }
    writer.EndArray();
    writer.EndObject();

    appendProgressionLine( buffer.GetString() );
    updatePossessionSequence( wm, carrier, line, line_break_count, false );
}

} // namespace

void
gameAnalysisProgressionOnCycle( const rcsc::WorldModel & wm )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const PossessionCarrier carrier = detectPossessionCarrier( wm );
    if ( ! shouldAnalyzeProgression( wm, carrier ) )
    {
        if ( S_possession.active )
        {
            finalizePossessionSequence( wm, "left_attacking_zone" );
        }
        return;
    }

    if ( ! shouldSnapshotThisCycle( wm, carrier ) )
    {
        updatePossessionSequence( wm, carrier, DefensiveLineInfo(), 0, false );
        return;
    }

    const DefensiveLineInfo line = analyzeDefensiveLine( wm, carrier.pos );
    writeOffensiveProgressionSnapshot( wm, carrier, line );
    S_last_progression_cycle = wm.time().cycle();
}

void
gameAnalysisProgressionOnKickDecision( const rcsc::WorldModel & wm,
                                       const GameAnalysisKickDecisionRecord & rec )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    const PossessionCarrier carrier = detectPossessionCarrier( wm );
    if ( ! shouldAnalyzeProgression( wm, carrier ) )
    {
        return;
    }

    const DefensiveLineInfo line = analyzeDefensiveLine( wm, carrier.pos );
    const double nearest_opp = nearestOpponentToPoint( wm, carrier.pos );
    const bool under_pressure = nearest_opp >= 0.0 && nearest_opp <= PRESSURE_OPP_DIST;
    if ( ! under_pressure )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const bool is_pass = rec.selected_action
        && std::strcmp( rec.selected_action, "pass" ) == 0;
    const bool is_dribble = rec.selected_action
        && std::strcmp( rec.selected_action, "dribble" ) == 0;
    const rcsc::Vector2D target
        = rec.target_point_valid ? rec.target_point : rcsc::Vector2D::INVALIDATED;

    int line_break_options = 0;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == wm.self().unum() )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || ! tm->pos().isValid() )
        {
            continue;
        }
        if ( line.line_x > -500.0 && tm->pos().x > line.line_x + 0.5
             && carrier.pos.dist( tm->pos() ) <= MAX_PASS_DIST )
        {
            ++line_break_options;
        }
    }

    bool chose_pass_under_marking = false;
    bool plausible_dribble = false;
    if ( is_pass && nearest_opp <= MARKED_OPP_DIST )
    {
        chose_pass_under_marking = true;
    }
    if ( is_dribble && target.isValid() && nearest_opp <= MARKED_OPP_DIST )
    {
        plausible_dribble = target.x > self_pos.x + 0.5
            || std::fabs( target.y ) + 1.0e-6 < std::fabs( self_pos.y );
    }

    if ( is_pass && line_break_options > 0
         && rec.receiver_unum > 0 && target.isValid()
         && line.line_x > -500.0 && target.x <= line.line_x + 0.5 )
    {
        if ( S_possession.active )
        {
            ++S_possession.safe_pass_cycles;
        }
    }
    if ( is_pass && line.line_x > -500.0 && target.isValid()
         && target.x > line.line_x + 0.5 )
    {
        if ( S_possession.active )
        {
            S_possession.line_break_chosen = true;
        }
    }

    if ( is_pass && S_possession.active )
    {
        const double dx = ( target.isValid() ? target.x - self_pos.x : 0.0 );
        const char * dir = classifyPassDirection( dx );
        if ( std::strcmp( dir, "forward" ) == 0 )
        {
            ++S_possession.forward_passes;
        }
        else if ( std::strcmp( dir, "backward" ) == 0 )
        {
            ++S_possession.backward_passes;
        }
        else
        {
            ++S_possession.lateral_passes;
        }
        updatePossessionSequence( wm, carrier, line, line_break_options, true );
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "carrier_under_pressure_decision" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "carrier_unum" );
    writer.Int( wm.self().unum() );
    writeVec2( writer, "carrier_pos", self_pos );
    writer.Key( "nearest_opponent_dist" );
    writer.Double( nearest_opp );
    writer.Key( "opponent_defensive_line_x" );
    writer.Double( line.line_x );
    writer.Key( "line_break_option_count" );
    writer.Int( line_break_options );
    writer.Key( "selected_action" );
    writer.String( rec.selected_action ? rec.selected_action : "unknown" );
    if ( target.isValid() )
    {
        writeVec2( writer, "action_target", target );
    }
    writer.Key( "chose_pass_under_marking" );
    writer.Bool( chose_pass_under_marking );
    writer.Key( "plausible_dribble_available" );
    writer.Bool( plausible_dribble );
    writer.Key( "one_vs_one_feint_enabled" );
    writer.Bool( Setting::i()->mChainAction->mUseOneVsOneFeint );
    writer.Key( "forward_central_option_count" );
    writer.Int( rec.forward_central_option_count );
    writer.Key( "forward_central_option_existed_but_not_selected" );
    writer.Bool( rec.forward_central_option_existed_but_not_selected );
    writer.Key( "line_break_option_existed_but_safe_pass" );
    writer.Bool( line_break_options > 0 && is_pass && target.isValid()
                 && line.line_x > -500.0 && target.x <= line.line_x + 0.5 );
    writer.EndObject();
    appendProgressionLine( buffer.GetString() );
}

void
gameAnalysisProgressionOnOneVsOneFeint( const rcsc::WorldModel & wm,
                                        const bool considered,
                                        const bool executed )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! considered && ! executed )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "one_vs_one_feint_event" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "player_unum" );
    writer.Int( wm.self().unum() );
    writeVec2( writer, "pos", wm.self().pos() );
    writer.Key( "considered" );
    writer.Bool( considered );
    writer.Key( "executed" );
    writer.Bool( executed );
    writer.EndObject();
    appendProgressionLine( buffer.GetString() );
}
