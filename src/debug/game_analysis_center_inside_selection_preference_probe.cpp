#include "game_analysis_center_inside_selection_preference_probe.h"

#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "game_analysis_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/center_inside_selection_preference.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>

namespace {

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    if ( ! v.isValid() )
    {
        return;
    }
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

void
writeScoreIfValid( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                   const char * key,
                   const double value )
{
    if ( value <= -1.0e9 + 1.0 )
    {
        return;
    }
    writer.Key( key );
    writer.Double( value );
}

} // namespace

void
gameAnalysisLogCenterInsideSelectionPreferenceProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    if ( ! diagReady( wm )
         || graph.getAllChain().empty()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn
         || ! graph.centerInsideSelectionPreferenceEvaluated() )
    {
        return;
    }

    const CenterInsideSelectionPreferenceState & st
        = graph.centerInsideSelectionPreference();
    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const char * carrier_lane = gameAnalysisAttackLaneFromPos( self_pos );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "center_inside_selection_preference_probe" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "play_mode" );
    writer.String( "play_on" );
    writeVec2( writer, "self_pos", self_pos );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "selected_action" );
    writer.String( selected_action ? selected_action : "" );
    writeVec2( writer, "selected_target", graph.getFirstAction().targetPoint() );
    writer.Key( "selected_receiver" );
    writer.Int( graph.getFirstAction().targetPlayerUnum() );
    writer.Key( "selected_eval" );
    writer.Double( graph.bestEvaluation() );
    writer.Key( "selected_progress_x" );
    writer.Double( st.selected_progress_x );
    writer.Key( "selected_original_type" );
    writer.String( st.selected_original_type );
    writeScoreIfValid( writer, "selected_original_score", st.selected_original_score );
    writer.Key( "selected_original_lane" );
    writer.String( st.selected_original_lane );
    writeVec2( writer, "selected_original_target", st.selected_original_target );
    writer.Key( "selected_original_receiver" );
    writer.Int( st.selected_original_receiver );
    writer.Key( "inside_rank" );
    writer.Int( st.override_candidate_rank );
    writer.Key( "inside_receiver" );
    writer.Int( st.override_candidate_receiver );
    writeVec2( writer, "inside_target", st.override_candidate_target );
    writer.Key( "inside_eval" );
    writer.Double( st.override_candidate_score );
    writer.Key( "inside_score_gap" );
    writer.Double( st.score_gap );
    writer.Key( "score_gap" );
    writer.Double( st.score_gap );
    writer.Key( "inside_quality" );
    writer.String( st.quality_class ? st.quality_class : "" );
    writer.Key( "quality_class" );
    writer.String( st.quality_class ? st.quality_class : "" );
    writer.Key( "inside_progress_x" );
    writer.Double( st.inside_progress_x );
    writer.Key( "inside_goal_distance_delta" );
    writer.Double( st.inside_goal_distance_delta );
    writer.Key( "inside_safe_with_noise" );
    writer.Bool( st.safe_with_noise );
    writer.Key( "safe_candidate" );
    writer.Bool( st.safe_candidate );
    writer.Key( "safe_with_noise" );
    writer.Bool( st.safe_with_noise );
    writer.Key( "receiver_mark_dist" );
    writer.Double( st.receiver_mark_dist );
    writer.Key( "lane" );
    writer.String( carrier_lane );
    writer.Key( "center_circulation" );
    writer.Bool( st.center_circulation );
    writer.Key( "would_override" );
    writer.Bool( st.would_override );
    writer.Key( "behavior_enabled" );
    writer.Bool( st.behavior_enabled );
    writer.Key( "override_applied" );
    writer.Bool( st.override_applied );
    writer.Key( "override_reason" );
    writer.String( st.override_reason ? st.override_reason : "" );
    writer.Key( "override_candidate_type" );
    writer.String( st.override_candidate_type );
    writeScoreIfValid( writer, "override_candidate_score", st.override_candidate_score );
    writer.Key( "override_candidate_rank" );
    writer.Int( st.override_candidate_rank );
    writer.Key( "override_candidate_receiver" );
    writer.Int( st.override_candidate_receiver );
    writer.Key( "override_candidate_lane" );
    writer.String( st.override_candidate_lane );
    writeVec2( writer, "override_candidate_target", st.override_candidate_target );
    writer.Key( "reject_reason" );
    writer.String( st.reject_reason ? st.reject_reason : "" );
    writer.Key( "log_only" );
    writer.Bool( ! st.behavior_enabled );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
