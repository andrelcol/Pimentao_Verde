#include "game_analysis_wing_progression_pass_support.h"

#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

#include <algorithm>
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

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point,
                        int * nearest_unum )
{
    double best = -1.0;
    int best_unum = -1;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 )
        {
            continue;
        }
        const double d = opp->pos().dist( point );
        if ( best < 0.0 || d < best )
        {
            best = d;
            best_unum = unum;
        }
    }
    if ( nearest_unum )
    {
        *nearest_unum = best_unum;
    }
    return best;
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

struct TeammateDiag {
    int unum = -1;
    bool exists = false;
    rcsc::Vector2D pos = rcsc::Vector2D::INVALIDATED;
    const char * lane = "unknown";
    double dist_to_goal = -1.0;
    bool ahead_of_9 = false;
    double x_gain_from_9 = -1.0e10;
    double y_gap_from_9 = -1.0e10;
    double mark_dist = -1.0;
    int nearest_opponent_unum = -1;
    double nearest_opponent_dist = -1.0;
    bool is_in_better_zone = false;
    bool is_reasonable_receiver = false;
    const char * classification = "unknown";
};

struct PassCandDiag {
    int receiver_unum = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    const char * pass_type = "unknown";
    double score = -1.0e10;
    bool safe_with_noise = false;
    const char * safe_with_noise_reason = "";
    int danger_eval = 0;
    int normalized_intercept_margin = 0;
    double receiver_mark_dist = -1.0;
    double target_x_gain = -1.0e10;
    double target_dist_to_goal = -1.0;
    const char * target_lane = "unknown";
    bool selected = false;
    bool safe_candidate = false;
    bool opp_can_intercept = false;
    bool opp_can_intercept_maybe = false;
    double pass_distance = -1.0;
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

} // namespace

void
gameAnalysisLogWingProgressionPassSupport( const rcsc::WorldModel & wm,
                                           const char * selected_action,
                                           const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const double self_dist = gameAnalysisDistToGoal( wm, self_pos );
    const CooperativeAction & selected = graph.getFirstAction();
    const double selected_score = graph.bestEvaluation();

    std::vector< PassCandDiag > all_passes;
    all_passes.reserve( graph.firstStepCandidates().size() );

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() != CooperativeAction::Pass )
        {
            continue;
        }
        PassCandDiag cand;
        cand.receiver_unum = action.targetPlayerUnum();
        cand.target = action.targetPoint();
        cand.pass_type = passTypeFromDescription( action.description() );
        cand.score = it->evaluation;
        cand.safe_with_noise = action.safeWithNoise();
        cand.safe_with_noise_reason = action.safeWithNoiseReason();
        cand.danger_eval = action.danger();
        cand.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
        cand.safe_candidate = action.safeWithNoise() && action.danger() <= 0;
        cand.opp_can_intercept = action.M_generator_opp_minus_ball_step < 2;
        cand.opp_can_intercept_maybe = action.M_generator_opp_minus_ball_step < 3;
        if ( cand.target.isValid() )
        {
            cand.target_x_gain = cand.target.x - self_pos.x;
            cand.target_dist_to_goal = gameAnalysisDistToGoal( wm, cand.target );
            cand.target_lane = gameAnalysisAttackLaneFromPos( cand.target );
            cand.pass_distance = ball_pos.dist( cand.target );
            GameAnalysisKickDecisionRecord recv;
            gameAnalysisFillPassReceiver( wm,
                                          cand.receiver_unum,
                                          cand.target,
                                          recv );
            cand.receiver_mark_dist = recv.receiver_nearest_opp_dist;
        }
        cand.selected = ( selected.category() == CooperativeAction::Pass
                          && selected.targetPlayerUnum() == cand.receiver_unum
                          && selected.targetPoint().dist( cand.target ) < 0.3 );
        all_passes.push_back( cand );
    }

    bool any_safe_forward_91011 = false;
    for ( std::vector< PassCandDiag >::const_iterator it = all_passes.begin();
          it != all_passes.end();
          ++it )
    {
        if ( ( it->receiver_unum == 10 || it->receiver_unum == 11 )
             && it->safe_with_noise && it->safe_candidate
             && it->target.isValid() && it->target.x > self_pos.x + 0.5 )
        {
            any_safe_forward_91011 = true;
            break;
        }
    }

    TeammateDiag teammates[2];
    for ( int i = 0; i < 2; ++i )
    {
        teammates[i].unum = ( i == 0 ? 10 : 11 );
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( teammates[i].unum );
        if ( tm && tm->unum() == teammates[i].unum && tm->pos().isValid() )
        {
            teammates[i].exists = true;
            teammates[i].pos = tm->pos();
            teammates[i].lane = gameAnalysisAttackLaneFromPos( tm->pos() );
            teammates[i].dist_to_goal = gameAnalysisDistToGoal( wm, tm->pos() );
            teammates[i].ahead_of_9 = tm->pos().x > self_pos.x + 0.5;
            teammates[i].x_gain_from_9 = tm->pos().x - self_pos.x;
            teammates[i].y_gap_from_9 = tm->pos().y - self_pos.y;
            teammates[i].mark_dist = nearestOpponentToPoint( wm,
                                                             tm->pos(),
                                                             &teammates[i].nearest_opponent_unum );
            teammates[i].nearest_opponent_dist = teammates[i].mark_dist;
            const bool central_lane
                = ( std::strcmp( teammates[i].lane, "center" ) == 0
                    || std::strcmp( teammates[i].lane, "half_space" ) == 0 );
            teammates[i].is_in_better_zone
                = ( teammates[i].dist_to_goal + 0.5 < self_dist
                    && central_lane
                    && teammates[i].ahead_of_9 );
            teammates[i].is_reasonable_receiver
                = ( teammates[i].is_in_better_zone
                    && teammates[i].mark_dist >= MARK_DIST_THRESHOLD
                    && teammates[i].x_gain_from_9 > -1.0 );
        }

        std::vector< PassCandDiag > pass_to_tm;
        for ( std::vector< PassCandDiag >::const_iterator pit = all_passes.begin();
              pit != all_passes.end();
              ++pit )
        {
            if ( pit->receiver_unum == teammates[i].unum )
            {
                pass_to_tm.push_back( *pit );
            }
        }

        if ( ! teammates[i].exists || ! teammates[i].is_in_better_zone )
        {
            teammates[i].classification = "receiver_not_available_positionally";
        }
        else if ( pass_to_tm.empty() )
        {
            teammates[i].classification = "receiver_available_but_no_pass_candidate";
        }
        else
        {
            const PassCandDiag * best_safe = 0;
            for ( std::vector< PassCandDiag >::const_iterator pit = pass_to_tm.begin();
                  pit != pass_to_tm.end();
                  ++pit )
            {
                if ( pit->safe_with_noise && pit->safe_candidate )
                {
                    if ( ! best_safe || pit->score > best_safe->score )
                    {
                        best_safe = &( *pit );
                    }
                }
            }
            if ( ! best_safe )
            {
                teammates[i].classification = "pass_candidate_exists_but_unsafe";
            }
            else if ( selected.category() == CooperativeAction::Pass
                      && selected.targetPlayerUnum() == teammates[i].unum
                      && selected.safeWithNoise() )
            {
                teammates[i].classification = "pass_candidate_exists_safe_and_selected";
            }
            else if ( selected_score > best_safe->score + 1.0e-6 )
            {
                teammates[i].classification = "pass_candidate_exists_safe_but_low_score";
            }
            else
            {
                teammates[i].classification = "pass_candidate_exists_safe_but_low_score";
            }
        }
    }

    const char * global_backward_flag = "";
    if ( selected.category() == CooperativeAction::Pass
         && any_safe_forward_91011
         && selected.targetPoint().isValid()
         && selected.targetPoint().x < self_pos.x + 0.5 )
    {
        global_backward_flag = "selected_backward_despite_safe_forward";
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_progression_pass_support" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "play_mode" ); writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "kickable" ); writer.Bool( true );
    writeVec2( writer, "self_pos", self_pos );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "dist_to_goal" ); writer.Double( self_dist );
    writer.Key( "abs_y" ); writer.Double( self_pos.absY() );
    writer.Key( "lane" ); writer.String( "wing" );
    writer.Key( "selected_action" ); writer.String( selected_action ? selected_action : "" );
    if ( selected.targetPoint().isValid() )
    {
        writeVec2( writer, "selected_target", selected.targetPoint() );
    }
    writer.Key( "selected_score" ); writer.Double( selected_score );
    if ( selected.category() == CooperativeAction::Pass )
    {
        writer.Key( "selected_receiver" ); writer.Int( selected.targetPlayerUnum() );
    }
    if ( global_backward_flag[0] != '\0' )
    {
        writer.Key( "global_classification" );
        writer.String( global_backward_flag );
    }

    if ( selected.category() == CooperativeAction::Dribble && selected.targetPoint().isValid() )
    {
        const rcsc::Vector2D & tgt = selected.targetPoint();
        writer.Key( "dribble" );
        writer.StartObject();
        writeVec2( writer, "target", tgt );
        writer.Key( "expected_dist_improvement" );
        writer.Double( self_dist - gameAnalysisDistToGoal( wm, tgt ) );
        writer.Key( "expected_abs_y_improvement" );
        writer.Double( self_pos.absY() - tgt.absY() );
        writer.EndObject();
    }

    writer.Key( "teammates" );
    writer.StartArray();
    for ( int i = 0; i < 2; ++i )
    {
        writer.StartObject();
        writer.Key( "unum" ); writer.Int( teammates[i].unum );
        writer.Key( "exists" ); writer.Bool( teammates[i].exists );
        if ( teammates[i].exists )
        {
            writeVec2( writer, "pos", teammates[i].pos );
            writer.Key( "lane" ); writer.String( teammates[i].lane );
            writer.Key( "dist_to_goal" ); writer.Double( teammates[i].dist_to_goal );
            writer.Key( "is_ahead_of_9" ); writer.Bool( teammates[i].ahead_of_9 );
            writer.Key( "x_gain_from_9" ); writer.Double( teammates[i].x_gain_from_9 );
            writer.Key( "y_gap_from_9" ); writer.Double( teammates[i].y_gap_from_9 );
            writer.Key( "mark_dist" ); writer.Double( teammates[i].mark_dist );
            writer.Key( "nearest_opponent_unum" ); writer.Int( teammates[i].nearest_opponent_unum );
            writer.Key( "nearest_opponent_dist" ); writer.Double( teammates[i].nearest_opponent_dist );
            writer.Key( "is_in_better_zone" ); writer.Bool( teammates[i].is_in_better_zone );
            writer.Key( "is_reasonable_receiver" ); writer.Bool( teammates[i].is_reasonable_receiver );
        }
        writer.Key( "classification" );
        writer.String( teammates[i].classification );
        writer.EndObject();
    }
    writer.EndArray();

    writer.Key( "pass_candidates" );
    writer.StartArray();
    for ( std::vector< PassCandDiag >::const_iterator it = all_passes.begin();
          it != all_passes.end();
          ++it )
    {
        if ( it->receiver_unum != 10 && it->receiver_unum != 11 )
        {
            continue;
        }
        writer.StartObject();
        writer.Key( "receiver_unum" ); writer.Int( it->receiver_unum );
        if ( it->target.isValid() )
        {
            writeVec2( writer, "target", it->target );
        }
        writer.Key( "pass_type" ); writer.String( it->pass_type );
        writer.Key( "score" ); writer.Double( it->score );
        writer.Key( "safe_with_noise" ); writer.Bool( it->safe_with_noise );
        if ( it->safe_with_noise_reason && it->safe_with_noise_reason[0] != '\0' )
        {
            writer.Key( "safe_with_noise_reason" ); writer.String( it->safe_with_noise_reason );
        }
        writer.Key( "danger_eval" ); writer.Int( it->danger_eval );
        writer.Key( "normalized_intercept_margin" ); writer.Int( it->normalized_intercept_margin );
        writer.Key( "receiver_mark_dist" ); writer.Double( it->receiver_mark_dist );
        writer.Key( "target_x_gain" ); writer.Double( it->target_x_gain );
        writer.Key( "target_dist_to_goal" ); writer.Double( it->target_dist_to_goal );
        writer.Key( "target_lane" ); writer.String( it->target_lane );
        writer.Key( "selected" ); writer.Bool( it->selected );
        writer.Key( "safe_candidate" ); writer.Bool( it->safe_candidate );
        writer.Key( "opp_can_intercept" ); writer.Bool( it->opp_can_intercept );
        writer.Key( "opp_can_intercept_maybe" ); writer.Bool( it->opp_can_intercept_maybe );
        writer.Key( "pass_distance" ); writer.Double( it->pass_distance );
        if ( ! it->safe_with_noise || ! it->safe_candidate )
        {
            writer.Key( "unsafe_reason" );
            writer.StartArray();
            if ( ! it->safe_with_noise )
            {
                writer.String( "safe_with_noise_false" );
            }
            if ( it->danger_eval > 0 )
            {
                writer.String( "danger_eval_positive" );
            }
            if ( it->normalized_intercept_margin < 2 )
            {
                writer.String( "low_intercept_margin" );
            }
            if ( it->receiver_mark_dist >= 0.0 && it->receiver_mark_dist < MARK_DIST_THRESHOLD )
            {
                writer.String( "receiver_marked_close" );
            }
            if ( it->opp_can_intercept )
            {
                writer.String( "opp_can_intercept" );
            }
            writer.EndArray();
        }
        writer.EndObject();
    }
    writer.EndArray();

    writer.Key( "pass_candidates_total_to_9_10_11" );
    writer.Int( static_cast< int >( all_passes.size() ) );

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
