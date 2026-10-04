#include "game_analysis_p9_explicit_wing_cut_in_log.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;

struct PendingFollow {
    int anchor_cycle = -1;
    double anchor_dist = -1.0;
    P9ExplicitWingCutInLogInput input;
    struct Snap {
        int cycle = -1;
        bool recorded = false;
        bool kept = false;
        bool lost = false;
        bool trap = false;
        bool stagnant = false;
        bool ball_wing = false;
        bool ball_center_hs = false;
        bool final_third = false;
        bool inside30 = false;
        bool shoot = false;
        bool p9_carrier = false;
    } horizons[NUM_HORIZONS];
};

std::vector< PendingFollow > s_pending;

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
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    w.Key( "x" ); w.Double( v.x );
    w.Key( "y" ); w.Double( v.y );
    w.EndObject();
}

const char *
categoryString( const CooperativeAction::ActionCategory cat )
{
    switch ( cat )
    {
    case CooperativeAction::Dribble: return "dribble";
    case CooperativeAction::Pass: return "pass";
    case CooperativeAction::Hold: return "hold";
    case CooperativeAction::Shoot: return "shoot";
    default: return "other";
    }
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & w,
              const char * key,
              const PendingFollow::Snap & s )
{
    w.Key( key );
    w.StartObject();
    w.Key( "cycle" ); w.Int( s.cycle );
    w.Key( "kept" ); w.Bool( s.kept );
    w.Key( "lost" ); w.Bool( s.lost );
    w.Key( "trap" ); w.Bool( s.trap );
    w.Key( "stagnant" ); w.Bool( s.stagnant );
    w.Key( "ball_wing" ); w.Bool( s.ball_wing );
    w.Key( "ball_half_space_center" ); w.Bool( s.ball_center_hs );
    w.Key( "final_third" ); w.Bool( s.final_third );
    w.Key( "inside30" ); w.Bool( s.inside30 );
    w.Key( "shoot" ); w.Bool( s.shoot );
    w.Key( "p9_still_carrier" ); w.Bool( s.p9_carrier );
    w.EndObject();
}

} // namespace

void
gameAnalysisLogP9ExplicitWingCutIn( const rcsc::WorldModel & wm,
                                    const P9ExplicitWingCutInLogInput & input )
{
    if ( ! diagReady( wm ) )
    {
        return;
    }

    const ChainActionSetting * cfg = Setting::i()->mChainAction;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_explicit_wing_cut_in_candidate_audit" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writeVec2( writer, "p9_pos", input.p9_pos );
    writeVec2( writer, "ball_pos", input.ball_pos );

    writer.Key( "feature_enabled" ); writer.Bool( input.feature_enabled );
    writer.Key( "trigger_matched" ); writer.Bool( input.trigger_matched );
    writer.Key( "trigger_skip_reason" );
    writer.String( input.trigger_skip_reason ? input.trigger_skip_reason : "" );

    writer.Key( "UseP9ExplicitWingCutInDribbleCandidates" );
    writer.Bool( cfg && cfg->mUseP9ExplicitWingCutInDribbleCandidates );

    writer.Key( "selected_before" );
    writer.String( categoryString( input.selected_before ) );
    writer.Key( "selected_after" );
    writer.String( categoryString( input.selected_after ) );

    writer.Key( "original_dribble_candidates_count" );
    writer.Int( input.original_dribble_candidates_count );
    writer.Key( "original_wing_candidates_count" );
    writer.Int( input.original_wing_candidates_count );
    writer.Key( "original_half_space_candidates_count" );
    writer.Int( input.original_half_space_candidates_count );
    writer.Key( "original_center_candidates_count" );
    writer.Int( input.original_center_candidates_count );
    writer.Key( "explicit_candidates_generated" );
    writer.Int( input.explicit_candidates_generated );
    writer.Key( "explicit_candidates_accepted" );
    writer.Int( input.explicit_candidates_accepted );
    writer.Key( "explicit_candidates_rejected" );
    writer.Int( input.explicit_candidates_rejected );

    writer.Key( "selected_is_explicit_cut_in" );
    writer.Bool( input.selected_is_explicit_cut_in );
    writer.Key( "selected_candidate_id" );
    writer.Int( input.selected_candidate_id );
    if ( input.selected_target.isValid() )
    {
        writeVec2( writer, "selected_target", input.selected_target );
    }
    writer.Key( "selected_lane" );
    writer.String( input.selected_lane );
    writer.Key( "selected_score" );
    writer.Double( input.selected_score );
    writer.Key( "selected_reduces_abs_y" );
    writer.Bool( input.selected_reduces_abs_y );
    writer.Key( "selected_abs_y_reduction" );
    writer.Double( input.selected_abs_y_reduction );
    writer.Key( "selected_forward_dx" );
    writer.Double( input.selected_forward_dx );
    writer.Key( "selected_safety_status" );
    writer.String( input.selected_safety_status ? input.selected_safety_status : "" );

    writer.Key( "target_points_tested" );
    writer.Int( input.target_points_tested );
    writer.Key( "courses_pushed" );
    writer.Int( input.courses_pushed );

    writer.Key( "explicit_candidates" );
    writer.StartArray();
    for ( std::vector< P9ExplicitWingCutInCandidateLog >::const_iterator it
              = input.candidates.begin();
          it != input.candidates.end();
          ++it )
    {
        writer.StartObject();
        writer.Key( "candidate_id" ); writer.Int( it->candidate_id );
        if ( it->target.isValid() )
        {
            writeVec2( writer, "target", it->target );
        }
        writer.Key( "dx" ); writer.Double( it->dx );
        writer.Key( "inward" ); writer.Double( it->inward );
        writer.Key( "lane" ); writer.String( it->lane );
        writer.Key( "abs_y_reduction" ); writer.Double( it->abs_y_reduction );
        writer.Key( "forward_dx" ); writer.Double( it->forward_dx );
        writer.Key( "safety_passed" ); writer.Bool( it->safety_passed );
        writer.Key( "reject_reason" ); writer.String( it->reject_reason );
        if ( it->evaluation > -1.0e9 )
        {
            writer.Key( "evaluation" ); writer.Double( it->evaluation );
        }
        if ( it->rank > 0 )
        {
            writer.Key( "rank" ); writer.Int( it->rank );
        }
        writer.Key( "selected" ); writer.Bool( it->selected );
        writer.EndObject();
    }
    writer.EndArray();

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
gameAnalysisRegisterP9ExplicitWingCutInFollowup( const rcsc::WorldModel & wm,
                                                 const P9ExplicitWingCutInLogInput & input )
{
    if ( ! input.trigger_matched )
    {
        return;
    }
    PendingFollow pf;
    pf.anchor_cycle = wm.time().cycle();
    pf.anchor_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
    pf.input = input;
    s_pending.push_back( pf );
}

void
gameAnalysisProcessP9ExplicitWingCutInFollowupImpl( const rcsc::WorldModel & wm )
{
    if ( s_pending.empty() || ! diagReady( wm ) )
    {
        return;
    }

    const int cycle = wm.time().cycle();

    for ( std::vector< PendingFollow >::iterator pf = s_pending.begin();
          pf != s_pending.end();
          ++pf )
    {
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            PendingFollow::Snap & snap = pf->horizons[i];
            if ( snap.recorded )
            {
                continue;
            }
            if ( cycle < pf->anchor_cycle + HORIZONS[i] )
            {
                continue;
            }
            snap.cycle = cycle;
            snap.recorded = true;

            const int carrier = wm.interceptTable().firstTeammate()
                                ? wm.interceptTable().firstTeammate()->unum()
                                : -1;
            snap.p9_carrier = ( carrier == 9 );
            snap.kept = snap.p9_carrier;
            snap.lost = ( carrier != 9 && carrier > 0 );

            const rcsc::Vector2D ball = wm.ball().pos();
            const char * lane = gameAnalysisAttackLaneFromPos( ball );
            snap.ball_wing = ( std::strcmp( lane, "wing" ) == 0 );
            snap.ball_center_hs
                = ( std::strcmp( lane, "center" ) == 0
                    || std::strcmp( lane, "half_space" ) == 0 );

            const double nd = gameAnalysisDistToGoal( wm, ball );
            snap.trap = snap.ball_wing && nd > pf->anchor_dist - 1.0 && HORIZONS[i] >= 3;
            snap.stagnant = std::fabs( nd - pf->anchor_dist ) < 1.0;
            snap.final_third = ( ball.x > 36.0 );
            snap.inside30 = ( nd <= 30.0 );
            snap.shoot = false;
        }

        bool all_done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! pf->horizons[i].recorded )
            {
                all_done = false;
                break;
            }
        }
        if ( ! all_done )
        {
            continue;
        }

        rapidjson::StringBuffer buffer;
        rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
        writer.StartObject();
        writer.Key( "type" );
        writer.String( "p9_explicit_wing_cut_in_candidate_audit" );
        writer.Key( "cycle" ); writer.Int( pf->anchor_cycle );
        writer.Key( "followup_complete" ); writer.Bool( true );
        writer.Key( "selected_is_explicit_cut_in" );
        writer.Bool( pf->input.selected_is_explicit_cut_in );
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            char key[32];
            std::snprintf( key, sizeof( key ), "followup_after_%d", HORIZONS[i] );
            writeHorizon( writer, key, pf->horizons[i] );
        }
        writer.EndObject();

        GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
        pf = s_pending.erase( pf ) - 1;
    }
}
