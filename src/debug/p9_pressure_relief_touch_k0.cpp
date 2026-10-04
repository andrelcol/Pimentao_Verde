// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0.cpp
  \brief WorldModel glue, possession latch, shadow log, optional KickOneStep apply.
  Pure evaluate lives in p9_pressure_relief_touch_k0_eval.cpp (frozen).
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0.h"
#include "p9_pressure_relief_touch_k0_v21_gate.h"
#include "p9_pressure_relief_touch_k0_v212_gate.h"
#include "k0_v212_randomized_pilot.h"
#include "c3_hybrid_shadow.h"

#include "game_analysis_logger.h"
#include "setting.h"
#include "strategy.h"

#include "basic_actions/body_kick_one_step.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/abstract_player_object.h>
#include <rcsc/player/player_object.h>
#include <rcsc/player/action_effector.h>
#include <rcsc/player/player_command.h>
#include <rcsc/common/server_param.h>
#include <rcsc/common/logger.h>

#include <algorithm>
#include <cstdio>
#include <cmath>
#include <sstream>
#include <string>

namespace P9PressureReliefTouchK0 {

namespace {

using rcsc::Vector2D;
using rcsc::AbstractPlayerObject;
using rcsc::PlayerObject;
using rcsc::PlayerCommand;
using rcsc::PlayerKickCommand;

constexpr int FLICKER_GAP = 2;
constexpr double POSS_END_DIST = 4.0;

EpisodeState g_episode;
int g_last_cycle = -1;

// V2.1 shadow counters (process-lifetime; logged in events).
long g_k0_v1_would_apply = 0;
long g_k0_v21_certified_safe_outer = 0;
long g_k0_v21_certified_safe_interval = 0;
long g_k0_v21_nominal_threat = 0;
long g_k0_v21_uncertainty_threat = 0;
long g_k0_v21_unresolved = 0;
long g_k0_v21_would_apply = 0;
long g_k0_v21_applied = 0; // must remain 0 unless separate apply task
long g_k0_v212_would_apply = 0;
long g_k0_v212_reject = 0;
long g_k0_v212_no_valid = 0;
long g_k0_v212_applied = 0; // must remain 0 — shadow only

struct PendingTouch {
    bool pending = false;
    int apply_cycle = -1;
    std::string episode_id;
    std::string touch_id;
    std::string candidate_id;
    std::string relief_class;
    Vector2D touch_target;
    double first_speed = 0.0;
    bool force_mode = false;
    Vector2D pred_self_t1;
    Vector2D pred_ball_t1;
    double pred_dist_t1 = 0.0;
    double raw_reserve = 0.0;
    double net_reserve = 0.0;
    double req_margin = 0.0;
    double opp_race = 0.0;
    double field_margin = 0.0;
    double kick_power = 0.0;
    double kick_dir = 0.0;
    bool is_v212 = false;
};

PendingTouch g_pending;

PlayerSnap fromAbstract( const AbstractPlayerObject * p, int unum_fallback )
{
    PlayerSnap v;
    v.unum = ( p && p->unum() > 0 ) ? p->unum() : unum_fallback;
    if ( p && p->pos().isValid() )
    {
        v.pos = p->pos();
        v.valid = true;
    }
    if ( p && p->vel().isValid() ) v.vel = p->vel();
    if ( p ) v.body_deg = p->body().degree();
    v.ghost = p ? p->isGhost() : true;
    return v;
}

bool
ourTeamProbablePossession( const rcsc::WorldModel & wm )
{
    if ( wm.self().isKickable() ) return true;
    if ( wm.kickableTeammate() != static_cast< const PlayerObject * >( 0 ) ) return true;
    if ( wm.interceptTable().teammateStep() <= wm.interceptTable().opponentStep()
         && wm.ball().posCount() <= 3 )
    {
        return true;
    }
    return false;
}

bool
oppKickableNow( const rcsc::WorldModel & wm )
{
    return wm.kickableOpponent() != static_cast< const PlayerObject * >( 0 );
}

std::string
hexDouble( double x )
{
    union { double d; unsigned long long u; } u;
    u.d = x;
    char buf[32];
    std::snprintf( buf, sizeof( buf ), "hex:%016llx",
                   static_cast< unsigned long long >( u.u ) );
    return std::string( buf );
}

std::string
bodyCmdName( const rcsc::PlayerBodyCommand * cmd )
{
    if ( ! cmd ) return "none";
    switch ( cmd->type() )
    {
    case PlayerCommand::KICK: return "kick";
    case PlayerCommand::DASH: return "dash";
    case PlayerCommand::TURN: return "turn";
    case PlayerCommand::CATCH: return "catch";
    case PlayerCommand::MOVE: return "move";
    case PlayerCommand::TACKLE: return "tackle";
    default: return "other";
    }
}

void
appendActuationLine( const rcsc::WorldModel & wm, const std::string & line )
{
    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, line.c_str() );
}

std::string
serializeActuationEvent( const K0WorldSnap & snap,
                         const K0Decision & dec,
                         const EpisodeState & ep,
                         const char * status,
                         bool execute_ok,
                         bool real_kick,
                         const char * body_cmd,
                         double kick_power,
                         double kick_dir,
                         bool intention_before,
                         bool intention_after,
                         bool blocked_already,
                         bool fallback_to_basic,
                         const char * chain_category )
{
    std::ostringstream o;
    o << '{'
      << "\"type\":\"k0_touch_actuation\","
      << "\"schema_version\":\"k0_touch_actuation_v1\","
      << "\"cycle\":" << snap.cycle << ','
      << "\"unum\":" << snap.self_unum << ','
      << "\"playmode\":\"" << snap.playmode << "\","
      << "\"possession_episode_id\":\"" << ep.episode_id << "\","
      << "\"touch_id\":\"" << ep.touch_id << "\","
      << "\"candidate_id\":\"" << dec.candidate_id << "\","
      << "\"relief_class\":\"" << dec.relief_class << "\","
      << "\"eligible\":" << ( dec.eligible ? "true" : "false" ) << ','
      << "\"exclusion_reason\":\"" << dec.exclusion_reason << "\","
      << "\"actuation_status\":\"" << ( status ? status : "" ) << "\","
      << "\"K0_APPLIED\":" << ( dec.k0_applied ? 1 : 0 ) << ','
      << "\"k0_already_applied\":" << ( ep.k0_already_applied ? "true" : "false" ) << ','
      << "\"blocked_by_already_applied\":" << ( blocked_already ? "true" : "false" ) << ','
      << "\"execute_return\":" << ( execute_ok ? "true" : "false" ) << ','
      << "\"real_kick_path\":" << ( real_kick ? "true" : "false" ) << ','
      << "\"queued_body_command\":\"" << ( body_cmd ? body_cmd : "none" ) << "\","
      << "\"kick_power\":\"" << hexDouble( kick_power ) << "\","
      << "\"kick_direction\":\"" << hexDouble( kick_dir ) << "\","
      << "\"force_mode\":false,"
      << "\"touch_target\":[\"" << hexDouble( dec.touch_target.x ) << "\",\""
      << hexDouble( dec.touch_target.y ) << "\"],"
      << "\"requested_first_speed\":\"" << hexDouble( dec.requested_first_speed ) << "\","
      << "\"predicted_self_position_t1\":[\"" << hexDouble( dec.predicted_self_position_t1.x )
      << "\",\"" << hexDouble( dec.predicted_self_position_t1.y ) << "\"],"
      << "\"predicted_ball_position_t1\":[\"" << hexDouble( dec.predicted_ball_position_t1.x )
      << "\",\"" << hexDouble( dec.predicted_ball_position_t1.y ) << "\"],"
      << "\"predicted_self_ball_distance_t1\":\"" << hexDouble( dec.predicted_self_ball_distance_t1 ) << "\","
      << "\"raw_kickable_reserve\":\"" << hexDouble( dec.raw_kickable_reserve ) << "\","
      << "\"required_control_margin\":\"" << hexDouble( dec.required_control_margin ) << "\","
      << "\"net_control_reserve\":\"" << hexDouble( dec.net_control_reserve ) << "\","
      << "\"opponent_race_margin\":\"" << hexDouble( dec.opponent_race_margin ) << "\","
      << "\"field_boundary_margin\":\"" << hexDouble( dec.field_boundary_margin ) << "\","
      << "\"intention_before\":" << ( intention_before ? "true" : "false" ) << ','
      << "\"intention_after\":" << ( intention_after ? "true" : "false" ) << ','
      << "\"intention_created_by_k0\":false,"
      << "\"fallback_to_basic_offensive\":" << ( fallback_to_basic ? "true" : "false" ) << ','
      << "\"chain_category\":\"" << ( chain_category ? chain_category : "" ) << "\","
      << "\"c3_decision\":\"" << snap.c3_decision << "\""
      << '}';
    return o.str();
}

std::string
serializeOutcomeT1( const rcsc::WorldModel & wm,
                    const PendingTouch & p,
                    const char * next_category_hint )
{
    const Vector2D self_pos = wm.self().pos();
    const Vector2D ball_pos = wm.ball().pos();
    const double dist = self_pos.dist( ball_pos );
    const double ball_err = ball_pos.dist( p.pred_ball_t1 );
    const double self_err = self_pos.dist( p.pred_self_t1 );
    const double dist_err = std::fabs( dist - p.pred_dist_t1 );
    double observed_first = 0.0;
    if ( wm.ball().velValid() )
    {
        // Undo one decay to estimate release speed at kick cycle.
        const double decay = rcsc::ServerParam::i().ballDecay();
        if ( decay > 1e-9 )
            observed_first = wm.ball().vel().r() / decay;
    }
    const double speed_err = std::fabs( observed_first - p.first_speed );
    const bool ball_in =
        std::fabs( ball_pos.x ) <= rcsc::ServerParam::i().pitchHalfLength()
        && std::fabs( ball_pos.y ) <= rcsc::ServerParam::i().pitchHalfWidth();

    std::ostringstream o;
    o << '{'
      << "\"type\":\"k0_touch_outcome_t1\","
      << "\"schema_version\":\"k0_touch_outcome_t1_v1\","
      << "\"cycle\":" << wm.time().cycle() << ','
      << "\"apply_cycle\":" << p.apply_cycle << ','
      << "\"possession_episode_id\":\"" << p.episode_id << "\","
      << "\"touch_id\":\"" << p.touch_id << "\","
      << "\"candidate_id\":\"" << p.candidate_id << "\","
      << "\"relief_class\":\"" << p.relief_class << "\","
      << "\"wm_self_pos\":[\"" << hexDouble( self_pos.x ) << "\",\"" << hexDouble( self_pos.y ) << "\"],"
      << "\"wm_ball_pos\":[\"" << hexDouble( ball_pos.x ) << "\",\"" << hexDouble( ball_pos.y ) << "\"],"
      << "\"wm_self_ball_dist\":\"" << hexDouble( dist ) << "\","
      << "\"wm_p9_kickable\":" << ( wm.self().isKickable() ? "true" : "false" ) << ','
      << "\"wm_opp_kickable\":" << ( oppKickableNow( wm ) ? "true" : "false" ) << ','
      << "\"wm_our_team_probable\":" << ( ourTeamProbablePossession( wm ) ? "true" : "false" ) << ','
      << "\"ball_in_field\":" << ( ball_in ? "true" : "false" ) << ','
      << "\"predicted_ball_pos_t1\":[\"" << hexDouble( p.pred_ball_t1.x ) << "\",\""
      << hexDouble( p.pred_ball_t1.y ) << "\"],"
      << "\"predicted_self_pos_t1\":[\"" << hexDouble( p.pred_self_t1.x ) << "\",\""
      << hexDouble( p.pred_self_t1.y ) << "\"],"
      << "\"ball_pos_error_wm\":\"" << hexDouble( ball_err ) << "\","
      << "\"self_pos_error_wm\":\"" << hexDouble( self_err ) << "\","
      << "\"self_ball_dist_error_wm\":\"" << hexDouble( dist_err ) << "\","
      << "\"observed_first_speed_est\":\"" << hexDouble( observed_first ) << "\","
      << "\"requested_first_speed\":\"" << hexDouble( p.first_speed ) << "\","
      << "\"first_speed_error\":\"" << hexDouble( speed_err ) << "\","
      << "\"next_cycle_category_hint\":\"" << ( next_category_hint ? next_category_hint : "" ) << "\""
      << '}';
    return o.str();
}

bool
actuationLogOn()
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    return ga && ga->mEnableGameAnalysisLog && ga->mLogP9PressureReliefTouchK0Actuation;
}

bool
actuationV212LogOn()
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    return ga && ga->mEnableGameAnalysisLog && ga->mLogP9PressureReliefTouchK0V212Actuation;
}

K0WorldSnap
buildEvalSnap( rcsc::PlayerAgent * agent,
               bool priority_shoot,
               bool priority_pass )
{
    const rcsc::WorldModel & wm = agent->world();
    C3HybridShadow::C3WorldView c3view
        = C3HybridShadow::buildViewFromWorldModel( wm, 0, "k0-inline" );
    C3HybridShadow::C3Decision c3dec
        = C3HybridShadow::evaluateC3HybridDecision( c3view, false );
    const std::string poss = g_episode.active
        ? g_episode.episode_id
        : ( c3view.possession_id.empty() ? "k0-inline" : c3view.possession_id );
    return buildSnapFromWorldModel(
        wm,
        c3dec.decision,
        c3dec.carrier_fallback_class,
        priority_shoot,
        priority_pass,
        poss );
}

} // namespace

bool
updatePossessionEpisode( EpisodeState & st,
                         int cycle,
                         bool play_on,
                         bool p9_kickable,
                         double ball_dist_to_p9,
                         bool ball_nearer_opponent,
                         bool opp_kickable,
                         const std::string & match_tag )
{
    bool ended = false;

    // Track last cycle where P9 still "holds" the ball region (for flicker).
    if ( p9_kickable || ball_dist_to_p9 <= POSS_END_DIST )
        st.last_our_team_ball_cycle = cycle;

    if ( ! st.active )
    {
        if ( play_on && p9_kickable )
        {
            st.active = true;
            st.k0_already_applied = false;
            st.applied_cycle = -1;
            st.touch_id.clear();
            st.start_cycle = cycle;
            char buf[96];
            std::snprintf( buf, sizeof( buf ), "k0poss-%s-%d",
                           match_tag.empty() ? "m" : match_tag.c_str(), cycle );
            st.episode_id = buf;
            st.last_our_team_ball_cycle = cycle;
        }
        return false;
    }

    const bool lost_geom = ( ball_dist_to_p9 > POSS_END_DIST && ball_nearer_opponent );
    // Flicker: brief far/nearer-opp blips within FLICKER_GAP do not end.
    bool lose = false;
    if ( ! play_on || opp_kickable )
    {
        lose = true;
    }
    else if ( lost_geom )
    {
        if ( st.last_our_team_ball_cycle < 0
             || cycle - st.last_our_team_ball_cycle > FLICKER_GAP )
        {
            lose = true;
        }
    }

    if ( lose )
    {
        st.active = false;
        st.k0_already_applied = false;
        st.applied_cycle = -1;
        st.touch_id.clear();
        st.episode_id.clear();
        st.start_cycle = -1;
        ended = true;
    }
    return ended;
}

const EpisodeState &
episodeState()
{
    return g_episode;
}

K0WorldSnap
buildSnapFromWorldModel( const rcsc::WorldModel & wm,
                         const std::string & c3_decision,
                         const std::string & carrier_fallback_class,
                         bool priority_shoot,
                         bool priority_pass,
                         const std::string & possession_id )
{
    K0WorldSnap s;
    s.cycle = wm.time().cycle();
    s.playmode = ( wm.gameMode().type() == rcsc::GameMode::PlayOn ) ? "play_on" : "other";
    s.self_unum = wm.self().unum();
    s.possession_id = possession_id;
    s.attack_direction = 1.0;
    s.ball_pos = wm.ball().pos();
    s.ball_vel = wm.ball().vel();
    s.c3_decision = c3_decision;
    s.carrier_fallback_class = carrier_fallback_class;
    s.priority_shoot = priority_shoot;
    s.priority_pass = priority_pass;

    s.p9 = fromAbstract( wm.ourPlayer( 9 ), 9 );
    if ( wm.self().unum() == 9 )
    {
        s.p9.pos = wm.self().pos();
        s.p9.vel = wm.self().vel();
        s.p9.body_deg = wm.self().body().degree();
        s.p9.valid = true;
        s.p9.ghost = false;
        s.p9_kickable = wm.self().isKickable();
        s.p9_is_carrier = wm.self().isKickable();
    }
    else
    {
        s.p9_kickable = ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 );
        s.p9_is_carrier = s.p9_kickable;
    }

    for ( int u = 1; u <= 11; ++u )
        s.teammates.push_back( fromAbstract( wm.ourPlayer( u ), u ) );

    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    for ( PlayerObject::Cont::const_iterator it = opps.begin(); it != opps.end(); ++it )
    {
        if ( ! *it ) continue;
        s.opponents.push_back( fromAbstract( *it, ( *it )->unum() ) );
    }
    std::sort( s.opponents.begin(), s.opponents.end(),
               []( const PlayerSnap & a, const PlayerSnap & b ) {
                   if ( a.unum != b.unum ) return a.unum < b.unum;
                   if ( a.pos.x != b.pos.x ) return a.pos.x < b.pos.x;
                   return a.pos.y < b.pos.y;
               } );

    s.kickable_area = wm.self().playerType().kickableArea();
    s.player_size = wm.self().playerType().playerSize();
    s.kickable_margin = wm.self().playerType().kickableMargin();
    s.player_decay = wm.self().playerType().playerDecay();
    s.kick_power_rate = wm.self().playerType().kickPowerRate();
    s.control_margin = 0.16275;
    return s;
}

void
onCycle( rcsc::PlayerAgent * agent )
{
    if ( ! agent ) return;
    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return;

    const int cycle = wm.time().cycle();
    if ( cycle == g_last_cycle ) return;
    g_last_cycle = cycle;

    const bool play_on = ( wm.gameMode().type() == rcsc::GameMode::PlayOn );
    const double ball_dist = wm.ball().pos().dist( wm.self().pos() );
    bool nearer_opp = false;
    if ( const PlayerObject * opp = wm.getOpponentNearestToBall( 10, false ) )
    {
        const double od = opp->pos().dist( wm.ball().pos() );
        nearer_opp = od + 1e-9 < ball_dist;
    }
    updatePossessionEpisode(
        g_episode,
        cycle,
        play_on,
        wm.self().isKickable(),
        ball_dist,
        nearer_opp,
        oppKickableNow( wm ),
        "live" );

    if ( g_pending.pending && cycle == g_pending.apply_cycle + 1 )
    {
        if ( g_pending.is_v212 )
        {
            if ( actuationV212LogOn() )
            {
                // Reuse outcome serializer shape with V212 type tag via thin wrapper.
                std::string line = serializeOutcomeT1( wm, g_pending, "normal_tree" );
                // Retarget type field for analyzer.
                const std::string from = "\"type\":\"k0_touch_outcome_t1\"";
                const std::string to = "\"type\":\"k0_v212_outcome_t1\",\"schema_version\":\"k0_v212_outcome_t1_v1\"";
                const size_t pos = line.find( from );
                if ( pos != std::string::npos )
                    line.replace( pos, from.size(), to );
                appendActuationLine( wm, line );
            }
        }
        else if ( actuationLogOn() )
        {
            appendActuationLine( wm, serializeOutcomeT1( wm, g_pending, "normal_tree" ) );
        }
        g_pending.pending = false;
    }
}

void
shadowMaybeLog( rcsc::PlayerAgent * agent,
                const char * chain_category,
                const char * why_k0_not_owning )
{
    if ( ! agent ) return;

    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    const bool log_v1 = ga && ga->mEnableGameAnalysisLog && ga->mLogP9PressureReliefTouchK0Shadow;
    const bool log_v21 = ga && ga->mEnableGameAnalysisLog && ga->mLogP9PressureReliefTouchK0V21Shadow;
    const bool log_v212 = ga && ga->mEnableGameAnalysisLog && ga->mLogP9PressureReliefTouchK0V212Shadow;
    if ( ! log_v1 && ! log_v21 && ! log_v212 ) return;
    if ( ! om || ! om->mEnableC3HybridShadowEvaluation ) return;

    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return;
    if ( ! wm.self().isKickable() ) return;
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn ) return;

    C3HybridShadow::C3WorldView c3view
        = C3HybridShadow::buildViewFromWorldModel( wm, 0, "k0-inline" );
    C3HybridShadow::C3Decision c3dec
        = C3HybridShadow::evaluateC3HybridDecision( c3view, false );
    if ( c3dec.decision != "NO_SUPPORT_REGION" ) return;

    K0WorldSnap snap = buildSnapFromWorldModel(
        wm,
        c3dec.decision,
        c3dec.carrier_fallback_class,
        /*priority_shoot=*/false,
        /*priority_pass=*/false,
        g_episode.active ? g_episode.episode_id
            : ( c3view.possession_id.empty() ? "k0-inline" : c3view.possession_id ) );

    K0Decision dec = evaluateP9PressureReliefTouchK0( snap );
    dec.k0_applied = false;
    dec.not_taking_decision_reason = why_k0_not_owning
        ? why_k0_not_owning
        : "shadow_only_before_Bhv_BasicOffensiveKick";

    if ( dec.eligible ) ++g_k0_v1_would_apply;

    // V2.1 certified gate shadow (no actuation).
    if ( log_v21 && dec.eligible )
    {
        using namespace P9PressureReliefTouchK0V21;
        LiveTackleServerParams params;
        params.tackle_dist = rcsc::ServerParam::i().tackleDist();
        params.tackle_back_dist = rcsc::ServerParam::i().tackleBackDist();
        params.tackle_width = rcsc::ServerParam::i().tackleWidth();
        params.tackle_exponent = rcsc::ServerParam::i().tackleExponent();

        WorldSnapshot world;
        world.ball.pos = snap.ball_pos;
        world.opponents.clear();
        const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
        for ( rcsc::PlayerObject::Cont::const_iterator it = opps.begin();
              it != opps.end(); ++it )
        {
            const rcsc::PlayerObject * p = *it;
            if ( ! p ) continue;
            OpponentSnapshot o;
            o.unum = p->unum();
            o.pos = p->pos();
            o.body_deg = p->body().degree();
            o.valid = p->posValid();
            o.ghost = p->isGhost();
            o.body_valid = p->bodyValid();
            o.pos_count = p->posCount();
            o.body_count = p->bodyCount();
            world.opponents.push_back( o );
        }

        K0V1Lite v1;
        v1.eligible = dec.eligible;
        v1.exclusion_reason = dec.exclusion_reason;
        v1.candidate_id = dec.candidate_id;
        v1.relief_class = dec.relief_class;
        v1.direction_deg = dec.direction_deg;
        v1.touch_target = dec.touch_target;
        v1.requested_first_speed = dec.requested_first_speed;

        const K0V21Decision v21 = evaluateP9PressureReliefTouchK0V21( v1, world, params );
        switch ( v21.aggregate_certificate )
        {
        case CertificateType::CERTIFIED_SAFE_OUTER_RADIUS: ++g_k0_v21_certified_safe_outer; break;
        case CertificateType::CERTIFIED_SAFE_INTERVAL: ++g_k0_v21_certified_safe_interval; break;
        case CertificateType::NOMINAL_TACKLE_THREAT: ++g_k0_v21_nominal_threat; break;
        case CertificateType::UNCERTAINTY_TACKLE_THREAT: ++g_k0_v21_uncertainty_threat; break;
        case CertificateType::TACKLE_BOUND_UNRESOLVED:
        case CertificateType::INVALID_SERVER_PARAMS: ++g_k0_v21_unresolved; break;
        }
        if ( v21.v21_eligible ) ++g_k0_v21_would_apply;
        // Never apply in this task.
        (void)g_k0_v21_applied;

        std::ostringstream oss;
        oss << "{"
            << "\"type\":\"k0_v21_shadow\","
            << "\"schema_version\":\"k0_v21_shadow_v1\","
            << "\"cycle\":" << wm.time().cycle() << ","
            << "\"unum\":" << wm.self().unum() << ","
            << "\"v1_eligible\":true,"
            << "\"v1_candidate_id\":\"" << dec.candidate_id << "\","
            << "\"v1_relief_class\":\"" << dec.relief_class << "\","
            << "\"v1_direction_deg\":" << dec.direction_deg << ","
            << "\"v1_first_speed\":" << dec.requested_first_speed << ","
            << "\"v1_first_speed_hex\":\"" << doubleToHex( dec.requested_first_speed ) << "\","
            << "\"v1_target\":[" << dec.touch_target.x << "," << dec.touch_target.y << "],"
            << "\"collision_gate_rejected\":" << ( v21.collision_gate_rejected ? "true" : "false" ) << ","
            << "\"v21_eligible\":" << ( v21.v21_eligible ? "true" : "false" ) << ","
            << "\"certificate_type\":\"" << certificateTypeName( v21.aggregate_certificate ) << "\","
            << "\"threatening_opponent_unum\":" << v21.threatening_opponent_unum << ","
            << "\"maximum_nominal_probability\":" << v21.maximum_nominal_probability << ","
            << "\"maximum_nominal_probability_hex\":\"" << doubleToHex( v21.maximum_nominal_probability ) << "\","
            << "\"maximum_upper_probability\":" << v21.maximum_upper_probability << ","
            << "\"maximum_upper_probability_hex\":\"" << doubleToHex( v21.maximum_upper_probability ) << "\","
            << "\"exclusion_reason\":\"" << v21.exclusion_reason << "\","
            << "\"gate_runtime_us\":" << v21.gate_runtime_us << ","
            << "\"server_params\":{"
            << "\"tackle_dist\":" << params.tackle_dist
            << ",\"tackle_dist_hex\":\"" << doubleToHex( params.tackle_dist ) << "\""
            << ",\"tackle_back_dist\":" << params.tackle_back_dist
            << ",\"tackle_back_dist_hex\":\"" << doubleToHex( params.tackle_back_dist ) << "\""
            << ",\"tackle_width\":" << params.tackle_width
            << ",\"tackle_width_hex\":\"" << doubleToHex( params.tackle_width ) << "\""
            << ",\"tackle_exponent\":" << params.tackle_exponent
            << ",\"tackle_exponent_hex\":\"" << doubleToHex( params.tackle_exponent ) << "\""
            << ",\"source\":\"LIVE_SERVER_PARAM\"},"
            << "\"K0_V21_APPLIED\":false,"
            << "\"counters\":{"
            << "\"K0_V1_WOULD_APPLY\":" << g_k0_v1_would_apply << ","
            << "\"K0_V21_CERTIFIED_SAFE_OUTER\":" << g_k0_v21_certified_safe_outer << ","
            << "\"K0_V21_CERTIFIED_SAFE_INTERVAL\":" << g_k0_v21_certified_safe_interval << ","
            << "\"K0_V21_NOMINAL_THREAT\":" << g_k0_v21_nominal_threat << ","
            << "\"K0_V21_UNCERTAINTY_THREAT\":" << g_k0_v21_uncertainty_threat << ","
            << "\"K0_V21_UNRESOLVED\":" << g_k0_v21_unresolved << ","
            << "\"K0_V21_WOULD_APPLY\":" << g_k0_v21_would_apply << ","
            << "\"K0_V21_APPLIED\":" << g_k0_v21_applied
            << "},"
            << "\"normal_behavior_continues\":true,"
            << "\"why_k0_not_owning\":\"" << ( why_k0_not_owning ? why_k0_not_owning : "" ) << "\""
            << "}";
        GameAnalysisLogger::i().appendSupportAnalysisLine( wm, oss.str().c_str() );
    }

    // V2.1.2 conservative gate shadow (no actuation). Log every V1-eligible candidate.
    if ( log_v212 && dec.eligible )
    {
        using namespace P9PressureReliefTouchK0V212;
        LiveTackleServerParams params;
        params.tackle_dist = rcsc::ServerParam::i().tackleDist();
        params.tackle_back_dist = rcsc::ServerParam::i().tackleBackDist();
        params.tackle_width = rcsc::ServerParam::i().tackleWidth();
        params.tackle_exponent = rcsc::ServerParam::i().tackleExponent();

        WorldSnapshot world;
        world.ball.pos = snap.ball_pos;
        world.opponents.clear();
        const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
        for ( rcsc::PlayerObject::Cont::const_iterator it = opps.begin();
              it != opps.end(); ++it )
        {
            const rcsc::PlayerObject * p = *it;
            if ( ! p ) continue;
            OpponentSnapshot o;
            o.unum = p->unum();
            o.pos = p->pos();
            o.body_deg = p->body().degree();
            o.valid = p->posValid();
            o.ghost = p->isGhost();
            o.body_valid = p->bodyValid();
            o.pos_count = p->posCount();
            o.body_count = p->bodyCount();
            world.opponents.push_back( o );
        }

        K0V1Lite v1;
        v1.eligible = dec.eligible;
        v1.exclusion_reason = dec.exclusion_reason;
        v1.candidate_id = dec.candidate_id;
        v1.relief_class = dec.relief_class;
        v1.direction_deg = dec.direction_deg;
        v1.touch_target = dec.touch_target;
        v1.requested_first_speed = dec.requested_first_speed;

        const K0V212Decision v212 = evaluateP9PressureReliefTouchK0V212( v1, world, params );
        if ( v212.v212_eligible ) ++g_k0_v212_would_apply;
        else ++g_k0_v212_reject;
        if ( v212.certificate == CertificateType::NO_VALID_OPPONENT ) ++g_k0_v212_no_valid;
        (void)g_k0_v212_applied; // never increments

        const std::string side = ( wm.ourSide() == rcsc::LEFT ) ? "l" : "r";
        std::ostringstream oss;
        oss << "{"
            << "\"type\":\"k0_v212_shadow\","
            << "\"schema_version\":\"k0_v212_shadow_v2\","
            << "\"schema_note\":\"v2 limiting=argmin(signed_margin); v1 limiting fields on accepts are not semantically trustworthy\","
            << "\"cycle\":" << wm.time().cycle() << ","
            << "\"unum\":" << wm.self().unum() << ","
            << "\"side\":\"" << side << "\","
            << "\"team\":\"" << wm.ourTeamName() << "\","
            << "\"possession_id\":\"" << snap.possession_id << "\","
            << "\"episode_id\":\"" << ( g_episode.active ? g_episode.episode_id : snap.possession_id ) << "\","
            << "\"event_key\":\"k0v212-" << wm.time().cycle() << "-" << wm.self().unum()
            << "-" << dec.candidate_id << "\","
            << "\"c3_decision\":\"" << c3dec.decision << "\","
            << "\"c3_fallback_class\":\"" << c3dec.carrier_fallback_class << "\","
            << "\"v1_eligible\":true,"
            << "\"v1_exclusion_reason\":\"" << dec.exclusion_reason << "\","
            << "\"v1_candidate_id\":\"" << dec.candidate_id << "\","
            << "\"v1_relief_class\":\"" << dec.relief_class << "\","
            << "\"v1_direction_deg\":" << dec.direction_deg << ","
            << "\"v1_first_speed\":" << dec.requested_first_speed << ","
            << "\"v1_first_speed_hex\":\"" << doubleToHex( dec.requested_first_speed ) << "\","
            << "\"v1_target\":[" << dec.touch_target.x << "," << dec.touch_target.y << "],"
            << "\"v1_target_x_hex\":\"" << doubleToHex( dec.touch_target.x ) << "\","
            << "\"v1_target_y_hex\":\"" << doubleToHex( dec.touch_target.y ) << "\","
            << "\"ball_pos\":[" << world.ball.pos.x << "," << world.ball.pos.y << "],"
            << "\"ball_x_hex\":\"" << doubleToHex( world.ball.pos.x ) << "\","
            << "\"ball_y_hex\":\"" << doubleToHex( world.ball.pos.y ) << "\","
            << "\"opponents\":[";
        for ( size_t i = 0; i < world.opponents.size(); ++i )
        {
            const OpponentSnapshot & o = world.opponents[i];
            if ( i ) oss << ",";
            std::string why = o.valid ? ( o.ghost ? "included_valid_ghost" : "included_valid" )
                                      : "excluded_valid_false";
            oss << "{\"unum\":" << o.unum
                << ",\"valid\":" << ( o.valid ? "true" : "false" )
                << ",\"ghost\":" << ( o.ghost ? "true" : "false" )
                << ",\"pos_count\":" << o.pos_count
                << ",\"pos\":[" << o.pos.x << "," << o.pos.y << "]"
                << ",\"x_hex\":\"" << doubleToHex( o.pos.x ) << "\""
                << ",\"y_hex\":\"" << doubleToHex( o.pos.y ) << "\""
                << ",\"inclusion_or_exclusion\":\"" << why << "\"}";
        }
        oss << "],"
            << "\"evaluated_valid_opponent_count\":" << v212.evaluated_valid_opponent_count << ","
            << "\"v212_eligible\":" << ( v212.v212_eligible ? "true" : "false" ) << ","
            << "\"reject\":" << ( v212.reject ? "true" : "false" ) << ","
            << "\"decision\":\"" << ( v212.reject ? "REJECT" : "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE" ) << "\","
            << "\"certificate\":\"" << certificateTypeName( v212.certificate ) << "\",";
        if ( v212.limiting_opponent_unum >= 0 )
            oss << "\"limiting_opponent_unum\":" << v212.limiting_opponent_unum << ",";
        else
            oss << "\"limiting_opponent_unum\":null,";
        if ( v212.failure_opponent_unum >= 0 )
            oss << "\"failure_opponent_unum\":" << v212.failure_opponent_unum << ",";
        else
            oss << "\"failure_opponent_unum\":null,";
        if ( v212.has_limiting_margin )
        {
            oss << "\"limiting_lower_d2\":" << v212.limiting_lower_d2 << ","
                << "\"limiting_lower_d2_hex\":\"" << doubleToHex( v212.limiting_lower_d2 ) << "\","
                << "\"limiting_upper_threshold_d2\":" << v212.limiting_upper_threshold_d2 << ","
                << "\"limiting_upper_threshold_d2_hex\":\"" << doubleToHex( v212.limiting_upper_threshold_d2 ) << "\","
                << "\"certificate_margin_lower_d2_minus_upper_T2\":"
                << v212.certificate_margin_lower_d2_minus_upper_T2 << ","
                << "\"certificate_margin_hex\":\""
                << doubleToHex( v212.certificate_margin_lower_d2_minus_upper_T2 ) << "\",";
        }
        else
        {
            oss << "\"limiting_lower_d2\":null,"
                << "\"limiting_lower_d2_hex\":null,"
                << "\"limiting_upper_threshold_d2\":null,"
                << "\"limiting_upper_threshold_d2_hex\":null,"
                << "\"certificate_margin_lower_d2_minus_upper_T2\":null,"
                << "\"certificate_margin_hex\":null,";
        }
        oss << "\"exclusion_reason\":\"" << v212.exclusion_reason << "\","
            << "\"Lmax\":" << v212.Lmax << ","
            << "\"Lmax_hex\":\"" << doubleToHex( v212.Lmax ) << "\","
            << "\"R_conservative\":" << v212.R_conservative << ","
            << "\"R_conservative_hex\":\"" << doubleToHex( v212.R_conservative ) << "\","
            << "\"rounding_mode\":" << v212.rounding_mode << ","
            << "\"rounding_ok\":" << ( v212.rounding_ok ? "true" : "false" ) << ","
            << "\"gate_runtime_us\":" << v212.gate_runtime_us << ","
            << "\"per_opponent\":[";
        for ( size_t i = 0; i < v212.per_opponent.size(); ++i )
        {
            const PerOpponentDecision & p = v212.per_opponent[i];
            if ( i ) oss << ",";
            oss << "{\"unum\":" << p.unum
                << ",\"evaluated\":" << ( p.evaluated ? "true" : "false" )
                << ",\"skipped_invalid\":" << ( p.skipped_invalid ? "true" : "false" )
                << ",\"inclusion_or_exclusion\":\"" << p.inclusion_or_exclusion << "\""
                << ",\"certificate\":\"" << certificateTypeName( p.certificate ) << "\""
                << ",\"pos_radius\":" << p.pos_radius
                << ",\"pos_radius_hex\":\"" << doubleToHex( p.pos_radius ) << "\""
                << ",\"threshold\":" << p.threshold
                << ",\"threshold_hex\":\"" << doubleToHex( p.threshold ) << "\""
                << ",\"lower_d2\":" << p.lower_d2
                << ",\"lower_d2_hex\":\"" << doubleToHex( p.lower_d2 ) << "\""
                << ",\"upper_threshold_d2\":" << p.upper_threshold_d2
                << ",\"upper_threshold_d2_hex\":\"" << doubleToHex( p.upper_threshold_d2 ) << "\"";
            if ( p.has_signed_margin )
            {
                oss << ",\"signed_margin_d2\":" << p.signed_margin_d2
                    << ",\"signed_margin_d2_hex\":\"" << doubleToHex( p.signed_margin_d2 ) << "\"";
            }
            else
            {
                oss << ",\"signed_margin_d2\":null,\"signed_margin_d2_hex\":null";
            }
            oss << "}";
        }
        oss << "],"
            << "\"server_params\":{"
            << "\"tackle_dist\":" << params.tackle_dist
            << ",\"tackle_dist_hex\":\"" << doubleToHex( params.tackle_dist ) << "\""
            << ",\"tackle_back_dist\":" << params.tackle_back_dist
            << ",\"tackle_back_dist_hex\":\"" << doubleToHex( params.tackle_back_dist ) << "\""
            << ",\"tackle_width\":" << params.tackle_width
            << ",\"tackle_width_hex\":\"" << doubleToHex( params.tackle_width ) << "\""
            << ",\"tackle_exponent\":" << params.tackle_exponent
            << ",\"tackle_exponent_hex\":\"" << doubleToHex( params.tackle_exponent ) << "\""
            << ",\"source\":\"LIVE_SERVER_PARAM\"},"
            << "\"K0_V212_APPLIED\":false,"
            << "\"counters\":{"
            << "\"K0_V1_WOULD_APPLY\":" << g_k0_v1_would_apply << ","
            << "\"K0_V212_WOULD_APPLY\":" << g_k0_v212_would_apply << ","
            << "\"K0_V212_REJECT\":" << g_k0_v212_reject << ","
            << "\"K0_V212_NO_VALID_OPPONENT\":" << g_k0_v212_no_valid << ","
            << "\"K0_V212_APPLIED\":" << g_k0_v212_applied
            << "},"
            << "\"normal_behavior_continues\":true,"
            << "\"why_k0_not_owning\":\"" << ( why_k0_not_owning ? why_k0_not_owning : "" ) << "\""
            << "}";
        GameAnalysisLogger::i().appendSupportAnalysisLine( wm, oss.str().c_str() );
    }

    if ( log_v1 )
    {
        const std::string line = serializeShadowEvent(
            snap, dec,
            "deferred_to_Bhv_BasicOffensiveKick",
            chain_category ? chain_category : "chain_returned_false",
            false,
            false,
            "" );
        GameAnalysisLogger::i().appendSupportAnalysisLine( wm, line.c_str() );
    }
}

bool
tryApply( rcsc::PlayerAgent * agent,
          const char * chain_category )
{
    if ( ! agent ) return false;

    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    if ( ! om || ! om->mUseP9PressureReliefTouchK0 ) return false;
    // Never apply when V2.1 apply flag is also requested (mutual exclusion).
    if ( om->mUseP9PressureReliefTouchK0V21 ) return false;
    // Classification only: C3 shadow eval must be on so NO_SUPPORT gate is live.
    if ( ! om->mEnableC3HybridShadowEvaluation ) return false;

    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return false;
    if ( ! wm.self().isKickable() ) return false;
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn ) return false;

    // Ensure episode is current for this kickable cycle.
    {
        const double ball_dist = wm.ball().pos().dist( wm.self().pos() );
        bool nearer_opp = false;
        if ( const PlayerObject * opp = wm.getOpponentNearestToBall( 10, false ) )
        {
            const double od = opp->pos().dist( wm.ball().pos() );
            nearer_opp = od + 1e-9 < ball_dist;
        }
        updatePossessionEpisode(
            g_episode,
            wm.time().cycle(),
            true,
            true,
            ball_dist,
            nearer_opp,
            oppKickableNow( wm ),
            "live" );
    }

    K0WorldSnap snap = buildEvalSnap( agent, false, false );
    if ( snap.c3_decision != "NO_SUPPORT_REGION" ) return false;

    K0Decision dec = evaluateP9PressureReliefTouchK0( snap );
    if ( ! dec.eligible ) return false;

    const bool log_on = actuationLogOn();

    if ( g_episode.k0_already_applied )
    {
        dec.actuation_status = "K0_BLOCKED_ALREADY_APPLIED";
        if ( log_on )
        {
            appendActuationLine(
                wm,
                serializeActuationEvent(
                    snap, dec, g_episode,
                    "K0_BLOCKED_ALREADY_APPLIED",
                    false, false, "none", 0.0, 0.0,
                    false, false, true, false, chain_category ) );
        }
        return false;
    }

    // Intention: KickOneStep never setIntention; we never call it.
    const bool intention_before = false;

    // Capture plan bits — do not recalc target/speed.
    const Vector2D target = dec.touch_target;
    const double first_speed = dec.requested_first_speed;
    const bool force_mode = false;

    Body_KickOneStep kick( target, first_speed, force_mode );
    const bool exec_ok = kick.execute( agent );
    const bool real_kick = exec_ok && kick.ballResultPos().isValid();

    const rcsc::PlayerBodyCommand * cmd = agent->effector().bodyCommand();
    const std::string cmd_name = bodyCmdName( cmd );
    double kpow = 0.0;
    double kdir = 0.0;
    if ( cmd && cmd->type() == PlayerCommand::KICK )
    {
        const PlayerKickCommand * kc = dynamic_cast< const PlayerKickCommand * >( cmd );
        if ( kc )
        {
            kpow = kc->kickPower();
            kdir = kc->kickDir();
        }
    }

    const bool intention_after = false; // never setIntention on this path

    if ( real_kick && cmd && cmd->type() == PlayerCommand::KICK )
    {
        dec.k0_applied = true;
        dec.actuation_status = "K0_APPLIED";
        g_episode.k0_already_applied = true;
        g_episode.applied_cycle = snap.cycle;
        {
            char buf[160];
            std::snprintf( buf, sizeof( buf ), "k0touch-%s-%d-%s",
                           g_episode.episode_id.c_str(),
                           snap.cycle,
                           dec.candidate_id.c_str() );
            g_episode.touch_id = buf;
        }

        g_pending.pending = true;
        g_pending.is_v212 = false;
        g_pending.apply_cycle = snap.cycle;
        g_pending.episode_id = g_episode.episode_id;
        g_pending.touch_id = g_episode.touch_id;
        g_pending.candidate_id = dec.candidate_id;
        g_pending.relief_class = dec.relief_class;
        g_pending.touch_target = target;
        g_pending.first_speed = first_speed;
        g_pending.force_mode = force_mode;
        g_pending.pred_self_t1 = dec.predicted_self_position_t1;
        g_pending.pred_ball_t1 = dec.predicted_ball_position_t1;
        g_pending.pred_dist_t1 = dec.predicted_self_ball_distance_t1;
        g_pending.raw_reserve = dec.raw_kickable_reserve;
        g_pending.net_reserve = dec.net_control_reserve;
        g_pending.req_margin = dec.required_control_margin;
        g_pending.opp_race = dec.opponent_race_margin;
        g_pending.field_margin = dec.field_boundary_margin;
        g_pending.kick_power = kpow;
        g_pending.kick_dir = kdir;

        if ( log_on )
        {
            appendActuationLine(
                wm,
                serializeActuationEvent(
                    snap, dec, g_episode,
                    "K0_APPLIED",
                    exec_ok, true, cmd_name.c_str(), kpow, kdir,
                    intention_before, intention_after, false, false, chain_category ) );
        }
        rcsc::dlog.addText( rcsc::Logger::TEAM,
                      __FILE__": K0_APPLIED cycle=%d touch=%s",
                      snap.cycle, g_episode.touch_id.c_str() );
        return true;
    }

    // Execution failed or Hold/Stop fallback — do not latch.
    dec.k0_applied = false;
    dec.actuation_status = "K0_EXECUTION_FAILED";
    const bool partial = ( cmd != static_cast< const rcsc::PlayerBodyCommand * >( 0 ) );
    if ( log_on )
    {
        appendActuationLine(
            wm,
            serializeActuationEvent(
                snap, dec, g_episode,
                "K0_EXECUTION_FAILED",
                exec_ok, false, cmd_name.c_str(), kpow, kdir,
                intention_before, intention_after, false,
                /*fallback*/ ! partial,
                chain_category ) );
    }
    // If a non-kick command was queued by Hold/Stop, we must not add another body
    // command. Returning false would let callers add BasicOffensiveKick — unsafe.
    // Return true to own the cycle without claiming K0_APPLIED success.
    if ( partial )
        return true;
    return false;
}

bool
tryApplyV212( rcsc::PlayerAgent * agent,
              const char * chain_category )
{
    if ( ! agent ) return false;

    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    if ( ! om || ! om->mUseP9PressureReliefTouchK0V212 ) return false;
    // Mutual exclusion with older apply flags.
    if ( om->mUseP9PressureReliefTouchK0 ) return false;
    if ( om->mUseP9PressureReliefTouchK0V21 ) return false;
    if ( ! om->mEnableC3HybridShadowEvaluation ) return false;

    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return false;
    if ( ! wm.self().isKickable() ) return false;
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn ) return false;

    {
        const double ball_dist = wm.ball().pos().dist( wm.self().pos() );
        bool nearer_opp = false;
        if ( const PlayerObject * opp = wm.getOpponentNearestToBall( 10, false ) )
        {
            const double od = opp->pos().dist( wm.ball().pos() );
            nearer_opp = od + 1e-9 < ball_dist;
        }
        updatePossessionEpisode(
            g_episode,
            wm.time().cycle(),
            true,
            true,
            ball_dist,
            nearer_opp,
            oppKickableNow( wm ),
            "live" );
    }

    K0WorldSnap snap = buildEvalSnap( agent, false, false );
    if ( snap.c3_decision != "NO_SUPPORT_REGION" ) return false;

    K0Decision dec = evaluateP9PressureReliefTouchK0( snap );
    if ( ! dec.eligible ) return false;

    using namespace P9PressureReliefTouchK0V212;
    LiveTackleServerParams params;
    params.tackle_dist = rcsc::ServerParam::i().tackleDist();
    params.tackle_back_dist = rcsc::ServerParam::i().tackleBackDist();
    params.tackle_width = rcsc::ServerParam::i().tackleWidth();
    params.tackle_exponent = rcsc::ServerParam::i().tackleExponent();

    WorldSnapshot world;
    world.ball.pos = snap.ball_pos;
    world.opponents.clear();
    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    for ( PlayerObject::Cont::const_iterator it = opps.begin();
          it != opps.end(); ++it )
    {
        const PlayerObject * p = *it;
        if ( ! p ) continue;
        OpponentSnapshot o;
        o.unum = p->unum();
        o.pos = p->pos();
        o.body_deg = p->body().degree();
        o.valid = p->posValid();
        o.ghost = p->isGhost();
        o.body_valid = p->bodyValid();
        o.pos_count = p->posCount();
        o.body_count = p->bodyCount();
        world.opponents.push_back( o );
    }

    K0V1Lite v1;
    v1.eligible = dec.eligible;
    v1.exclusion_reason = dec.exclusion_reason;
    v1.candidate_id = dec.candidate_id;
    v1.relief_class = dec.relief_class;
    v1.direction_deg = dec.direction_deg;
    v1.touch_target = dec.touch_target;
    v1.requested_first_speed = dec.requested_first_speed;

    const K0V212Decision v212 = evaluateP9PressureReliefTouchK0V212( v1, world, params );
    const bool log_on = actuationV212LogOn();
    const bool latch_before = g_episode.k0_already_applied;
    const std::string side = ( wm.ourSide() == rcsc::LEFT ) ? "l" : "r";

    auto emit = [&]( const char * status,
                     bool exec_ok,
                     bool real_kick,
                     const char * cmd_name,
                     double kpow,
                     double kdir,
                     bool latch_after,
                     bool blocked )
    {
        if ( ! log_on ) return;
        std::ostringstream oss;
        oss << "{"
            << "\"type\":\"k0_v212_actuation\","
            << "\"schema_version\":\"k0_v212_actuation_v1\","
            << "\"cycle\":" << snap.cycle << ","
            << "\"unum\":" << snap.self_unum << ","
            << "\"side\":\"" << side << "\","
            << "\"playmode\":\"" << snap.playmode << "\","
            << "\"possession_episode_id\":\"" << g_episode.episode_id << "\","
            << "\"touch_id\":\"" << g_episode.touch_id << "\","
            << "\"v1_candidate_id\":\"" << dec.candidate_id << "\","
            << "\"v1_relief_class\":\"" << dec.relief_class << "\","
            << "\"v1_direction_deg\":" << dec.direction_deg << ","
            << "\"v1_target\":[" << dec.touch_target.x << "," << dec.touch_target.y << "],"
            << "\"v1_target_x_hex\":\"" << doubleToHex( dec.touch_target.x ) << "\","
            << "\"v1_target_y_hex\":\"" << doubleToHex( dec.touch_target.y ) << "\","
            << "\"v1_first_speed\":" << dec.requested_first_speed << ","
            << "\"v1_first_speed_hex\":\"" << doubleToHex( dec.requested_first_speed ) << "\","
            << "\"v212_eligible\":" << ( v212.v212_eligible ? "true" : "false" ) << ","
            << "\"reject\":" << ( v212.reject ? "true" : "false" ) << ","
            << "\"certificate\":\"" << certificateTypeName( v212.certificate ) << "\",";
        if ( v212.limiting_opponent_unum >= 0 )
            oss << "\"limiting_opponent_unum\":" << v212.limiting_opponent_unum << ",";
        else
            oss << "\"limiting_opponent_unum\":null,";
        if ( v212.failure_opponent_unum >= 0 )
            oss << "\"failure_opponent_unum\":" << v212.failure_opponent_unum << ",";
        else
            oss << "\"failure_opponent_unum\":null,";
        if ( v212.has_limiting_margin )
        {
            oss << "\"certificate_margin_lower_d2_minus_upper_T2\":"
                << v212.certificate_margin_lower_d2_minus_upper_T2 << ","
                << "\"certificate_margin_hex\":\""
                << doubleToHex( v212.certificate_margin_lower_d2_minus_upper_T2 ) << "\",";
        }
        else
        {
            oss << "\"certificate_margin_lower_d2_minus_upper_T2\":null,"
                << "\"certificate_margin_hex\":null,";
        }
        oss << "\"actuation_status\":\"" << status << "\","
            << "\"K0_V212_APPLIED\":" << ( std::string( status ) == "K0_V212_APPLIED" ? "true" : "false" ) << ","
            << "\"latch_before\":" << ( latch_before ? "true" : "false" ) << ","
            << "\"latch_after\":" << ( latch_after ? "true" : "false" ) << ","
            << "\"blocked_by_already_applied\":" << ( blocked ? "true" : "false" ) << ","
            << "\"execute_return\":" << ( exec_ok ? "true" : "false" ) << ","
            << "\"real_kick_path\":" << ( real_kick ? "true" : "false" ) << ","
            << "\"queued_body_command\":\"" << ( cmd_name ? cmd_name : "none" ) << "\","
            << "\"kick_power\":" << kpow << ","
            << "\"kick_power_hex\":\"" << doubleToHex( kpow ) << "\","
            << "\"kick_direction\":" << kdir << ","
            << "\"kick_direction_hex\":\"" << doubleToHex( kdir ) << "\","
            << "\"p9_pos\":[" << snap.p9.pos.x << "," << snap.p9.pos.y << "],"
            << "\"p9_vel\":[" << snap.p9.vel.x << "," << snap.p9.vel.y << "],"
            << "\"p9_body_deg\":" << snap.p9.body_deg << ","
            << "\"ball_pos\":[" << snap.ball_pos.x << "," << snap.ball_pos.y << "],"
            << "\"ball_vel\":[" << snap.ball_vel.x << "," << snap.ball_vel.y << "],"
            << "\"kickable_area\":" << snap.kickable_area << ","
            << "\"SoccerIntention_present\":false,"
            << "\"intention_created_by_k0_v212\":false,"
            << "\"chain_category\":\"" << ( chain_category ? chain_category : "" ) << "\","
            << "\"predicted_ball_position_t1\":[" << dec.predicted_ball_position_t1.x
            << "," << dec.predicted_ball_position_t1.y << "],"
            << "\"predicted_self_position_t1\":[" << dec.predicted_self_position_t1.x
            << "," << dec.predicted_self_position_t1.y << "],"
            << "\"predicted_self_ball_distance_t1\":" << dec.predicted_self_ball_distance_t1
            << "}";
        appendActuationLine( wm, oss.str() );
    };

    // Never actuate REJECT / non-SAFE.
    if ( v212.reject || ! v212.v212_eligible
         || v212.certificate != CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE )
    {
        ++g_k0_v212_reject;
        emit( "K0_V212_REJECT_NO_ACTUATION", false, false, "none", 0.0, 0.0, latch_before, false );
        return false;
    }

    if ( g_episode.k0_already_applied )
    {
        emit( "K0_V212_BLOCKED_ALREADY_APPLIED", false, false, "none", 0.0, 0.0, true, true );
        return false;
    }

    // Frozen plan bits — do not recalc.
    const Vector2D target = dec.touch_target;
    const double first_speed = dec.requested_first_speed;
    const bool force_mode = false;

    Body_KickOneStep kick( target, first_speed, force_mode );
    const bool exec_ok = kick.execute( agent );
    const bool real_kick = exec_ok && kick.ballResultPos().isValid();

    const rcsc::PlayerBodyCommand * cmd = agent->effector().bodyCommand();
    const std::string cmd_name = bodyCmdName( cmd );
    double kpow = 0.0;
    double kdir = 0.0;
    if ( cmd && cmd->type() == PlayerCommand::KICK )
    {
        const PlayerKickCommand * kc = dynamic_cast< const PlayerKickCommand * >( cmd );
        if ( kc )
        {
            kpow = kc->kickPower();
            kdir = kc->kickDir();
        }
    }

    if ( real_kick && cmd && cmd->type() == PlayerCommand::KICK )
    {
        g_episode.k0_already_applied = true;
        g_episode.applied_cycle = snap.cycle;
        {
            char buf[160];
            std::snprintf( buf, sizeof( buf ), "k0v212touch-%s-%d-%s",
                           g_episode.episode_id.c_str(),
                           snap.cycle,
                           dec.candidate_id.c_str() );
            g_episode.touch_id = buf;
        }
        ++g_k0_v212_applied;

        g_pending.pending = true;
        g_pending.is_v212 = true;
        g_pending.apply_cycle = snap.cycle;
        g_pending.episode_id = g_episode.episode_id;
        g_pending.touch_id = g_episode.touch_id;
        g_pending.candidate_id = dec.candidate_id;
        g_pending.relief_class = dec.relief_class;
        g_pending.touch_target = target;
        g_pending.first_speed = first_speed;
        g_pending.force_mode = force_mode;
        g_pending.pred_self_t1 = dec.predicted_self_position_t1;
        g_pending.pred_ball_t1 = dec.predicted_ball_position_t1;
        g_pending.pred_dist_t1 = dec.predicted_self_ball_distance_t1;
        g_pending.raw_reserve = dec.raw_kickable_reserve;
        g_pending.net_reserve = dec.net_control_reserve;
        g_pending.req_margin = dec.required_control_margin;
        g_pending.opp_race = dec.opponent_race_margin;
        g_pending.field_margin = dec.field_boundary_margin;
        g_pending.kick_power = kpow;
        g_pending.kick_dir = kdir;

        emit( "K0_V212_APPLIED", exec_ok, true, cmd_name.c_str(), kpow, kdir, true, false );
        rcsc::dlog.addText( rcsc::Logger::TEAM,
                      __FILE__": K0_V212_APPLIED cycle=%d touch=%s",
                      snap.cycle, g_episode.touch_id.c_str() );
        return true;
    }

    // execute failed — do not consume latch.
    const bool partial = ( cmd != static_cast< const rcsc::PlayerBodyCommand * >( 0 ) );
    emit( "K0_V212_EXECUTION_FAILED", exec_ok, false, cmd_name.c_str(), kpow, kdir, latch_before, false );
    if ( partial )
        return true;
    return false;
}

bool
tryRandomizedPilotV212( rcsc::PlayerAgent * agent,
                        const char * chain_category )
{
    if ( ! agent ) return false;
    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    if ( ! om || ! om->mUseP9PressureReliefTouchK0V212RandomizedPilot ) return false;
    // Unconditional apply must stay off during pilot.
    if ( om->mUseP9PressureReliefTouchK0V212 ) return false;
    if ( om->mUseP9PressureReliefTouchK0 ) return false;
    if ( om->mUseP9PressureReliefTouchK0V21 ) return false;
    if ( ! om->mEnableC3HybridShadowEvaluation ) return false;

    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return false;
    if ( ! wm.self().isKickable() ) return false;
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn ) return false;

    {
        const double ball_dist = wm.ball().pos().dist( wm.self().pos() );
        bool nearer_opp = false;
        if ( const PlayerObject * opp = wm.getOpponentNearestToBall( 10, false ) )
        {
            const double od = opp->pos().dist( wm.ball().pos() );
            nearer_opp = od + 1e-9 < ball_dist;
        }
        updatePossessionEpisode(
            g_episode,
            wm.time().cycle(),
            true,
            true,
            ball_dist,
            nearer_opp,
            oppKickableNow( wm ),
            "live" );
    }

    K0V212RandomizedPilot::onCycle( wm.time().cycle(), true );

    // Episode already enrolled as control: never apply K0 this possession.
    if ( K0V212RandomizedPilot::episodeEnrollmentLatch( g_episode.episode_id )
         && K0V212RandomizedPilot::lastAssignedArm() == "CONTROL_SHADOW" )
    {
        return false;
    }
    // Episode already successfully actuated treatment.
    if ( K0V212RandomizedPilot::episodeActuationSuccessLatch( g_episode.episode_id )
         || g_episode.k0_already_applied )
    {
        return false;
    }

    K0WorldSnap snap = buildEvalSnap( agent, false, false );
    if ( snap.c3_decision != "NO_SUPPORT_REGION" ) return false;

    K0Decision dec = evaluateP9PressureReliefTouchK0( snap );
    if ( ! dec.eligible ) return false;

    using namespace P9PressureReliefTouchK0V212;
    LiveTackleServerParams params;
    params.tackle_dist = rcsc::ServerParam::i().tackleDist();
    params.tackle_back_dist = rcsc::ServerParam::i().tackleBackDist();
    params.tackle_width = rcsc::ServerParam::i().tackleWidth();
    params.tackle_exponent = rcsc::ServerParam::i().tackleExponent();

    WorldSnapshot world;
    world.ball.pos = snap.ball_pos;
    world.opponents.clear();
    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    for ( PlayerObject::Cont::const_iterator it = opps.begin();
          it != opps.end(); ++it )
    {
        const PlayerObject * p = *it;
        if ( ! p ) continue;
        OpponentSnapshot o;
        o.unum = p->unum();
        o.pos = p->pos();
        o.body_deg = p->body().degree();
        o.valid = p->posValid();
        o.ghost = p->isGhost();
        o.body_valid = p->bodyValid();
        o.pos_count = p->posCount();
        o.body_count = p->bodyCount();
        world.opponents.push_back( o );
    }

    K0V1Lite v1;
    v1.eligible = dec.eligible;
    v1.exclusion_reason = dec.exclusion_reason;
    v1.candidate_id = dec.candidate_id;
    v1.relief_class = dec.relief_class;
    v1.direction_deg = dec.direction_deg;
    v1.touch_target = dec.touch_target;
    v1.requested_first_speed = dec.requested_first_speed;

    const K0V212Decision v212 = evaluateP9PressureReliefTouchK0V212( v1, world, params );
    // Event 1218 / any REJECT: never enroll.
    if ( v212.reject || ! v212.v212_eligible
         || v212.certificate != CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE )
    {
        return false;
    }

    // Enroll before assignment/apply (ITT).
    const K0V212RandomizedPilot::EnrollResult er =
        K0V212RandomizedPilot::tryEnroll(
            wm, g_episode.episode_id, dec.relief_class, dec.candidate_id );
    if ( er.failed_closed )
    {
        rcsc::dlog.addText( rcsc::Logger::TEAM,
                      __FILE__": K0 pilot fail-closed: %s", er.fail_reason );
        return false;
    }
    if ( ! er.enrolled )
    {
        return false; // washout / window / ineligible — do not consume further
    }

    const bool log_on = actuationV212LogOn();
    auto emit_pilot = [&]( const char * status,
                           const char * arm,
                           bool applied,
                           bool exec_ok,
                           double kpow,
                           double kdir )
    {
        if ( ! log_on ) return;
        std::ostringstream oss;
        oss << "{"
            << "\"type\":\"k0_v212_pilot\","
            << "\"schema_version\":\"k0_v212_pilot_v1\","
            << "\"cycle\":" << snap.cycle << ","
            << "\"unum\":9,"
            << "\"side\":\"" << ( wm.ourSide() == rcsc::LEFT ? "l" : "r" ) << "\","
            << "\"possession_episode_id\":\"" << g_episode.episode_id << "\","
            << "\"v1_candidate_id\":\"" << dec.candidate_id << "\","
            << "\"v1_relief_class\":\"" << dec.relief_class << "\","
            << "\"v212_eligible\":true,"
            << "\"reject\":false,"
            << "\"certificate\":\"CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE\","
            << "\"arm\":\"" << arm << "\","
            << "\"global_trial_id\":" << er.global_trial_id << ","
            << "\"stratum_trial_index\":" << er.stratum_trial_index << ","
            << "\"stratum\":\"" << er.stratum << "\","
            << "\"actuation_status\":\"" << status << "\","
            << "\"K0_V212_APPLIED\":" << ( applied ? "true" : "false" ) << ","
            << "\"execute_return\":" << ( exec_ok ? "true" : "false" ) << ","
            << "\"kick_power\":" << kpow << ","
            << "\"kick_direction\":" << kdir << ","
            << "\"v1_target\":[" << dec.touch_target.x << "," << dec.touch_target.y << "],"
            << "\"v1_first_speed\":" << dec.requested_first_speed << ","
            << "\"chain_category\":\"" << ( chain_category ? chain_category : "" ) << "\","
            << "\"trial_enrollment_latch\":true,"
            << "\"SoccerIntention_present\":false"
            << "}";
        appendActuationLine( wm, oss.str() );
    };

    if ( er.arm == "CONTROL_SHADOW" )
    {
        emit_pilot( "K0_V212_PILOT_CONTROL_SHADOW", "CONTROL_SHADOW", false, false, 0.0, 0.0 );
        // Continue normal tree — not contamination.
        return false;
    }

    // TREATMENT_APPLY
    const Vector2D target = dec.touch_target;
    const double first_speed = dec.requested_first_speed;
    Body_KickOneStep kick( target, first_speed, false );
    const bool exec_ok = kick.execute( agent );
    const bool real_kick = exec_ok && kick.ballResultPos().isValid();
    const rcsc::PlayerBodyCommand * cmd = agent->effector().bodyCommand();
    const std::string cmd_name = bodyCmdName( cmd );
    double kpow = 0.0;
    double kdir = 0.0;
    if ( cmd && cmd->type() == PlayerCommand::KICK )
    {
        const PlayerKickCommand * kc = dynamic_cast< const PlayerKickCommand * >( cmd );
        if ( kc )
        {
            kpow = kc->kickPower();
            kdir = kc->kickDir();
        }
    }

    if ( real_kick && cmd && cmd->type() == PlayerCommand::KICK )
    {
        g_episode.k0_already_applied = true;
        g_episode.applied_cycle = snap.cycle;
        {
            char buf[160];
            std::snprintf( buf, sizeof( buf ), "k0v212pilot-%s-%d-%s",
                           g_episode.episode_id.c_str(),
                           snap.cycle,
                           dec.candidate_id.c_str() );
            g_episode.touch_id = buf;
        }
        K0V212RandomizedPilot::markActuationSuccess( g_episode.episode_id, true );
        ++g_k0_v212_applied;

        g_pending.pending = true;
        g_pending.is_v212 = true;
        g_pending.apply_cycle = snap.cycle;
        g_pending.episode_id = g_episode.episode_id;
        g_pending.touch_id = g_episode.touch_id;
        g_pending.candidate_id = dec.candidate_id;
        g_pending.relief_class = dec.relief_class;
        g_pending.touch_target = target;
        g_pending.first_speed = first_speed;
        g_pending.force_mode = false;
        g_pending.pred_self_t1 = dec.predicted_self_position_t1;
        g_pending.pred_ball_t1 = dec.predicted_ball_position_t1;
        g_pending.pred_dist_t1 = dec.predicted_self_ball_distance_t1;
        g_pending.raw_reserve = dec.raw_kickable_reserve;
        g_pending.net_reserve = dec.net_control_reserve;
        g_pending.req_margin = dec.required_control_margin;
        g_pending.opp_race = dec.opponent_race_margin;
        g_pending.field_margin = dec.field_boundary_margin;
        g_pending.kick_power = kpow;
        g_pending.kick_dir = kdir;

        emit_pilot( "K0_V212_PILOT_TREATMENT_APPLIED", "TREATMENT_APPLY", true, exec_ok, kpow, kdir );
        (void)cmd_name;
        return true;
    }

    // execute failed — remain ITT treatment; do not clear enrollment latch.
    K0V212RandomizedPilot::markActuationSuccess( g_episode.episode_id, false );
    emit_pilot( "K0_V212_PILOT_EXECUTION_FAILED", "TREATMENT_APPLY", false, exec_ok, kpow, kdir );
    if ( cmd != static_cast< const rcsc::PlayerBodyCommand * >( 0 ) )
        return true;
    return false;
}

} // namespace P9PressureReliefTouchK0
