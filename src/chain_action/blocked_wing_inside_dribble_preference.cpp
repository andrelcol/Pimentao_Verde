#include "blocked_wing_inside_dribble_preference.h"

#include "../debug/game_analysis_blocked_wing_inside_dribble_selection_trace.h"
#include "../debug/game_analysis_blocked_wing_inside_preference_log.h"
#include "../debug/game_analysis_context.h"
#include "bhv_improved_dribble.h"
#include "bhv_normal_dribble.h"
#include "../setting.h"

#include "basic_actions/neck_turn_to_goalie_or_scan.h"
#include <rcsc/player/player_agent.h>
#include <rcsc/player/world_model.h>

using namespace rcsc;

#include <cmath>
#include <cstring>

namespace {

constexpr double MARK_SAFE = 5.0;

static int s_applied_possession[12];

double
nearestOpponentAt( const rcsc::WorldModel & wm, const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
        if ( ! opp || opp->unum() < 1 )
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

bool
isSafePass( const CooperativeAction & action )
{
    return ( action.category() == CooperativeAction::Pass
             && action.safeWithNoise()
             && action.danger() <= 0
             && action.M_generator_opp_minus_ball_step >= 1 );
}

bool
hasSafeProgressivePassTo1011( const rcsc::WorldModel & wm,
                              const ActionChainGraph & graph )
{
    const double self_x = wm.self().pos().x;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafePass( action ) )
        {
            continue;
        }
        const int recv = action.targetPlayerUnum();
        if ( recv != 10 && recv != 11 )
        {
            continue;
        }
        if ( action.targetPoint().x > self_x + 0.5 )
        {
            return true;
        }
    }
    return false;
}

bool
isDribbleInside( const rcsc::WorldModel & wm, const CooperativeAction & action )
{
    if ( action.category() != CooperativeAction::Dribble
         || ! action.targetPoint().isValid() )
    {
        return false;
    }
    const rcsc::Vector2D self = wm.self().pos();
    const rcsc::Vector2D t = action.targetPoint();
    return ( t.absY() < self.absY() - 0.5
             && nearestOpponentAt( wm, t ) >= MARK_SAFE );
}

const char *
categoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Shoot:
        return "shoot";
    default:
        return "other";
    }
}

void
buildSequence( const std::vector< ActionStatePair > & chain,
               char * dest,
               std::size_t dest_size )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    dest[0] = '\0';
    for ( std::size_t i = 0; i < chain.size(); ++i )
    {
        if ( i > 0 )
        {
            std::strncat( dest, "->", dest_size - std::strlen( dest ) - 1 );
        }
        std::strncat( dest,
                      categoryString( chain[i].action().category() ),
                      dest_size - std::strlen( dest ) - 1 );
    }
}

const ActionChainFirstStepCandidate *
findBestInsideCandidate( const rcsc::WorldModel & wm,
                         const ActionChainGraph & graph )
{
    const ActionChainFirstStepCandidate * best = 0;
    double best_score = -1.0e10;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        if ( ! isDribbleInside( wm, it->pair.action() ) )
        {
            continue;
        }
        if ( ! best || it->evaluation > best_score )
        {
            best = &( *it );
            best_score = it->evaluation;
        }
    }
    return best;
}

void
fillLogBase( const rcsc::WorldModel & wm,
             const ActionChainGraph & graph,
             const CooperativeAction & final_first,
             BlockedWingInsidePreferenceLogInput & out )
{
    out.unum = wm.self().unum();
    out.self_pos = wm.self().pos();
    out.ball_pos = wm.ball().pos();
    out.dist_to_goal = gameAnalysisDistToGoal( wm, wm.self().pos() );
    out.abs_y = wm.self().pos().absY();
    out.lane = gameAnalysisAttackLaneFromPos( wm.self().pos() );
    out.final_selected_action = categoryString( final_first.category() );
    out.final_selected_target = final_first.targetPoint();
    out.final_selected_score = graph.bestEvaluation();
    out.final_selected_sequence[0] = '\0';
    buildSequence( graph.getAllChain(),
                   out.final_selected_sequence,
                   sizeof( out.final_selected_sequence ) );
}

bool
executeInsideDribble( rcsc::PlayerAgent * agent,
                      const CooperativeAction & inside_action,
                      const rcsc::Vector2D & target )
{
    NeckAction::Ptr neck( new Neck_TurnToGoalieOrScan( 0 ) );
    if ( inside_action.description() != nullptr
         && std::strcmp( inside_action.description(), PIMENTAO_IMPROVED_DRIBBLE_DESC ) == 0 )
    {
        return Bhv_ImprovedDribble( inside_action, neck, ViewAction::Ptr(), target )
            .execute( agent );
    }
    return Bhv_NormalDribble( inside_action, neck, ViewAction::Ptr(), target )
        .execute( agent );
}

} // namespace

bool
tryBlockedWingInsideDribblePreference( rcsc::PlayerAgent * agent,
                                       const ActionChainGraph & graph,
                                       int possession_id,
                                       rcsc::Vector2D * executed_target )
{
    if ( executed_target )
    {
        executed_target->invalidate();
    }
    const rcsc::WorldModel & wm = agent->world();
    const ChainActionSetting * cfg = Setting::i()->mChainAction;
    BlockedWingInsidePreferenceLogInput log;
    log.enabled = ( cfg && cfg->mUseBlockedWingInsideDribblePreference );
    log.final_selected_sequence[0] = '\0';

    if ( graph.getAllChain().empty() )
    {
        return false;
    }

    if ( ! log.enabled )
    {
        return false;
    }

    const CooperativeAction & final_first = graph.getFirstAction();
    fillLogBase( wm, graph, final_first, log );

    auto skip = [&]( const char * reason ) -> bool {
        log.skip_reason = reason;
        gameAnalysisLogBlockedWingInsideDribblePreference( wm, log );
        return false;
    };

    log.replaced_action_type = categoryString( final_first.category() );

    if ( cfg->mBlockedWingInsideOnlyForUnum9 && wm.self().unum() != 9 )
    {
        return skip( "not_unum9" );
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return skip( "not_play_on" );
    }
    if ( ! wm.self().isKickable() )
    {
        return skip( "not_kickable" );
    }

    const double self_dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( self_dist <= cfg->mBlockedWingInsideMinDistToGoal
         || self_dist > cfg->mBlockedWingInsideMaxDistToGoal )
    {
        return skip( "dist_out_of_range" );
    }
    if ( wm.self().pos().absY() < cfg->mBlockedWingInsideMinAbsY )
    {
        return skip( "abs_y_too_small" );
    }
    if ( cfg->mBlockedWingInsideRequireWing
         && std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) != 0 )
    {
        return skip( "not_wing_lane" );
    }
    if ( cfg->mBlockedWingInsideRequireProgressivePassBlocked
         && hasSafeProgressivePassTo1011( wm, graph ) )
    {
        return skip( "progressive_pass_open" );
    }

    const ActionChainFirstStepCandidate * inside_row = findBestInsideCandidate( wm, graph );
    if ( cfg->mBlockedWingInsideRequireInsideCandidate && ! inside_row )
    {
        return skip( "no_inside_candidate" );
    }
    if ( ! inside_row )
    {
        return skip( "no_inside_candidate" );
    }

    const CooperativeAction & inside_action = inside_row->pair.action();
    const rcsc::Vector2D inside_target = inside_action.targetPoint();

    fillLogBase( wm, graph, final_first, log );
    log.inside_target = inside_target;
    log.inside_score = inside_row->evaluation;
    log.inside_chain_score = inside_row->evaluation;
    double chain_score = 0.0;
    if ( gameAnalysisBlockedWingInsideBestChainScore( &chain_score ) )
    {
        log.inside_chain_score = chain_score;
    }
    log.score_gap_inside_vs_selected = log.inside_score - log.final_selected_score;
    log.inside_delta_abs_y = wm.self().pos().absY() - inside_target.absY();
    log.inside_delta_dist_to_goal
        = gameAnalysisDistToGoal( wm, wm.self().pos() )
          - gameAnalysisDistToGoal( wm, inside_target );
    log.inside_target_lane = gameAnalysisAttackLaneFromPos( inside_target );
    log.nearest_opponent_dist = nearestOpponentAt( wm, inside_target );
    log.replaced_action_type = categoryString( final_first.category() );

    if ( isDribbleInside( wm, final_first ) )
    {
        return skip( "selected_already_inside" );
    }
    if ( cfg->mBlockedWingInsideMaxPerPossession > 0
         && s_applied_possession[wm.self().unum()] == possession_id )
    {
        return skip( "max_per_possession" );
    }
    if ( cfg->mBlockedWingInsideRequireTargetReducesAbsY
         && log.inside_delta_abs_y < cfg->mBlockedWingInsideMinAbsYReduction )
    {
        return skip( "insufficient_abs_y_reduction" );
    }
    const double dist_worsen = -log.inside_delta_dist_to_goal;
    if ( dist_worsen > cfg->mBlockedWingInsideAllowSmallDistWorsen + 1.0e-6 )
    {
        return skip( "dist_to_goal_worsened" );
    }
    if ( log.nearest_opponent_dist >= 0.0
         && log.nearest_opponent_dist < cfg->mBlockedWingInsideMinNearestOpponentDist )
    {
        return skip( "opponent_too_close" );
    }
    if ( ! inside_action.safeWithNoise() || inside_action.danger() > 0 )
    {
        return skip( "inside_not_safe" );
    }
    if ( log.inside_score + cfg->mBlockedWingInsideMaxScoreGap + 1.0e-6
         < log.final_selected_score )
    {
        return skip( "inside_score_gap" );
    }

    log.applied = true;
    log.executed_inside_dribble = executeInsideDribble( agent, inside_action, inside_target );
    if ( ! log.executed_inside_dribble )
    {
        log.applied = false;
        return skip( "dribble_execute_failed" );
    }

    s_applied_possession[wm.self().unum()] = possession_id;
    if ( executed_target )
    {
        *executed_target = inside_target;
    }
    gameAnalysisRegisterBlockedWingInsidePreferenceFollowup( wm, log );
    return true;
}

void
updateBlockedWingInsidePreferenceFollowup( const rcsc::WorldModel & wm )
{
    gameAnalysisProcessBlockedWingInsidePreferenceFollowup( wm );
}
