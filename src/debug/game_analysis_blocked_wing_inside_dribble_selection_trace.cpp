#include "game_analysis_blocked_wing_inside_dribble_selection_trace.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double MARK_SAFE = 5.0;

struct FirstStepSnap {
    bool valid = false;
    int candidate_index = -1;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    double score = -1.0e10;
    double base_field_score = -1.0e10;
    double danger_eval = 0.0;
    int spend_time = 0;
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    const char * target_lane = "unknown";
    double predicted_ball_x = -1.0e10;
    double predicted_abs_y = -1.0e10;
};

struct ChainSnap {
    bool valid = false;
    char sequence[64];
    int chain_length = 0;
    double first_action_score = -1.0e10;
    double final_chain_score = -1.0e10;
    rcsc::Vector2D first_target = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D final_ball_pos = rcsc::Vector2D::INVALIDATED;
    double final_dist_to_goal = -1.0;
    double final_abs_y = -1.0;
    bool contains_pass = false;
    bool contains_shoot = false;
    bool contains_dribble = false;
    bool was_pruned = false;
    char prune_reason[48];
};

struct TraceState {
    bool collecting = false;
    int cycle = -1;
    ChainSnap best_overall;
    ChainSnap best_inside_chain;
    ChainSnap best_line_chain;
};

TraceState s_trace;

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

bool
wingCarrierEligible( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9
         || ! wm.self().isKickable()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( dist <= 35.0 || dist > 60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0;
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

double
nearestOpponent( const rcsc::WorldModel & wm, const rcsc::Vector2D & point )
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
             && nearestOpponent( wm, t ) >= MARK_SAFE );
}

bool
isDribbleLineMixed( const rcsc::WorldModel & wm, const CooperativeAction & action )
{
    return ( action.category() == CooperativeAction::Dribble
             && ! isDribbleInside( wm, action ) );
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
buildSequence( const std::vector< ActionStatePair > & series,
               char * dest,
               std::size_t dest_size )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    dest[0] = '\0';
    for ( std::size_t i = 0; i < series.size(); ++i )
    {
        if ( i > 0 )
        {
            std::strncat( dest, "->", dest_size - std::strlen( dest ) - 1 );
        }
        std::strncat( dest,
                      categoryString( series[i].action().category() ),
                      dest_size - std::strlen( dest ) - 1 );
    }
}

void
fillChainSnap( const rcsc::WorldModel & wm,
               const std::vector< ActionStatePair > & series,
               double final_chain_score,
               bool was_pruned,
               const char * prune_reason,
               ChainSnap & out )
{
    if ( series.empty() )
    {
        return;
    }
    out.valid = true;
    out.final_chain_score = final_chain_score;
    out.chain_length = static_cast< int >( series.size() );
    buildSequence( series, out.sequence, sizeof( out.sequence ) );
    out.first_target = series.front().action().targetPoint();
    out.was_pruned = was_pruned;
    if ( prune_reason )
    {
        std::strncpy( out.prune_reason, prune_reason, sizeof( out.prune_reason ) - 1 );
    }

    const PredictState & final_state = series.back().state();
    out.final_ball_pos = final_state.ball().pos();
    if ( out.final_ball_pos.isValid() )
    {
        out.final_dist_to_goal = gameAnalysisDistToGoal( wm, out.final_ball_pos );
        out.final_abs_y = std::fabs( out.final_ball_pos.y );
    }

    for ( std::size_t i = 0; i < series.size(); ++i )
    {
        switch ( series[i].action().category() )
        {
        case CooperativeAction::Dribble:
            out.contains_dribble = true;
            break;
        case CooperativeAction::Pass:
            out.contains_pass = true;
            break;
        case CooperativeAction::Shoot:
            out.contains_shoot = true;
            break;
        default:
            break;
        }
    }
}

void
maybeUpdateChain( const rcsc::WorldModel & wm,
                  const std::vector< ActionStatePair > & series,
                  double final_chain_score,
                  bool entered_queue,
                  const char * prune_reason,
                  ChainSnap & slot )
{
    if ( final_chain_score <= slot.final_chain_score + 1.0e-6 )
    {
        return;
    }
    fillChainSnap( wm,
                   series,
                   final_chain_score,
                   ! entered_queue,
                   prune_reason,
                   slot );
}

void
fillFirstStepSnap( const rcsc::WorldModel & wm,
                   const ActionChainGraph & graph,
                   const ActionChainFirstStepCandidate & row,
                   int index,
                   FirstStepSnap & out )
{
    const CooperativeAction & action = row.pair.action();
    const GameAnalysisCandidateScoreBreakdown breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    row.pair,
                                                    graph.dangerEvaluationEnabled() );
    const rcsc::Vector2D target = action.targetPoint();
    const PredictState & post = row.pair.state();

    out.valid = true;
    out.candidate_index = index;
    out.target = target;
    out.score = row.evaluation;
    out.base_field_score = breakdown.field.total;
    out.danger_eval = breakdown.raw_danger_eval;
    out.spend_time = static_cast< int >( post.spendTime() );
    if ( target.isValid() )
    {
        out.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
        out.target_abs_y = std::fabs( target.y );
        out.target_lane = gameAnalysisAttackLaneFromPos( target );
    }
    const rcsc::Vector2D ball = post.ball().pos();
    if ( ball.isValid() )
    {
        out.predicted_ball_x = ball.x;
        out.predicted_abs_y = std::fabs( ball.y );
    }
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

void
writeFirstStep( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                const char * key,
                const FirstStepSnap & s )
{
    if ( ! s.valid )
    {
        writer.Key( key );
        writer.Null();
        return;
    }
    writer.Key( key );
    writer.StartObject();
    writer.Key( "candidate_index" ); writer.Int( s.candidate_index );
    if ( s.target.isValid() )
    {
        writeVec2( writer, "target", s.target );
    }
    writer.Key( "score" ); writer.Double( s.score );
    writer.Key( "base_field_score" ); writer.Double( s.base_field_score );
    writer.Key( "danger_eval" ); writer.Double( s.danger_eval );
    writer.Key( "spend_time" ); writer.Int( s.spend_time );
    if ( s.target_dist_to_goal >= 0.0 )
    {
        writer.Key( "target_dist_to_goal" ); writer.Double( s.target_dist_to_goal );
        writer.Key( "target_abs_y" ); writer.Double( s.target_abs_y );
        writer.Key( "target_lane" ); writer.String( s.target_lane );
    }
    if ( s.predicted_ball_x > -1.0e9 )
    {
        writer.Key( "predicted_final_ball_x" ); writer.Double( s.predicted_ball_x );
        writer.Key( "predicted_final_abs_y" ); writer.Double( s.predicted_abs_y );
    }
    writer.EndObject();
}

void
writeChain( rapidjson::Writer< rapidjson::StringBuffer > & writer,
            const char * key,
            const ChainSnap & s )
{
    if ( ! s.valid )
    {
        writer.Key( key );
        writer.Null();
        return;
    }
    writer.Key( key );
    writer.StartObject();
    writer.Key( "chain_sequence" ); writer.String( s.sequence );
    writer.Key( "chain_length" ); writer.Int( s.chain_length );
    writer.Key( "first_action_score" ); writer.Double( s.first_action_score );
    writer.Key( "final_chain_score" ); writer.Double( s.final_chain_score );
    if ( s.first_target.isValid() )
    {
        writeVec2( writer, "first_action_target", s.first_target );
    }
    if ( s.final_ball_pos.isValid() )
    {
        writeVec2( writer, "final_ball_pos", s.final_ball_pos );
        writer.Key( "final_dist_to_goal" ); writer.Double( s.final_dist_to_goal );
        writer.Key( "final_abs_y" ); writer.Double( s.final_abs_y );
    }
    writer.Key( "contains_pass" ); writer.Bool( s.contains_pass );
    writer.Key( "contains_shoot" ); writer.Bool( s.contains_shoot );
    writer.Key( "contains_dribble" ); writer.Bool( s.contains_dribble );
    writer.Key( "was_pruned" ); writer.Bool( s.was_pruned );
    if ( s.prune_reason[0] != '\0' )
    {
        writer.Key( "prune_reason" ); writer.String( s.prune_reason );
    }
    writer.EndObject();
}

bool
actionsDiffer( const CooperativeAction & a, const CooperativeAction & b )
{
    if ( a.category() != b.category() )
    {
        return true;
    }
    if ( a.targetPlayerUnum() != b.targetPlayerUnum() )
    {
        return true;
    }
    if ( a.targetPoint().isValid() != b.targetPoint().isValid() )
    {
        return true;
    }
    if ( a.targetPoint().isValid()
         && a.targetPoint().dist( b.targetPoint() ) > 0.2 )
    {
        return true;
    }
    return false;
}

const char *
classifyNonSelection( const FirstStepSnap & inside_first,
                      const ChainSnap & inside_chain,
                      const ChainSnap & line_chain,
                      double selected_first_score,
                      double selected_final_score,
                      bool selected_is_dribble_inside,
                      bool choose_better_overrode,
                      bool selected_from_safe,
                      bool inside_first_step_wins )
{
    if ( ! inside_first.valid )
    {
        return "not_in_first_step_candidates";
    }
    if ( inside_chain.valid && inside_chain.was_pruned
         && inside_chain.final_chain_score > selected_final_score + 1.0e-6 )
    {
        return "chain_pruned";
    }
    if ( choose_better_overrode )
    {
        return "choose_better_overrode";
    }
    if ( inside_first_step_wins
         && inside_chain.valid
         && inside_chain.final_chain_score + 1.0e-6 < selected_final_score )
    {
        return "first_step_score_higher_but_chain_score_lower";
    }
    if ( inside_chain.valid
         && line_chain.valid
         && line_chain.final_chain_score > inside_chain.final_chain_score + 1.0e-6
         && line_chain.final_chain_score >= selected_final_score - 1.0e-6 )
    {
        return "multi_step_future_score_prefers_line";
    }
    if ( ! selected_from_safe && inside_first.score > selected_first_score + 1.0e-6 )
    {
        return "safe_candidate_filter";
    }
    if ( inside_first.score + 1.0e-6 < selected_first_score )
    {
        return "first_step_score_lower";
    }
    if ( selected_is_dribble_inside )
    {
        return "unknown";
    }
    return "unknown";
}

} // namespace

void
gameAnalysisResetBlockedWingInsideDribbleSelectionTrace( const rcsc::WorldModel & wm )
{
    s_trace = TraceState();
    if ( ! wingCarrierEligible( wm ) )
    {
        return;
    }
    s_trace.collecting = true;
    s_trace.cycle = wm.time().cycle();
}

void
gameAnalysisUpdateBlockedWingInsideDribbleSelectionTrace(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double final_chain_score,
    bool entered_queue,
    const char * prune_reason )
{
    if ( ! s_trace.collecting || candidate_series.empty() )
    {
        return;
    }

    maybeUpdateChain( wm, candidate_series, final_chain_score, entered_queue, prune_reason,
                      s_trace.best_overall );

    const CooperativeAction & first = candidate_series.front().action();
    if ( isDribbleInside( wm, first ) )
    {
        maybeUpdateChain( wm, candidate_series, final_chain_score, entered_queue, prune_reason,
                          s_trace.best_inside_chain );
    }
    else if ( isDribbleLineMixed( wm, first ) )
    {
        maybeUpdateChain( wm, candidate_series, final_chain_score, entered_queue, prune_reason,
                          s_trace.best_line_chain );
    }
}

void
gameAnalysisLogBlockedWingInsideDribbleSelectionTrace(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    (void)selected_action;

    if ( ! s_trace.collecting
         || ! wingCarrierEligible( wm )
         || ! diagReady( wm )
         || graph.getAllChain().empty()
         || hasSafeProgressivePassTo1011( wm, graph ) )
    {
        s_trace.collecting = false;
        return;
    }

    FirstStepSnap inside_first;
    FirstStepSnap line_first;
    int idx = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it, ++idx )
    {
        const CooperativeAction & action = it->pair.action();
        if ( isDribbleInside( wm, action ) )
        {
            if ( ! inside_first.valid || it->evaluation > inside_first.score )
            {
                fillFirstStepSnap( wm, graph, *it, idx, inside_first );
            }
        }
        else if ( isDribbleLineMixed( wm, action ) )
        {
            if ( ! line_first.valid || it->evaluation > line_first.score )
            {
                fillFirstStepSnap( wm, graph, *it, idx, line_first );
            }
        }
    }

    if ( ! inside_first.valid )
    {
        s_trace.collecting = false;
        return;
    }

    if ( s_trace.best_inside_chain.valid )
    {
        s_trace.best_inside_chain.first_action_score = inside_first.score;
    }
    if ( s_trace.best_line_chain.valid && line_first.valid )
    {
        s_trace.best_line_chain.first_action_score = line_first.score;
    }
    if ( s_trace.best_overall.valid )
    {
        const ActionChainFirstStepCandidate * overall_first
            = gameAnalysisFindFirstStepCandidateForAction(
                graph.firstStepCandidates(),
                graph.getAllChain().front().action() );
        if ( overall_first )
        {
            s_trace.best_overall.first_action_score = overall_first->evaluation;
        }
    }

    const CooperativeAction & final_first = graph.getFirstAction();
    const PredictState & final_state = graph.getFinalResult();
    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       final_first );

    char selected_sequence[64];
    buildSequence( graph.getAllChain(), selected_sequence, sizeof( selected_sequence ) );

    const double selected_first_score
        = ( selected_row ? selected_row->evaluation : graph.bestEvaluation() );
    const double selected_final_score = graph.bestEvaluation();
    const bool selected_is_inside = isDribbleInside( wm, final_first );
    const bool selected_from_safe
        = ( final_first.safeWithNoise() && final_first.danger() <= 0 );

    bool selected_is_raw_best = false;
    bool choose_better_overrode = false;
    bool selected_from_choose_better = false;
    if ( ! graph.rawBestChain().empty() )
    {
        selected_is_raw_best
            = ! actionsDiffer( graph.rawBestChain().front().action(), final_first );
        choose_better_overrode
            = actionsDiffer( graph.rawBestChain().front().action(), final_first );
    }
    const char * reason = graph.finalChoiceReason();
    if ( reason && std::strstr( reason, "choose_better" ) != 0 )
    {
        selected_from_choose_better = true;
    }

    double best_first_step_score = -1.0e10;
    int best_first_step_index = -1;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        if ( it->evaluation > best_first_step_score )
        {
            best_first_step_score = it->evaluation;
            best_first_step_index = static_cast< int >(
                std::distance( graph.firstStepCandidates().begin(), it ) );
        }
    }

    const bool inside_first_step_wins
        = ( inside_first.score > selected_first_score + 1.0e-6
            && inside_first.score >= best_first_step_score - 1.0e-6 );

    const char * loss_reason
        = classifyNonSelection( inside_first,
                                  s_trace.best_inside_chain,
                                  s_trace.best_line_chain,
                                  selected_first_score,
                                  selected_final_score,
                                  selected_is_inside,
                                  choose_better_overrode && selected_from_choose_better,
                                  selected_from_safe,
                                  inside_first_step_wins );

    const rcsc::Vector2D final_ball = final_state.ball().pos();
    const rcsc::Vector2D selected_target = final_first.targetPoint();

    auto wouldWin = []( double selected, double alt, double bonus ) {
        return alt + bonus > selected + 1.0e-6;
    };

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "blocked_wing_inside_dribble_selection_trace" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );

    writer.Key( "selected_final" );
    writer.StartObject();
    writer.Key( "selected_action_type" );
    writer.String( categoryString( final_first.category() ) );
    if ( selected_target.isValid() )
    {
        writeVec2( writer, "selected_target", selected_target );
        writer.Key( "selected_direction" );
        writer.String( gameAnalysisDribbleDirection( wm, selected_target ) );
        writer.Key( "selected_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( selected_target ) );
    }
    writer.Key( "selected_score" ); writer.Double( selected_final_score );
    writer.Key( "selected_chain_sequence" ); writer.String( selected_sequence );
    writer.Key( "selected_chain_length" );
    writer.Int( static_cast< int >( graph.bestChainLength() ) );
    writer.Key( "selected_first_action_score" ); writer.Double( selected_first_score );
    writer.Key( "selected_final_score" ); writer.Double( selected_final_score );
    writer.Key( "selected_is_raw_best" ); writer.Bool( selected_is_raw_best );
    writer.Key( "selected_from_choose_better" ); writer.Bool( selected_from_choose_better );
    writer.Key( "selected_from_safe_candidate" ); writer.Bool( selected_from_safe );
    writer.Key( "selected_from_chain_best" ); writer.Bool( true );
    writer.Key( "final_choice_reason" );
    writer.String( reason ? reason : "" );
    if ( final_ball.isValid() )
    {
        writeVec2( writer, "selected_final_ball_pos", final_ball );
        writer.Key( "selected_final_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, final_ball ) );
        writer.Key( "selected_final_abs_y" );
        writer.Double( std::fabs( final_ball.y ) );
    }
    writer.EndObject();

    writeFirstStep( writer, "best_inside_first_step", inside_first );
    writeFirstStep( writer, "best_line_first_step", line_first );
    writeChain( writer, "best_inside_chain", s_trace.best_inside_chain );
    writeChain( writer, "best_line_chain", s_trace.best_line_chain );
    writeChain( writer, "best_overall_chain", s_trace.best_overall );

    writer.Key( "inside_loses_reason" ); writer.String( loss_reason );

    writer.Key( "counterfactual" );
    writer.StartObject();
    writer.Key( "would_select_inside_if_use_first_step_score_only" );
    writer.Bool( inside_first.valid
                 && inside_first.candidate_index == best_first_step_index );
    writer.Key( "would_select_inside_if_bonus_inside_plus_0_5" );
    writer.Bool( wouldWin( selected_final_score, inside_first.score, 0.5 ) );
    writer.Key( "would_select_inside_if_bonus_inside_plus_1" );
    writer.Bool( wouldWin( selected_final_score, inside_first.score, 1.0 ) );
    if ( line_first.valid )
    {
        writer.Key( "would_select_inside_if_penalize_line_dribble_minus_1" );
        writer.Bool( inside_first.score + 1.0 > line_first.score + 1.0e-6
                     && inside_first.score > selected_final_score + 1.0e-6 );
    }
    if ( s_trace.best_inside_chain.valid )
    {
        writer.Key( "would_select_inside_if_ignore_second_step_advantage" );
        writer.Bool( s_trace.best_inside_chain.final_chain_score
                     > selected_final_score + 1.0e-6 );
    }
    writer.Key( "would_select_inside_if_choose_best_first_action_by_score" );
    writer.Bool( inside_first.valid
                 && inside_first.candidate_index == best_first_step_index );
    writer.EndObject();

    writer.Key( "gaps" );
    writer.StartObject();
    writer.Key( "selected_final_minus_inside_first_step" );
    writer.Double( selected_final_score - inside_first.score );
    writer.Key( "selected_first_minus_inside_first" );
    writer.Double( selected_first_score - inside_first.score );
    if ( s_trace.best_inside_chain.valid )
    {
        writer.Key( "selected_final_minus_best_inside_chain" );
        writer.Double( selected_final_score - s_trace.best_inside_chain.final_chain_score );
    }
    if ( s_trace.best_line_chain.valid && s_trace.best_inside_chain.valid )
    {
        writer.Key( "best_line_chain_minus_best_inside_chain" );
        writer.Double( s_trace.best_line_chain.final_chain_score
                       - s_trace.best_inside_chain.final_chain_score );
    }
    writer.EndObject();

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
    s_trace.collecting = false;
}

bool
gameAnalysisBlockedWingInsideBestChainScore( double * out_score )
{
    if ( ! out_score || ! s_trace.best_inside_chain.valid )
    {
        return false;
    }
    *out_score = s_trace.best_inside_chain.final_chain_score;
    return true;
}
