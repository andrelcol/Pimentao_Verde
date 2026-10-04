// -*-c++-*-
/*!
  \file c3_parity_replay_main.cpp
  \brief Thin C++ replay: dump JSON → buildViewFromDumpJson → evaluateC3HybridDecision.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "c3_hybrid_shadow.h"

#include <rcsc/common/server_param.h>

#include <rapidjson/document.h>
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cstdio>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

namespace {

std::string readFile( const std::string & path )
{
    std::ifstream in( path.c_str() );
    if ( ! in ) return {};
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

void writeDouble( rapidjson::Writer<rapidjson::StringBuffer> & w, double x )
{
    static_assert( sizeof( double ) == 8, "double must be IEEE754 binary64" );
    std::uint64_t bits = 0;
    std::memcpy( &bits, &x, sizeof( bits ) );
    char buf[32];
    std::snprintf( buf, sizeof( buf ), "hex:%016llx",
                   static_cast<unsigned long long>( bits ) );
    w.String( buf );
}

} // namespace

int
main( int argc, char ** argv )
{
    // ServerParam defaults needed for pitch bounds in evaluator.
    // rcsc::ServerParam is typically initialized by agent; for offline replay
    // use compile-time defaults via singleton (already constructed).

    if ( argc < 2 )
    {
        std::cerr << "usage: c3_parity_replay <event.json> [--trace]\n"
                  << "   or: c3_parity_replay --stdin [--trace]\n";
        return 2;
    }

    bool trace = false;
    bool use_stdin = false;
    bool self_roundtrip = false;
    std::string path;
    for ( int i = 1; i < argc; ++i )
    {
        std::string a = argv[i];
        if ( a == "--trace" ) trace = true;
        else if ( a == "--stdin" ) use_stdin = true;
        else if ( a == "--self-roundtrip" ) self_roundtrip = true;
        else path = a;
    }

    std::string json;
    if ( use_stdin )
    {
        std::ostringstream ss;
        ss << std::cin.rdbuf();
        json = ss.str();
    }
    else
    {
        json = readFile( path );
        if ( json.empty() )
        {
            std::cerr << "failed to read " << path << "\n";
            return 2;
        }
    }

    C3HybridShadow::C3WorldView view;
    std::string err;
    if ( ! C3HybridShadow::buildViewFromDumpJson( json.c_str(), view, err ) )
    {
        std::cerr << "buildViewFromDumpJson failed: " << err << "\n";
        return 3;
    }

    C3HybridShadow::C3Decision dec
        = C3HybridShadow::evaluateC3HybridDecision( view, trace );

    if ( self_roundtrip )
    {
        const std::string ser = C3HybridShadow::serializeShadowEvent( view, dec );
        C3HybridShadow::C3WorldView view2;
        std::string err2;
        if ( ! C3HybridShadow::buildViewFromDumpJson( ser.c_str(), view2, err2 ) )
        {
            std::cerr << "self-roundtrip rebuild failed: " << err2 << "\n";
            return 4;
        }
        C3HybridShadow::C3Decision dec2
            = C3HybridShadow::evaluateC3HybridDecision( view2, false );
        const bool same_dec = dec.decision == dec2.decision
            && dec.selected_runner == dec2.selected_runner
            && dec.classification == dec2.classification
            && dec.selected_candidate_id == dec2.selected_candidate_id
            && ( ! dec.has_target
                 || ( dec2.has_target
                      && dec.selected_target.x == dec2.selected_target.x
                      && dec.selected_target.y == dec2.selected_target.y ) );
        std::cerr << "SELF_ROUNDTRIP " << ( same_dec ? "OK" : "FAIL" )
                  << " cid1=" << dec.selected_candidate_id
                  << " cid2=" << dec2.selected_candidate_id << "\n";
        if ( ! same_dec ) return 5;
    }

    rapidjson::StringBuffer buf;
    rapidjson::Writer<rapidjson::StringBuffer> w( buf );
    w.StartObject();
    w.Key( "decision" ); w.String( dec.decision.c_str() );
    w.Key( "not_eligible_reason" );
    if ( dec.not_eligible_reason.empty() ) w.Null();
    else w.String( dec.not_eligible_reason.c_str() );
    w.Key( "selected_runner" ); w.Int( dec.selected_runner );
    w.Key( "has_target" ); w.Bool( dec.has_target );
    if ( dec.has_target )
    {
        w.Key( "target" ); w.StartArray();
        writeDouble( w, dec.selected_target.x );
        writeDouble( w, dec.selected_target.y );
        w.EndArray();
    }
    w.Key( "classification" ); w.String( dec.classification.c_str() );
    w.Key( "selected_candidate_id" ); w.String( dec.selected_candidate_id.c_str() );
    w.Key( "carrier_fallback_class" ); w.String( dec.carrier_fallback_class.c_str() );
    w.Key( "funnel_raw_10" ); w.Int( dec.funnel_raw[0] );
    w.Key( "funnel_util_10" ); w.Int( dec.funnel_util[0] );
    w.Key( "funnel_safe_10" ); w.Int( dec.funnel_safe[0] );
    w.Key( "funnel_raw_11" ); w.Int( dec.funnel_raw[1] );
    w.Key( "funnel_util_11" ); w.Int( dec.funnel_util[1] );
    w.Key( "funnel_safe_11" ); w.Int( dec.funnel_safe[1] );
    w.Key( "empty_reason_10" ); w.String( dec.empty_reason_10.c_str() );
    w.Key( "empty_reason_11" ); w.String( dec.empty_reason_11.c_str() );
    w.Key( "elapsed_usec" ); w.Int( dec.elapsed_usec );
    if ( trace )
    {
        w.Key( "candidates" ); w.StartArray();
        for ( const auto & c : dec.candidate_traces )
        {
            w.StartObject();
            w.Key( "candidate_id" ); w.String( c.candidate_id.c_str() );
            w.Key( "runner_unum" ); w.Int( c.runner_unum );
            w.Key( "generation_index" ); w.Int( c.generation_index );
            w.Key( "target" ); w.StartArray();
            writeDouble( w, c.target.x ); writeDouble( w, c.target.y );
            w.EndArray();
            w.Key( "stage" ); w.String( c.stage.c_str() );
            w.Key( "full_utility" ); w.Bool( c.full_utility );
            w.Key( "safety_pass" ); w.Bool( c.safety_pass );
            w.EndObject();
        }
        w.EndArray();
    }
    w.EndObject();
    std::cout << buf.GetString() << "\n";
    return 0;
}
