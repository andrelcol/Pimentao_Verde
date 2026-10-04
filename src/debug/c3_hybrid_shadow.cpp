// -*-c++-*-
/*!
  \file c3_hybrid_shadow.cpp
  \brief WorldModel glue + onCycle for C3 hybrid shadow.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "c3_hybrid_shadow.h"

#include "game_analysis_logger.h"
#include "setting.h"
#include "strategy.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/abstract_player_object.h>
#include <rcsc/player/player_object.h>
#include <rcsc/common/server_param.h>

#include <cstdio>
#include <string>

namespace C3HybridShadow {

namespace {

using rcsc::Vector2D;
using rcsc::AbstractPlayerObject;
using rcsc::PlayerObject;

static int g_last_eval_cycle = -1;
static int g_last_poss_start = -1;
static bool g_our_ball_prev = false;
static std::string g_possession_id;

PlayerView fromAbstract( const AbstractPlayerObject * p,
                         int unum_fallback,
                         const Vector2D & home,
                         bool home_valid )
{
    PlayerView v;
    v.unum = ( p && p->unum() > 0 ) ? p->unum() : unum_fallback;
    if ( p && p->pos().isValid() )
    {
        v.pos = p->pos();
        v.valid = true;
    }
    if ( p && p->vel().isValid() ) v.vel = p->vel();
    if ( p ) v.body_deg = p->body().degree();
    v.pos_count = p ? p->posCount() : 999;
    v.vel_count = p ? p->velCount() : 999;
    v.body_count = p ? p->bodyCount() : 999;
    v.ghost = p ? p->isGhost() : true;
    v.confidence = p ? 1.0 / ( 1.0 + p->posCount() ) : 0.0;
    v.age_cycles = p ? p->posCount() : 999;
    v.goalie = p ? p->goalie() : false;
    v.home_pos = home;
    v.home_valid = home_valid;
    return v;
}

} // namespace

C3WorldView
buildViewFromWorldModel( const rcsc::WorldModel & wm,
                         int eval_index_in_possession,
                         const std::string & possession_id )
{
    C3WorldView v;
    v.cycle = wm.time().cycle();
    v.stopped_cycle = wm.time().stopped();
    v.playmode = ( wm.gameMode().type() == rcsc::GameMode::PlayOn ) ? "play_on" : "other";
    v.self_unum = wm.self().unum();
    v.evaluation_index_in_possession = eval_index_in_possession;
    v.possession_id = possession_id;
    v.attack_direction = 1.0;
    v.offside_line_x = wm.offsideLineX();
    v.ball_pos = wm.ball().pos();
    v.ball_vel = wm.ball().vel();
    v.ball_pos_count = wm.ball().posCount();
    v.ball_vel_count = wm.ball().velCount();

    v.our_ball = wm.self().isKickable()
        || ( wm.kickableTeammate() != static_cast< const PlayerObject * >( 0 ) )
        || ( wm.interceptTable().teammateStep() <= wm.interceptTable().opponentStep()
             && wm.ball().posCount() <= 3 );

    const AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    Vector2D home9 = Strategy::i().getPosition( 9 );
    v.p9 = fromAbstract( p9, 9, home9, home9.isValid() );
    if ( ! v.p9.valid ) { v.p9.pos = wm.ball().pos(); v.p9.valid = true; }
    v.p9_kickable = ( wm.self().unum() == 9 && wm.self().isKickable() )
        || ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 );
    v.p9_is_carrier = v.p9_kickable
        || ( wm.kickableTeammate() && wm.kickableTeammate()->unum() == 9 );

    for ( int u = 1; u <= 11; ++u )
    {
        Vector2D home = Strategy::i().getPosition( u );
        PlayerView pv = fromAbstract( wm.ourPlayer( u ), u, home, home.isValid() );
        v.teammates.push_back( pv );
        if ( u == 10 ) v.runner10 = pv;
        if ( u == 11 ) v.runner11 = pv;
    }

    // Deterministic opponent order: collect then sort by unum, then x, then y
    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    for ( PlayerObject::Cont::const_iterator it = opps.begin(); it != opps.end(); ++it )
    {
        const PlayerObject * o = *it;
        if ( ! o ) continue;
        v.opponents.push_back( fromAbstract( o, o->unum(), Vector2D(), false ) );
    }
    std::sort( v.opponents.begin(), v.opponents.end(),
               []( const PlayerView & a, const PlayerView & b ) {
                   if ( a.unum != b.unum ) return a.unum < b.unum;
                   if ( a.pos.x != b.pos.x ) return a.pos.x < b.pos.x;
                   return a.pos.y < b.pos.y;
               } );
    return v;
}

void
onCycle( rcsc::PlayerAgent * agent )
{
    if ( ! agent ) return;
    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    if ( ! om || ! om->mEnableC3HybridShadowEvaluation ) return;

    const rcsc::WorldModel & wm = agent->world();
    if ( wm.self().unum() != 9 ) return;

    const int cycle = wm.time().cycle();
    if ( cycle == g_last_eval_cycle ) return;

    const bool our_ball = wm.self().isKickable()
        || ( wm.kickableTeammate() != static_cast< const PlayerObject * >( 0 ) )
        || ( wm.interceptTable().teammateStep() <= wm.interceptTable().opponentStep()
             && wm.ball().posCount() <= 3 );
    if ( our_ball && ! g_our_ball_prev )
    {
        g_last_poss_start = cycle;
        char buf[64];
        std::snprintf( buf, sizeof( buf ), "c3poss-%d", cycle );
        g_possession_id = buf;
    }
    g_our_ball_prev = our_ball;

    int eval_index = 0;
    if ( g_last_poss_start >= 0 && our_ball && g_last_eval_cycle >= g_last_poss_start )
    {
        eval_index = 1;
    }
    g_last_eval_cycle = cycle;

    C3WorldView view = buildViewFromWorldModel( wm, eval_index, g_possession_id );
    C3Decision dec = evaluateC3HybridDecision( view, /*traces=*/false );

    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    if ( ! ( ga && ga->mEnableGameAnalysisLog && ga->mLogC3HybridShadow ) ) return;

    const std::string line = serializeShadowEvent( view, dec );
    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, line.c_str() );
}

} // namespace C3HybridShadow
