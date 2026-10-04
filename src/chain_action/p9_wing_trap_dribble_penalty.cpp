#include "p9_wing_trap_dribble_penalty.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_p9_wing_trap_dribble_penalty_log.h"
#include "../setting.h"
#include "cooperative_action.h"

#include <rcsc/game_mode.h>
#include <rcsc/player/player_object.h>
#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <deque>

namespace {

constexpr int REPEATED_LOOKBACK = 8;
constexpr double ABS_Y_REDUCTION_MIN = 1.5;
constexpr double PRESSURE_DIST = 5.0;
constexpr double MIN_TRAP_RISK = 2.0;

std::deque< int > s_recent_p9_wing_dribble_cycles;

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
isCentralOrHalfLane( const char * lane )
{
    return lane
           && ( std::strcmp( lane, "center" ) == 0
                || std::strcmp( lane, "half_space" ) == 0 );
}

bool
isSafeFirstStep( const CooperativeAction & action )
{
    return action.safeWithNoise() && action.danger() <= 0;
}

bool
isSafeForwardPass( const CooperativeAction & action,
                   const rcsc::Vector2D & carrier )
{
    if ( action.category() != CooperativeAction::Pass || ! isSafeFirstStep( action ) )
    {
        return false;
    }
    const rcsc::Vector2D ball = action.targetPoint();
    if ( ! ball.isValid() || ball.x <= carrier.x + 0.5 )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( ball );
    return isCentralOrHalfLane( lane )
           || ball.absY() + 1.0 < carrier.absY();
}

bool
eligibleCarrier( const rcsc::WorldModel & wm,
                 const ChainActionSetting * setting )
{
    if ( ! setting || ! setting->mUseP9WingTrapDribblePenalty )
    {
        return false;
    }
    if ( setting->mP9WingTrapDribblePenaltyRequireP9 && wm.self().unum() != 9 )
    {
        return false;
    }
    if ( ! wm.self().isKickable()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( dist <= setting->mP9WingTrapDribblePenaltyMinX
         || dist > setting->mP9WingTrapDribblePenaltyMaxX )
    {
        return false;
    }
    if ( setting->mP9WingTrapDribblePenaltyRequireWing )
    {
        const char * lane = gameAnalysisAttackLaneFromPos( wm.self().pos() );
        if ( std::strcmp( lane, "wing" ) != 0
             && wm.self().pos().absY() < setting->mP9WingTrapDribblePenaltyMinAbsY )
        {
            return false;
        }
    }
    return true;
}

bool
hasSafeForwardSupport( const rcsc::WorldModel & wm,
                       const std::vector< ActionChainFirstStepCandidate > & candidates,
                       const rcsc::Vector2D & carrier )
{
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( isSafeForwardPass( it->pair.action(), carrier ) )
        {
            return true;
        }
        if ( it->pair.action().category() == CooperativeAction::Dribble
             && isSafeFirstStep( it->pair.action() ) )
        {
            const rcsc::Vector2D ball = it->pair.state().ball().pos();
            const char * lane = gameAnalysisAttackLaneFromPos( ball );
            if ( isCentralOrHalfLane( lane )
                 && ball.x > carrier.x + 0.5
                 && ball.absY() + ABS_Y_REDUCTION_MIN <= carrier.absY() )
            {
                return true;
            }
        }
    }
    return false;
}

int
countRecentWingDribble( const int cycle )
{
    int count = 0;
    for ( std::deque< int >::const_iterator it = s_recent_p9_wing_dribble_cycles.begin();
          it != s_recent_p9_wing_dribble_cycles.end();
          ++it )
    {
        if ( cycle - *it > 0 && cycle - *it <= REPEATED_LOOKBACK )
        {
            ++count;
        }
    }
    return count;
}

void
recordWingDribbleCycle( const int cycle )
{
    s_recent_p9_wing_dribble_cycles.push_back( cycle );
    while ( s_recent_p9_wing_dribble_cycles.size() > static_cast< size_t >( REPEATED_LOOKBACK ) )
    {
        s_recent_p9_wing_dribble_cycles.pop_front();
    }
}

double
nearestOpponentDist( const rcsc::WorldModel & wm, const rcsc::Vector2D & pos )
{
    double best = 1.0e6;
    for ( rcsc::PlayerObject::Cont::const_iterator it = wm.opponentsFromSelf().begin();
          it != wm.opponentsFromSelf().end();
          ++it )
    {
        if ( ( *it )->posCount() > 10 || ! ( *it )->pos().isValid() )
        {
            continue;
        }
        best = std::min( best, ( *it )->pos().dist( pos ) );
    }
    return best;
}

struct CandidateAdjust {
    size_t index = 0;
    double score_before = -1.0e10;
    double score_after = -1.0e10;
    double penalty = 0.0;
    bool penalized = false;
    bool repeated = false;
    bool pressure = false;
    bool no_forward = false;
    bool no_shoot = false;
    double trap_risk = 0.0;
    bool reduces_abs_y = false;
    bool half_space = false;
    bool center = false;
    bool inside30 = false;
    const char * lane = "unknown";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    const char * type = "";
};

bool
candidateMaintainsWing( const rcsc::WorldModel & wm,
                        const ActionChainFirstStepCandidate & row,
                        const rcsc::Vector2D & carrier,
                        const ChainActionSetting * setting,
                        CandidateAdjust & out )
{
    const CooperativeAction & action = row.pair.action();
    out.type = categoryString( action.category() );
    if ( action.category() != CooperativeAction::Dribble
         && action.category() != CooperativeAction::Hold )
    {
        return false;
    }

    const rcsc::Vector2D ball = row.pair.state().ball().pos();
    if ( ! ball.isValid() )
    {
        return false;
    }
    out.target = action.targetPoint().isValid() ? action.targetPoint() : ball;
    out.lane = gameAnalysisAttackLaneFromPos( ball );
    const double dist = gameAnalysisDistToGoal( wm, ball );
    out.inside30 = dist <= 30.0;
    if ( out.inside30 )
    {
        return false;
    }
    const double abs_y_delta = carrier.absY() - ball.absY();
    out.reduces_abs_y = abs_y_delta >= ABS_Y_REDUCTION_MIN;
    out.half_space = std::strcmp( out.lane, "half_space" ) == 0;
    out.center = std::strcmp( out.lane, "center" ) == 0;
    if ( out.reduces_abs_y || out.half_space || out.center )
    {
        return false;
    }
    if ( setting->mP9WingTrapDribblePenaltyRequireWing
         && std::strcmp( out.lane, "wing" ) != 0
         && ball.absY() < setting->mP9WingTrapDribblePenaltyMinAbsY )
    {
        return false;
    }
    if ( dist <= setting->mP9WingTrapDribblePenaltyMinX
         || dist > setting->mP9WingTrapDribblePenaltyMaxX )
    {
        return false;
    }
    return true;
}

bool
computePenaltyForCandidate( const rcsc::WorldModel & wm,
                            const ActionChainFirstStepCandidate & row,
                            const std::vector< ActionChainFirstStepCandidate > & candidates,
                            const ChainActionSetting * setting,
                            const rcsc::Vector2D & carrier,
                            const int cycle,
                            CandidateAdjust & out )
{
    out.score_before = row.evaluation;
    out.score_after = row.evaluation;
    out.penalized = false;

    if ( ! candidateMaintainsWing( wm, row, carrier, setting, out ) )
    {
        return false;
    }

    if ( setting->mP9WingTrapDribblePenaltyRequireNoTerminalShoot )
    {
        const rcsc::Vector2D ball = row.pair.state().ball().pos();
        const double dist = gameAnalysisDistToGoal( wm, ball );
        if ( dist <= 30.0 || row.pair.state().M_shoot_open_angle > 0.15 )
        {
            return false;
        }
        out.no_shoot = true;
    }

    out.no_forward = ! hasSafeForwardSupport( wm, candidates, carrier );
    if ( setting->mP9WingTrapDribblePenaltyRequireNoSafeForwardSupport
         && ! out.no_forward )
    {
        return false;
    }

    out.trap_risk = 0.0;
    if ( std::strcmp( out.lane, "wing" ) == 0 )
    {
        out.trap_risk += 2.0;
    }
    if ( nearestOpponentDist( wm, carrier ) < PRESSURE_DIST )
    {
        out.trap_risk += 1.0;
    }
    if ( out.no_forward )
    {
        out.trap_risk += 1.0;
    }
    out.repeated = countRecentWingDribble( cycle ) > 0;
    if ( out.repeated )
    {
        out.trap_risk += 1.0;
    }
    if ( setting->mP9WingTrapDribblePenaltyRequireTrapRisk
         && out.trap_risk < MIN_TRAP_RISK )
    {
        return false;
    }

    int safe_count = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( isSafeFirstStep( it->pair.action() ) )
        {
            ++safe_count;
        }
    }
    if ( safe_count <= 1 && isSafeFirstStep( row.pair.action() ) )
    {
        return false;
    }

    double penalty = setting->mP9WingTrapDribblePenaltyValue;
    if ( out.repeated )
    {
        penalty += setting->mP9WingTrapDribblePenaltyRepeatedDribbleBonus;
    }
    if ( nearestOpponentDist( wm, carrier ) < PRESSURE_DIST )
    {
        penalty += setting->mP9WingTrapDribblePenaltyPressureBonus;
        out.pressure = true;
    }
    penalty = std::min( penalty, setting->mP9WingTrapDribblePenaltyMaxValue );

    out.penalty = penalty;
    out.score_after = out.score_before - penalty;
    out.penalized = true;
    return true;
}

} // namespace

bool
applyP9WingTrapDribblePenalty( const rcsc::WorldModel & wm,
                               std::vector< ActionStatePair > & chain,
                               std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                               const ChainActionSetting * setting,
                               double * selected_score,
                               const char ** final_choice_reason )
{
    P9WingTrapDribblePenaltyLogInput log;
    log.enabled = ( setting && setting->mUseP9WingTrapDribblePenalty );
    log.cycle = wm.time().cycle();
    log.p9_pos = wm.self().pos();
    log.ball_pos = wm.ball().pos();

    if ( ! log.enabled || chain.empty() || first_step_candidates.empty() )
    {
        log.skip_reason = chain.empty() ? "empty_chain" : "disabled_or_no_candidates";
        gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
        return false;
    }

    log.selected_before = categoryString( chain.front().action().category() );
    log.selected_after = log.selected_before;

    if ( ! eligibleCarrier( wm, setting ) )
    {
        log.skip_reason = "carrier_not_eligible";
        gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
        return false;
    }

    log.eligible = true;
    const rcsc::Vector2D carrier = wm.self().pos();
    const int cycle = wm.time().cycle();

    std::vector< CandidateAdjust > adjusts( first_step_candidates.size() );
    for ( size_t i = 0; i < first_step_candidates.size(); ++i )
    {
        adjusts[i].index = i;
        computePenaltyForCandidate( wm,
                                    first_step_candidates[i],
                                    first_step_candidates,
                                    setting,
                                    carrier,
                                    cycle,
                                    adjusts[i] );
    }

    size_t best_idx = 0;
    double best_score = -1.0e10;
    for ( size_t i = 0; i < adjusts.size(); ++i )
    {
        const double score = adjusts[i].penalized
            ? adjusts[i].score_after
            : adjusts[i].score_before;
        if ( score > best_score )
        {
            best_score = score;
            best_idx = i;
        }
        if ( adjusts[i].penalized )
        {
            first_step_candidates[i].evaluation = adjusts[i].score_after;
        }
    }

    const CooperativeAction & before = chain.front().action();
    const CooperativeAction & after_action = first_step_candidates[best_idx].pair.action();
    double before_score = selected_score ? *selected_score : -1.0e10;
    for ( size_t i = 0; i < first_step_candidates.size(); ++i )
    {
        const CooperativeAction & cand = first_step_candidates[i].pair.action();
        if ( cand.category() == before.category()
             && cand.targetPlayerUnum() == before.targetPlayerUnum()
             && ( ! before.targetPoint().isValid()
                  || cand.targetPoint().dist( before.targetPoint() ) < 0.5 ) )
        {
            before_score = adjusts[i].score_before;
            break;
        }
    }

    size_t selected_idx = 0;
    for ( size_t i = 0; i < first_step_candidates.size(); ++i )
    {
        if ( &first_step_candidates[i].pair.action() == &before
             || ( before.targetPoint().isValid()
                  && first_step_candidates[i].pair.action().targetPoint().dist( before.targetPoint() ) < 0.5
                  && first_step_candidates[i].pair.action().category() == before.category() ) )
        {
            selected_idx = i;
            break;
        }
    }

    CandidateAdjust * sel_adj = &adjusts[selected_idx];

    const bool selected_is_wing_dribble_hold
        = ( before.category() == CooperativeAction::Dribble
            || before.category() == CooperativeAction::Hold )
          && std::strcmp( sel_adj->lane, "wing" ) == 0;

    log.candidate_type = sel_adj->type;
    log.candidate_lane = sel_adj->lane;
    log.candidate_target = sel_adj->target;
    log.candidate_score_before = sel_adj->score_before;
    log.candidate_score_after = sel_adj->penalized
        ? sel_adj->score_after
        : sel_adj->score_before;
    log.penalty_applied = sel_adj->penalized;
    log.penalty_value = sel_adj->penalty;
    log.trap_risk = sel_adj->trap_risk;
    log.repeated_wing_dribble = sel_adj->repeated;
    log.pressure_bonus_applied = sel_adj->pressure;
    log.no_safe_forward_support = sel_adj->no_forward;
    log.no_terminal_shoot = sel_adj->no_shoot;
    log.reduces_abs_y = sel_adj->reduces_abs_y;
    log.enters_half_space = sel_adj->half_space;
    log.enters_center = sel_adj->center;
    log.enters_inside30 = sel_adj->inside30;

    if ( ! selected_is_wing_dribble_hold )
    {
        log.skip_reason = "selected_not_wing_dribble_hold";
        gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
        return false;
    }

    if ( ! sel_adj->penalized )
    {
        log.skip_reason = "selected_not_penalized_wing_dribble";
        gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
        return false;
    }

    const double selected_adj_score = sel_adj->score_after;

    if ( best_idx != selected_idx )
    {
        const CandidateAdjust & alt = adjusts[best_idx];
        const double alt_score = alt.penalized ? alt.score_after : alt.score_before;
        if ( alt_score <= selected_adj_score + 1.0e-6 )
        {
            log.skip_reason = "flip_guard_insufficient_gap";
            gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
            return true;
        }
        if ( std::strcmp( log.selected_before, "dribble" ) != 0
             && std::strcmp( log.selected_before, "hold" ) != 0 )
        {
            log.skip_reason = "flip_guard_not_from_dribble_hold";
            gameAnalysisLogP9WingTrapDribblePenalty( wm, log );
            return false;
        }
        log.alternative_candidate_type = alt.type;
        log.alternative_target = alt.target;
        log.alternative_score_before = alt.score_before;
        log.alternative_score_after = alt.penalized ? alt.score_after : alt.score_before;
        log.score_gap_before = before_score - alt.score_before;
        log.score_gap_after = ( sel_adj->penalized ? sel_adj->score_after : sel_adj->score_before )
                              - ( alt.penalized ? alt.score_after : alt.score_before );

        chain.front() = first_step_candidates[best_idx].pair;
        if ( selected_score )
        {
            *selected_score = best_score;
        }
        log.flipped = true;
        log.flip_from = log.selected_before;
        log.flip_to = categoryString( after_action.category() );
        log.selected_after = log.flip_to;
        if ( final_choice_reason )
        {
            *final_choice_reason = "p9_wing_trap_dribble_penalty";
        }
        gameAnalysisRegisterP9WingTrapDribblePenaltyFollowup( wm, log );
        log.skip_reason = "flipped";
    }
    else if ( sel_adj->penalized )
    {
        log.score_gap_before = before_score - best_score;
        log.score_gap_after = selected_adj_score - best_score;
        log.skip_reason = "penalty_applied_no_flip";
        gameAnalysisRegisterP9WingTrapDribblePenaltyFollowup( wm, log );
    }
    else
    {
        log.skip_reason = "no_penalty";
    }

    gameAnalysisLogP9WingTrapDribblePenalty( wm, log );

    if ( std::strcmp( log.selected_after, "dribble" ) == 0
         || std::strcmp( log.selected_after, "hold" ) == 0 )
    {
        const rcsc::Vector2D result_ball = chain.front().state().ball().pos();
        if ( std::strcmp( gameAnalysisAttackLaneFromPos( result_ball ), "wing" ) == 0 )
        {
            recordWingDribbleCycle( cycle );
        }
    }

    return log.flipped || log.penalty_applied;
}
