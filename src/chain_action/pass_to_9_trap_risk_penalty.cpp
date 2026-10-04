#include "pass_to_9_trap_risk_penalty.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_pass_to_9_trap_risk_penalty_log.h"
#include "../debug/game_analysis_decision_log.h"
#include "../setting.h"
#include "cooperative_action.h"
#include "simple_pass_checker_diagnostic.h"
#include "predict_state.h"

#include <rcsc/game_mode.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>

namespace {

constexpr double MARK_SAFE = 5.0;
constexpr double WING_ABS_Y_MIN = 15.0;

static int s_applied_this_possession[12];

const char *
categoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Dribble: return "dribble";
    case CooperativeAction::Pass: return "pass";
    case CooperativeAction::Hold: return "hold";
    case CooperativeAction::Shoot: return "shoot";
    default: return "other";
    }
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
isSafeCandidate( const CooperativeAction & action )
{
    if ( action.category() == CooperativeAction::Pass )
    {
        return isSafePass( action );
    }
    return false;
}

bool
isWingTrapDist( const double dist )
{
    return dist > 35.0 && dist <= 60.0;
}

bool
isWingTrapPos( const rcsc::WorldModel & wm, const rcsc::Vector2D & pos )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, pos );
    if ( ! isWingTrapDist( dist ) )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "wing" ) == 0
           || pos.absY() >= WING_ABS_Y_MIN;
}

bool
predictProgressive1011( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & carrier,
                        int * blocker_unum )
{
    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    if ( ! p9 || p9->unum() != 9 || ! p9->pos().isValid() )
    {
        return false;
    }
    for ( int recv_u = 10; recv_u <= 11; ++recv_u )
    {
        const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( recv_u );
        if ( ! recv || recv->unum() != recv_u || ! recv->pos().isValid() )
        {
            continue;
        }
        const double half_y = ( carrier.y > 0.0 ? 15.0 : -15.0 );
        const rcsc::Vector2D alt_target( carrier.x + 5.0, half_y );
        PredictState st( wm );
        SimplePassCheckDiag diag;
        simplePassCheckerDiagnose( st, *p9, *recv, alt_target, 2.0, diag );
        if ( diag.pass_check_ok
             && diag.blocker_opponent_unum_cone <= 0
             && alt_target.x > carrier.x + 0.5 )
        {
            return true;
        }
        if ( blocker_unum && diag.blocker_opponent_unum_cone > 0 )
        {
            *blocker_unum = diag.blocker_opponent_unum_cone;
        }
    }
    return false;
}

double
computeTrapRiskScore( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & target,
                      bool * receiver9_marked,
                      bool * corridor_blocked,
                      bool * no_forward_safe )
{
    double score = 0.0;
    const bool wing = isWingTrapPos( wm, target );
    if ( wing )
    {
        score += 2.0;
    }

    GameAnalysisKickDecisionRecord p9_recv;
    gameAnalysisFillPassReceiver( wm, 9, target, p9_recv );
    const bool marked = ( p9_recv.receiver_nearest_opp_dist >= 0.0
                          && p9_recv.receiver_nearest_opp_dist < MARK_SAFE );
    if ( receiver9_marked )
    {
        *receiver9_marked = marked;
    }
    if ( marked )
    {
        score += 1.0;
    }

    int blocker = 0;
    const bool prog = predictProgressive1011( wm, target, &blocker );
    const bool blocked = wing && ! prog;
    if ( corridor_blocked )
    {
        *corridor_blocked = blocked;
    }
    if ( no_forward_safe )
    {
        *no_forward_safe = ! prog;
    }
    if ( blocked )
    {
        score += 2.0;
    }
    return score;
}

const char *
altCategoryFor( const rcsc::WorldModel & wm,
                const CooperativeAction & action,
                const rcsc::Vector2D & carrier )
{
    if ( action.category() != CooperativeAction::Pass )
    {
        return "other";
    }
    const int recv = action.targetPlayerUnum();
    const rcsc::Vector2D target = action.targetPoint();
    if ( recv >= 10 && recv <= 11 )
    {
        return "pass_10_11";
    }
    if ( recv >= 5 && recv <= 8 )
    {
        return "pass_5_8";
    }
    if ( recv != 9 && target.x > carrier.x + 0.5 )
    {
        return "forward_non9";
    }
    if ( target.x < carrier.x - 1.0 )
    {
        return "recycle";
    }
    const char * lane = gameAnalysisAttackLaneFromPos( target );
    if ( lane && ( std::strcmp( lane, "center" ) == 0
                   || std::strcmp( lane, "half_space" ) == 0 ) )
    {
        return "central_half";
    }
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() == recv
         && carrier.y * tm->pos().y < 0.0
         && std::fabs( tm->pos().y ) > 12.0 )
    {
        return "switch";
    }
    return "other";
}

const ActionChainFirstStepCandidate *
findBestSafeAlternative( const rcsc::WorldModel & wm,
                         const std::vector< ActionChainFirstStepCandidate > & candidates,
                         const rcsc::Vector2D & carrier,
                         const char ** category_out )
{
    const ActionChainFirstStepCandidate * best = 0;
    double best_score = -1.0e10;
    const char * best_cat = "";
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafeCandidate( action ) )
        {
            continue;
        }
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() == 9 )
        {
            continue;
        }
        const char * cat = altCategoryFor( wm, action, carrier );
        if ( std::strcmp( cat, "other" ) == 0 )
        {
            continue;
        }
        if ( ! best || it->evaluation > best_score )
        {
            best = &( *it );
            best_score = it->evaluation;
            best_cat = cat;
        }
    }
    if ( category_out )
    {
        *category_out = best_cat;
    }
    return best;
}

void
resetPossessionIfNeeded( const rcsc::WorldModel & wm )
{
    static int s_last_kickable[12] = { 0 };
    const int holder = wm.self().isKickable() ? wm.self().unum() : 0;
    for ( int u = 1; u <= 11; ++u )
    {
        if ( wm.self().unum() == u && holder == u && s_last_kickable[u] != u )
        {
            s_applied_this_possession[u] = 0;
        }
        if ( wm.self().unum() == u )
        {
            s_last_kickable[u] = holder;
        }
    }
}

void
fillAltFields( const rcsc::WorldModel & wm,
               const CooperativeAction & action,
               PassTo9TrapRiskPenaltyLogInput & log )
{
    const rcsc::Vector2D target = action.targetPoint();
    log.best_safe_alternative_receiver = action.targetPlayerUnum();
    log.best_safe_alternative_score = 0.0;
    log.best_safe_alternative_target = target;
    if ( target.isValid() )
    {
        log.best_safe_alternative_lane = gameAnalysisAttackLaneFromPos( target );
        log.best_safe_alternative_dist_to_goal = gameAnalysisDistToGoal( wm, target );
        log.best_safe_alternative_abs_y = target.absY();
    }
}

} // namespace

bool
applyPassTo9TrapRiskPenalty( const rcsc::WorldModel & wm,
                             std::vector< ActionStatePair > & chain,
                             const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                             const ChainActionSetting * setting,
                             double * selected_score )
{
    PassTo9TrapRiskPenaltyLogInput log;
    log.enabled = ( setting && setting->mUsePassTo9TrapRiskPenalty );
    log.skip_reason = "disabled";
    log.passer_unum = wm.self().unum();

    if ( ! log.enabled || chain.empty() )
    {
        return false;
    }

    const CooperativeAction & first = chain.front().action();
    log.selected_before_action = categoryString( first.category() );
    log.selected_after_action = log.selected_before_action;
    log.selected_before_receiver = first.targetPlayerUnum();
    log.selected_after_receiver = log.selected_before_receiver;

    if ( first.category() != CooperativeAction::Pass
         || first.targetPlayerUnum() != 9 )
    {
        return false;
    }

    log.receiver_unum = 9;
    log.pass9_target = first.targetPoint();
    log.pass9_score_before = first_step_candidates.empty()
        ? ( selected_score ? *selected_score : -1.0e10 )
        : -1.0e10;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = first_step_candidates.begin();
          it != first_step_candidates.end();
          ++it )
    {
        if ( it->pair.action().category() == CooperativeAction::Pass
             && it->pair.action().targetPlayerUnum() == 9 )
        {
            log.pass9_score_before = it->evaluation;
            break;
        }
    }
    if ( log.pass9_score_before < -1.0e8 && selected_score )
    {
        log.pass9_score_before = *selected_score;
    }
    log.pass9_score_after = log.pass9_score_before;
    log.penalty_value = setting->mPassTo9TrapRiskPenaltyValue;

    auto finish = [&]( const char * reason ) -> bool {
        log.skip_reason = reason;
        gameAnalysisLogPassTo9TrapRiskPenalty( wm, log );
        return log.applied;
    };

    resetPossessionIfNeeded( wm );

    if ( setting->mPassTo9TrapRiskPenaltyRequirePasserUnum
         && wm.self().unum() != setting->mPassTo9TrapRiskPenaltyPasserUnum )
    {
        return finish( "passer_not_allowed" );
    }

    if ( setting->mPassTo9TrapRiskPenaltyOnlyPlayOn
         && wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return finish( "not_play_on" );
    }
    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn
         && ! wm.gameMode().isPenaltyKickMode() )
    {
        return finish( "set_play" );
    }

    const rcsc::Vector2D target = first.targetPoint();
    if ( ! target.isValid() )
    {
        return finish( "invalid_target" );
    }

    log.target_lane = gameAnalysisAttackLaneFromPos( target );
    log.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
    log.target_abs_y = target.absY();

    if ( log.target_dist_to_goal <= setting->mPassTo9TrapRiskPenaltyMinDistToGoal
         || log.target_dist_to_goal > setting->mPassTo9TrapRiskPenaltyMaxDistToGoal )
    {
        return finish( "dist_out_of_range" );
    }
    if ( setting->mPassTo9TrapRiskPenaltyRequireWing
         && std::strcmp( log.target_lane, "wing" ) != 0
         && log.target_abs_y < WING_ABS_Y_MIN )
    {
        return finish( "not_wing" );
    }

    bool marked = false;
    bool corridor = false;
    bool no_forward = false;
    log.trap_risk_score = computeTrapRiskScore( wm, target,
                                                &marked, &corridor, &no_forward );
    if ( setting->mPassTo9TrapRiskPenaltyRequireTrapRisk
         && log.trap_risk_score < setting->mPassTo9TrapRiskPenaltyMinTrapRiskScore )
    {
        return finish( "trap_risk_too_low" );
    }

    const char * alt_cat = "";
    const rcsc::Vector2D carrier = wm.self().pos();
    const ActionChainFirstStepCandidate * alt
        = findBestSafeAlternative( wm, first_step_candidates, carrier, &alt_cat );
    log.has_safe_alternative = ( alt != 0 );
    if ( setting->mPassTo9TrapRiskPenaltyRequireSafeAlternative && ! alt )
    {
        return finish( "no_safe_alternative" );
    }
    if ( alt )
    {
        log.best_safe_alternative_category = alt_cat;
        log.best_safe_alternative_score = alt->evaluation;
        fillAltFields( wm, alt->pair.action(), log );
        log.score_gap_before = log.pass9_score_before - alt->evaluation;
    }

    if ( setting->mPassTo9TrapRiskPenaltyMaxPerPossession > 0
         && s_applied_this_possession[wm.self().unum()] >=
            setting->mPassTo9TrapRiskPenaltyMaxPerPossession )
    {
        return finish( "max_per_possession" );
    }

    const double penalized = log.pass9_score_before - log.penalty_value;
    log.pass9_score_after = penalized;
    if ( alt )
    {
        log.score_gap_after = penalized - alt->evaluation;
    }

    if ( ! alt || alt->evaluation <= penalized + 1.0e-6 )
    {
        log.applied = true;
        log.action_changed = false;
        s_applied_this_possession[wm.self().unum()] += 1;
        return finish( "penalty_insufficient_to_switch" );
    }

    chain.front() = alt->pair;
    if ( selected_score )
    {
        *selected_score = alt->evaluation;
    }
    log.applied = true;
    log.action_changed = true;
    log.selected_after_action = categoryString( alt->pair.action().category() );
    log.selected_after_receiver = alt->pair.action().targetPlayerUnum();
    log.changed_to_category = alt_cat;
    s_applied_this_possession[wm.self().unum()] += 1;
    gameAnalysisRegisterPassTo9TrapRiskPenaltyFollowup( wm, log );
    log.skip_reason = "switched";
    gameAnalysisLogPassTo9TrapRiskPenalty( wm, log );
    return true;
}
