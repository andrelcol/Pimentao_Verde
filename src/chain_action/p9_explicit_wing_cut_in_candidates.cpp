#include "p9_explicit_wing_cut_in_candidates.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_p9_explicit_wing_cut_in_log.h"
#include "../setting.h"
#include "action_chain_graph.h"
#include "dribble.h"

#include <rcsc/common/server_param.h>
#include <rcsc/game_mode.h>
#include <rcsc/geom/line_2d.h>
#include <rcsc/player/abstract_player_object.h>
#include <rcsc/player/player_object.h>
#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <set>
#include <vector>

using namespace rcsc;

const char P9_EXPLICIT_WING_CUT_IN_DESC[] = "p9_explicit_wing_cut_in";

namespace {

constexpr int BONUS_STEP = 1;
constexpr double PATH_OPP_CLOSE = 2.5;
constexpr double CENTER_ABS_Y = 10.0;
constexpr double WING_ABS_Y = 20.0;

struct TargetSpec {
    double dx;
    double inward;
};

const TargetSpec FAMILY_A[] = {
    { 1.0, 4.0 }, { 1.0, 6.0 }, { 1.0, 8.0 },
    { 2.0, 4.0 }, { 2.0, 6.0 }, { 2.0, 8.0 },
    { 3.0, 4.0 }, { 3.0, 6.0 }, { 3.0, 8.0 },
};
const TargetSpec FAMILY_B[] = {
    { 1.0, 8.0 }, { 1.0, 10.0 },
    { 2.0, 8.0 }, { 2.0, 10.0 },
};
const TargetSpec FAMILY_C[] = {
    { 1.0, 4.0 }, { 1.0, 6.0 },
};

bool
isExplicitDesc( const CooperativeAction & action )
{
    return action.category() == CooperativeAction::Dribble
           && action.description()
           && std::strcmp( action.description(), P9_EXPLICIT_WING_CUT_IN_DESC ) == 0;
}

double
nearestOpponentDist( const rcsc::WorldModel & wm, const rcsc::Vector2D & pos )
{
    double best = 1.0e6;
    for ( rcsc::PlayerObject::Cont::const_iterator o = wm.opponentsFromBall().begin();
          o != wm.opponentsFromBall().end();
          ++o )
    {
        best = std::min( best, ( *o )->pos().dist( pos ) );
    }
    return best;
}

bool
pathBlocked( const rcsc::Vector2D & from,
             const rcsc::Vector2D & to,
             const rcsc::WorldModel & wm )
{
    const rcsc::Line2D line( from, to );
    for ( rcsc::PlayerObject::Cont::const_iterator o = wm.opponentsFromBall().begin();
          o != wm.opponentsFromBall().end();
          ++o )
    {
        if ( line.dist( ( *o )->pos() ) < PATH_OPP_CLOSE )
        {
            return true;
        }
    }
    return false;
}

bool
opponentCanReach( const PredictState & state,
                  const rcsc::Vector2D & target,
                  const int holder_reach_step,
                  const rcsc::PlayerType * ptype )
{
    for ( rcsc::AbstractPlayerObject::Cont::const_iterator o = state.theirPlayers().begin();
          o != state.theirPlayers().end();
          ++o )
    {
        const double opp_move_dist = ( *o )->pos().dist( target );
        const int o_step
            = 1 + ( *o )->playerTypePtr()->cyclesToReachDistance(
                      opp_move_dist - ptype->kickableArea() );
        if ( o_step - BONUS_STEP <= holder_reach_step )
        {
            return true;
        }
    }
    return false;
}

int
countCutInDribbles( const std::vector< ActionStatePair > & candidates,
                    const rcsc::Vector2D & carrier,
                    const double min_abs_y_reduction )
{
    int count = 0;
    for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( isExplicitDesc( it->action() ) )
        {
            continue;
        }
        if ( it->action().category() != CooperativeAction::Dribble )
        {
            continue;
        }
        const rcsc::Vector2D tp = it->action().targetPoint();
        if ( ! tp.isValid() )
        {
            continue;
        }
        const double reduction = carrier.absY() - tp.absY();
        if ( reduction + 1.0e-6 < min_abs_y_reduction )
        {
            continue;
        }
        if ( tp.absY() >= WING_ABS_Y - 0.5 )
        {
            continue;
        }
        if ( tp.absY() < CENTER_ABS_Y )
        {
            continue;
        }
        ++count;
    }
    return count;
}

bool
hasTerminalShootCandidate( const std::vector< ActionStatePair > & candidates,
                           const rcsc::WorldModel & wm,
                           const double dist_to_goal )
{
    if ( dist_to_goal <= 30.0 )
    {
        return true;
    }
    if ( wm.self().isKickable() )
    {
        const double open_angle = wm.getDistOpponentNearestToSelf( 5, 10 );
        (void)open_angle;
    }
    for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( it->action().category() == CooperativeAction::Shoot
             && it->state().M_shoot_open_angle > 0.15
             && dist_to_goal <= 40.0 )
        {
            return true;
        }
    }
    return false;
}

bool
acceptableCutInLane( const rcsc::Vector2D & carrier,
                     const rcsc::Vector2D & target,
                     const ChainActionSetting * setting )
{
    if ( target.absY() < CENTER_ABS_Y )
    {
        return false;
    }
    const double reduction = carrier.absY() - target.absY();
    if ( reduction + 1.0e-6 < setting->mP9ExplicitWingCutInMinAbsYReduction )
    {
        return false;
    }
    if ( target.absY() >= carrier.absY() - 0.5 )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( target );
    if ( lane && std::strcmp( lane, "center" ) == 0 )
    {
        return false;
    }
    if ( lane && std::strcmp( lane, "half_space" ) == 0 )
    {
        return true;
    }
    return reduction >= setting->mP9ExplicitWingCutInMinAbsYReduction;
}

const char *
checkTrigger( const rcsc::WorldModel & wm,
              const ChainActionSetting * setting,
              const std::vector< ActionStatePair > & candidates,
              const rcsc::Vector2D & carrier,
              const double dist_to_goal )
{
    if ( ! setting || ! setting->mUseP9ExplicitWingCutInDribbleCandidates )
    {
        return "disabled";
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return "not_play_on";
    }
    if ( setting->mP9ExplicitWingCutInRequireP9 && wm.self().unum() != 9 )
    {
        return "not_p9";
    }
    if ( ! wm.self().isKickable() )
    {
        return "not_kickable";
    }
    if ( dist_to_goal <= setting->mP9ExplicitWingCutInMinX
         || dist_to_goal > setting->mP9ExplicitWingCutInMaxX )
    {
        return "dist_out_of_range";
    }
    if ( setting->mP9ExplicitWingCutInRequireWing )
    {
        const char * lane = gameAnalysisAttackLaneFromPos( carrier );
        if ( std::strcmp( lane, "wing" ) != 0
             && carrier.absY() < setting->mP9ExplicitWingCutInMinAbsY )
        {
            return "not_wing";
        }
    }
    else if ( carrier.absY() < setting->mP9ExplicitWingCutInMinAbsY )
    {
        return "abs_y_low";
    }
    if ( setting->mP9ExplicitWingCutInRequireNoTerminalShoot
         && hasTerminalShootCandidate( candidates, wm, dist_to_goal ) )
    {
        return "terminal_shoot";
    }
    if ( countCutInDribbles( candidates, carrier,
                             setting->mP9ExplicitWingCutInMinAbsYReduction ) > 0 )
    {
        return "pool_has_cutin";
    }
    return nullptr;
}

const char *
rejectTarget( const rcsc::Vector2D & carrier,
              const rcsc::Vector2D & target,
              const ChainActionSetting * setting,
              const PredictState & state,
              const rcsc::WorldModel & wm,
              const rcsc::PlayerType * ptype,
              const int holder_reach_step,
              const std::set< std::pair< int, int > > & seen )
{
    const rcsc::ServerParam & SP = rcsc::ServerParam::i();
    const double max_x = SP.pitchHalfLength() - 1.0;
    const double max_y = SP.pitchHalfWidth() - 1.0;

    if ( target.absX() > max_x || target.absY() > max_y )
    {
        return "out_of_field";
    }
    const int qx = static_cast< int >( target.x * 10.0 );
    const int qy = static_cast< int >( target.y * 10.0 );
    if ( seen.count( std::make_pair( qx, qy ) ) )
    {
        return "duplicate_candidate";
    }
    const double forward_dx = target.x - carrier.x;
    if ( forward_dx + 1.0e-6 < setting->mP9ExplicitWingCutInMinForwardDx
         || forward_dx > setting->mP9ExplicitWingCutInMaxForwardDx + 1.0e-6 )
    {
        return "backward_or_no_forward_dx";
    }
    const double abs_y_reduction = carrier.absY() - target.absY();
    if ( abs_y_reduction + 1.0e-6 < setting->mP9ExplicitWingCutInMinAbsYReduction )
    {
        return "insufficient_abs_y_reduction";
    }
    if ( target.absY() > carrier.absY() + 0.1 )
    {
        return "insufficient_abs_y_reduction";
    }
    if ( ! acceptableCutInLane( carrier, target, setting ) )
    {
        return "stays_wing";
    }
    const double move_dist = carrier.dist( target );
    if ( move_dist > 12.0 || move_dist < 1.0 )
    {
        return "body_unreachable";
    }
    if ( setting->mP9ExplicitWingCutInRequireSafety )
    {
        if ( nearestOpponentDist( wm, target ) < setting->mP9ExplicitWingCutInMaxRiskOppDist )
        {
            return "opponent_too_close";
        }
        if ( opponentCanReach( state, target, holder_reach_step, ptype ) )
        {
            return "opponent_can_reach";
        }
        if ( pathBlocked( carrier, target, wm ) )
        {
            return "path_blocked";
        }
    }
    (void)state;
    return nullptr;
}

void
collectSpecs( std::vector< TargetSpec > & specs )
{
    specs.clear();
    specs.insert( specs.end(), FAMILY_A, FAMILY_A + sizeof( FAMILY_A ) / sizeof( FAMILY_A[0] ) );
    specs.insert( specs.end(), FAMILY_B, FAMILY_B + sizeof( FAMILY_B ) / sizeof( FAMILY_B[0] ) );
    specs.insert( specs.end(), FAMILY_C, FAMILY_C + sizeof( FAMILY_C ) / sizeof( FAMILY_C[0] ) );
}

P9ExplicitWingCutInLogInput s_cycle_log;
bool s_cycle_active = false;

} // namespace

void
appendP9ExplicitWingCutInCandidates( const rcsc::WorldModel & wm,
                                     const PredictState & state,
                                     std::vector< ActionStatePair > & candidates,
                                     const std::vector< ActionStatePair > & path,
                                     const ChainActionSetting * setting )
{
    if ( ! path.empty() )
    {
        return;
    }

    const AbstractPlayerObject * holder = state.ballHolder();
    if ( ! holder )
    {
        return;
    }

    const rcsc::Vector2D carrier = state.ball().pos();
    const double dist_to_goal = gameAnalysisDistToGoal( wm, carrier );

    s_cycle_log = P9ExplicitWingCutInLogInput();
    s_cycle_log.feature_enabled
        = ( setting && setting->mUseP9ExplicitWingCutInDribbleCandidates );
    s_cycle_log.cycle = wm.time().cycle();
    s_cycle_log.p9_pos = wm.self().pos();
    s_cycle_log.ball_pos = carrier;
    s_cycle_active = s_cycle_log.feature_enabled;

    if ( ! s_cycle_log.feature_enabled )
    {
        s_cycle_log.trigger_skip_reason = "disabled";
        return;
    }

    const char * skip = checkTrigger( wm, setting, candidates, carrier, dist_to_goal );
    if ( skip )
    {
        s_cycle_log.trigger_skip_reason = skip;
        return;
    }

    s_cycle_log.trigger_matched = true;
    s_cycle_log.trigger_skip_reason = "";

    s_cycle_log.original_dribble_candidates_count = 0;
    s_cycle_log.original_wing_candidates_count = 0;
    s_cycle_log.original_half_space_candidates_count = 0;
    s_cycle_log.original_center_candidates_count = 0;
    for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( it->action().category() != CooperativeAction::Dribble )
        {
            continue;
        }
        ++s_cycle_log.original_dribble_candidates_count;
        const rcsc::Vector2D tp = it->action().targetPoint();
        if ( ! tp.isValid() )
        {
            continue;
        }
        const char * lane = gameAnalysisAttackLaneFromPos( tp );
        if ( std::strcmp( lane, "wing" ) == 0 )
        {
            ++s_cycle_log.original_wing_candidates_count;
        }
        else if ( std::strcmp( lane, "half_space" ) == 0 )
        {
            ++s_cycle_log.original_half_space_candidates_count;
        }
        else if ( std::strcmp( lane, "center" ) == 0 )
        {
            ++s_cycle_log.original_center_candidates_count;
        }
    }

    std::vector< TargetSpec > specs;
    collectSpecs( specs );

    const rcsc::PlayerType * ptype = holder->playerTypePtr();
    const rcsc::ServerParam & SP = rcsc::ServerParam::i();
    const double sign = ( carrier.y >= 0.0 ? 1.0 : -1.0 );
    std::set< std::pair< int, int > > seen;

    struct Accepted {
        TargetSpec spec;
        rcsc::Vector2D target;
        int holder_reach_step;
        double abs_y_reduction;
    };
    std::vector< Accepted > accepted;

    for ( std::vector< TargetSpec >::const_iterator sp = specs.begin();
          sp != specs.end();
          ++sp )
    {
        ++s_cycle_log.explicit_candidates_generated;

        const rcsc::Vector2D target( carrier.x + sp->dx,
                                     carrier.y - sign * sp->inward );
        const double move_dist = carrier.dist( target );
        const int holder_reach_step
            = 1 + 1
            + ptype->cyclesToReachDistance( move_dist - ptype->kickableArea() * 0.5 );

        P9ExplicitWingCutInCandidateLog cand;
        cand.candidate_id = s_cycle_log.explicit_candidates_generated;
        cand.target = target;
        cand.dx = sp->dx;
        cand.inward = sp->inward;
        cand.forward_dx = sp->dx;
        cand.abs_y_reduction = carrier.absY() - target.absY();
        const char * lane = gameAnalysisAttackLaneFromPos( target );
        std::strncpy( cand.lane, lane ? lane : "unknown", sizeof( cand.lane ) - 1 );

        const char * reject = rejectTarget( carrier, target, setting, state, wm,
                                            ptype, holder_reach_step, seen );
        if ( reject )
        {
            ++s_cycle_log.explicit_candidates_rejected;
            cand.safety_passed = false;
            std::strncpy( cand.reject_reason, reject, sizeof( cand.reject_reason ) - 1 );
            s_cycle_log.candidates.push_back( cand );
            continue;
        }

        const int qx = static_cast< int >( target.x * 10.0 );
        const int qy = static_cast< int >( target.y * 10.0 );
        seen.insert( std::make_pair( qx, qy ) );

        Accepted acc;
        acc.spec = *sp;
        acc.target = target;
        acc.holder_reach_step = holder_reach_step;
        acc.abs_y_reduction = cand.abs_y_reduction;
        accepted.push_back( acc );

        cand.safety_passed = true;
        std::strncpy( cand.reject_reason, "", sizeof( cand.reject_reason ) - 1 );
        s_cycle_log.candidates.push_back( cand );
    }

    std::sort( accepted.begin(), accepted.end(),
               []( const Accepted & a, const Accepted & b ) {
                   if ( a.abs_y_reduction != b.abs_y_reduction )
                   {
                       return a.abs_y_reduction > b.abs_y_reduction;
                   }
                   return a.spec.dx < b.spec.dx;
               } );

    const int max_push = setting->mP9ExplicitWingCutInMaxCandidates;
    static int s_action_index = 0;
    static rcsc::GameTime s_last_time( 0, 0 );
    if ( wm.time() != s_last_time )
    {
        s_action_index = 0;
        s_last_time = wm.time();
    }

    int pushed = 0;
    for ( std::vector< Accepted >::const_iterator acc = accepted.begin();
          acc != accepted.end() && pushed < max_push;
          ++acc, ++pushed )
    {
        const double ball_speed
            = SP.firstBallSpeed( carrier.dist( acc->target ), acc->holder_reach_step );
        PredictState::ConstPtr result_state(
            new PredictState( state,
                              acc->holder_reach_step,
                              holder->unum(),
                              acc->target ) );
        CooperativeAction::Ptr action(
            new Dribble( holder->unum(),
                         acc->target,
                         ball_speed,
                         1,
                         1,
                         acc->holder_reach_step + 2,
                         P9_EXPLICIT_WING_CUT_IN_DESC ) );
        ++s_action_index;
        action->setIndex( 90000 + s_action_index );
        candidates.push_back( ActionStatePair( action, result_state ) );
        ++s_cycle_log.explicit_candidates_accepted;
        ++s_cycle_log.courses_pushed;
    }

    s_cycle_log.target_points_tested = static_cast< int >( specs.size() );
}

void
gameAnalysisLogP9ExplicitWingCutInFromGraph( const rcsc::WorldModel & wm,
                                             const ActionChainGraph & graph )
{
    if ( ! s_cycle_active || ! wm.self().isKickable() )
    {
        return;
    }

    if ( s_cycle_log.cycle != wm.time().cycle() )
    {
        return;
    }

    if ( ! graph.getAllChain().empty() )
    {
        const CooperativeAction & final_action = graph.getFirstAction();
        s_cycle_log.selected_after = final_action.category();
        if ( final_action.targetPoint().isValid() )
        {
            s_cycle_log.selected_target = final_action.targetPoint();
            const char * lane = gameAnalysisAttackLaneFromPos( final_action.targetPoint() );
            std::strncpy( s_cycle_log.selected_lane, lane ? lane : "unknown",
                          sizeof( s_cycle_log.selected_lane ) - 1 );
        }
        s_cycle_log.selected_score = graph.bestEvaluation();
        s_cycle_log.selected_is_explicit_cut_in = isExplicitDesc( final_action );
        if ( s_cycle_log.selected_is_explicit_cut_in )
        {
            s_cycle_log.selected_candidate_id = final_action.index();
        }
        s_cycle_log.selected_reduces_abs_y
            = ( final_action.targetPoint().absY() + 0.5
                < wm.self().pos().absY() );
        s_cycle_log.selected_abs_y_reduction
            = wm.self().pos().absY() - final_action.targetPoint().absY();
        s_cycle_log.selected_forward_dx
            = final_action.targetPoint().x - wm.ball().pos().x;
        s_cycle_log.selected_safety_status
            = ( final_action.safeWithNoise() && final_action.danger() <= 0
                ? "safe" : "unsafe" );
    }

    if ( ! graph.rawBestChain().empty() )
    {
        const CooperativeAction & raw = graph.rawBestChain().front().action();
        s_cycle_log.selected_before = raw.category();
    }

  // rank explicit candidates in first_step pool
    int rank = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        ++rank;
        if ( ! isExplicitDesc( it->pair.action() ) )
        {
            continue;
        }
        for ( std::vector< P9ExplicitWingCutInCandidateLog >::iterator c
                  = s_cycle_log.candidates.begin();
              c != s_cycle_log.candidates.end();
              ++c )
        {
            if ( ! c->safety_passed )
            {
                continue;
            }
            if ( c->target.dist( it->pair.action().targetPoint() ) < 0.5 )
            {
                c->evaluation = it->evaluation;
                c->rank = rank;
                c->selected = isExplicitDesc( graph.getFirstAction() )
                              && graph.getFirstAction().targetPoint().dist( c->target ) < 0.5;
                break;
            }
        }
    }

    gameAnalysisLogP9ExplicitWingCutIn( wm, s_cycle_log );
    if ( s_cycle_log.trigger_matched )
    {
        gameAnalysisRegisterP9ExplicitWingCutInFollowup( wm, s_cycle_log );
    }

    s_cycle_active = false;
}

void
gameAnalysisProcessP9ExplicitWingCutInFollowup( const rcsc::WorldModel & wm )
{
    gameAnalysisProcessP9ExplicitWingCutInFollowupImpl( wm );
}
