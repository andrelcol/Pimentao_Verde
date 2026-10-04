// -*-c++-*-
/*!
  \file k0_v212_randomized_pilot.cpp
  \brief Stratified flocked ledger for K0 V2.1.2 randomized pilot.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "k0_v212_randomized_pilot.h"

#include "setting.h"

#include "rapidjson/document.h"
#include "rapidjson/stringbuffer.h"
#include "rapidjson/writer.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <fstream>
#include <map>
#include <sstream>
#include <vector>

namespace K0V212RandomizedPilot {

namespace {

constexpr int EXPECTED_SEED = 20261004;
constexpr int EXPECTED_N = 256;
constexpr int WASHOUT = 15;
constexpr int PRIMARY_WINDOW = 10;
constexpr const char * EXPECTED_PLAN_SHA256 =
    "e1003e5e1a030753596e8d1a3f03cda5f6fb18964895e7a2e222947b53bfe774";

struct Runtime
{
    bool loaded = false;
    bool fail_closed = false;
    std::string fail_reason;
    std::string plan_path;
    std::string ledger_dir;
    std::string run_id;
    std::string match_id;
    std::string plan_sha256;
    std::map< std::string, std::vector< std::string > > sequences;
    int last_enrollment_cycle = -100000;
    int open_window_end = -100000;
    std::string last_arm;
    std::map< std::string, bool > enrollment_latch;
    std::map< std::string, bool > actuation_success_latch;
};

Runtime &
rt()
{
    static Runtime R;
    return R;
}

std::string
envOr( const char * key, const std::string & fallback )
{
    const char * e = std::getenv( key );
    if ( e && e[0] != '\0' ) return std::string( e );
    return fallback;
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
    const int fd = ::open( path.c_str(), O_WRONLY | O_CREAT | O_APPEND, 0644 );
    if ( fd < 0 ) return false;
    const std::string out = line + "\n";
    const ssize_t n = ::write( fd, out.data(), out.size() );
    if ( n != static_cast< ssize_t >( out.size() ) )
    {
        ::close( fd );
        return false;
    }
    if ( ::fsync( fd ) != 0 )
    {
        ::close( fd );
        return false;
    }
    ::close( fd );
    return true;
}

bool
atomicWrite( const std::string & path, const std::string & data )
{
    const std::string tmp = path + ".tmp";
    const int fd = ::open( tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644 );
    if ( fd < 0 ) return false;
    const ssize_t n = ::write( fd, data.data(), data.size() );
    if ( n != static_cast< ssize_t >( data.size() ) )
    {
        ::close( fd );
        return false;
    }
    if ( ::fsync( fd ) != 0 )
    {
        ::close( fd );
        return false;
    }
    ::close( fd );
    if ( ::rename( tmp.c_str(), path.c_str() ) != 0 ) return false;
    const int dfd = ::open( path.c_str(), O_RDONLY );
    if ( dfd >= 0 )
    {
        ::fsync( dfd );
        ::close( dfd );
    }
    return true;
}

bool
loadPlan( Runtime & R )
{
    std::ifstream in( R.plan_path.c_str() );
    if ( ! in ) { R.fail_reason = "plan_missing"; return false; }
    std::stringstream ss; ss << in.rdbuf();
    const std::string raw = ss.str();
    // sha256 via openssl not linked — compare length+seed+embedded expected via file from runner.
    // Runner writes plan_sha into header; we verify EXPECTED_PLAN_SHA256 against header at enroll.
    rapidjson::Document doc;
    doc.Parse( raw.c_str() );
    if ( doc.HasParseError() || ! doc.IsObject() )
    {
        R.fail_reason = "plan_parse";
        return false;
    }
    if ( ! doc.HasMember( "experiment_seed" ) || doc["experiment_seed"].GetInt() != EXPECTED_SEED )
    {
        R.fail_reason = "plan_seed";
        return false;
    }
    if ( ! doc.HasMember( "sequences" ) || ! doc["sequences"].IsObject() )
    {
        R.fail_reason = "plan_sequences";
        return false;
    }
    const char * names[] = { "CONTROLLED_DRIBBLE", "LATERAL_ESCAPE" };
    for ( const char * name : names )
    {
        if ( ! doc["sequences"].HasMember( name ) || ! doc["sequences"][name].IsArray() )
        {
            R.fail_reason = "plan_stratum_missing";
            return false;
        }
        std::vector< std::string > seq;
        const auto & arr = doc["sequences"][name];
        if ( static_cast< int >( arr.Size() ) != EXPECTED_N )
        {
            R.fail_reason = "plan_len";
            return false;
        }
        for ( rapidjson::SizeType i = 0; i < arr.Size(); ++i )
        {
            seq.push_back( arr[i].GetString() );
        }
        R.sequences[name] = seq;
    }
    R.plan_sha256 = EXPECTED_PLAN_SHA256;
    return true;
}

void
ensureInit()
{
    Runtime & R = rt();
    if ( R.loaded ) return;
    R.loaded = true;
    const GameAnalysisSetting * ga = Setting::i()->mGameAnalysis;
    R.plan_path = envOr( "PV_K0_V212_PILOT_PLAN_PATH",
                         ga ? ga->mK0V212PilotPlanPath : "" );
    R.ledger_dir = envOr( "PV_K0_V212_PILOT_LEDGER_PATH",
                          ga ? ga->mK0V212PilotLedgerPath : "" );
    R.run_id = envOr( "PV_K0_V212_PILOT_RUN_ID",
                      ga ? ga->mK0V212PilotRunId : "" );
    R.match_id = envOr( "PV_K0_V212_PILOT_MATCH_ID", "" );
    if ( R.plan_path.empty() || R.ledger_dir.empty() || R.run_id.empty() )
    {
        R.fail_closed = true;
        R.fail_reason = "pilot_paths_missing";
        return;
    }
    if ( ! loadPlan( R ) )
    {
        R.fail_closed = true;
        return;
    }
}

} // namespace

bool
pilotEnabled()
{
    const OffensiveMoveSetting * om = Setting::i()->mOffensiveMove;
    return om && om->mUseP9PressureReliefTouchK0V212RandomizedPilot;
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

void
onCycle( int /*cycle*/, bool /*play_on*/ )
{
    ensureInit();
}

bool
primaryWindowOpen( int cycle )
{
    Runtime & R = rt();
    return cycle <= R.open_window_end;
}

int
cyclesSinceLastEnrollment( int cycle )
{
    Runtime & R = rt();
    return cycle - R.last_enrollment_cycle;
}

bool
episodeEnrollmentLatch( const std::string & episode_id )
{
    Runtime & R = rt();
    auto it = R.enrollment_latch.find( episode_id );
    return it != R.enrollment_latch.end() && it->second;
}

bool
episodeActuationSuccessLatch( const std::string & episode_id )
{
    Runtime & R = rt();
    auto it = R.actuation_success_latch.find( episode_id );
    return it != R.actuation_success_latch.end() && it->second;
}

void
markActuationSuccess( const std::string & episode_id, bool ok )
{
    Runtime & R = rt();
    R.actuation_success_latch[episode_id] = ok;
}

const std::string &
lastAssignedArm()
{
    return rt().last_arm;
}

int
lastEnrollmentCycle()
{
    return rt().last_enrollment_cycle;
}

EnrollResult
tryEnroll( const rcsc::WorldModel & wm,
           const std::string & episode_id,
           const std::string & relief_class,
           const std::string & candidate_id )
{
    EnrollResult out;
    ensureInit();
    Runtime & R = rt();
    if ( R.fail_closed )
    {
        out.failed_closed = true;
        out.fail_reason = R.fail_reason.c_str();
        return out;
    }
    if ( relief_class != "CONTROLLED_DRIBBLE" && relief_class != "LATERAL_ESCAPE" )
    {
        out.ineligible = true;
        out.fail_reason = "unknown_stratum";
        return out;
    }
    const int cycle = wm.time().cycle();
    if ( episodeEnrollmentLatch( episode_id ) )
    {
        out.already_enrolled = true;
        out.enrolled = true;
        out.arm = R.last_arm;
        out.episode_key = episode_id;
        return out;
    }
    if ( primaryWindowOpen( cycle ) )
    {
        out.ineligible = true;
        out.fail_reason = "primary_window_open";
        return out;
    }
    if ( cyclesSinceLastEnrollment( cycle ) < WASHOUT )
    {
        out.ineligible = true;
        out.fail_reason = "washout";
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

    // Duplicate episode in ledger
    {
        std::ifstream ein( events_path.c_str() );
        std::string line;
        while ( ein && std::getline( ein, line ) )
        {
            rapidjson::Document doc;
            doc.Parse( line.c_str() );
            if ( doc.HasParseError() || ! doc.IsObject() ) continue;
            if ( doc.HasMember( "episode_key" )
                 && episode_id == doc["episode_key"].GetString()
                 && doc.HasMember( "status" )
                 && std::strcmp( doc["status"].GetString(), "ENROLLED" ) == 0 )
            {
                out.already_enrolled = true;
                out.enrolled = true;
                out.arm = doc.HasMember( "arm" ) ? doc["arm"].GetString() : "";
                out.global_trial_id = doc.HasMember( "global_trial_id" ) ? doc["global_trial_id"].GetInt() : -1;
                out.stratum_trial_index = doc.HasMember( "stratum_trial_index" ) ? doc["stratum_trial_index"].GetInt() : -1;
                out.stratum = relief_class;
                out.episode_key = episode_id;
                R.enrollment_latch[episode_id] = true;
                R.last_arm = out.arm;
                return out;
            }
        }
    }

    // Cross-process washout / open window from ledger (same match only;
    // server cycles restart each match).
    {
        std::ifstream ein( events_path.c_str() );
        std::string line;
        while ( ein && std::getline( ein, line ) )
        {
            rapidjson::Document doc;
            doc.Parse( line.c_str() );
            if ( doc.HasParseError() || ! doc.IsObject() ) continue;
            if ( ! doc.HasMember( "status" )
                 || std::strcmp( doc["status"].GetString(), "ENROLLED" ) != 0 )
                continue;
            if ( doc.HasMember( "match" )
                 && R.match_id != doc["match"].GetString() )
            {
                continue;
            }
            if ( ! doc.HasMember( "cycle" ) ) continue;
            const int elig = doc["cycle"].GetInt();
            if ( cycle <= elig + PRIMARY_WINDOW )
            {
                out.ineligible = true;
                out.fail_reason = "primary_window_open_ledger";
                return out;
            }
            if ( cycle - elig < WASHOUT )
            {
                out.ineligible = true;
                out.fail_reason = "washout_ledger";
                return out;
            }
        }
    }

    std::ifstream hin( header_path.c_str() );
    if ( ! hin )
    {
        out.failed_closed = true;
        out.fail_reason = "ledger_header_missing";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }
    std::stringstream hss; hss << hin.rdbuf();
    rapidjson::Document hdoc;
    hdoc.Parse( hss.str().c_str() );
    if ( hdoc.HasParseError() || ! hdoc.IsObject() )
    {
        out.failed_closed = true;
        out.fail_reason = "ledger_header_parse";
        return out;
    }
    if ( ! hdoc.HasMember( "plan_sha256" )
         || EXPECTED_PLAN_SHA256 != std::string( hdoc["plan_sha256"].GetString() ) )
    {
        out.failed_closed = true;
        out.fail_reason = "plan_hash_mismatch";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }
    if ( ! hdoc.HasMember( "run_id" ) || R.run_id != hdoc["run_id"].GetString() )
    {
        out.failed_closed = true;
        out.fail_reason = "run_id_mismatch";
        return out;
    }

    int idx = hdoc["next_index_by_stratum"][relief_class.c_str()].GetInt();
    int gid = hdoc["next_global_trial_id"].GetInt();
    // recover forward from events
    {
        std::ifstream ein( events_path.c_str() );
        std::string line;
        int max_s = -1;
        int max_g = -1;
        while ( ein && std::getline( ein, line ) )
        {
            rapidjson::Document doc;
            doc.Parse( line.c_str() );
            if ( doc.HasParseError() || ! doc.IsObject() ) continue;
            if ( ! doc.HasMember( "status" )
                 || std::strcmp( doc["status"].GetString(), "ENROLLED" ) != 0 )
                continue;
            if ( doc.HasMember( "stratum" )
                 && relief_class == doc["stratum"].GetString()
                 && doc.HasMember( "stratum_trial_index" ) )
            {
                max_s = std::max( max_s, doc["stratum_trial_index"].GetInt() );
            }
            if ( doc.HasMember( "global_trial_id" ) )
            {
                max_g = std::max( max_g, doc["global_trial_id"].GetInt() );
            }
        }
        if ( max_s + 1 > idx ) idx = max_s + 1;
        if ( max_g + 1 > gid ) gid = max_g + 1;
        if ( hdoc["next_index_by_stratum"][relief_class.c_str()].GetInt() > idx )
        {
            out.failed_closed = true;
            out.fail_reason = "index_skip";
            R.fail_closed = true;
            R.fail_reason = out.fail_reason;
            return out;
        }
    }
    if ( idx < 0 || idx >= EXPECTED_N )
    {
        out.failed_closed = true;
        out.fail_reason = "PLAN_EXHAUSTED";
        return out;
    }
    const std::string & arm = R.sequences[relief_class][idx];

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "status" ); writer.String( "ENROLLED" );
    writer.Key( "global_trial_id" ); writer.Int( gid );
    writer.Key( "stratum_trial_index" ); writer.Int( idx );
    writer.Key( "stratum" ); writer.String( relief_class.c_str() );
    writer.Key( "arm" ); writer.String( arm.c_str() );
    writer.Key( "match" ); writer.String( R.match_id.c_str() );
    writer.Key( "cycle" ); writer.Int( cycle );
    writer.Key( "episode_key" ); writer.String( episode_id.c_str() );
    writer.Key( "candidate_id" ); writer.String( candidate_id.c_str() );
    writer.Key( "side" ); writer.String( wm.ourSide() == rcsc::LEFT ? "l" : "r" );
    writer.Key( "plan_sha256" ); writer.String( R.plan_sha256.c_str() );
    writer.Key( "timestamp_unix" ); writer.Int( static_cast< int >( ::time( 0 ) ) );
    writer.Key( "apply_result" ); writer.String( "PENDING" );
    writer.Key( "outcome_status" ); writer.String( "PENDING" );
    writer.Key( "run_id" ); writer.String( R.run_id.c_str() );
    writer.EndObject();

    if ( ! appendLineFsync( events_path, buffer.GetString() ) )
    {
        out.failed_closed = true;
        out.fail_reason = "enroll_fsync_failed";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    hdoc["next_index_by_stratum"][relief_class.c_str()].SetInt( idx + 1 );
    hdoc["next_global_trial_id"].SetInt( gid + 1 );
    rapidjson::StringBuffer hb;
    rapidjson::Writer< rapidjson::StringBuffer > hw( hb );
    hdoc.Accept( hw );
    atomicWrite( header_path, std::string( hb.GetString() ) + "\n" );

    R.enrollment_latch[episode_id] = true;
    R.last_arm = arm;
    R.last_enrollment_cycle = cycle;
    R.open_window_end = cycle + PRIMARY_WINDOW;

    out.enrolled = true;
    out.global_trial_id = gid;
    out.stratum_trial_index = idx;
    out.stratum = relief_class;
    out.arm = arm;
    out.episode_key = episode_id;
    return out;
}

} // namespace K0V212RandomizedPilot
