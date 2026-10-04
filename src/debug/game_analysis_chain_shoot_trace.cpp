#include "game_analysis_chain_shoot_trace.h"

#include "game_analysis_context.h"
#include "game_analysis_trainer_context.h"
#include "game_analysis_logger.h"
#include "../chain_action/actgen_shoot.h"
#include "../chain_action/action_state_pair.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/field_analyzer.h"
#include "../chain_action/shoot_generator.h"
#include "game_analysis_goal_terminal_rescore.h"
#include "game_analysis_chain_shoot_plan_followup.h"
#include "../chain_action/chain_planned_second_step_shoot.h"
#include "../sample_field_evaluator_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/player_object.h>

#include <cmath>
#include <cstring>
#include <string>

namespace {

ChainShootGenerationTrace s_trace;
int s_trace_cycle = -1;
int s_trace_unum = -1;
bool s_trace_logged = false;
bool s_eval_limit_hit = false;
double s_current_second_step_first_score = -1.0e10;

bool
ready( const rcsc::WorldModel & wm )
{
    if ( ! wm.self().isKickable() )
    {
        return false;
    }
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return false;
    }
    return true;
}

void
copy_str( char * dest, std::size_t dest_size, const char * src )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    if ( ! src )
    {
        dest[0] = '\0';
        return;
    }
    std::strncpy( dest, src, dest_size - 1 );
    dest[dest_size - 1] = '\0';
}

void
reset_trace( const rcsc::WorldModel & wm )
{
    s_trace = ChainShootGenerationTrace();
    s_trace_logged = false;
    s_eval_limit_hit = false;
    s_current_second_step_first_score = -1.0e10;
    s_trace_cycle = wm.time().cycle();
    s_trace_unum = wm.self().unum();
    s_trace.kickable = true;
    s_trace.self_dist_to_goal = gameAnalysisDistToGoal( wm, wm.self().pos() );
    s_trace.actgen_shoot_min_chain_length = 2;
    copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ), "unknown" );
    gameAnalysisResetGoalTerminalRescoreCycle( wm );
    std::memset( s_trace.second_step_best_shoot_first_action, 0,
                 sizeof( s_trace.second_step_best_shoot_first_action ) );
    std::memset( s_trace.second_step_best_shoot_second_action, 0,
                 sizeof( s_trace.second_step_best_shoot_second_action ) );
    std::memset( s_trace.best_chain_with_shoot_first_action, 0,
                 sizeof( s_trace.best_chain_with_shoot_first_action ) );
    std::memset( s_trace.best_chain_with_shoot_second_action, 0,
                 sizeof( s_trace.best_chain_with_shoot_second_action ) );
    std::memset( s_trace.best_overall_first_action, 0,
                 sizeof( s_trace.best_overall_first_action ) );
}

void
ensure_cycle( const rcsc::WorldModel & wm )
{
    if ( s_trace_cycle != wm.time().cycle()
         || s_trace_unum != wm.self().unum() )
    {
        reset_trace( wm );
    }
}

const char *
category_string( const CooperativeAction::ActionCategory category )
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
    default:
        return "unknown";
    }
}

void
build_graph_chain_sequence( const ActionChainGraph & graph,
                            char * dest,
                            std::size_t dest_size )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    dest[0] = '\0';
    const std::vector< ActionStatePair > & chain = graph.getAllChain();
    for ( std::size_t i = 0; i < chain.size(); ++i )
    {
        if ( i > 0 )
        {
            std::strncat( dest, "->", dest_size - std::strlen( dest ) - 1 );
        }
        std::strncat( dest,
                      category_string( chain[i].action().category() ),
                      dest_size - std::strlen( dest ) - 1 );
    }
}

int
count_shoot_pairs( const std::vector< ActionStatePair > & candidates )
{
    int n = 0;
    for ( std::vector< ActionStatePair >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( it->action().category() == CooperativeAction::Shoot )
        {
            ++n;
        }
    }
    return n;
}

void
write_optional_str( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                    const char * key,
                    const char * value )
{
    if ( value && value[0] != '\0' )
    {
        writer.Key( key );
        writer.String( value );
    }
}

void
build_sequence( const std::vector< ActionStatePair > & series,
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
                      category_string( series[i].action().category() ),
                      dest_size - std::strlen( dest ) - 1 );
    }
}

void
fill_chain_score_snapshot(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & series,
    double raw_eval,
    double centrality_reward,
    double approach_reward,
    double danger_eval,
    double spend,
    double z_kick,
    double final_chain_score,
    ChainScoreSnapshot & snap )
{
    snap = ChainScoreSnapshot();
    if ( series.empty() )
    {
        return;
    }

    const PredictState & final_state = series.back().state();
    snap.chain_length = static_cast< int >( series.size() );
    build_sequence( series, snap.sequence, sizeof( snap.sequence ) );

    snap.final_ball_x = final_state.ball().pos().x;
    snap.final_ball_y = final_state.ball().pos().y;
    snap.final_dist_to_goal
        = gameAnalysisDistToGoal( wm, final_state.ball().pos() );

    const rcsc::AbstractPlayerObject * holder = final_state.ballHolder();
    if ( holder )
    {
        snap.final_holder_unum = holder->unum();
    }

    SampleFieldEvaluatorComponents eval_comp;
    sampleFieldEvaluatorDecompose( final_state, wm, eval_comp );
    snap.final_open_angle = eval_comp.shoot_open_angle;
    snap.eval_can_shoot_final = eval_comp.can_shoot_from;
    snap.eval_ball_x_term = eval_comp.ball_x_term;
    snap.eval_dist_goal_term = eval_comp.dist_goal_term;
    snap.eval_shoot_bonus = eval_comp.shoot_bonus;
    snap.eval_shoot_self_bonus = eval_comp.shoot_self_bonus;
    snap.raw_eval = eval_comp.raw_total;
    snap.centrality_reward = centrality_reward;
    snap.approach_reward = approach_reward;
    snap.danger = danger_eval;
    snap.spend_time = spend;
    snap.z_kick = z_kick;
    snap.chain_score = final_chain_score;
}

void
infer_score_loss_reason( const ChainScoreSnapshot & overall,
                         const ChainScoreSnapshot & shoot,
                         char * dest,
                         std::size_t dest_size )
{
    if ( ! dest || dest_size == 0 )
    {
        return;
    }
    copy_str( dest, dest_size, "unknown" );

    if ( shoot.chain_length <= 0 || shoot.chain_score <= -1.0e9 )
    {
        copy_str( dest, dest_size, "second_step_shoot_never_evaluated" );
        return;
    }
    if ( overall.chain_length <= 0 )
    {
        return;
    }

    const double bonus_gap = ( overall.eval_shoot_bonus + overall.eval_shoot_self_bonus )
                               - ( shoot.eval_shoot_bonus + shoot.eval_shoot_self_bonus );
    if ( bonus_gap > 500000.0
         || ( overall.eval_can_shoot_final && ! shoot.eval_can_shoot_final ) )
    {
        copy_str( dest, dest_size, "shoot_terminal_state_low_value" );
        return;
    }
    if ( overall.chain_score > shoot.chain_score + 1.0e-6
         && overall.eval_shoot_bonus + overall.eval_shoot_self_bonus > 500000.0
         && shoot.eval_shoot_bonus + shoot.eval_shoot_self_bonus < 100000.0 )
    {
        copy_str( dest, dest_size, "dribble_score_outlier" );
        return;
    }
    if ( shoot.danger > overall.danger + 5.0 )
    {
        copy_str( dest, dest_size, "danger_high" );
        return;
    }
    if ( shoot.spend_time > overall.spend_time + 0.5 )
    {
        copy_str( dest, dest_size, "spend_time_high" );
        return;
    }
    if ( shoot.final_ball_x + 3.0 < overall.final_ball_x )
    {
        copy_str( dest, dest_size, "final_state_worse_position" );
        return;
    }
    if ( shoot.z_kick < overall.z_kick - 0.05 )
    {
        copy_str( dest, dest_size, "z_kick_penalty" );
        return;
    }
    if ( overall.chain_length < shoot.chain_length
         && shoot.spend_time > overall.spend_time + 0.1 )
    {
        copy_str( dest, dest_size, "chain_length_penalty" );
        return;
    }
    if ( overall.chain_score > shoot.chain_score + 1.0e-6 )
    {
        copy_str( dest, dest_size, "dribble_score_outlier" );
    }
}

void
write_score_snapshot_fields(
    rapidjson::Writer< rapidjson::StringBuffer > & writer,
    const char * prefix,
    const ChainScoreSnapshot & snap )
{
    if ( ! prefix || prefix[0] == '\0' || snap.chain_length <= 0 )
    {
        return;
    }

    std::string key;
    key.reserve( 64 );
    key = prefix;
    key += "chain_length";
    writer.Key( key.c_str() );
    writer.Int( snap.chain_length );

    key = prefix;
    key += "sequence";
    writer.Key( key.c_str() );
    writer.String( snap.sequence );

    key = prefix;
    key += "score";
    writer.Key( key.c_str() );
    writer.Double( snap.chain_score );

    key = prefix;
    key += "final_ball_x";
    writer.Key( key.c_str() );
    writer.Double( snap.final_ball_x );

    key = prefix;
    key += "final_ball_y";
    writer.Key( key.c_str() );
    writer.Double( snap.final_ball_y );

    key = prefix;
    key += "final_dist_to_goal";
    writer.Key( key.c_str() );
    writer.Double( snap.final_dist_to_goal );

    key = prefix;
    key += "open_angle";
    writer.Key( key.c_str() );
    writer.Double( snap.final_open_angle );

    key = prefix;
    key += "raw_eval";
    writer.Key( key.c_str() );
    writer.Double( snap.raw_eval );

    key = prefix;
    key += "eval_ball_x_term";
    writer.Key( key.c_str() );
    writer.Double( snap.eval_ball_x_term );

    key = prefix;
    key += "eval_dist_goal_term";
    writer.Key( key.c_str() );
    writer.Double( snap.eval_dist_goal_term );

    key = prefix;
    key += "eval_shoot_bonus";
    writer.Key( key.c_str() );
    writer.Double( snap.eval_shoot_bonus + snap.eval_shoot_self_bonus );

    key = prefix;
    key += "eval_can_shoot_final";
    writer.Key( key.c_str() );
    writer.Bool( snap.eval_can_shoot_final );

    key = prefix;
    key += "danger";
    writer.Key( key.c_str() );
    writer.Double( snap.danger );

    key = prefix;
    key += "spend_time";
    writer.Key( key.c_str() );
    writer.Double( snap.spend_time );

    key = prefix;
    key += "z_kick";
    writer.Key( key.c_str() );
    writer.Double( snap.z_kick );

    key = prefix;
    key += "centrality_reward";
    writer.Key( key.c_str() );
    writer.Double( snap.centrality_reward );

    key = prefix;
    key += "approach_reward";
    writer.Key( key.c_str() );
    writer.Double( snap.approach_reward );

    key = prefix;
    key += "final_holder_unum";
    writer.Key( key.c_str() );
    writer.Int( snap.final_holder_unum );
}

} // namespace

void
gameAnalysisResetChainShootTrace( const rcsc::WorldModel & wm )
{
    if ( ! ready( wm ) )
    {
        return;
    }
    reset_trace( wm );
}

void
gameAnalysisRecordChainShootFirstStepGenerate(
    const rcsc::WorldModel & wm,
    const PredictState & state,
    const std::vector< ActionStatePair > & candidates,
    const std::vector< ActionStatePair > & path )
{
    if ( ! ready( wm ) )
    {
        return;
    }
    ensure_cycle( wm );

    s_trace.path_size_at_generate = static_cast< int >( path.size() );
    s_trace.actgen_shoot_filter_allows
        = ( static_cast< int >( path.size() ) + 1
            >= s_trace.actgen_shoot_min_chain_length );

    rcsc::AbstractPlayerObject::Cont opponents;
    const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
    opponents.reserve( opps.size() );
    for ( rcsc::PlayerObject::Cont::const_iterator it = opps.begin();
          it != opps.end();
          ++it )
    {
        if ( *it && ( *it )->posCount() <= 10 )
        {
            opponents.push_back( *it );
        }
    }

    s_trace.actgen_open_angle
        = FieldAnalyzer::can_shoot_from( true,
                                         wm.self().pos(),
                                         opponents,
                                         10 );
    s_trace.field_analyzer_can_shoot = s_trace.actgen_open_angle > 1.0e-6;

    s_trace.shoot_action_state_pairs_from_composite = count_shoot_pairs( candidates );

    if ( s_trace.actgen_shoot_filter_allows )
    {
        s_trace.actgen_called = true;
        ActGen_Shoot shoot_gen;
        std::vector< ActionStatePair > probe;
        shoot_gen.generate( &probe, state, wm, path );
        s_trace.actgen_shoot_probe_created = static_cast< int >( probe.size() );
        if ( probe.empty() && s_trace.field_analyzer_can_shoot )
        {
            copy_str( s_trace.actgen_skip_reason, sizeof( s_trace.actgen_skip_reason ),
                  "open_angle_positive_but_actgen_empty" );
        }
    }
    else
    {
        s_trace.actgen_called = false;
        copy_str( s_trace.actgen_skip_reason, sizeof( s_trace.actgen_skip_reason ),
                  "chain_length_filter_min_2_requires_path_size_ge_1" );
        copy_str( s_trace.filter_reason, sizeof( s_trace.filter_reason ),
                  "action_type_not_allowed_in_first_step" );
        s_trace.actgen_shoot_probe_created = 0;
    }

    s_trace.shoot_generator_courses = ShootGenerator::instance().diagCoursesPushed();
}

void
gameAnalysisRecordChainShootSecondStepGenerate(
    const rcsc::WorldModel & wm,
    const PredictState & state,
    const std::vector< ActionStatePair > & candidates,
    const std::vector< ActionStatePair > & path,
    double first_action_score )
{
    if ( ! ready( wm ) || path.size() != 1 )
    {
        return;
    }
    ensure_cycle( wm );

    ++s_trace.second_step_path_expansions;
    s_current_second_step_first_score = first_action_score;

    const CooperativeAction & first = path.front().action();
    copy_str( s_trace.last_second_step_first_action, sizeof( s_trace.last_second_step_first_action ),
              category_string( first.category() ) );
    s_trace.last_second_step_first_action_score = first_action_score;

    const int composite_shoot = count_shoot_pairs( candidates );
    s_trace.second_step_shoot_in_composite += composite_shoot;
    s_trace.last_second_step_shoot_candidates_created = composite_shoot;

    const bool filter_allows = ( static_cast< int >( path.size() ) + 1
                                 >= s_trace.actgen_shoot_min_chain_length );
    if ( filter_allows )
    {
        s_trace.second_step_actgen_called = true;
        ActGen_Shoot shoot_gen;
        std::vector< ActionStatePair > probe;
        shoot_gen.generate( &probe, state, wm, path );
        const int probe_n = static_cast< int >( probe.size() );
        s_trace.second_step_actgen_probe_created += probe_n;
        s_trace.second_step_shoot_candidates_created += probe_n;
    }
}

void
gameAnalysisRecordChainShootTwoLinkChain(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double resulting_chain_score,
    bool entered_queue,
    const char * prune_reason )
{
    if ( ! ready( wm )
         || candidate_series.size() != 2
         || candidate_series[1].action().category() != CooperativeAction::Shoot )
    {
        return;
    }
    ensure_cycle( wm );

    ++s_trace.second_step_chain_contains_shoot_count;
    if ( entered_queue )
    {
        ++s_trace.second_step_chains_with_shoot_queued;
    }
    else
    {
        ++s_trace.second_step_chains_with_shoot_pruned;
    }

    const char * first_type
        = category_string( candidate_series[0].action().category() );
    const char * second_type = "shoot";

    if ( resulting_chain_score > s_trace.second_step_best_shoot_chain_score )
    {
        s_trace.second_step_best_shoot_chain_score = resulting_chain_score;
        copy_str( s_trace.second_step_best_shoot_first_action,
                  sizeof( s_trace.second_step_best_shoot_first_action ),
                  first_type );
        copy_str( s_trace.second_step_best_shoot_second_action,
                  sizeof( s_trace.second_step_best_shoot_second_action ),
                  second_type );
        s_trace.second_step_best_shoot_queued = entered_queue;
        copy_str( s_trace.second_step_best_shoot_prune_reason,
                  sizeof( s_trace.second_step_best_shoot_prune_reason ),
                  prune_reason ? prune_reason : "" );
    }

    if ( resulting_chain_score > s_trace.best_chain_with_shoot_score )
    {
        s_trace.best_chain_with_shoot_score = resulting_chain_score;
        copy_str( s_trace.best_chain_with_shoot_first_action,
                  sizeof( s_trace.best_chain_with_shoot_first_action ),
                  first_type );
        copy_str( s_trace.best_chain_with_shoot_second_action,
                  sizeof( s_trace.best_chain_with_shoot_second_action ),
                  second_type );
        s_trace.best_chain_with_shoot_pruned = ! entered_queue;
        copy_str( s_trace.best_chain_with_shoot_prune_reason,
                  sizeof( s_trace.best_chain_with_shoot_prune_reason ),
                  prune_reason ? prune_reason : "" );
    }
}

void
gameAnalysisUpdateChainScoreSnapshot(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double raw_eval,
    double centrality_reward,
    double approach_reward,
    double danger_eval,
    double spend,
    double z_kick,
    double final_chain_score )
{
    if ( ! ready( wm ) || candidate_series.empty() )
    {
        return;
    }
    ensure_cycle( wm );

    ChainScoreSnapshot snap;
    fill_chain_score_snapshot( wm,
                               candidate_series,
                               raw_eval,
                               centrality_reward,
                               approach_reward,
                               danger_eval,
                               spend,
                               z_kick,
                               final_chain_score,
                               snap );

    if ( final_chain_score > s_trace.best_overall.chain_score )
    {
        s_trace.best_overall = snap;
        copy_str( s_trace.best_overall_first_action,
                  sizeof( s_trace.best_overall_first_action ),
                  snap.sequence );
        s_trace.best_overall_chain_score = final_chain_score;
    }

    if ( candidate_series.size() == 2
         && candidate_series[1].action().category() == CooperativeAction::Shoot
         && final_chain_score > s_trace.best_shoot_chain.chain_score )
    {
        s_trace.best_shoot_chain = snap;
    }

    if ( candidate_series.size() == 1
         && candidate_series[0].action().category() == CooperativeAction::Dribble
         && final_chain_score > s_trace.best_first_dribble.chain_score )
    {
        s_trace.best_first_dribble = snap;
    }
}

void
gameAnalysisMarkChainShootEvalLimitReached( const rcsc::WorldModel & wm )
{
    if ( ! ready( wm ) )
    {
        return;
    }
    ensure_cycle( wm );
    s_eval_limit_hit = true;
}

void
gameAnalysisFinalizeChainShootGenerationTrace(
    const rcsc::WorldModel & wm,
    const ActionChainGraph & graph,
    const GameAnalysisDecisionLog::ChainCandidateSummary & summary,
    const char * selected_action )
{
    if ( ! ready( wm ) )
    {
        return;
    }
    ensure_cycle( wm );

    if ( s_trace_logged )
    {
        return;
    }
    s_trace_logged = true;

    s_trace.shoot_candidate_count_final = summary.shoot_candidate_count;
    s_trace.best_shoot_score = summary.best_shoot_score;
    s_trace.best_non_shoot_score = summary.best_non_shoot_score;
    s_trace.selected_action_score = summary.selected_score;
    copy_str( s_trace.selected_action_type, sizeof( s_trace.selected_action_type ),
              ( summary.selected_candidate_action_type
                && summary.selected_candidate_action_type[0] != '\0'
                ? summary.selected_candidate_action_type
                : ( selected_action ? selected_action : "" ) ) );
    if ( summary.best_non_shoot_action_type )
    {
        copy_str( s_trace.best_non_shoot_action_type,
                  sizeof( s_trace.best_non_shoot_action_type ),
                  summary.best_non_shoot_action_type );
    }

    int first_step_shoot = 0;
    const std::vector< ActionChainFirstStepCandidate > & first_steps
        = graph.firstStepCandidates();
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = first_steps.begin();
          it != first_steps.end();
          ++it )
    {
        if ( it->pair.action().category() == CooperativeAction::Shoot )
        {
            ++first_step_shoot;
        }
    }
    s_trace.shoot_candidates_inserted_into_first_step = first_step_shoot;

    s_trace.best_chain_contains_shoot
        = graph.bestChainContainsCategory( CooperativeAction::Shoot );
    s_trace.shoot_candidates_in_best_chain
        = s_trace.best_chain_contains_shoot ? 1 : 0;

    s_trace.best_overall_chain_score = graph.bestEvaluation();
    if ( ! graph.getAllChain().empty() )
    {
        copy_str( s_trace.best_overall_first_action,
                  sizeof( s_trace.best_overall_first_action ),
                  category_string( graph.getAllChain().front().action().category() ) );
    }

    if ( graph.getAllChain().empty() && first_steps.empty() )
    {
        s_trace.graph_search_early_exit = true;
    }

    if ( s_trace.best_shoot_chain.chain_score > -1.0e9 )
    {
        s_trace.best_chain_with_shoot_score = s_trace.best_shoot_chain.chain_score;
    }

    if ( s_trace.best_overall.chain_score > -1.0e9 )
    {
        s_trace.best_overall_chain_score = s_trace.best_overall.chain_score;
    }

    if ( s_trace.best_chain_with_shoot_score > -1.0e9
         && s_trace.best_overall_chain_score > -1.0e9 )
    {
        s_trace.score_gap_best_shoot_chain_vs_best_overall
            = s_trace.best_overall_chain_score - s_trace.best_chain_with_shoot_score;
    }

    infer_score_loss_reason( s_trace.best_overall,
                             s_trace.best_shoot_chain,
                             s_trace.likely_score_loss_reason,
                             sizeof( s_trace.likely_score_loss_reason ) );

    if ( s_eval_limit_hit
         && s_trace.second_step_chain_contains_shoot_count > 0
         && ! s_trace.best_chain_contains_shoot )
    {
        s_trace.best_chain_with_shoot_pruned = true;
        if ( s_trace.best_chain_with_shoot_prune_reason[0] == '\0' )
        {
            copy_str( s_trace.best_chain_with_shoot_prune_reason,
                      sizeof( s_trace.best_chain_with_shoot_prune_reason ),
                      "max_evaluate_limit" );
        }
    }

    if ( s_trace.second_step_chain_contains_shoot_count <= 0
         && s_trace.field_analyzer_can_shoot
         && s_trace.shoot_generator_courses > 0 )
    {
        if ( ! s_trace.actgen_shoot_filter_allows
             || s_trace.second_step_path_expansions <= 0 )
        {
            copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                      "second_step_shoot_never_generated" );
        }
        else if ( s_trace.second_step_shoot_candidates_created <= 0
                  && s_trace.second_step_actgen_probe_created <= 0 )
        {
            copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                      "second_step_actgen_empty" );
        }
        else
        {
            copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                      "second_step_shoot_never_evaluated" );
        }
    }
    else if ( s_trace.second_step_chain_contains_shoot_count > 0
              && ! s_trace.best_chain_contains_shoot
              && s_trace.score_gap_best_shoot_chain_vs_best_overall > 1.0e-6 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "second_step_shoot_loses_on_score" );
        copy_str( s_trace.filter_reason, sizeof( s_trace.filter_reason ),
                  "lower_score_than_best_overall" );
    }
    else if ( s_trace.second_step_chain_contains_shoot_count > 0
              && s_trace.second_step_chains_with_shoot_pruned > 0
              && s_trace.second_step_chains_with_shoot_queued <= 0 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "second_step_shoot_pruned" );
    }
    else if ( ! s_trace.actgen_shoot_filter_allows
              && first_step_shoot <= 0 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "filtered_before_first_step" );
        if ( s_trace.filter_reason[0] == '\0' )
        {
            copy_str( s_trace.filter_reason, sizeof( s_trace.filter_reason ),
                      "action_type_not_allowed_in_first_step" );
        }
    }
    else if ( selected_action && std::strcmp( selected_action, "shoot" ) == 0 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "generated_and_selected" );
    }
    else if ( s_trace.best_chain_contains_shoot )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "best_chain_contains_shoot_not_first_step" );
    }
    else if ( s_trace.second_step_chain_contains_shoot_count > 0 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "second_step_shoot_exists_not_in_best_chain" );
    }
    else
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "first_step_only_no_second_shoot" );
    }

    if ( s_trace.graph_search_early_exit
         && s_trace.second_step_chain_contains_shoot_count <= 0 )
    {
        copy_str( s_trace.missing_stage, sizeof( s_trace.missing_stage ),
                  "graph_insertion_skipped" );
        copy_str( s_trace.filter_reason, sizeof( s_trace.filter_reason ),
                  "graph_search_early_exit" );
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_shoot_generation_trace" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "kickable" );
    writer.Bool( s_trace.kickable );
    gameAnalysisWriteTrainerContext( writer );
    writer.Key( "self_dist_to_goal" );
    writer.Double( s_trace.self_dist_to_goal );
    writer.Key( "inside17_context" );
    writer.Bool( s_trace.self_dist_to_goal <= 17.0 + 1.0e-6 );
    writer.Key( "inside30_context" );
    writer.Bool( s_trace.self_dist_to_goal <= 30.0 + 1.0e-6 );
    writer.Key( "path_size_at_generate" );
    writer.Int( s_trace.path_size_at_generate );
    writer.Key( "actgen_shoot_filter_allows" );
    writer.Bool( s_trace.actgen_shoot_filter_allows );
    writer.Key( "actgen_called" );
    writer.Bool( s_trace.actgen_called );
    writer.Key( "field_analyzer_can_shoot" );
    writer.Bool( s_trace.field_analyzer_can_shoot );
    writer.Key( "actgen_open_angle" );
    writer.Double( s_trace.actgen_open_angle );
    writer.Key( "shoot_generator_courses" );
    writer.Int( s_trace.shoot_generator_courses );
    writer.Key( "actgen_shoot_probe_created" );
    writer.Int( s_trace.actgen_shoot_probe_created );
    writer.Key( "shoot_candidates_inserted_into_first_step" );
    writer.Int( s_trace.shoot_candidates_inserted_into_first_step );
    writer.Key( "shoot_candidate_count_final" );
    writer.Int( s_trace.shoot_candidate_count_final );
    writer.Key( "second_step_path_expansions" );
    writer.Int( s_trace.second_step_path_expansions );
    writer.Key( "second_step_actgen_called" );
    writer.Bool( s_trace.second_step_actgen_called );
    writer.Key( "second_step_shoot_candidates_created" );
    writer.Int( s_trace.second_step_shoot_candidates_created );
    writer.Key( "second_step_shoot_in_composite" );
    writer.Int( s_trace.second_step_shoot_in_composite );
    writer.Key( "second_step_actgen_probe_created" );
    writer.Int( s_trace.second_step_actgen_probe_created );
    writer.Key( "second_step_chain_contains_shoot_count" );
    writer.Int( s_trace.second_step_chain_contains_shoot_count );
    writer.Key( "second_step_chains_with_shoot_queued" );
    writer.Int( s_trace.second_step_chains_with_shoot_queued );
    writer.Key( "second_step_chains_with_shoot_pruned" );
    writer.Int( s_trace.second_step_chains_with_shoot_pruned );
    writer.Key( "second_step_best_shoot_chain_score" );
    writer.Double( s_trace.second_step_best_shoot_chain_score );
    write_optional_str( writer, "second_step_best_shoot_first_action",
                        s_trace.second_step_best_shoot_first_action );
    write_optional_str( writer, "second_step_best_shoot_second_action",
                        s_trace.second_step_best_shoot_second_action );
    writer.Key( "second_step_best_shoot_queued" );
    writer.Bool( s_trace.second_step_best_shoot_queued );
    write_optional_str( writer, "second_step_best_shoot_prune_reason",
                        s_trace.second_step_best_shoot_prune_reason );
    writer.Key( "best_chain_contains_shoot" );
    writer.Bool( s_trace.best_chain_contains_shoot );
    writer.Key( "best_chain_with_shoot_score" );
    writer.Double( s_trace.best_chain_with_shoot_score );
    write_optional_str( writer, "best_chain_with_shoot_first_action",
                        s_trace.best_chain_with_shoot_first_action );
    write_optional_str( writer, "best_chain_with_shoot_second_action",
                        s_trace.best_chain_with_shoot_second_action );
    writer.Key( "best_chain_with_shoot_pruned" );
    writer.Bool( s_trace.best_chain_with_shoot_pruned );
    write_optional_str( writer, "best_chain_with_shoot_prune_reason",
                        s_trace.best_chain_with_shoot_prune_reason );
    writer.Key( "best_overall_chain_score" );
    writer.Double( s_trace.best_overall_chain_score );
    write_optional_str( writer, "best_overall_first_action",
                        s_trace.best_overall_first_action );
    writer.Key( "score_gap_best_shoot_chain_vs_best_overall" );
    writer.Double( s_trace.score_gap_best_shoot_chain_vs_best_overall );
    write_optional_str( writer, "likely_score_loss_reason",
                        s_trace.likely_score_loss_reason );
    write_score_snapshot_fields( writer, "best_overall_", s_trace.best_overall );
    write_score_snapshot_fields( writer, "best_shoot_chain_", s_trace.best_shoot_chain );
    write_score_snapshot_fields( writer, "best_first_dribble_", s_trace.best_first_dribble );
    write_optional_str( writer, "last_second_step_first_action",
                        s_trace.last_second_step_first_action );
    writer.Key( "last_second_step_first_action_score" );
    writer.Double( s_trace.last_second_step_first_action_score );
    writer.Key( "last_second_step_shoot_candidates_created" );
    writer.Int( s_trace.last_second_step_shoot_candidates_created );
    writer.Key( "selected_action_type" );
    writer.String( s_trace.selected_action_type );
    writer.Key( "selected_action_score" );
    writer.Double( s_trace.selected_action_score );
    writer.Key( "best_shoot_candidate_score" );
    writer.Double( s_trace.best_shoot_score );
    write_optional_str( writer, "best_non_shoot_action_type",
                        s_trace.best_non_shoot_action_type[0] != '\0'
                            ? s_trace.best_non_shoot_action_type
                            : 0 );
    writer.Key( "best_non_shoot_score" );
    writer.Double( s_trace.best_non_shoot_score );
    writer.Key( "missing_stage" );
    writer.String( s_trace.missing_stage[0] != '\0' ? s_trace.missing_stage : "unknown" );
    write_optional_str( writer, "filter_reason", s_trace.filter_reason );
    write_optional_str( writer, "actgen_skip_reason", s_trace.actgen_skip_reason );
    writer.Key( "graph_search_early_exit" );
    writer.Bool( s_trace.graph_search_early_exit );
    writer.Key( "eval_limit_reached" );
    writer.Bool( s_eval_limit_hit );

    const ChainActionSetting * chain_setting = Setting::i()->mChainAction;
    const bool rescore_enabled
        = ( chain_setting && chain_setting->mUseGoalTerminalRescore );
    writer.Key( "goal_terminal_rescore_enabled" );
    writer.Bool( rescore_enabled );
    writer.Key( "goal_terminal_rescore_applied" );
    writer.Int( gameAnalysisGoalTerminalRescoreAppliedCount( wm ) );
    rcsc::Vector2D rescore_ball;
    double rescore_before = 0.0;
    double rescore_after = 0.0;
    double rescore_open_angle = 0.0;
    if ( gameAnalysisGoalTerminalRescoreLastApplied( wm,
                                                    &rescore_ball,
                                                    &rescore_before,
                                                    &rescore_after,
                                                    &rescore_open_angle ) )
    {
        writer.Key( "goal_terminal_score_before" );
        writer.Double( rescore_before );
        writer.Key( "goal_terminal_score_after" );
        writer.Double( rescore_after );
        writer.Key( "goal_terminal_open_angle" );
        writer.Double( rescore_open_angle );
        writer.Key( "goal_terminal_ball_x" );
        writer.Double( rescore_ball.x );
        writer.Key( "goal_terminal_ball_y" );
        writer.Double( rescore_ball.y );
    }

    char selected_chain_sequence[64];
    build_graph_chain_sequence( graph, selected_chain_sequence, sizeof( selected_chain_sequence ) );

    const char * executed_action
        = ( selected_action && selected_action[0] != '\0'
            ? selected_action
            : s_trace.selected_action_type );
    gameAnalysisProcessChainShootPlanFollowup( wm,
                                               selected_chain_sequence,
                                               executed_action,
                                               s_trace.best_chain_contains_shoot );
    gameAnalysisRecordChainShootPlan( wm,
                                      graph,
                                      selected_chain_sequence,
                                      s_trace.best_chain_with_shoot_score,
                                      s_trace.best_overall_chain_score,
                                      gameAnalysisGoalTerminalRescoreAppliedCount( wm ),
                                      s_trace.shoot_generator_courses );

    ChainPlannedSecondStepShoot::onChainFinalized( wm,
                                                   graph,
                                                   selected_chain_sequence,
                                                   s_trace.best_chain_contains_shoot,
                                                   s_trace.best_chain_with_shoot_score );

    writer.Key( "selected_chain_sequence" );
    writer.String( selected_chain_sequence );
    writer.Key( "chain_contains_shoot" );
    writer.Bool( s_trace.best_chain_contains_shoot );
    if ( ! graph.getAllChain().empty() )
    {
        writer.Key( "selected_first_action" );
        writer.String(
            category_string( graph.getAllChain().front().action().category() ) );
    }
    if ( selected_action && selected_action[0] != '\0' )
    {
        writer.Key( "executed_action_type" );
        writer.String( selected_action );
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
gameAnalysisEnsureChainShootTraceLogged(
    const rcsc::WorldModel & wm,
    const ActionChainGraph & graph )
{
    if ( s_trace_logged )
    {
        return;
    }

    GameAnalysisDecisionLog::ChainCandidateSummary summary;
    summary.first_step_total
        = static_cast< int >( graph.firstStepCandidates().size() );
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Shoot )
        {
            ++summary.shoot_candidate_count;
            summary.best_shoot_score
                = std::max( summary.best_shoot_score, it->evaluation );
        }
        else if ( action.category() == CooperativeAction::Pass )
        {
            summary.best_pass_score
                = std::max( summary.best_pass_score, it->evaluation );
        }
        else if ( action.category() == CooperativeAction::Dribble )
        {
            summary.best_dribble_score
                = std::max( summary.best_dribble_score, it->evaluation );
        }
    }

    gameAnalysisFinalizeChainShootGenerationTrace( wm, graph, summary, "" );
}
