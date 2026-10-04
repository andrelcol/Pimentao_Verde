// -*-c++-*-

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "bhv_smart_shoot.h"

#include "../data_extractor/offensive_data_extractor.h"
#include "../setting.h"
#include "../debug/game_analysis_shoot_log.h"
#include "../debug/game_analysis_decision_log.h"
#include "bhv_strict_check_shoot.h"
#include "smart_shoot_evaluator.h"

#include <rcsc/player/player_agent.h>
#include <rcsc/common/logger.h>

using namespace rcsc;

/*-------------------------------------------------------------------*/
/*!

 */
bool
Bhv_SmartShoot::execute( PlayerAgent * agent )
{
    if ( ! Setting::i()->mChainAction
         || ! Setting::i()->mChainAction->mUseSmartShoot )
    {
        GameAnalysisShootLog::logSmartShootPath( agent->world(),
                                                 false,
                                                 false,
                                                 "smart_shoot_disabled",
                                                 false );
        return Bhv_StrictCheckShoot( opp_dist_thr ).execute( agent );
    }

    const WorldModel & wm
        = OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE
        ? agent->fullstateWorld()
        : agent->world();

    if ( ! wm.self().isKickable() )
    {
        std::cerr << __FILE__ << ": " << __LINE__
                  << " not ball kickable!"
                  << std::endl;
        dlog.addText( Logger::ACTION,
                      __FILE__":  not kickable" );
        return false;
    }

    const SmartShootSelection selection
        = SmartShootEvaluator::selectBest( wm, opp_dist_thr );

    if ( ! selection.valid )
    {
        dlog.addText( Logger::SHOOT,
                      __FILE__": invalid selection, fallback strict" );
        GameAnalysisShootLog::logSmartShootPath( wm,
                                                 true,
                                                 false,
                                                 "invalid_selection",
                                                 false );
        return Bhv_StrictCheckShoot( opp_dist_thr ).execute( agent );
    }

    if ( Bhv_StrictCheckShoot::executeKickForCourse( agent,
                                                     wm,
                                                     selection.course ) )
    {
        GameAnalysisShootLog::logSmartShootPath( wm,
                                                 true,
                                                 true,
                                                 "",
                                                 true );
        GameAnalysisKickDecisionRecord rec;
        rec.decision_path = "smart_shoot";
        rec.selected_action = "smart_shoot";
        rec.target_point = selection.course.target_point_;
        rec.target_point_valid = true;
        GameAnalysisDecisionLog::logKickDecision( wm, rec );
        return true;
    }

    dlog.addText( Logger::SHOOT,
                  __FILE__": kick failed, fallback strict" );
    GameAnalysisShootLog::logSmartShootPath( wm,
                                             true,
                                             true,
                                             "kick_failed",
                                             false );
    return Bhv_StrictCheckShoot( opp_dist_thr ).execute( agent );
}
