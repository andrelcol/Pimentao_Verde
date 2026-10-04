#include "center_inside_selection_preference.h"

#include "../debug/game_analysis_chain_candidate_breakdown.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_decision_log.h"
#include "../setting.h"
#include "action_chain_graph.h"
#include "cooperative_action.h"

#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int ATTACK_UNUMS[] = { 7, 8, 9, 10, 11 };
constexpr int NUM_ATTACK_UNUMS = 5;
constexpr double MARK_CLOSE = 5.0;
constexpr double DEFAULT_SCORE_MARGIN = 8.0;
constexpr int DEFAULT_MAX_INSIDE_RANK = 3;

void
copyStr( char * dest, const size_t dest_size, const char * src )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    std::strncpy( dest, src ? src : "", dest_size - 1 );
    dest[dest_size - 1] = '\0';
}

const char *
cooperativeCategoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Shoot:
        return "shoot";
    case CooperativeAction::Clear:
        return "clear";
    case CooperativeAction::Move:
        return "move";
    case CooperativeAction::NoAction:
        return "no_action";
    default:
        return "unknown";
    }
}

bool
isCentralOrHalfLane( const char * lane )
{
    return std::strcmp( lane, "center" ) == 0
           || std::strcmp( lane, "half_space" ) == 0;
}

bool
isAttackUnum( const int unum )
{
    for ( int i = 0; i < NUM_ATTACK_UNUMS; ++i )
    {
        if ( ATTACK_UNUMS[i] == unum )
        {
            return true;
        }
    }
    return false;
}

bool
isInsidePassCandidate( const CooperativeAction & action,
                       const GameAnalysisCandidateScoreBreakdown & breakdown,
                       const rcsc::Vector2D & self_pos )
{
    if ( action.category() != CooperativeAction::Pass )
    {
        return false;
    }
    const rcsc::Vector2D target = action.targetPoint();
    if ( ! target.isValid() )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( target );
    if ( ! isCentralOrHalfLane( lane ) )
    {
        return false;
    }
    if ( std::fabs( target.y ) + 1.0e-6 < std::fabs( self_pos.y ) )
    {
        return true;
    }
    if ( breakdown.goal_distance_delta < -1.0 - 1.0e-6 )
    {
        return true;
    }
    if ( breakdown.progress_x > 1.0 + 1.0e-6 )
    {
        return true;
    }
    return false;
}

const char *
classifyInsideQuality( const GameAnalysisCandidateScoreBreakdown & breakdown,
                       const char * target_lane,
                       const double receiver_mark,
                       const double carrier_dist,
                       const double receiver_dist,
                       const bool safe )
{
    const double px = breakdown.progress_x;
    const double gdd = breakdown.goal_distance_delta;

    if ( receiver_mark >= 0.0 && receiver_mark < MARK_CLOSE )
    {
        return "receiver_marked";
    }
    if ( receiver_dist > carrier_dist + 5.0 )
    {
        return "receiver_too_deep";
    }
    if ( ! safe )
    {
        if ( px > 1.0 || gdd < -1.0 )
        {
            return "pass_progressive_but_risky";
        }
        return "unknown";
    }
    if ( px <= 0.0 && gdd >= -0.5 )
    {
        return "pass_safe_but_no_progress";
    }
    if ( px > 2.0 && gdd < -2.0 && isCentralOrHalfLane( target_lane ) )
    {
        return "forward_inside_good";
    }
    if ( px > 0.5 || gdd < -1.0 )
    {
        return "forward_inside_marginal";
    }
    return "pass_safe_but_no_progress";
}

bool
qualityMeetsGate( const char * quality )
{
    return std::strcmp( quality, "forward_inside_good" ) == 0
           || std::strcmp( quality, "forward_inside_marginal" ) == 0;
}

bool
isRecycleLikeSelected( const rcsc::WorldModel & wm,
                       const CooperativeAction & selected,
                       const GameAnalysisCandidateScoreBreakdown & selected_bd )
{
    if ( selected.category() == CooperativeAction::Hold )
    {
        return true;
    }
    if ( selected.category() == CooperativeAction::Dribble )
    {
        return true;
    }
    if ( selected.category() != CooperativeAction::Pass )
    {
        return false;
    }
    const rcsc::Vector2D target = selected.targetPoint();
    if ( ! target.isValid() )
    {
        return false;
    }
    const rcsc::Vector2D self_pos = wm.self().pos();
    if ( target.x < self_pos.x - 0.5 )
    {
        return true;
    }
    if ( target.x <= self_pos.x + 0.5
         && std::fabs( target.y - self_pos.y ) > std::fabs( target.x - self_pos.x ) )
    {
        return true;
    }
    if ( selected_bd.progress_x <= 0.5 + 1.0e-6
         && selected_bd.goal_distance_delta >= -0.5 - 1.0e-6 )
    {
        return true;
    }
    return false;
}

bool
hasShootOrFinalApproachPriority(
    const rcsc::WorldModel & wm,
    const CooperativeAction & selected,
    const std::vector< ActionChainFirstStepCandidate > & sorted_candidates,
    const double selected_score )
{
    if ( selected.category() == CooperativeAction::Shoot )
    {
        return true;
    }
    const double self_dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( self_dist > 30.0 + 1.0e-6 )
    {
        return false;
    }
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = sorted_candidates.begin();
          it != sorted_candidates.end();
          ++it )
    {
        if ( it->pair.action().category() == CooperativeAction::Shoot
             && it->evaluation >= selected_score - 1.0e-6 )
        {
            return true;
        }
    }
    return false;
}

bool
isProtectedSelectedCategory( const CooperativeAction & selected )
{
    return selected.category() == CooperativeAction::Shoot
        || selected.category() == CooperativeAction::Clear;
}

struct InsidePick {
    const ActionChainFirstStepCandidate * candidate = 0;
    GameAnalysisCandidateScoreBreakdown breakdown;
    int rank = -1;
    const char * quality = "unknown";
    double receiver_mark = -1.0;
};

} // namespace

void
applyCenterInsideSelectionPreference(
    const rcsc::WorldModel & wm,
    std::vector< ActionStatePair > & chain,
    const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
    const ChainActionSetting * setting,
    const bool danger_evaluation_enabled,
    double * selected_score,
    const char ** final_choice_reason,
    CenterInsideSelectionPreferenceState * state )
{
    if ( ! state || chain.empty() )
    {
        return;
    }

    *state = CenterInsideSelectionPreferenceState();
    state->behavior_enabled = ( setting && setting->mUseCenterInsideSelectionPreference );

    if ( wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        state->reject_reason = "not_play_on";
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const char * carrier_lane = gameAnalysisAttackLaneFromPos( self_pos );
    state->center_circulation = isCentralOrHalfLane( carrier_lane );
    if ( ! state->center_circulation )
    {
        state->reject_reason = "not_center_circulation";
        return;
    }

    const CooperativeAction & selected = chain.front().action();
    if ( isProtectedSelectedCategory( selected ) )
    {
        state->reject_reason = "protected_selected_category";
        return;
    }
    if ( selected.category() == CooperativeAction::Move )
    {
        state->reject_reason = "defensive_move";
        return;
    }

    std::vector< ActionChainFirstStepCandidate > sorted_candidates
        = first_step_candidates;
    std::sort( sorted_candidates.begin(),
               sorted_candidates.end(),
               []( const ActionChainFirstStepCandidate & lhs,
                   const ActionChainFirstStepCandidate & rhs ) {
                   return lhs.evaluation > rhs.evaluation;
               } );

    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( sorted_candidates, selected );
    const GameAnalysisCandidateScoreBreakdown selected_bd
        = gameAnalysisBuildCandidateScoreBreakdown(
            wm,
            selected_row ? selected_row->pair : chain.front(),
            danger_evaluation_enabled );
    const double selected_eval
        = ( selected_row ? selected_row->evaluation
           : ( selected_score ? *selected_score : -1.0e10 ) );

    state->selected_original_score = selected_eval;
    state->selected_progress_x = selected_bd.progress_x;
    copyStr( state->selected_original_type,
             sizeof( state->selected_original_type ),
             cooperativeCategoryString( selected.category() ) );
    state->selected_original_target = selected.targetPoint();
    state->selected_original_receiver = selected.targetPlayerUnum();
    if ( selected.targetPoint().isValid() )
    {
        copyStr( state->selected_original_lane,
                 sizeof( state->selected_original_lane ),
                 gameAnalysisAttackLaneFromPos( selected.targetPoint() ) );
    }

    if ( ! isRecycleLikeSelected( wm, selected, selected_bd ) )
    {
        state->reject_reason = "selected_not_recycle_like";
        return;
    }

    const double score_margin = ( setting
                                ? setting->mCenterInsideSelectionPreferenceScoreMargin
                                : DEFAULT_SCORE_MARGIN );
    const int max_inside_rank = ( setting
                                  ? setting->mCenterInsideSelectionPreferenceMaxInsideRank
                                  : DEFAULT_MAX_INSIDE_RANK );
    const double carrier_dist = gameAnalysisDistToGoal( wm, self_pos );

    InsidePick best_inside;
    for ( int rank = 1; rank <= static_cast< int >( sorted_candidates.size() ); ++rank )
    {
        const ActionChainFirstStepCandidate & row = sorted_candidates[ rank - 1 ];
        const CooperativeAction & action = row.pair.action();
        const GameAnalysisCandidateScoreBreakdown bd
            = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                        row.pair,
                                                        danger_evaluation_enabled );
        if ( ! isInsidePassCandidate( action, bd, self_pos ) )
        {
            continue;
        }
        const bool safe = bd.safe_with_noise || bd.safe_candidate;
        if ( ! safe )
        {
            continue;
        }
        if ( ! best_inside.candidate
             || row.evaluation > best_inside.candidate->evaluation )
        {
            double receiver_mark = -1.0;
            double receiver_dist = -1.0;
            if ( action.targetPlayerUnum() > 0 )
            {
                GameAnalysisKickDecisionRecord recv_info;
                gameAnalysisFillPassReceiver( wm,
                                              action.targetPlayerUnum(),
                                              action.targetPoint(),
                                              recv_info );
                receiver_mark = recv_info.receiver_nearest_opp_dist;
                receiver_dist = recv_info.receiver_dist_to_goal;
            }
            const char * target_lane = gameAnalysisAttackLaneFromPos( action.targetPoint() );
            best_inside.candidate = &row;
            best_inside.breakdown = bd;
            best_inside.rank = rank;
            best_inside.receiver_mark = receiver_mark;
            best_inside.quality
                = classifyInsideQuality( bd,
                                         target_lane,
                                         receiver_mark,
                                         carrier_dist,
                                         receiver_dist,
                                         safe );
        }
    }

    if ( ! best_inside.candidate )
    {
        state->reject_reason = "no_inside_safe_candidate";
        return;
    }

    state->evaluated = true;
    const CooperativeAction & inside_action = best_inside.candidate->pair.action();
    const double inside_eval = best_inside.candidate->evaluation;
    state->score_gap = selected_eval - inside_eval;
    state->safe_candidate = best_inside.breakdown.safe_candidate;
    state->safe_with_noise = best_inside.breakdown.safe_with_noise;
    state->receiver_mark_dist = best_inside.receiver_mark;
    state->inside_progress_x = best_inside.breakdown.progress_x;
    state->inside_goal_distance_delta = best_inside.breakdown.goal_distance_delta;
    state->quality_class = best_inside.quality;

    copyStr( state->override_candidate_type,
             sizeof( state->override_candidate_type ),
             cooperativeCategoryString( inside_action.category() ) );
    state->override_candidate_score = inside_eval;
    state->override_candidate_rank = best_inside.rank;
    state->override_candidate_receiver = inside_action.targetPlayerUnum();
    state->override_candidate_target = inside_action.targetPoint();
    if ( inside_action.targetPoint().isValid() )
    {
        copyStr( state->override_candidate_lane,
                 sizeof( state->override_candidate_lane ),
                 gameAnalysisAttackLaneFromPos( inside_action.targetPoint() ) );
    }

    if ( selected.category() == inside_action.category()
         && selected.targetPlayerUnum() == inside_action.targetPlayerUnum()
         && selected.targetPoint().isValid()
         && inside_action.targetPoint().isValid()
         && selected.targetPoint().dist( inside_action.targetPoint() ) < 0.5 )
    {
        state->reject_reason = "already_selected_inside";
        return;
    }

    const char * reject_reason = "";
    bool would_override = true;

    if ( ! qualityMeetsGate( best_inside.quality ) )
    {
        would_override = false;
        reject_reason = "inside_quality_below_marginal";
    }
    else if ( best_inside.rank > max_inside_rank )
    {
        would_override = false;
        reject_reason = "inside_rank_too_low";
    }
    else if ( state->score_gap > score_margin + 1.0e-6 )
    {
        would_override = false;
        reject_reason = "score_gap_too_large";
    }
    else if ( ! isAttackUnum( inside_action.targetPlayerUnum() ) )
    {
        would_override = false;
        reject_reason = "receiver_not_attack_unum";
    }
    else if ( ! ( best_inside.breakdown.safe_with_noise
                  || best_inside.breakdown.safe_candidate ) )
    {
        would_override = false;
        reject_reason = "inside_unsafe";
    }
    else if ( hasShootOrFinalApproachPriority( wm,
                                               selected,
                                               sorted_candidates,
                                               selected_eval ) )
    {
        would_override = false;
        reject_reason = "shoot_or_final_approach_priority";
    }

    state->would_override = would_override;
    state->reject_reason = ( reject_reason[0] != '\0'
                             ? reject_reason
                             : ( would_override ? "none" : "unknown" ) );

    if ( ! would_override || ! state->behavior_enabled )
    {
        return;
    }

    chain.front() = best_inside.candidate->pair;
    if ( selected_score )
    {
        *selected_score = inside_eval;
    }
    if ( final_choice_reason )
    {
        *final_choice_reason = "center_inside_selection_preference";
    }
    state->override_applied = true;
    state->override_reason = "inside_over_recycle";
}
