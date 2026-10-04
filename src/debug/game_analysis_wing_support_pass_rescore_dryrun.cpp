#include "game_analysis_wing_support_pass_rescore_dryrun.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double MARK_DIST_THRESHOLD = 5.0;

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
eligibleCarrier( const rcsc::WorldModel & wm )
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
isCentralOrHalfLane( const char * lane )
{
    return std::strcmp( lane, "center" ) == 0
           || std::strcmp( lane, "half_space" ) == 0;
}

const char *
passTypeFromDescription( const char * description )
{
    if ( ! description || description[0] == '\0' )
    {
        return "unknown";
    }
    if ( std::strstr( description, "through" ) ) return "through";
    if ( std::strstr( description, "lead" ) ) return "lead";
    if ( std::strstr( description, "direct" ) ) return "direct";
    return "other";
}

struct PassRescoreRow {
    int receiver_unum = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    const char * pass_type = "unknown";
    double score = -1.0e10;
    double base_field_score = -1.0e10;
    double danger_eval = 0.0;
    int action_danger = 0;
    int spend_time = 0;
    bool safe_with_noise = false;
    int normalized_intercept_margin = 0;
    double receiver_mark_dist = -1.0;
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    double target_x_gain = -1.0e10;
    const char * target_lane = "unknown";
    double expected_delta_dist_to_goal = 0.0;
    double expected_delta_abs_y = 0.0;
    bool is_forward = false;
    bool receiver_lane_central = false;
};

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
writePassRow( rapidjson::Writer< rapidjson::StringBuffer > & writer,
              const PassRescoreRow & row )
{
    writer.StartObject();
    writer.Key( "receiver_unum" ); writer.Int( row.receiver_unum );
    if ( row.target.isValid() )
    {
        writeVec2( writer, "target", row.target );
    }
    writer.Key( "pass_type" ); writer.String( row.pass_type );
    writer.Key( "score" ); writer.Double( row.score );
    writer.Key( "base_field_score" ); writer.Double( row.base_field_score );
    writer.Key( "danger_eval" ); writer.Double( row.danger_eval );
    writer.Key( "action_danger" ); writer.Int( row.action_danger );
    writer.Key( "spend_time" ); writer.Int( row.spend_time );
    writer.Key( "safe_with_noise" ); writer.Bool( row.safe_with_noise );
    writer.Key( "normalized_intercept_margin" ); writer.Int( row.normalized_intercept_margin );
    writer.Key( "receiver_mark_dist" ); writer.Double( row.receiver_mark_dist );
    writer.Key( "target_dist_to_goal" ); writer.Double( row.target_dist_to_goal );
    writer.Key( "target_abs_y" ); writer.Double( row.target_abs_y );
    writer.Key( "target_x_gain" ); writer.Double( row.target_x_gain );
    writer.Key( "target_lane" ); writer.String( row.target_lane );
    writer.Key( "expected_delta_dist_to_goal" ); writer.Double( row.expected_delta_dist_to_goal );
    writer.Key( "expected_delta_abs_y" ); writer.Double( row.expected_delta_abs_y );
    writer.Key( "is_forward" ); writer.Bool( row.is_forward );
    writer.Key( "receiver_lane_central" ); writer.Bool( row.receiver_lane_central );
    writer.EndObject();
}

bool
buildPassRow( const rcsc::WorldModel & wm,
              const rcsc::Vector2D & carrier_pos,
              const double carrier_dist,
              const double carrier_abs_y,
              const ActionChainFirstStepCandidate & candidate,
              const bool danger_enabled,
              PassRescoreRow & out )
{
    const CooperativeAction & action = candidate.pair.action();
    if ( action.category() != CooperativeAction::Pass )
    {
        return false;
    }
    const int recv = action.targetPlayerUnum();
    if ( recv != 10 && recv != 11 )
    {
        return false;
    }
    if ( ! action.safeWithNoise() || action.danger() > 0 )
    {
        return false;
    }
    if ( action.M_generator_opp_minus_ball_step < 1 )
    {
        return false;
    }

    const rcsc::Vector2D target = action.targetPoint();
    if ( ! target.isValid() )
    {
        return false;
    }

    const GameAnalysisCandidateScoreBreakdown breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    candidate.pair,
                                                    danger_enabled );

    out.receiver_unum = recv;
    out.target = target;
    out.pass_type = passTypeFromDescription( action.description() );
    out.score = candidate.evaluation;
    out.base_field_score = breakdown.field.total;
    out.danger_eval = breakdown.raw_danger_eval;
    out.action_danger = breakdown.action_danger;
    out.spend_time = static_cast< int >( candidate.pair.state().spendTime() );
    out.safe_with_noise = breakdown.safe_with_noise;
    out.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    out.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
    out.target_abs_y = std::fabs( target.y );
    out.target_x_gain = target.x - carrier_pos.x;
    out.target_lane = gameAnalysisAttackLaneFromPos( target );
    out.expected_delta_dist_to_goal = carrier_dist - out.target_dist_to_goal;
    out.expected_delta_abs_y = carrier_abs_y - out.target_abs_y;
    out.is_forward = target.x > carrier_pos.x + 0.5;

    GameAnalysisKickDecisionRecord recv_info;
    gameAnalysisFillPassReceiver( wm, recv, target, recv_info );
    out.receiver_mark_dist = recv_info.receiver_nearest_opp_dist;

    if ( out.receiver_mark_dist < MARK_DIST_THRESHOLD )
    {
        return false;
    }

    const bool central_target = isCentralOrHalfLane( out.target_lane );
    if ( out.expected_delta_dist_to_goal <= 0.0 && ! central_target )
    {
        return false;
    }

    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    out.receiver_lane_central
        = ( tm && tm->unum() == recv && tm->pos().isValid()
            && isCentralOrHalfLane( gameAnalysisAttackLaneFromPos( tm->pos() ) ) );

    return true;
}

const char *
selectedRescoreClass( const char * selected_action,
                      const CooperativeAction & selected,
                      const double carrier_x )
{
    if ( std::strcmp( selected_action, "dribble" ) == 0 )
    {
        return "selected_dribble";
    }
    if ( std::strcmp( selected_action, "pass" ) != 0 )
    {
        return "selected_other";
    }
    const int recv = selected.targetPlayerUnum();
    if ( recv != 10 && recv != 11 )
    {
        return "selected_pass_not_10_11";
    }
    const rcsc::Vector2D target = selected.targetPoint();
    if ( target.isValid() && target.x < carrier_x + 0.5 )
    {
        return "selected_pass_backward";
    }
    const char * lane = gameAnalysisAttackLaneFromPos( target );
    if ( std::strcmp( lane, "wing" ) == 0 )
    {
        return "selected_pass_wing";
    }
    return "selected_pass_progressive_10_11";
}

bool
selectedNeedsRescore( const char * selected_class )
{
    return std::strcmp( selected_class, "selected_dribble" ) == 0
           || std::strcmp( selected_class, "selected_pass_not_10_11" ) == 0
           || std::strcmp( selected_class, "selected_pass_backward" ) == 0
           || std::strcmp( selected_class, "selected_pass_wing" ) == 0;
}

} // namespace

void
gameAnalysisLogWingSupportPassRescoreDryRun( const rcsc::WorldModel & wm,
                                             const char * selected_action,
                                             const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    const char * sel_str = selected_action ? selected_action : "";
    if ( std::strcmp( sel_str, "dribble" ) != 0
         && std::strcmp( sel_str, "pass" ) != 0
         && std::strcmp( sel_str, "hold" ) != 0 )
    {
        return;
    }

    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    const double carrier_abs_y = carrier_pos.absY();
    const CooperativeAction & selected_obj = graph.getFirstAction();
    const bool danger_enabled = graph.dangerEvaluationEnabled();

    const char * selected_class
        = selectedRescoreClass( sel_str, selected_obj, carrier_pos.x );
    if ( ! selectedNeedsRescore( selected_class ) )
    {
        return;
    }

    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       selected_obj );
    if ( ! selected_row )
    {
        return;
    }

    double selected_score = selected_row->evaluation;

    std::vector< PassRescoreRow > qualifying;
    qualifying.reserve( graph.firstStepCandidates().size() );

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        PassRescoreRow row;
        if ( buildPassRow( wm,
                           carrier_pos,
                           carrier_dist,
                           carrier_abs_y,
                           *it,
                           danger_enabled,
                           row ) )
        {
            qualifying.push_back( row );
        }
    }

    if ( qualifying.empty() )
    {
        return;
    }

    const PassRescoreRow * best = &qualifying[0];
    for ( std::vector< PassRescoreRow >::const_iterator it = qualifying.begin() + 1;
          it != qualifying.end();
          ++it )
    {
        if ( it->score > best->score )
        {
            best = &( *it );
        }
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_support_pass_rescore_dryrun" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "abs_y" ); writer.Double( carrier_abs_y );
    writer.Key( "lane" ); writer.String( "wing" );
    writer.Key( "selected_action" ); writer.String( sel_str );
    writer.Key( "selected_class" ); writer.String( selected_class );
    writer.Key( "selected_score" ); writer.Double( selected_score );
    if ( selected_obj.targetPoint().isValid() )
    {
        writeVec2( writer, "selected_target", selected_obj.targetPoint() );
        if ( selected_obj.category() == CooperativeAction::Pass )
        {
            writer.Key( "selected_receiver" ); writer.Int( selected_obj.targetPlayerUnum() );
        }
    }

    writer.Key( "qualifying_pass_count" );
    writer.Int( static_cast< int >( qualifying.size() ) );
    writer.Key( "best_rescore_pass" );
    writePassRow( writer, *best );

    writer.Key( "score_gap_before_bonus" );
    writer.Double( selected_score - best->score );

    writer.Key( "qualifying_passes" );
    writer.StartArray();
    for ( std::vector< PassRescoreRow >::const_iterator it = qualifying.begin();
          it != qualifying.end();
          ++it )
    {
        writePassRow( writer, *it );
    }
    writer.EndArray();

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
