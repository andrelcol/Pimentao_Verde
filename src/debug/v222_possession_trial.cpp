// -*-c++-*-
/*!
  \file v222_possession_trial.cpp
  \brief Possession-randomized trial: flocked ledger + state machine.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "v222_possession_trial.h"

#include "game_analysis_logger.h"
#include "setting.h"

#include <rcsc/common/logger.h>

#include "rapidjson/document.h"
#include "rapidjson/stringbuffer.h"
#include "rapidjson/writer.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <vector>

namespace V222PossessionTrial {

namespace {

constexpr int EXPECTED_SEED = 20260928;
constexpr int EXPECTED_SEQ_LEN = 128;
constexpr int OUTCOME_WINDOW = 15;
constexpr int WASHOUT = 15;
constexpr double POSS_DIST = 2.5;
constexpr double POSS_END_DIST = 4.0;
constexpr int FLICKER_GAP = 2;
constexpr const char * EXPECTED_PLAN_SHA256 =
    "492595f35f598929206bd9ad565f6e2095f51e4f3130ad1049fa7a6d49e2f437";

struct Runtime
{
    bool loaded = false;
    bool fail_closed = false;
    std::string fail_reason;
    std::vector< std::string > sequence;
    std::string plan_path;
    std::string ledger_dir;
    std::string run_id;
    std::string match_id;
    std::string block_id;
    std::string plan_sha256;

    State state = State::Idle;
    int poss_start_cycle = -1;
    std::string possession_id;
    bool enrolled = false;
    int trial_index = -1;
    std::string assigned_arm;
    std::string trial_id;
    int eligible_cycle = -1;
    int runner_unum = -1;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int outcome_end = -1;
    int washout_end = -1;
    int possession_end = -1;
    int last_in_poss = -1;
    bool censored = false;
    std::string actual_action = "PENDING";
    std::string compliance = "PENDING";
};

Runtime &
rt()
{
    static Runtime R;
    return R;
}

std::string
envOrSettingPath( const char * env_key, const std::string & setting_val )
{
    const char * e = std::getenv( env_key );
    if ( e && e[0] != '\0' )
    {
        return std::string( e );
    }
    return setting_val;
}

std::string
sha1_16( const std::string & s )
{
    // Lightweight non-crypto id mixer sufficient for deterministic possession_id
    // matching protocol formula requires sha1 — use a portable FNV-ish fallback
    // ONLY if we also log the formula inputs. Protocol requires sha1[:16].
    // Implement minimal SHA-1.
    // (Public-domain compact SHA-1)
    auto rol = []( uint32_t v, uint32_t n ) { return ( v << n ) | ( v >> ( 32 - n ) ); };
    uint32_t h0 = 0x67452301, h1 = 0xEFCDAB89, h2 = 0x98BADCFE, h3 = 0x10325476, h4 = 0xC3D2E1F0;
    std::vector< uint8_t > data( s.begin(), s.end() );
    uint64_t bitlen = static_cast< uint64_t >( data.size() ) * 8ULL;
    data.push_back( 0x80 );
    while ( ( data.size() % 64 ) != 56 )
    {
        data.push_back( 0 );
    }
    for ( int i = 7; i >= 0; --i )
    {
        data.push_back( static_cast< uint8_t >( ( bitlen >> ( i * 8 ) ) & 0xff ) );
    }
    for ( size_t chunk = 0; chunk < data.size(); chunk += 64 )
    {
        uint32_t w[80];
        for ( int i = 0; i < 16; ++i )
        {
            w[i] = ( data[chunk + i * 4] << 24 ) | ( data[chunk + i * 4 + 1] << 16 )
                   | ( data[chunk + i * 4 + 2] << 8 ) | ( data[chunk + i * 4 + 3] );
        }
        for ( int i = 16; i < 80; ++i )
        {
            w[i] = rol( w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1 );
        }
        uint32_t a = h0, b = h1, c = h2, d = h3, e = h4;
        for ( int i = 0; i < 80; ++i )
        {
            uint32_t f, k;
            if ( i < 20 )
            {
                f = ( b & c ) | ( ( ~b ) & d );
                k = 0x5A827999;
            }
            else if ( i < 40 )
            {
                f = b ^ c ^ d;
                k = 0x6ED9EBA1;
            }
            else if ( i < 60 )
            {
                f = ( b & c ) | ( b & d ) | ( c & d );
                k = 0x8F1BBCDC;
            }
            else
            {
                f = b ^ c ^ d;
                k = 0xCA62C1D6;
            }
            uint32_t temp = rol( a, 5 ) + f + e + k + w[i];
            e = d;
            d = c;
            c = rol( b, 30 );
            b = a;
            a = temp;
        }
        h0 += a;
        h1 += b;
        h2 += c;
        h3 += d;
        h4 += e;
    }
    char buf[41];
    std::snprintf( buf, sizeof( buf ), "%08x%08x%08x%08x%08x", h0, h1, h2, h3, h4 );
    return std::string( buf, 16 );
}

std::string
makePossessionId( const std::string & run_id,
                  const std::string & match_id,
                  int start_cycle )
{
    std::ostringstream oss;
    oss << run_id << '|' << match_id << '|' << start_cycle << "|carrier=9";
    return sha1_16( oss.str() );
}

bool
loadPlanLocked( Runtime & R )
{
    if ( R.loaded && ! R.sequence.empty() )
    {
        return true;
    }
    std::ifstream in( R.plan_path.c_str() );
    if ( ! in )
    {
        R.fail_closed = true;
        R.fail_reason = "plan_missing";
        return false;
    }
    std::stringstream ss;
    ss << in.rdbuf();
    rapidjson::Document doc;
    doc.Parse( ss.str().c_str() );
    if ( doc.HasParseError() || ! doc.IsObject() )
    {
        R.fail_closed = true;
        R.fail_reason = "plan_parse_error";
        return false;
    }
    if ( ! doc.HasMember( "experiment_seed" ) || doc["experiment_seed"].GetInt() != EXPECTED_SEED )
    {
        R.fail_closed = true;
        R.fail_reason = "seed_diverge";
        return false;
    }
    if ( ! doc.HasMember( "global_sequence" ) || ! doc["global_sequence"].IsArray() )
    {
        R.fail_closed = true;
        R.fail_reason = "sequence_missing";
        return false;
    }
    const auto & arr = doc["global_sequence"];
    if ( static_cast< int >( arr.Size() ) != EXPECTED_SEQ_LEN )
    {
        R.fail_closed = true;
        R.fail_reason = "sequence_length_diverge";
        return false;
    }
    R.sequence.clear();
    for ( rapidjson::SizeType i = 0; i < arr.Size(); ++i )
    {
        const char * a = arr[i].GetString();
        if ( std::strcmp( a, "TREATMENT_APPLY" ) != 0
             && std::strcmp( a, "CONTROL_SHADOW" ) != 0 )
        {
            R.fail_closed = true;
            R.fail_reason = "unknown_arm";
            return false;
        }
        R.sequence.push_back( a );
    }
    R.loaded = true;
    return true;
}

class FileLock
{
public:
    explicit FileLock( const std::string & path )
        : fd_( -1 )
    {
        fd_ = ::open( path.c_str(), O_RDWR | O_CREAT, 0644 );
        if ( fd_ >= 0 )
        {
            if ( ::flock( fd_, LOCK_EX ) != 0 )
            {
                ::close( fd_ );
                fd_ = -1;
            }
        }
    }
    ~FileLock()
    {
        if ( fd_ >= 0 )
        {
            ::flock( fd_, LOCK_UN );
            ::close( fd_ );
        }
    }
    bool ok() const { return fd_ >= 0; }

private:
    int fd_;
};

bool
appendLineFsync( const std::string & path, const std::string & line )
{
    FILE * fp = std::fopen( path.c_str(), "a" );
    if ( ! fp )
    {
        return false;
    }
    std::fwrite( line.data(), 1, line.size(), fp );
    std::fwrite( "\n", 1, 1, fp );
    std::fflush( fp );
    ::fsync( fileno( fp ) );
    std::fclose( fp );
    return true;
}

bool
atomicWrite( const std::string & path, const std::string & content )
{
    const std::string tmp = path + ".tmp";
    FILE * fp = std::fopen( tmp.c_str(), "w" );
    if ( ! fp )
    {
        return false;
    }
    std::fwrite( content.data(), 1, content.size(), fp );
    std::fflush( fp );
    ::fsync( fileno( fp ) );
    std::fclose( fp );
    if ( ::rename( tmp.c_str(), path.c_str() ) != 0 )
    {
        return false;
    }
    return true;
}

int
recoverNextIndex( const std::string & events_path )
{
    std::ifstream in( events_path.c_str() );
    if ( ! in )
    {
        return 0;
    }
    int max_idx = -1;
    std::string line;
    while ( std::getline( in, line ) )
    {
        if ( line.find( "\"ENROLLED\"" ) == std::string::npos )
        {
            continue;
        }
        rapidjson::Document doc;
        doc.Parse( line.c_str() );
        if ( doc.HasParseError() || ! doc.IsObject() )
        {
            continue;
        }
        if ( doc.HasMember( "state" ) && std::strcmp( doc["state"].GetString(), "ENROLLED" ) == 0
             && doc.HasMember( "trial_index" ) )
        {
            const int idx = doc["trial_index"].GetInt();
            if ( idx > max_idx )
            {
                max_idx = idx;
            }
        }
    }
    return max_idx + 1;
}

bool
possessionAlreadyEnrolled( const std::string & events_path,
                           const std::string & possession_id,
                           EnrollResult & out )
{
    std::ifstream in( events_path.c_str() );
    if ( ! in )
    {
        return false;
    }
    std::string line;
    while ( std::getline( in, line ) )
    {
        rapidjson::Document doc;
        doc.Parse( line.c_str() );
        if ( doc.HasParseError() || ! doc.IsObject() )
        {
            continue;
        }
        if ( ! doc.HasMember( "state" ) || std::strcmp( doc["state"].GetString(), "ENROLLED" ) != 0 )
        {
            continue;
        }
        if ( doc.HasMember( "possession_id" )
             && possession_id == doc["possession_id"].GetString() )
        {
            out.already_enrolled_same_possession = true;
            out.trial_index = doc["trial_index"].GetInt();
            out.assigned_arm = doc["assigned_arm"].GetString();
            out.trial_id = doc.HasMember( "trial_id" ) ? doc["trial_id"].GetString() : "";
            out.possession_id = possession_id;
            return true;
        }
    }
    return false;
}

void
ensureInit()
{
    Runtime & R = rt();
    if ( R.fail_closed )
    {
        return;
    }
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    if ( ! ga || ! om || ! om->mUseV222PossessionRandomizedTrial )
    {
        return;
    }
    R.plan_path = envOrSettingPath( "PV_V222_TRIAL_PLAN_PATH", ga->mV222PossessionTrialPlanPath );
    R.ledger_dir = envOrSettingPath( "PV_V222_TRIAL_LEDGER_PATH", ga->mV222PossessionTrialLedgerPath );
    R.run_id = envOrSettingPath( "PV_V222_TRIAL_RUN_ID", ga->mV222PossessionTrialRunId );
    const char * mid = std::getenv( "PV_V222_TRIAL_MATCH_ID" );
    R.match_id = mid ? mid : "match_unknown";
    const char * bid = std::getenv( "PV_V222_TRIAL_BLOCK_ID" );
    R.block_id = bid ? bid : "block_unknown";

    if ( R.plan_path.empty() || R.ledger_dir.empty() || R.run_id.empty() )
    {
        R.fail_closed = true;
        R.fail_reason = "trial_paths_incomplete";
        return;
    }
    if ( om->mUseAdvancedOffensiveSupportV222RegionPocket )
    {
        R.fail_closed = true;
        R.fail_reason = "incompatible_V222_always_apply";
        return;
    }
    if ( om->mUseAdvancedOffensiveSupportV221PocketSearch )
    {
        R.fail_closed = true;
        R.fail_reason = "incompatible_V221";
        return;
    }
    if ( ! loadPlanLocked( R ) )
    {
        return;
    }
    // Header must exist (runner-initialized) with matching plan hash.
    const std::string header_path = R.ledger_dir + "/ledger_header.json";
    std::ifstream hin( header_path.c_str() );
    if ( ! hin )
    {
        R.fail_closed = true;
        R.fail_reason = "ledger_header_missing";
        return;
    }
    std::stringstream hss;
    hss << hin.rdbuf();
    rapidjson::Document hdoc;
    hdoc.Parse( hss.str().c_str() );
    if ( hdoc.HasParseError() || ! hdoc.IsObject()
         || ! hdoc.HasMember( "plan_sha256" )
         || EXPECTED_PLAN_SHA256 != std::string( hdoc["plan_sha256"].GetString() )
         || ! hdoc.HasMember( "experiment_seed" )
         || hdoc["experiment_seed"].GetInt() != EXPECTED_SEED
         || ! hdoc.HasMember( "run_id" )
         || R.run_id != hdoc["run_id"].GetString() )
    {
        R.fail_closed = true;
        R.fail_reason = "ledger_header_inconsistent";
        return;
    }
    R.plan_sha256 = hdoc["plan_sha256"].GetString();
}

void
go( Runtime & R, int cycle, State ns, const char * /*reason*/ )
{
    R.state = ns;
    (void)cycle;
}

} // namespace

bool
trialEnabled()
{
    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    return om && om->mUseV222PossessionRandomizedTrial;
}

bool
loggingEnabled()
{
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    return ga && ga->mEnableGameAnalysisLog && ga->mLogV222PossessionTrial;
}

bool
configOkOrFailClosed( std::string & reason )
{
    ensureInit();
    Runtime & R = rt();
    if ( R.fail_closed )
    {
        reason = R.fail_reason;
        return false;
    }
    reason.clear();
    return true;
}

State
state()
{
    return rt().state;
}

const std::string &
possessionId()
{
    return rt().possession_id;
}

bool
canEnroll()
{
    Runtime & R = rt();
    return R.state == State::P9PossessionArmed && ! R.enrolled && ! R.possession_id.empty()
           && ! R.fail_closed;
}

void
onCycle( const rcsc::WorldModel & wm,
         bool play_on,
         double ball_dist_to_p9,
         bool ball_nearer_opponent,
         int carrier_unum,
         bool half_boundary,
         bool time_over,
         bool referee_restart )
{
    if ( ! trialEnabled() )
    {
        return;
    }
    ensureInit();
    Runtime & R = rt();
    if ( R.fail_closed )
    {
        return;
    }
    const int cycle = wm.time().cycle();

    if ( time_over || half_boundary )
    {
        if ( R.enrolled )
        {
            R.censored = true;
            R.possession_end = ( R.possession_end < 0 ) ? cycle : R.possession_end;
            const int window_end = R.eligible_cycle + OUTCOME_WINDOW;
            const int start = std::max( R.possession_end, window_end );
            R.washout_end = start + WASHOUT;
            go( R, cycle, State::Washout, time_over ? "time_over" : "halftime" );
        }
        else
        {
            go( R, cycle, State::Idle, time_over ? "time_over" : "halftime" );
            R.possession_id.clear();
            R.enrolled = false;
        }
        return;
    }

    if ( referee_restart || ! play_on )
    {
        if ( R.state == State::P9PossessionArmed )
        {
            go( R, cycle, State::Idle, "restart" );
            R.possession_id.clear();
            R.enrolled = false;
        }
        else if ( R.enrolled
                  && ( R.state == State::TrialEnrolled || R.state == State::OutcomeWindow ) )
        {
            R.possession_end = cycle;
            const int window_end = R.eligible_cycle + OUTCOME_WINDOW;
            R.washout_end = std::max( R.possession_end, window_end ) + WASHOUT;
            go( R, cycle, State::Washout, "restart_during_trial" );
        }
        return;
    }

    const bool in_poss = ( ball_dist_to_p9 <= POSS_DIST )
                         && ( carrier_unum < 1 || carrier_unum == 9 );
    const bool lost = ( ball_dist_to_p9 > POSS_END_DIST && ball_nearer_opponent )
                      || ( carrier_unum >= 1 && carrier_unum != 9 );

    if ( R.state == State::Washout )
    {
        if ( R.washout_end >= 0 && cycle > R.washout_end )
        {
            go( R, cycle, State::ReadyForNextPossession, "washout_done" );
        }
        return;
    }

    if ( R.state == State::ReadyForNextPossession || R.state == State::Idle )
    {
        if ( in_poss )
        {
            R.poss_start_cycle = cycle;
            R.possession_id = makePossessionId( R.run_id, R.match_id, cycle );
            R.enrolled = false;
            R.trial_index = -1;
            R.assigned_arm.clear();
            R.trial_id.clear();
            R.eligible_cycle = -1;
            R.outcome_end = -1;
            R.washout_end = -1;
            R.possession_end = -1;
            R.last_in_poss = cycle;
            R.censored = false;
            R.actual_action = "PENDING";
            R.compliance = "PENDING";
            go( R, cycle, State::P9PossessionArmed, "poss_start" );
        }
        return;
    }

    if ( R.state == State::P9PossessionArmed )
    {
        if ( in_poss )
        {
            R.last_in_poss = cycle;
        }
        else if ( lost )
        {
            if ( R.last_in_poss >= 0 && cycle - R.last_in_poss <= FLICKER_GAP )
            {
                return;
            }
            go( R, cycle, State::Idle, "poss_end_no_enroll" );
            R.possession_id.clear();
        }
        return;
    }

    if ( R.state == State::TrialEnrolled || R.state == State::OutcomeWindow )
    {
        if ( R.state == State::TrialEnrolled )
        {
            go( R, cycle, State::OutcomeWindow, "outcome" );
        }
        if ( in_poss )
        {
            R.last_in_poss = cycle;
        }
        if ( lost && R.possession_end < 0 )
        {
            R.possession_end = cycle;
        }
        R.outcome_end = R.eligible_cycle + OUTCOME_WINDOW;
        if ( cycle > R.outcome_end && R.possession_end >= 0 )
        {
            R.washout_end = std::max( R.possession_end, R.outcome_end ) + WASHOUT;
            go( R, cycle, State::Washout, "enter_washout" );
        }
    }
}

EnrollResult
tryEnroll( const rcsc::WorldModel & wm,
           int runner_unum,
           const rcsc::Vector2D & target )
{
    EnrollResult out;
    if ( ! trialEnabled() )
    {
        return out;
    }
    ensureInit();
    Runtime & R = rt();
    if ( R.fail_closed )
    {
        out.failed_closed = true;
        out.fail_reason = R.fail_reason.c_str();
        return out;
    }
    if ( ! canEnroll() )
    {
        return out;
    }

    const std::string lock_path = R.ledger_dir + "/ledger.lock";
    const std::string events_path = R.ledger_dir + "/ledger_events.jsonl";
    const std::string header_path = R.ledger_dir + "/ledger_header.json";
    FileLock lock( lock_path );
    if ( ! lock.ok() )
    {
        out.failed_closed = true;
        out.fail_reason = "ledger_lock_failed";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    if ( possessionAlreadyEnrolled( events_path, R.possession_id, out ) )
    {
        // Latch locally; do not consume new index.
        R.enrolled = true;
        R.trial_index = out.trial_index;
        R.assigned_arm = out.assigned_arm;
        R.trial_id = out.trial_id;
        R.eligible_cycle = wm.time().cycle();
        R.outcome_end = R.eligible_cycle + OUTCOME_WINDOW;
        R.runner_unum = runner_unum;
        R.target = target;
        go( R, wm.time().cycle(), State::TrialEnrolled, "already_enrolled" );
        return out;
    }

    // Cross-process washout: refuse if any prior ENROLLED on this match is
    // still inside outcome+washout (conservative: eligible+15+15).
    {
        std::ifstream win( events_path.c_str() );
        std::string line;
        const int now = wm.time().cycle();
        while ( win && std::getline( win, line ) )
        {
            rapidjson::Document doc;
            doc.Parse( line.c_str() );
            if ( doc.HasParseError() || ! doc.IsObject() )
            {
                continue;
            }
            if ( ! doc.HasMember( "state" )
                 || std::strcmp( doc["state"].GetString(), "ENROLLED" ) != 0 )
            {
                continue;
            }
            if ( ! doc.HasMember( "eligible_cycle" ) )
            {
                continue;
            }
            if ( doc.HasMember( "match_id" )
                 && R.match_id != doc["match_id"].GetString() )
            {
                continue;
            }
            const int elig = doc["eligible_cycle"].GetInt();
            const int block_until = elig + OUTCOME_WINDOW + WASHOUT;
            if ( now <= block_until )
            {
                return out;
            }
        }
    }

    const int recovered = recoverNextIndex( events_path );
    std::ifstream hin( header_path.c_str() );
    std::stringstream hss;
    hss << hin.rdbuf();
    rapidjson::Document hdoc;
    hdoc.Parse( hss.str().c_str() );
    int next_idx = recovered;
    if ( ! hdoc.HasParseError() && hdoc.HasMember( "next_available_index" ) )
    {
        const int header_idx = hdoc["next_available_index"].GetInt();
        if ( header_idx < recovered )
        {
            next_idx = recovered; // recover forward
        }
        else if ( header_idx > recovered )
        {
            out.failed_closed = true;
            out.fail_reason = "index_skip";
            R.fail_closed = true;
            R.fail_reason = out.fail_reason;
            return out;
        }
        else
        {
            next_idx = header_idx;
        }
    }
    if ( next_idx < 0 || next_idx >= EXPECTED_SEQ_LEN )
    {
        out.failed_closed = true;
        out.fail_reason = "PLAN_EXHAUSTED";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    const std::string & arm = R.sequence[next_idx];
    char tid[128];
    std::snprintf( tid, sizeof( tid ), "TRIAL-%04d-%s", next_idx, R.possession_id.c_str() );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "state" );
    writer.String( "ENROLLED" );
    writer.Key( "trial_index" );
    writer.Int( next_idx );
    writer.Key( "assigned_arm" );
    writer.String( arm.c_str() );
    writer.Key( "run_id" );
    writer.String( R.run_id.c_str() );
    writer.Key( "match_id" );
    writer.String( R.match_id.c_str() );
    writer.Key( "block_id" );
    writer.String( R.block_id.c_str() );
    writer.Key( "possession_id" );
    writer.String( R.possession_id.c_str() );
    writer.Key( "trial_id" );
    writer.String( tid );
    writer.Key( "eligible_cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "runner_unum" );
    writer.Int( runner_unum );
    writer.Key( "target" );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( target.x );
    writer.Key( "y" );
    writer.Double( target.y );
    writer.EndObject();
    writer.Key( "plan_sha256" );
    writer.String( R.plan_sha256.c_str() );
    writer.Key( "actual_action" );
    writer.String( "PENDING" );
    writer.Key( "compliance" );
    writer.String( "PENDING" );
    writer.EndObject();

    if ( ! appendLineFsync( events_path, buffer.GetString() ) )
    {
        out.failed_closed = true;
        out.fail_reason = "enroll_fsync_failed";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    // Update header next_available_index
    if ( ! hdoc.HasParseError() && hdoc.IsObject() )
    {
        hdoc["next_available_index"].SetInt( next_idx + 1 );
        rapidjson::StringBuffer hb;
        rapidjson::Writer< rapidjson::StringBuffer > hw( hb );
        hdoc.Accept( hw );
        atomicWrite( header_path, std::string( hb.GetString() ) + "\n" );
    }

    R.enrolled = true;
    R.trial_index = next_idx;
    R.assigned_arm = arm;
    R.trial_id = tid;
    R.eligible_cycle = wm.time().cycle();
    R.outcome_end = R.eligible_cycle + OUTCOME_WINDOW;
    R.runner_unum = runner_unum;
    R.target = target;
    go( R, wm.time().cycle(), State::TrialEnrolled, "enrolled" );

    out.enrolled = true;
    out.trial_index = next_idx;
    out.assigned_arm = arm;
    out.trial_id = tid;
    out.possession_id = R.possession_id;
    return out;
}

void
markActualAction( const char * actual_action,
                  const char * compliance,
                  const char * noncompliance_reason )
{
    Runtime & R = rt();
    if ( ! R.enrolled )
    {
        return;
    }
    R.actual_action = actual_action ? actual_action : "";
    R.compliance = compliance ? compliance : "";
    (void)noncompliance_reason;
}

void
maybeCompleteIfWindowClosed( const rcsc::WorldModel & /*wm*/ )
{
    // COMPLETED rows are primarily written by the offline analyzer for smoke;
    // runtime may append later. Left as no-op hook for future.
}

void
logTrialEvent( const rcsc::WorldModel & wm,
               const char * event_type,
               const EnrollResult * enroll,
               bool assignment_created,
               bool behavior_applied )
{
    if ( ! loggingEnabled() )
    {
        return;
    }
    Runtime & R = rt();
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "v222_possession_trial" );
    writer.Key( "schema_version" );
    writer.String( "v222_possession_trial_v1" );
    writer.Key( "event" );
    writer.String( event_type ? event_type : "" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "state" );
    writer.String(
        R.state == State::Idle                          ? "IDLE"
        : R.state == State::P9PossessionArmed           ? "P9_POSSESSION_ARMED"
        : R.state == State::TrialEnrolled               ? "TRIAL_ENROLLED"
        : R.state == State::OutcomeWindow               ? "OUTCOME_WINDOW"
        : R.state == State::Washout                     ? "WASHOUT"
                                                      : "READY_FOR_NEXT_POSSESSION" );
    writer.Key( "run_id" );
    writer.String( R.run_id.c_str() );
    writer.Key( "match_id" );
    writer.String( R.match_id.c_str() );
    writer.Key( "block_id" );
    writer.String( R.block_id.c_str() );
    writer.Key( "possession_id" );
    writer.String( R.possession_id.c_str() );
    writer.Key( "trial_index" );
    writer.Int( R.trial_index );
    writer.Key( "trial_id" );
    writer.String( R.trial_id.c_str() );
    writer.Key( "assigned_arm" );
    writer.String( R.assigned_arm.c_str() );
    writer.Key( "actual_action" );
    writer.String( R.actual_action.c_str() );
    writer.Key( "compliance" );
    writer.String( R.compliance.c_str() );
    writer.Key( "runner_unum" );
    writer.Int( R.runner_unum );
    if ( R.target.isValid() )
    {
        writer.Key( "target" );
        writer.StartObject();
        writer.Key( "x" );
        writer.Double( R.target.x );
        writer.Key( "y" );
        writer.Double( R.target.y );
        writer.EndObject();
    }
    writer.Key( "eligible_cycle" );
    writer.Int( R.eligible_cycle );
    writer.Key( "outcome_end_cycle" );
    writer.Int( R.outcome_end );
    writer.Key( "washout_end_cycle" );
    writer.Int( R.washout_end );
    writer.Key( "plan_sha256" );
    writer.String( R.plan_sha256.c_str() );
    writer.Key( "assignment_created" );
    writer.Bool( assignment_created );
    writer.Key( "behavior_applied" );
    writer.Bool( behavior_applied );
    writer.Key( "fail_closed" );
    writer.Bool( R.fail_closed );
    writer.Key( "fail_reason" );
    writer.String( R.fail_reason.c_str() );
    if ( enroll )
    {
        writer.Key( "enroll_ok" );
        writer.Bool( enroll->enrolled );
    }
    writer.EndObject();
    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}

} // namespace V222PossessionTrial
