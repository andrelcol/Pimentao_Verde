#ifndef GAME_ANALYSIS_LOGGER_H
#define GAME_ANALYSIS_LOGGER_H

#include <ctime>
#include <string>

namespace rcsc {
class WorldModel;
class Vector2D;
}

class GameAnalysisLogger {
public:
    static GameAnalysisLogger & i();

    bool enabled() const;

    void onCycle( const rcsc::WorldModel & wm );

    void flush();

    bool ensureMatchDirForPlayer( const rcsc::WorldModel & wm );

    bool appendPlayerShootLine( const rcsc::WorldModel & wm,
                                const char * json_line );

    bool appendPlayerDecisionLine( const rcsc::WorldModel & wm,
                                   const char * json_line );

    bool appendSupportAnalysisLine( const rcsc::WorldModel & wm,
                                    const char * json_line );

    bool appendProgressionAnalysisLine( const char * json_line );

    void writePreSupportU10SharedState( const rcsc::WorldModel & wm,
                                        bool active,
                                        int anchor_cycle,
                                        const rcsc::Vector2D & target,
                                        bool reached,
                                        int cycles_to_reach,
                                        unsigned logged_followup_horizons = 0,
                                        int p9_carrier_cycle = -1,
                                        bool handoff_extended = false );

    bool readPreSupportU10SharedState( const rcsc::WorldModel & wm,
                                       bool & active,
                                       int & anchor_cycle,
                                       rcsc::Vector2D & target,
                                       bool & reached,
                                       int & cycles_to_reach,
                                       unsigned & logged_followup_horizons,
                                       int & p9_carrier_cycle,
                                       bool & handoff_extended );

    void updatePreSupportU10FollowupHorizons( const rcsc::WorldModel & wm,
                                              unsigned logged_followup_horizons );

    void writeU11ShortEscapeSharedState( const rcsc::WorldModel & wm,
                                         bool active,
                                         int anchor_cycle,
                                         const rcsc::Vector2D & target,
                                         bool reached,
                                         int cycles_to_reach,
                                         unsigned logged_followup_horizons = 0,
                                         int p9_carrier_cycle = -1,
                                         bool handoff_extended = false );

    bool readU11ShortEscapeSharedState( const rcsc::WorldModel & wm,
                                        bool & active,
                                        int & anchor_cycle,
                                        rcsc::Vector2D & target,
                                        bool & reached,
                                        int & cycles_to_reach,
                                        unsigned & logged_followup_horizons,
                                        int & p9_carrier_cycle,
                                        bool & handoff_extended );

    void updateU11ShortEscapeFollowupHorizons( const rcsc::WorldModel & wm,
                                               unsigned logged_followup_horizons );

private:
    GameAnalysisLogger();
    GameAnalysisLogger( const GameAnalysisLogger & );
    GameAnalysisLogger & operator=( const GameAnalysisLogger & );

    bool ensureMatchDir( const rcsc::WorldModel & wm );
    bool tryAttachExistingMatchDir( const rcsc::WorldModel & wm );
    bool createMatchDir( const rcsc::WorldModel & wm );
    void writeMatchMeta( const rcsc::WorldModel & wm );
    void writeMatchMetaUpdate( const rcsc::WorldModel & wm );
    void writeCycleSnapshot( const rcsc::WorldModel & wm );
    void writeOffensiveSupportSnapshot( const rcsc::WorldModel & wm );
    void writeSystemEvent( const rcsc::WorldModel & wm,
                           const char * event_type );

    bool appendJsonLine( const char * filename, const char * json_line );

    bool M_enabled;
    bool M_match_ready;
    bool M_meta_written;
    bool M_opponent_update_written;
    int M_last_play_mode_type;
    int M_last_snapshot_cycle;
    int M_snapshot_interval;
    std::time_t M_match_start_unix;
    std::string M_match_start_iso;
    std::string M_logged_opponent;
    std::string M_match_dir;
};

#endif
