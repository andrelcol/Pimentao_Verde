#include "game_analysis_wing_support_pass_target_audit.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../chain_action/simple_pass_checker.h"
#include "../sample_field_evaluator_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double MARK_DIST_OK = 5.0;
constexpr double REASONABLE_MARK = 3.0;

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

double
ballSpeedForPass( const double distance )
{
    double d = 0.0;
    double v = 1.3;
    while ( d < distance )
    {
        v /= rcsc::ServerParam::i().ballDecay();
        d += v;
    }
    return v;
}

rcsc::Vector2D
towardCenter( const rcsc::Vector2D & pos, const double amount )
{
    if ( std::fabs( pos.y ) < 0.1 )
    {
        return pos;
    }
    const double sign = ( pos.y > 0.0 ? -1.0 : 1.0 );
    return rcsc::Vector2D( pos.x, pos.y + sign * amount );
}

struct TargetAuditRow {
    const char * kind = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool target_valid_in_field = false;
    const char * target_lane = "unknown";
    double target_x = -1.0e10;
    double target_abs_y = -1.0e10;
    double target_dist_to_goal = -1.0e10;
    double predicted_ball_x = -1.0e10;
    double predicted_ball_abs_y = -1.0e10;
    double predicted_ball_dist_to_goal = -1.0e10;
    double expected_base_field_score = -1.0e10;
    double pass_distance = -1.0e10;
    double receiver_mark_dist = -1.0e10;
    double nearest_opp_to_target = -1.0e10;
    double nearest_opp_to_path = -1.0e10;
    double danger_eval = 0.0;
    bool simple_pass_check_ok = false;
    bool safe_with_noise_proxy = false;
    double intercept_margin_proxy = -1.0e10;
    bool offside_risk = false;
    double chain_score = -1.0e10;
    double base_field_score = -1.0e10;
    bool safe_with_noise = false;
    int normalized_intercept_margin = 0;
};

void
fillTargetAuditRow( const rcsc::WorldModel & wm,
                    const PredictState & base_state,
                    const rcsc::AbstractPlayerObject & holder,
                    const rcsc::AbstractPlayerObject & receiver,
                    const rcsc::Vector2D & target,
                    const char * kind,
                    const ActionChainFirstStepCandidate * real_candidate,
                    TargetAuditRow & row )
{
    row.kind = kind;
    row.target = target;
    const rcsc::ServerParam & sp = rcsc::ServerParam::i();
    row.target_valid_in_field
        = ( target.isValid()
            && target.absX() <= sp.pitchHalfLength()
            && target.absY() <= sp.pitchHalfWidth() );

    if ( ! row.target_valid_in_field )
    {
        return;
    }

    row.target_lane = gameAnalysisAttackLaneFromPos( target );
    row.target_x = target.x;
    row.target_abs_y = std::fabs( target.y );
    row.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
    row.predicted_ball_x = target.x;
    row.predicted_ball_abs_y = row.target_abs_y;
    row.predicted_ball_dist_to_goal = row.target_dist_to_goal;
    row.pass_distance = holder.pos().dist( target );

    GameAnalysisKickDecisionRecord recv_info;
    gameAnalysisFillPassReceiver( wm, receiver.unum(), target, recv_info );
    row.receiver_mark_dist = recv_info.receiver_nearest_opp_dist;
    row.nearest_opp_to_target = gameAnalysisNearestOpponentDist( wm, target );
    row.nearest_opp_to_path
        = gameAnalysisNearestOpponentDistToSegment( wm, holder.pos(), target );
    row.danger_eval = gameAnalysisDangerEvalForTarget( wm, target );

    const double ball_speed = ballSpeedForPass( row.pass_distance );
    const SimplePassChecker pass_check;
    row.simple_pass_check_ok
        = pass_check( base_state, holder, receiver, target, ball_speed );

    const double offside_line = wm.offsideLineX();
    row.offside_risk = ( target.x > offside_line + 0.5 );

    row.intercept_margin_proxy
        = ( row.nearest_opp_to_path >= 0.0 ? row.nearest_opp_to_path - 1.5 : -1.0 );

    row.safe_with_noise_proxy
        = ( row.simple_pass_check_ok
            && row.receiver_mark_dist >= MARK_DIST_OK
            && row.nearest_opp_to_path >= 3.0
            && ! row.offside_risk
            && row.danger_eval <= 0.0 );

    PredictState post_state( base_state,
                             2,
                             receiver.unum(),
                             target );
    SampleFieldEvaluatorComponents ev;
    sampleFieldEvaluatorDecompose( post_state, wm, ev );
    row.expected_base_field_score = ev.raw_total;

    if ( real_candidate )
    {
        const CooperativeAction & action = real_candidate->pair.action();
        row.chain_score = real_candidate->evaluation;
        row.base_field_score
            = gameAnalysisBuildCandidateScoreBreakdown(
                  wm,
                  real_candidate->pair,
                  false ).field.total;
        row.safe_with_noise = action.safeWithNoise();
        row.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    }
}

void
writeTargetRow( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                const TargetAuditRow & row,
                const bool is_generated )
{
    writer.StartObject();
    writer.Key( "kind" ); writer.String( row.kind );
    writer.Key( "is_generated" ); writer.Bool( is_generated );
    if ( row.target.isValid() )
    {
        writeVec2( writer, "target", row.target );
    }
    writer.Key( "target_valid_in_field" ); writer.Bool( row.target_valid_in_field );
    if ( row.target_valid_in_field )
    {
        writer.Key( "target_lane" ); writer.String( row.target_lane );
        writer.Key( "target_x" ); writer.Double( row.target_x );
        writer.Key( "target_abs_y" ); writer.Double( row.target_abs_y );
        writer.Key( "target_dist_to_goal" ); writer.Double( row.target_dist_to_goal );
        writeVec2( writer, "predicted_ball_pos", row.target );
        writer.Key( "predicted_ball_x" ); writer.Double( row.predicted_ball_x );
        writer.Key( "predicted_ball_abs_y" ); writer.Double( row.predicted_ball_abs_y );
        writer.Key( "predicted_ball_dist_to_goal" );
        writer.Double( row.predicted_ball_dist_to_goal );
        writer.Key( "expected_base_field_score" );
        writer.Double( row.expected_base_field_score );
        writer.Key( "pass_distance" ); writer.Double( row.pass_distance );
        writer.Key( "receiver_mark_dist" ); writer.Double( row.receiver_mark_dist );
        writer.Key( "nearest_opp_to_target" ); writer.Double( row.nearest_opp_to_target );
        writer.Key( "nearest_opp_to_path" ); writer.Double( row.nearest_opp_to_path );
        writer.Key( "danger_eval" ); writer.Double( row.danger_eval );
        writer.Key( "simple_pass_check_ok" ); writer.Bool( row.simple_pass_check_ok );
        writer.Key( "safe_with_noise_proxy" ); writer.Bool( row.safe_with_noise_proxy );
        writer.Key( "intercept_margin_proxy" ); writer.Double( row.intercept_margin_proxy );
        writer.Key( "offside_risk" ); writer.Bool( row.offside_risk );
        if ( is_generated )
        {
            writer.Key( "score" ); writer.Double( row.chain_score );
            writer.Key( "base_field_score" ); writer.Double( row.base_field_score );
            writer.Key( "safe_with_noise" ); writer.Bool( row.safe_with_noise );
            writer.Key( "normalized_intercept_margin" );
            writer.Int( row.normalized_intercept_margin );
        }
    }
    writer.EndObject();
}

void
buildAlternativeTargets( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & carrier_pos,
                         const rcsc::Vector2D & receiver_pos,
                         std::vector< std::pair< const char *, rcsc::Vector2D > > & out )
{
    out.clear();
    out.push_back( std::make_pair( "receiver_current", receiver_pos ) );
    out.push_back( std::make_pair( "receiver_plus_2m_forward",
                                   rcsc::Vector2D( receiver_pos.x + 2.0, receiver_pos.y ) ) );
    out.push_back( std::make_pair( "receiver_plus_4m_forward",
                                   rcsc::Vector2D( receiver_pos.x + 4.0, receiver_pos.y ) ) );
    out.push_back( std::make_pair( "receiver_plus_2m_center",
                                   towardCenter( receiver_pos, 2.0 ) ) );
    out.push_back( std::make_pair( "receiver_plus_4m_center",
                                   towardCenter( receiver_pos, 4.0 ) ) );
    out.push_back( std::make_pair( "receiver_plus_2m_diag_forward_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x + 2.0,
                                                                 receiver_pos.y ),
                                                 2.0 ) ) );
    out.push_back( std::make_pair( "receiver_plus_4m_diag_forward_center",
                                   towardCenter( rcsc::Vector2D( receiver_pos.x + 4.0,
                                                                 receiver_pos.y ),
                                                 4.0 ) ) );

    const double half_y = ( carrier_pos.y > 0.0 ? 15.0 : -15.0 );
    out.push_back( std::make_pair( "half_space_ahead_of_9",
                                   rcsc::Vector2D( carrier_pos.x + 5.0, half_y ) ) );

    const double mid_x = ( carrier_pos.x + wm.ourDefenseLineX() ) * 0.5;
    out.push_back( std::make_pair( "between_9_and_defense_line",
                                   rcsc::Vector2D( mid_x, towardCenter( receiver_pos, 2.0 ).y ) ) );
}

const char *
classifyAudit( const TargetAuditRow * best_generated,
               const TargetAuditRow * best_alt_by_base,
               const TargetAuditRow * best_alt_safe,
               const double receiver_mark_dist,
               const bool receiver_in_good_position )
{
    if ( receiver_mark_dist >= 0.0 && receiver_mark_dist < REASONABLE_MARK )
    {
        return "receiver_too_marked";
    }
    if ( ! receiver_in_good_position
         && ( ! best_generated || ! best_generated->target_valid_in_field ) )
    {
        return "receiver_position_not_good_enough";
    }
    if ( ! best_generated || ! best_generated->target_valid_in_field )
    {
        if ( ! best_alt_by_base || ! best_alt_by_base->target_valid_in_field )
        {
            return "no_better_target";
        }
        if ( best_alt_safe
             && best_alt_safe->target_valid_in_field
             && best_alt_safe->safe_with_noise_proxy )
        {
            return "better_target_exists_and_safe";
        }
        if ( ! best_alt_by_base->simple_pass_check_ok
             && best_alt_by_base->nearest_opp_to_path >= 0.0
             && best_alt_by_base->nearest_opp_to_path < 2.5 )
        {
            return "path_blocked";
        }
        return "better_target_exists_but_unsafe";
    }

    const double gen_base = best_generated->expected_base_field_score;

    if ( ! best_alt_by_base || ! best_alt_by_base->target_valid_in_field )
    {
        return "no_better_target";
    }

    if ( best_alt_by_base->expected_base_field_score <= gen_base + 0.25 )
    {
        return "generated_target_already_best";
    }

    if ( best_alt_safe
         && best_alt_safe->target_valid_in_field
         && best_alt_safe->safe_with_noise_proxy
         && best_alt_safe->expected_base_field_score > gen_base + 0.25 )
    {
        return "better_target_exists_and_safe";
    }

    if ( ! best_alt_by_base->simple_pass_check_ok
         && best_alt_by_base->nearest_opp_to_path >= 0.0
         && best_alt_by_base->nearest_opp_to_path < 2.5 )
    {
        return "path_blocked";
    }

    return "better_target_exists_but_unsafe";
}

} // namespace

void
gameAnalysisLogWingSupportPassTargetAudit( const rcsc::WorldModel & wm,
                                          const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    const PredictState base_state( wm );
    const rcsc::AbstractPlayerObject & holder = wm.self();

    bool any_receiver = false;
    for ( int recv = 10; recv <= 11; ++recv )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
        if ( tm && tm->unum() == recv && tm->pos().isValid() )
        {
            any_receiver = true;
            break;
        }
    }
    if ( ! any_receiver )
    {
        return;
    }

    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_support_pass_target_audit" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "carrier_dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "carrier_abs_y" ); writer.Double( carrier_pos.absY() );
    writer.Key( "lane" ); writer.String( "wing" );
    writeVec2( writer, "carrier_pos", carrier_pos );

    writer.Key( "receivers" );
    writer.StartArray();

    for ( int recv_unum = 10; recv_unum <= 11; ++recv_unum )
    {
        const rcsc::AbstractPlayerObject * receiver = wm.ourPlayer( recv_unum );
        if ( ! receiver || receiver->unum() != recv_unum || ! receiver->pos().isValid() )
        {
            continue;
        }

        GameAnalysisKickDecisionRecord recv_info;
        gameAnalysisFillPassReceiver( wm, recv_unum, receiver->pos(), recv_info );
        if ( recv_info.receiver_nearest_opp_dist >= 0.0
             && recv_info.receiver_nearest_opp_dist < REASONABLE_MARK )
        {
            continue;
        }

        std::vector< const ActionChainFirstStepCandidate * > real_passes;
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
            if ( action.targetPlayerUnum() != recv_unum )
            {
                continue;
            }
            real_passes.push_back( &( *it ) );
        }

        const bool receiver_in_good_position
            = ( recv_info.receiver_nearest_opp_dist < 0.0
                || recv_info.receiver_nearest_opp_dist >= REASONABLE_MARK )
              && receiver->pos().x > carrier_pos.x - 1.0;

        writer.StartObject();
        writer.Key( "receiver_unum" ); writer.Int( recv_unum );
        writeVec2( writer, "receiver_pos", receiver->pos() );
        writer.Key( "receiver_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( receiver->pos() ) );
        writer.Key( "receiver_mark_dist" );
        writer.Double( recv_info.receiver_nearest_opp_dist );
        writer.Key( "receiver_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, receiver->pos() ) );

        writer.Key( "generated_pass_count" );
        writer.Int( static_cast< int >( real_passes.size() ) );
        writer.Key( "has_generated_pass" );
        writer.Bool( ! real_passes.empty() );

        const ActionChainFirstStepCandidate * best_gen_cand = 0;
        TargetAuditRow best_gen_row;
        for ( std::vector< const ActionChainFirstStepCandidate * >::const_iterator
                  pit = real_passes.begin();
              pit != real_passes.end();
              ++pit )
        {
            const CooperativeAction & action = ( *pit )->pair.action();
            TargetAuditRow row;
            fillTargetAuditRow( wm,
                                base_state,
                                holder,
                                *receiver,
                                action.targetPoint(),
                                passTypeFromDescription( action.description() ),
                                *pit,
                                row );
            if ( ! best_gen_cand
                 || ( *pit )->evaluation > best_gen_cand->evaluation )
            {
                best_gen_cand = *pit;
                best_gen_row = row;
                best_gen_row.kind = passTypeFromDescription( action.description() );
            }
        }
        writer.Key( "best_generated_pass" );
        if ( best_gen_cand )
        {
            writeTargetRow( writer, best_gen_row, true );
        }
        else
        {
            writer.Null();
        }

        std::vector< std::pair< const char *, rcsc::Vector2D > > alt_specs;
        buildAlternativeTargets( wm, carrier_pos, receiver->pos(), alt_specs );

        writer.Key( "alternative_targets" );
        writer.StartArray();
        TargetAuditRow best_alt_row;
        TargetAuditRow best_alt_safe_row;
        const TargetAuditRow * best_alt_ptr = 0;
        const TargetAuditRow * best_alt_safe_ptr = 0;
        for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
                  ait = alt_specs.begin();
              ait != alt_specs.end();
              ++ait )
        {
            TargetAuditRow row;
            fillTargetAuditRow( wm,
                                base_state,
                                holder,
                                *receiver,
                                ait->second,
                                ait->first,
                                0,
                                row );
            writeTargetRow( writer, row, false );
            if ( row.target_valid_in_field
                 && row.expected_base_field_score > -1.0e8
                 && ( ! best_alt_ptr
                      || row.expected_base_field_score
                             > best_alt_row.expected_base_field_score ) )
            {
                best_alt_row = row;
                best_alt_ptr = &best_alt_row;
            }
            if ( row.target_valid_in_field
                 && row.safe_with_noise_proxy
                 && row.expected_base_field_score > -1.0e8
                 && ( ! best_alt_safe_ptr
                      || row.expected_base_field_score
                             > best_alt_safe_row.expected_base_field_score ) )
            {
                best_alt_safe_row = row;
                best_alt_safe_ptr = &best_alt_safe_row;
            }
        }
        writer.EndArray();

        const char * classification
            = classifyAudit( best_gen_cand ? &best_gen_row : 0,
                             best_alt_ptr,
                             best_alt_safe_ptr,
                             recv_info.receiver_nearest_opp_dist,
                             receiver_in_good_position );
        writer.Key( "classification" );
        writer.String( classification );

        if ( best_gen_cand && best_alt_ptr )
        {
            writer.Key( "base_field_gap_alt_minus_generated" );
            writer.Double( best_alt_row.expected_base_field_score
                           - best_gen_row.expected_base_field_score );
        }
        if ( best_alt_safe_ptr )
        {
            writer.Key( "best_safe_alt_kind" );
            writer.String( best_alt_safe_row.kind );
            writer.Key( "best_safe_alt_base_field" );
            writer.Double( best_alt_safe_row.expected_base_field_score );
        }

        writer.EndObject();
    }

    writer.EndArray();
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
