#include "game_analysis_wing_support_pass_target_reject_audit.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../chain_action/simple_pass_checker_diagnostic.h"
#include "../chain_action/strict_check_pass_generator.h"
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

constexpr double REASONABLE_MARK = 3.0;
constexpr double BETTER_BASE_MARGIN = 0.25;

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

void
buildAuditAlternativeTargets( const rcsc::WorldModel & wm,
                              const rcsc::Vector2D & carrier_pos,
                              const rcsc::Vector2D & receiver_pos,
                              std::vector< std::pair< const char *, rcsc::Vector2D > > & out )
{
    out.clear();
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

int
countOpponentsNear( const rcsc::WorldModel & wm,
                    const rcsc::Vector2D & point,
                    const double radius )
{
    int count = 0;
    const double r2 = radius * radius;
    for ( rcsc::PlayerObject::Cont::const_iterator it = wm.opponentsFromSelf().begin(),
              end = wm.opponentsFromSelf().end();
          it != end;
          ++it )
    {
        if ( ( *it )->posCount() > 20 )
        {
            continue;
        }
        if ( ( *it )->pos().dist2( point ) < r2 )
        {
            ++count;
        }
    }
    return count;
}

const char *
primaryRejectReason( const SimplePassCheckDiag & simple,
                     const StrictCheckPassGenerator::DryRunResult & strict )
{
    if ( ! simple.field_valid && std::strcmp( simple.reject_reason, "invalid_field" ) == 0 )
    {
        return "invalid_field";
    }
    if ( simple.offside || std::strcmp( simple.reject_reason, "offside" ) == 0 )
    {
        return "offside";
    }
    if ( ! simple.pass_check_ok )
    {
        return simple.reject_reason;
    }
    if ( strict.strict_accepted && strict.safe_with_noise )
    {
        return "";
    }
    if ( strict.strict_reject_reason && strict.strict_reject_reason[0] != '\0' )
    {
        return strict.strict_reject_reason;
    }
    if ( ! strict.safe_with_noise && strict.safe_with_noise_reason
         && strict.safe_with_noise_reason[0] != '\0' )
    {
        return strict.safe_with_noise_reason;
    }
    return "unknown";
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
writeAltRejectRow( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                   const rcsc::WorldModel & wm,
                   const PredictState & base_state,
                   const rcsc::AbstractPlayerObject & holder,
                   const rcsc::AbstractPlayerObject & receiver,
                   const char * alt_kind,
                   const rcsc::Vector2D & target,
                   const double gen_base_score )
{
    const rcsc::ServerParam & sp = rcsc::ServerParam::i();
    const bool field_valid
        = ( target.isValid()
            && target.absX() <= sp.pitchHalfLength()
            && target.absY() <= sp.pitchHalfWidth() );

    const double pass_distance = holder.pos().dist( target );
    const double first_speed = ballSpeedForPass( pass_distance );
    const rcsc::AngleDeg pass_angle = ( target - holder.pos() ).th();

    SimplePassCheckDiag simple;
    simplePassCheckerDiagnose( base_state,
                               holder,
                               receiver,
                               target,
                               first_speed,
                               simple );

    StrictCheckPassGenerator::DryRunResult strict;
    StrictCheckPassGenerator::instance().dryRunReceivePoint( wm,
                                                             receiver.unum(),
                                                             target,
                                                             strict );

    PredictState post_state( base_state,
                             2,
                             receiver.unum(),
                             target );
    SampleFieldEvaluatorComponents ev;
    sampleFieldEvaluatorDecompose( post_state, wm, ev );

    GameAnalysisKickDecisionRecord recv_info;
    gameAnalysisFillPassReceiver( wm, receiver.unum(), target, recv_info );

    const double nearest_target = gameAnalysisNearestOpponentDist( wm, target );
    const double nearest_path
        = gameAnalysisNearestOpponentDistToSegment( wm, holder.pos(), target );
    const double danger = gameAnalysisDangerEvalForTarget( wm, target );
    const double offside_line = wm.offsideLineX();
    const bool offside = ( target.x > offside_line + 0.5 );

    const bool safe_proxy
        = ( simple.pass_check_ok
            && strict.strict_accepted
            && strict.safe_with_noise
            && recv_info.receiver_nearest_opp_dist >= 5.0
            && nearest_path >= 3.0
            && ! offside
            && danger <= 0.0 );

    const char * reject = primaryRejectReason( simple, strict );

    writer.StartObject();
    writer.Key( "alt_kind" ); writer.String( alt_kind );
    writeVec2( writer, "target", target );
    writer.Key( "target_lane" ); writer.String( gameAnalysisAttackLaneFromPos( target ) );
    writer.Key( "target_x" ); writer.Double( target.x );
    writer.Key( "target_abs_y" ); writer.Double( std::fabs( target.y ) );
    writer.Key( "target_dist_to_goal" ); writer.Double( gameAnalysisDistToGoal( wm, target ) );
    writer.Key( "expected_base_field_score" ); writer.Double( ev.raw_total );
    writer.Key( "base_gap_vs_generated" ); writer.Double( ev.raw_total - gen_base_score );
    writer.Key( "pass_distance" ); writer.Double( pass_distance );
    writer.Key( "pass_angle_deg" ); writer.Double( pass_angle.degree() );
    writeVec2( writer, "receiver_pos", receiver.pos() );
    writer.Key( "receiver_reach_step" ); writer.Int( strict.receiver_step );
    writer.Key( "ball_travel_step" ); writer.Int( strict.step );
    writer.Key( "first_speed_estimated" ); writer.Double( first_speed );
    writer.Key( "required_first_speed_min" ); writer.Double( strict.min_first_ball_speed );
    writer.Key( "max_first_speed" ); writer.Double( strict.max_first_ball_speed );
    writer.Key( "strict_first_ball_speed" ); writer.Double( strict.first_ball_speed );
    writer.Key( "nearest_opponent_to_target" ); writer.Double( nearest_target );
    writer.Key( "nearest_opponent_to_path" ); writer.Double( nearest_path );
    writer.Key( "opponent_count_near_target" );
    writer.Int( countOpponentsNear( wm, target, 5.0 ) );
    writer.Key( "opponent_count_near_path" );
    writer.Int( countOpponentsNear( wm, ( holder.pos() + target ) * 0.5, 6.0 ) );
    writer.Key( "offside" ); writer.Bool( offside );
    writer.Key( "field_valid" ); writer.Bool( field_valid );
    writer.Key( "pass_check_ok" ); writer.Bool( simple.pass_check_ok );
    writer.Key( "strict_accepted" ); writer.Bool( strict.strict_accepted );
    writer.Key( "found_in_generated_courses" ); writer.Bool( strict.found_in_generated_courses );
    writer.Key( "safe_with_noise_proxy" ); writer.Bool( safe_proxy );
    writer.Key( "danger_eval_proxy" ); writer.Double( danger );
    writer.Key( "intercept_margin_proxy" ); writer.Double( strict.safety_margin );
    writer.Key( "simple_reject_reason" ); writer.String( simple.reject_reason );
    writer.Key( "strict_reject_reason" ); writer.String( strict.strict_reject_reason );
    writer.Key( "reject_reason" ); writer.String( reject ? reject : "" );
    writer.Key( "pass_type_considered" ); writer.String( strict.pass_type_considered );
    writer.Key( "step" ); writer.Int( strict.step );
    writer.Key( "receiver_step" ); writer.Int( strict.receiver_step );
    writer.Key( "opponent_step" ); writer.Int( strict.opponent_step );
    writer.Key( "o_step" ); writer.Int( strict.o_step );
    writer.Key( "kick_count" ); writer.Int( strict.kick_count );
    writer.Key( "pass_speed" ); writer.Double( strict.pass_speed );
    writer.Key( "safety_margin" ); writer.Int( strict.safety_margin );
    writer.Key( "opp_dif_cycle" ); writer.Int( strict.opp_dif_cycle );
    writer.Key( "tm_dif_cycle" ); writer.Int( strict.tm_dif_cycle );
    writer.Key( "safe_with_noise" ); writer.Bool( strict.safe_with_noise );
    if ( strict.safe_with_noise_reason && strict.safe_with_noise_reason[0] != '\0' )
    {
        writer.Key( "safe_with_noise_reason" );
        writer.String( strict.safe_with_noise_reason );
    }
    writer.Key( "danger" ); writer.Int( strict.danger );
    writer.Key( "blocking_opponent_unum" ); writer.Int( strict.blocking_opponent_unum );
    writer.Key( "simple_pass_course_cone_deg" ); writer.Double( simple.pass_course_cone_deg );
    writer.Key( "simple_eval_threshold_deg" ); writer.Double( simple.eval_threshold_deg );
    writer.Key( "receiver_mark_dist" ); writer.Double( recv_info.receiver_nearest_opp_dist );
    writer.EndObject();
}

} // namespace

void
gameAnalysisLogWingSupportPassTargetRejectAudit( const rcsc::WorldModel & wm,
                                                 const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    StrictCheckPassGenerator::instance().generate( wm );

    const PredictState base_state( wm );
    const rcsc::AbstractPlayerObject & holder = wm.self();
    const rcsc::Vector2D carrier_pos = holder.pos();

    bool any_row = false;
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_support_pass_target_reject_audit" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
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

        const ActionChainFirstStepCandidate * best_gen = 0;
        double gen_base = -1.0e10;
        {
            PredictState recv_state( base_state, 2, recv_unum, receiver->pos() );
            SampleFieldEvaluatorComponents recv_ev;
            sampleFieldEvaluatorDecompose( recv_state, wm, recv_ev );
            gen_base = recv_ev.raw_total;
        }
        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
                  = graph.firstStepCandidates().begin();
              it != graph.firstStepCandidates().end();
              ++it )
        {
            const CooperativeAction & action = it->pair.action();
            if ( action.category() != CooperativeAction::Pass
                 || action.targetPlayerUnum() != recv_unum )
            {
                continue;
            }
            PredictState post( base_state, 2, recv_unum, action.targetPoint() );
            SampleFieldEvaluatorComponents ev;
            sampleFieldEvaluatorDecompose( post, wm, ev );
            if ( ! best_gen || ev.raw_total > gen_base )
            {
                best_gen = &( *it );
                gen_base = ev.raw_total;
            }
        }

        std::vector< std::pair< const char *, rcsc::Vector2D > > alt_specs;
        buildAuditAlternativeTargets( wm, carrier_pos, receiver->pos(), alt_specs );

        std::vector< std::pair< const char *, rcsc::Vector2D > > better_alts;
        for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
                  ait = alt_specs.begin();
              ait != alt_specs.end();
              ++ait )
        {
            const rcsc::Vector2D & target = ait->second;
            if ( ! target.isValid() )
            {
                continue;
            }
            PredictState post( base_state, 2, recv_unum, target );
            SampleFieldEvaluatorComponents ev;
            sampleFieldEvaluatorDecompose( post, wm, ev );
            if ( ev.raw_total <= gen_base + BETTER_BASE_MARGIN )
            {
                continue;
            }
            better_alts.push_back( *ait );
        }

        if ( better_alts.empty() )
        {
            continue;
        }

        any_row = true;
        writer.StartObject();
        writer.Key( "receiver_unum" ); writer.Int( recv_unum );
        writeVec2( writer, "receiver_pos", receiver->pos() );
        writer.Key( "receiver_mark_dist" );
        writer.Double( recv_info.receiver_nearest_opp_dist );

        writer.Key( "best_generated_pass" );
        if ( best_gen )
        {
            const CooperativeAction & action = best_gen->pair.action();
            StrictCheckPassGenerator::DryRunResult gen_strict;
            StrictCheckPassGenerator::instance().dryRunReceivePoint(
                wm,
                recv_unum,
                action.targetPoint(),
                gen_strict );

            writer.StartObject();
            writeVec2( writer, "target", action.targetPoint() );
            writer.Key( "pass_type" );
            writer.String( passTypeFromDescription( action.description() ) );
            writer.Key( "score" ); writer.Double( best_gen->evaluation );
            writer.Key( "target_x" ); writer.Double( action.targetPoint().x );
            writer.Key( "target_lane" );
            writer.String( gameAnalysisAttackLaneFromPos( action.targetPoint() ) );
            writer.Key( "target_dist_to_goal" );
            writer.Double( gameAnalysisDistToGoal( wm, action.targetPoint() ) );
            writer.Key( "safe_with_noise" ); writer.Bool( action.safeWithNoise() );
            writer.Key( "accepted" ); writer.Bool( true );
            writer.Key( "strict_accepted" ); writer.Bool( gen_strict.strict_accepted );
            writer.Key( "found_in_generated_courses" );
            writer.Bool( gen_strict.found_in_generated_courses );
            writer.Key( "receiver_step" ); writer.Int( gen_strict.receiver_step );
            writer.Key( "opponent_step" ); writer.Int( gen_strict.opponent_step );
            writer.Key( "o_step" ); writer.Int( gen_strict.o_step );
            writer.Key( "pass_speed" ); writer.Double( action.firstBallSpeed() );
            writer.Key( "step" ); writer.Int( gen_strict.step );
            writer.Key( "kick_count" ); writer.Int( gen_strict.kick_count );
            writer.Key( "safety_margin" ); writer.Int( gen_strict.safety_margin );
            writer.EndObject();
        }
        else
        {
            writer.Null();
        }

        writer.Key( "alternative_rejects" );
        writer.StartArray();
        for ( std::vector< std::pair< const char *, rcsc::Vector2D > >::const_iterator
                  ait = better_alts.begin();
              ait != better_alts.end();
              ++ait )
        {
            writeAltRejectRow( writer,
                               wm,
                               base_state,
                               holder,
                               *receiver,
                               ait->first,
                               ait->second,
                               gen_base );
        }
        writer.EndArray();
        writer.EndObject();
    }

    writer.EndArray();
    if ( ! any_row )
    {
        return;
    }

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
