#include "game_analysis_finalists_attack_inspired_probe.h"

#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "game_analysis_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>
#include <rcsc/player/abstract_player_object.h>
#include <rcsc/common/server_param.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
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
probeLogEnabled()
{
    if ( envTrue( "PV_LOG_FINALISTS_ATTACK_INSPIRED_PROBE" ) )
    {
        return true;
    }
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mLogFinalistsAttackInspiredProbe;
}

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && probeLogEnabled()
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

double
sideSign( const rcsc::WorldModel & wm )
{
    // Attack frame: our attack = +x. LEFT side already attacks +x; RIGHT flips.
    return ( wm.ourSide() == rcsc::LEFT ? 1.0 : -1.0 );
}

rcsc::Vector2D
toAttack( const rcsc::WorldModel & wm,
          const rcsc::Vector2D & p )
{
    if ( ! p.isValid() )
    {
        return p;
    }
    const double s = sideSign( wm );
    return rcsc::Vector2D( s * p.x, s * p.y );
}

const char *
corridorFromAbsY( const double abs_y )
{
    if ( abs_y <= 8.5 )
    {
        return "CENTER";
    }
    if ( abs_y <= 20.0 )
    {
        return "HALF_SPACE";
    }
    return "WING";
}

const char *
directionFromDx( const double dx )
{
    if ( dx >= 0.5 )
    {
        return "FORWARD";
    }
    if ( dx <= -0.5 )
    {
        return "BACKWARD";
    }
    return "LATERAL";
}

const char *
routeTypeFromAction( const CooperativeAction & action,
                     const rcsc::WorldModel & wm )
{
    using Cat = CooperativeAction::ActionCategory;
    switch ( action.category() )
    {
    case Cat::Shoot:
        return "SHOT";
    case Cat::Dribble:
        return "DRIBBLE";
    case Cat::Hold:
        return "HOLD";
    case Cat::Pass:
        break;
    default:
        return "OTHER";
    }

    const char * desc = action.description();
    const std::string d = desc ? desc : "";
    if ( d.find( "Through" ) != std::string::npos
         || d.find( "through" ) != std::string::npos )
    {
        return "THROUGH_PASS";
    }
    if ( d.find( "Lead" ) != std::string::npos
         || d.find( "lead" ) != std::string::npos )
    {
        return "LEAD_PASS";
    }
    if ( d.find( "Direct" ) != std::string::npos
         || d.find( "direct" ) != std::string::npos
         || d.find( "actgenDirect" ) != std::string::npos )
    {
        return "DIRECT_PASS";
    }

    // Infer from geometry when description opaque (ActGen_DirectPass often).
    const int recv = action.targetPlayerUnum();
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() > 0 && tm->pos().isValid() && action.targetPoint().isValid() )
    {
        const double dist = tm->pos().dist( action.targetPoint() );
        if ( dist >= 1.5 )
        {
            // Lead point not explicitly exposed as production lead model → mark via type
            // but leave lead_observable false in JSON separately.
            return "LEAD_PASS";
        }
    }
    const rcsc::Vector2D ball_a = toAttack( wm, wm.ball().pos() );
    const rcsc::Vector2D tgt_a = toAttack( wm, action.targetPoint() );
    const double dx = tgt_a.x - ball_a.x;
    if ( dx <= -0.5 || std::fabs( dx ) < 0.5 )
    {
        return "RECYCLE";
    }
    return "DIRECT_PASS";
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    if ( ! v.isValid() )
    {
        writer.Null();
        return;
    }
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

struct DefShape
{
    std::string shape_class = "UNCLASSIFIED";
    double confidence_margin = 0.0;
    int n_valid_field_opponents = 0;
    int n_ghost = 0;
    int n_invalid = 0;
    double ball_x = 0.0;
    double ball_dist_to_opp_goal = 0.0;
    double opponent_defensive_line_x = 0.0;
    double back4_median_x = 0.0;
    double back4_x_dispersion = 0.0;
    int n_opponents_behind_ball = 0;
    int n_opponents_between_ball_and_goal = 0;
    int central_density = 0;
    int half_space_density = 0;
    double back4_lateral_width = 0.0;
    double back_to_mid_line_gap = 0.0;
    double offside_line_x = 0.0;
    double longitudinal_compaction = 0.0;
    double lateral_compaction = 0.0;
    bool features_valid = false;
    std::vector< int > opponent_unums;
};

double
medianSorted( std::vector< double > v )
{
    if ( v.empty() )
    {
        return 0.0;
    }
    std::sort( v.begin(), v.end() );
    const size_t n = v.size();
    if ( n % 2 == 1 )
    {
        return v[n / 2];
    }
    return 0.5 * ( v[n / 2 - 1] + v[n / 2] );
}

double
stdevPop( const std::vector< double > & v )
{
    if ( v.size() < 2 )
    {
        return 0.0;
    }
    double mean = 0.0;
    for ( double x : v )
    {
        mean += x;
    }
    mean /= static_cast< double >( v.size() );
    double acc = 0.0;
    for ( double x : v )
    {
        const double d = x - mean;
        acc += d * d;
    }
    return std::sqrt( acc / static_cast< double >( v.size() ) );
}

DefShape
classifyDefense( const rcsc::WorldModel & wm )
{
    DefShape out;
    const rcsc::Vector2D ball = wm.ball().pos();
    if ( ! ball.isValid() )
    {
        return out;
    }
    const rcsc::Vector2D ball_a = toAttack( wm, ball );
    out.ball_x = ball_a.x;
    out.ball_dist_to_opp_goal = std::hypot( 52.5 - ball_a.x, 0.0 - ball_a.y );
    out.offside_line_x = sideSign( wm ) * wm.offsideLineX();

    struct Opp
    {
        int unum;
        double x;
        double y;
        bool ghost;
    };
    std::vector< Opp > opps;
    for ( const rcsc::AbstractPlayerObject * p : wm.theirPlayers() )
    {
        if ( ! p || p->unum() < 1 )
        {
            ++out.n_invalid;
            continue;
        }
        if ( ! p->pos().isValid() )
        {
            ++out.n_invalid;
            continue;
        }
        if ( p->goalie() )
        {
            continue;
        }
        const rcsc::Vector2D a = toAttack( wm, p->pos() );
        Opp o;
        o.unum = p->unum();
        o.x = a.x;
        o.y = a.y;
        o.ghost = p->isGhost() || p->posCount() > 20;
        if ( o.ghost )
        {
            ++out.n_ghost;
        }
        opps.push_back( o );
        out.opponent_unums.push_back( o.unum );
    }
    out.n_valid_field_opponents = static_cast< int >( opps.size() );
    if ( out.n_valid_field_opponents < 6
         || out.n_ghost >= out.n_valid_field_opponents / 2 )
    {
        out.shape_class = "UNCLASSIFIED";
        out.features_valid = false;
        return out;
    }

    // deepest for them = largest x in our attack frame
    std::sort( opps.begin(), opps.end(),
               []( const Opp & a, const Opp & b ) { return a.x > b.x; } );
    std::vector< double > back4_x;
    std::vector< double > back4_y;
    for ( size_t i = 0; i < 4 && i < opps.size(); ++i )
    {
        back4_x.push_back( opps[i].x );
        back4_y.push_back( opps[i].y );
    }
    std::vector< double > mid4_x;
    for ( size_t i = 4; i < 8 && i < opps.size(); ++i )
    {
        mid4_x.push_back( opps[i].x );
    }

    out.back4_median_x = medianSorted( back4_x );
    out.opponent_defensive_line_x = out.back4_median_x;
    out.back4_x_dispersion = stdevPop( back4_x );
    out.longitudinal_compaction = out.back4_x_dispersion;
    out.back4_lateral_width = *std::max_element( back4_y.begin(), back4_y.end() )
                              - *std::min_element( back4_y.begin(), back4_y.end() );
    out.lateral_compaction = 34.0 - std::min( 34.0, out.back4_lateral_width );
    out.back_to_mid_line_gap = mid4_x.empty()
                               ? 0.0
                               : ( out.back4_median_x - medianSorted( mid4_x ) );

    for ( const Opp & o : opps )
    {
        if ( o.x < ball_a.x )
        {
            ++out.n_opponents_behind_ball;
        }
        if ( o.x >= ball_a.x && o.x <= 52.5 )
        {
            ++out.n_opponents_between_ball_and_goal;
        }
        if ( o.x >= 0.0 && o.x <= 52.5 && std::fabs( o.y ) <= 8.5 )
        {
            ++out.central_density;
        }
        if ( o.x >= 0.0 && o.x <= 52.5
             && std::fabs( o.y ) > 8.5 && std::fabs( o.y ) <= 20.0 )
        {
            ++out.half_space_density;
        }
    }
    out.features_valid = true;

    // Frozen priority rules from DEFENSIVE_SHAPE_CLASSIFIER_V1.json
    const double m = out.back4_median_x;
    const double disp = out.back4_x_dispersion;
    if ( m <= 9.0 && disp <= 2.0 && out.n_opponents_between_ball_and_goal >= 4 )
    {
        out.shape_class = "HIGH_COMPACT_LINE";
    }
    else if ( m > 28.0 )
    {
        out.shape_class = "DEEP_BLOCK";
    }
    else if ( m > 18.0 && m <= 28.0 && disp <= 3.0 )
    {
        out.shape_class = "LOW_WALL";
    }
    else if ( m > 9.0 && m <= 18.0 )
    {
        out.shape_class = "MID_BLOCK";
    }
    else
    {
        out.shape_class = "UNCLASSIFIED";
    }

    const double cuts[3] = { 9.0, 18.0, 28.0 };
    double margin = 1.0e9;
    for ( double c : cuts )
    {
        margin = std::min( margin, std::fabs( m - c ) );
    }
    out.confidence_margin = margin;
    return out;
}

} // namespace

void
gameAnalysisLogFinalistsAttackInspiredProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    // Flag false → zero work beyond this check (except env override for experiments).
    if ( ! probeLogEnabled() )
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

    const rcsc::Vector2D ball_a = toAttack( wm, wm.ball().pos() );
    // Eligibility: advanced-ish possession snapshots
    const bool advanced = ( ball_a.x >= -5.0 )
                          || ( ball_a.x >= 17.5 )
                          || ( wm.self().unum() >= 8 && wm.self().unum() <= 11 );
    if ( ball_a.x < -20.0 || ! advanced )
    {
        return;
    }

    const DefShape shape = classifyDefense( wm );
    const int carrier = wm.self().unum();
    const rcsc::Vector2D carrier_a = toAttack( wm, wm.self().pos() );

    // Teammates snapshot
    struct Tm
    {
        int unum;
        double x, y, vx, vy;
        int age;
        bool ghost;
    };
    std::vector< Tm > tms;
    int teammates_ahead = 0;
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * p = wm.ourPlayer( u );
        if ( ! p || ! p->pos().isValid() || u == carrier )
        {
            continue;
        }
        const rcsc::Vector2D a = toAttack( wm, p->pos() );
        const rcsc::Vector2D v = p->vel().isValid()
                                ? toAttack( wm, p->vel() )
                                : rcsc::Vector2D( 0.0, 0.0 );
        Tm t;
        t.unum = u;
        t.x = a.x; t.y = a.y;
        t.vx = v.x; t.vy = v.y;
        t.age = p->posCount();
        t.ghost = p->isGhost();
        tms.push_back( t );
        if ( a.x > ball_a.x + 0.5 )
        {
            ++teammates_ahead;
        }
    }

    double nearest_opp = 1.0e9;
    for ( const rcsc::AbstractPlayerObject * o : wm.theirPlayers() )
    {
        if ( ! o || ! o->pos().isValid() )
        {
            continue;
        }
        nearest_opp = std::min( nearest_opp, o->pos().dist( wm.self().pos() ) );
    }

    // Chain candidates — observe built list only (no regenerate).
    std::vector< ActionChainFirstStepCandidate > cands = graph.firstStepCandidates();
    std::sort( cands.begin(), cands.end(),
               []( const ActionChainFirstStepCandidate & a,
                   const ActionChainFirstStepCandidate & b ) {
                   return a.evaluation > b.evaluation;
               } );

    bool has_central_forward_accepted = false;
    int n_pass = 0;
    int n_dribble = 0;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "finalists_attack_inspired_probe_v1" );
    writer.Key( "label" );
    writer.String( "LOG_ONLY" );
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
    writeVec2( writer, "ball_pos_raw", wm.ball().pos() );
    writeVec2( writer, "ball_pos_attack", ball_a );
    writer.Key( "field_zone" );
    writer.String( corridorFromAbsY( std::fabs( ball_a.y ) ) );
    {
        const int left = wm.gameMode().scoreLeft();
        const int right = wm.gameMode().scoreRight();
        const int our = ( wm.ourSide() == rcsc::LEFT ? left : right );
        const int opp = ( wm.ourSide() == rcsc::LEFT ? right : left );
        writer.Key( "our_score" );
        writer.Int( our );
        writer.Key( "opp_score" );
        writer.Int( opp );
    }

    // Defense
    writer.Key( "defense" );
    writer.StartObject();
    writer.Key( "shape_class" );
    writer.String( shape.shape_class.c_str() );
    writer.Key( "confidence_margin" );
    writer.Double( shape.confidence_margin );
    writer.Key( "features_valid" );
    writer.Bool( shape.features_valid );
    writer.Key( "n_valid_field_opponents" );
    writer.Int( shape.n_valid_field_opponents );
    writer.Key( "n_ghost" );
    writer.Int( shape.n_ghost );
    writer.Key( "n_invalid" );
    writer.Int( shape.n_invalid );
    writer.Key( "ball_x" );
    writer.Double( shape.ball_x );
    writer.Key( "ball_dist_to_opp_goal" );
    writer.Double( shape.ball_dist_to_opp_goal );
    writer.Key( "opponent_defensive_line_x" );
    writer.Double( shape.opponent_defensive_line_x );
    writer.Key( "back4_median_x" );
    writer.Double( shape.back4_median_x );
    writer.Key( "back4_x_dispersion" );
    writer.Double( shape.back4_x_dispersion );
    writer.Key( "n_opponents_behind_ball" );
    writer.Int( shape.n_opponents_behind_ball );
    writer.Key( "n_opponents_between_ball_and_goal" );
    writer.Int( shape.n_opponents_between_ball_and_goal );
    writer.Key( "central_density" );
    writer.Int( shape.central_density );
    writer.Key( "half_space_density" );
    writer.Int( shape.half_space_density );
    writer.Key( "back4_lateral_width" );
    writer.Double( shape.back4_lateral_width );
    writer.Key( "back_to_mid_line_gap" );
    writer.Double( shape.back_to_mid_line_gap );
    writer.Key( "offside_line_x" );
    writer.Double( shape.offside_line_x );
    writer.Key( "longitudinal_compaction" );
    writer.Double( shape.longitudinal_compaction );
    writer.Key( "lateral_compaction" );
    writer.Double( shape.lateral_compaction );
    writer.Key( "opponent_unums" );
    writer.StartArray();
    for ( int u : shape.opponent_unums )
    {
        writer.Int( u );
    }
    writer.EndArray();
    writer.EndObject();

    // Attack context
    writer.Key( "attack" );
    writer.StartObject();
    writeVec2( writer, "carrier_pos_attack", carrier_a );
    writer.Key( "carrier_pressure_nearest_opp" );
    writer.Double( nearest_opp > 1.0e8 ? -1.0 : nearest_opp );
    writer.Key( "teammates_ahead" );
    writer.Int( teammates_ahead );
    writer.Key( "teammates" );
    writer.StartArray();
    for ( const Tm & t : tms )
    {
        writer.StartObject();
        writer.Key( "unum" ); writer.Int( t.unum );
        writer.Key( "x" ); writer.Double( t.x );
        writer.Key( "y" ); writer.Double( t.y );
        writer.Key( "vx" ); writer.Double( t.vx );
        writer.Key( "vy" ); writer.Double( t.vy );
        writer.Key( "age" ); writer.Int( t.age );
        writer.Key( "ghost" ); writer.Bool( t.ghost );
        writer.Key( "corridor" ); writer.String( corridorFromAbsY( std::fabs( t.y ) ) );
        writer.EndObject();
    }
    writer.EndArray();
    writer.EndObject();

    // Selected action
    writer.Key( "selected_action" );
    writer.String( selected_action ? selected_action : "" );
    writer.Key( "final_choice_reason" );
    writer.String( graph.finalChoiceReason() ? graph.finalChoiceReason() : "" );
    writer.Key( "selected_eval" );
    writer.Double( graph.bestEvaluation() );

    if ( ! graph.getAllChain().empty() )
    {
        const CooperativeAction & first = graph.getFirstAction();
        const char * rtype = routeTypeFromAction( first, wm );
        const rcsc::Vector2D tgt_a = toAttack( wm, first.targetPoint() );
        writer.Key( "selected_route_type" );
        writer.String( rtype );
        writer.Key( "selected_category" );
        writer.Int( static_cast< int >( first.category() ) );
        writer.Key( "selected_receiver" );
        writer.Int( first.targetPlayerUnum() );
        writeVec2( writer, "selected_target_attack", tgt_a );
        writer.Key( "selected_corridor" );
        writer.String( tgt_a.isValid() ? corridorFromAbsY( std::fabs( tgt_a.y ) ) : "NOT_OBSERVABLE" );
        writer.Key( "selected_direction" );
        writer.String( tgt_a.isValid() ? directionFromDx( tgt_a.x - ball_a.x ) : "NOT_OBSERVABLE" );
        writer.Key( "selected_first_speed" );
        writer.Double( first.firstBallSpeed() );
        writer.Key( "selected_safe_with_noise" );
        writer.Bool( first.safeWithNoise() );
        writer.Key( "selected_danger" );
        writer.Int( first.danger() );
        writer.Key( "selected_description" );
        writer.String( first.description() ? first.description() : "" );
        writer.Key( "selected_duration_step" );
        writer.Int( first.durationStep() );
    }

    // Full observable first-step candidate list
    writer.Key( "chain_candidates_observability" );
    writer.String( "FIRST_STEP_LIST" );
    writer.Key( "chain_candidates" );
    writer.StartArray();
    int rank = 0;
    for ( const ActionChainFirstStepCandidate & row : cands )
    {
        ++rank;
        const CooperativeAction & action = row.pair.action();
        const rcsc::Vector2D tgt_a = toAttack( wm, action.targetPoint() );
        const char * rtype = routeTypeFromAction( action, wm );
        const double dx = tgt_a.isValid() ? ( tgt_a.x - ball_a.x ) : 0.0;
        const char * corr = tgt_a.isValid() ? corridorFromAbsY( std::fabs( tgt_a.y ) ) : "NOT_OBSERVABLE";
        const char * dir = tgt_a.isValid() ? directionFromDx( dx ) : "NOT_OBSERVABLE";
        const bool accepted = action.safeWithNoise() && action.danger() <= 0;
        if ( action.category() == CooperativeAction::Pass )
        {
            ++n_pass;
            if ( accepted
                 && ( std::strcmp( corr, "CENTER" ) == 0
                      || std::strcmp( corr, "HALF_SPACE" ) == 0 )
                 && std::strcmp( dir, "FORWARD" ) == 0 )
            {
                has_central_forward_accepted = true;
            }
        }
        else if ( action.category() == CooperativeAction::Dribble )
        {
            ++n_dribble;
        }

        writer.StartObject();
        writer.Key( "rank" ); writer.Int( rank );
        writer.Key( "evaluation" ); writer.Double( row.evaluation );
        writer.Key( "category" ); writer.Int( static_cast< int >( action.category() ) );
        writer.Key( "route_type" ); writer.String( rtype );
        writer.Key( "receiver" ); writer.Int( action.targetPlayerUnum() );
        writeVec2( writer, "target_attack", tgt_a );
        writer.Key( "corridor" ); writer.String( corr );
        writer.Key( "direction" ); writer.String( dir );
        writer.Key( "progression_dx" ); writer.Double( dx );
        writer.Key( "first_speed" ); writer.Double( action.firstBallSpeed() );
        writer.Key( "duration_step" ); writer.Int( action.durationStep() );
        writer.Key( "safe_with_noise" ); writer.Bool( action.safeWithNoise() );
        writer.Key( "safe_with_noise_reason" );
        writer.String( action.safeWithNoiseReason() ? action.safeWithNoiseReason() : "" );
        writer.Key( "danger" ); writer.Int( action.danger() );
        writer.Key( "accepted" ); writer.Bool( accepted );
        writer.Key( "rejection_reason" );
        if ( accepted )
        {
            writer.String( "" );
        }
        else if ( ! action.safeWithNoise() )
        {
            writer.String( action.safeWithNoiseReason() ? action.safeWithNoiseReason() : "unsafe" );
        }
        else
        {
            writer.String( "danger_gt_0" );
        }
        writer.Key( "description" );
        writer.String( action.description() ? action.description() : "" );
        writer.Key( "score_before_centrality" ); writer.Double( row.score_before_centrality );
        writer.Key( "score_after_centrality" ); writer.Double( row.score_after_centrality );
        writer.Key( "centrality_reward_value" ); writer.Double( row.centrality_reward_value );
        writer.Key( "approach_central_lane_reward_value" );
        writer.Double( row.approach_central_lane_reward_value );

        // Receiver current pos for lead detection
        const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( action.targetPlayerUnum() );
        if ( recv && recv->pos().isValid() )
        {
            const rcsc::Vector2D rp = toAttack( wm, recv->pos() );
            writeVec2( writer, "receiver_pos_attack", rp );
            writer.Key( "target_receiver_dist" );
            writer.Double( action.targetPoint().isValid()
                           ? action.targetPoint().dist( recv->pos() )
                           : -1.0 );
            writer.Key( "lead_point_observable" );
            writer.Bool( action.targetPoint().isValid()
                         && action.targetPoint().dist( recv->pos() ) >= 1.5 );
        }
        else
        {
            writer.Key( "lead_point_observable" );
            writer.Bool( false );
        }
        writer.EndObject();
    }
    writer.EndArray();

    writer.Key( "n_chain_candidates" );
    writer.Int( static_cast< int >( cands.size() ) );
    writer.Key( "n_pass_candidates" );
    writer.Int( n_pass );
    writer.Key( "n_dribble_candidates" );
    writer.Int( n_dribble );
    writer.Key( "has_central_forward_accepted" );
    writer.Bool( has_central_forward_accepted );
    writer.Key( "candidate_generation_reject_reasons" );
    writer.String( "NOT_OBSERVABLE" ); // ActGen rejects not logged without regenerate
    writer.Key( "log_only" );
    writer.Bool( true );
    writer.Key( "behavior_enabled" );
    writer.Bool( false );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}
