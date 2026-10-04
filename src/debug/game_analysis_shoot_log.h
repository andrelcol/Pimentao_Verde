#ifndef GAME_ANALYSIS_SHOOT_LOG_H
#define GAME_ANALYSIS_SHOOT_LOG_H

#include "game_analysis_shoot_generator_diag.h"
#include "smart_shoot_evaluator.h"
#include "shoot_generator.h"

namespace rcsc {
class WorldModel;
}

class GameAnalysisShootLog {
public:
    static bool ready( const rcsc::WorldModel & wm );

    static void logDoShootInvoked( const rcsc::WorldModel & wm );

    static void logDoShootThresholdTry( const rcsc::WorldModel & wm,
                                        const double threshold,
                                        const bool success );

    static void logDoShootSuccess( const rcsc::WorldModel & wm,
                                   const double threshold );

    static void logDoShootAllFailed( const rcsc::WorldModel & wm );

    static void logSmartShootPath( const rcsc::WorldModel & wm,
                                   const bool smart_shoot_enabled,
                                   const bool course_valid,
                                   const char * fallback_reason,
                                   const bool kick_success );

    static void logSmartShootEval( const rcsc::WorldModel & wm,
                                   const std::size_t num_courses,
                                   const SmartShootSelection & selection,
                                   const char * invalid_reason );

    static void logStrictShoot( const rcsc::WorldModel & wm,
                                const double opp_dist_thr,
                                const std::size_t num_courses,
                                const ShootGenerator::Course * best_course,
                                const bool empty_container,
                                const bool below_min_score,
                                const bool kick_executed );

    static void logShootGeneratorSummary( const rcsc::WorldModel & wm,
                                          const ShootGeneratorSummaryDiag & diag );
};

#endif
