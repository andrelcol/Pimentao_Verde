// -*-c++-*-
/*!
  \file k0_v21_parity_replay_main.cpp
  \brief JSON-line replay for K0 V2.1 gate using the shared C++ library.
  Input JSON fields: ball_pos[2], opponents[{unum,pos,body_deg,pos_count,body_count,ghost,valid}],
  server_params{tackle_dist,tackle_back_dist,tackle_width,tackle_exponent},
  optional node_limit/depth_limit, optional v1_eligible.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v21_gate.h"

#include <rapidjson/document.h>
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <iostream>
#include <string>

using namespace P9PressureReliefTouchK0V21;

static double getD( const rapidjson::Value & v, const char * k, double def = 0.0 )
{
    if ( ! v.HasMember( k ) ) return def;
    if ( v[k].IsNumber() ) return v[k].GetDouble();
    return def;
}

static int getI( const rapidjson::Value & v, const char * k, int def = 0 )
{
    if ( ! v.HasMember( k ) ) return def;
    if ( v[k].IsInt() ) return v[k].GetInt();
    if ( v[k].IsNumber() ) return static_cast<int>( v[k].GetDouble() );
    return def;
}

static bool getB( const rapidjson::Value & v, const char * k, bool def = false )
{
    if ( ! v.HasMember( k ) ) return def;
    if ( v[k].IsBool() ) return v[k].GetBool();
    return def;
}

int
main( int argc, char ** argv )
{
    if ( argc < 2 )
    {
        std::cerr << "usage: k0_v21_parity_replay <json>\n";
        return 2;
    }
    rapidjson::Document doc;
    doc.Parse( argv[1] );
    if ( doc.HasParseError() || ! doc.IsObject() )
    {
        std::cerr << "parse_error\n";
        return 1;
    }

    LiveTackleServerParams sp;
    if ( doc.HasMember( "server_params" ) && doc["server_params"].IsObject() )
    {
        const auto & p = doc["server_params"];
        sp.tackle_dist = getD( p, "tackle_dist", 2.0 );
        sp.tackle_back_dist = getD( p, "tackle_back_dist", 0.0 );
        sp.tackle_width = getD( p, "tackle_width", 1.25 );
        sp.tackle_exponent = getD( p, "tackle_exponent", 6.0 );
    }
    else
    {
        sp.tackle_dist = 2.0; sp.tackle_back_dist = 0.0;
        sp.tackle_width = 1.25; sp.tackle_exponent = 6.0;
    }

    WorldSnapshot world;
    if ( doc.HasMember( "ball_pos" ) && doc["ball_pos"].IsArray() && doc["ball_pos"].Size() >= 2 )
    {
        world.ball.pos.x = doc["ball_pos"][0].GetDouble();
        world.ball.pos.y = doc["ball_pos"][1].GetDouble();
    }
    if ( doc.HasMember( "opponents" ) && doc["opponents"].IsArray() )
    {
        for ( auto & ov : doc["opponents"].GetArray() )
        {
            OpponentSnapshot o;
            o.unum = getI( ov, "unum", -1 );
            if ( ov.HasMember( "pos" ) && ov["pos"].IsArray() && ov["pos"].Size() >= 2 )
            {
                o.pos.x = ov["pos"][0].GetDouble();
                o.pos.y = ov["pos"][1].GetDouble();
            }
            o.body_deg = getD( ov, "body_deg", 0.0 );
            o.pos_count = getI( ov, "pos_count", 0 );
            o.body_count = getI( ov, "body_count", 0 );
            o.ghost = getB( ov, "ghost", false );
            o.valid = getB( ov, "valid", true );
            o.body_valid = getB( ov, "body_valid", true );
            world.opponents.push_back( o );
        }
    }

    BnBLimits lim;
    lim.node_limit = getI( doc, "node_limit", kNodeLimit );
    lim.depth_limit = getI( doc, "depth_limit", kDepthLimit );

    K0V1Lite v1;
    v1.eligible = getB( doc, "v1_eligible", true );
    v1.candidate_id = doc.HasMember( "candidate_id" ) && doc["candidate_id"].IsString()
        ? doc["candidate_id"].GetString() : "";

    const K0V21Decision dec = evaluateP9PressureReliefTouchK0V21( v1, world, sp, lim );

    rapidjson::StringBuffer buf;
    rapidjson::Writer<rapidjson::StringBuffer> w( buf );
    w.StartObject();
    w.Key( "v1_eligible" ); w.Bool( dec.v1_eligible );
    w.Key( "collision_gate_rejected" ); w.Bool( dec.collision_gate_rejected );
    w.Key( "v21_eligible" ); w.Bool( dec.v21_eligible );
    w.Key( "certificate_type" ); w.String( certificateTypeName( dec.aggregate_certificate ) );
    w.Key( "threatening_opponent_unum" ); w.Int( dec.threatening_opponent_unum );
    w.Key( "maximum_nominal_probability" ); w.Double( dec.maximum_nominal_probability );
    w.Key( "maximum_upper_probability" ); w.Double( dec.maximum_upper_probability );
    w.Key( "exclusion_reason" ); w.String( dec.exclusion_reason.c_str() );
    w.Key( "gate_runtime_us" ); w.Double( dec.gate_runtime_us );
    w.Key( "server_params" );
    w.StartObject();
    w.Key( "tackle_dist" ); w.Double( sp.tackle_dist );
    w.Key( "tackle_dist_hex" ); w.String( doubleToHex( sp.tackle_dist ).c_str() );
    w.Key( "tackle_back_dist" ); w.Double( sp.tackle_back_dist );
    w.Key( "tackle_back_dist_hex" ); w.String( doubleToHex( sp.tackle_back_dist ).c_str() );
    w.Key( "tackle_width" ); w.Double( sp.tackle_width );
    w.Key( "tackle_width_hex" ); w.String( doubleToHex( sp.tackle_width ).c_str() );
    w.Key( "tackle_exponent" ); w.Double( sp.tackle_exponent );
    w.Key( "tackle_exponent_hex" ); w.String( doubleToHex( sp.tackle_exponent ).c_str() );
    w.Key( "source" ); w.String( "LIVE_SERVER_PARAM_OR_REPLAY_INPUT" );
    w.EndObject();
    w.Key( "per_opponent" );
    w.StartArray();
    for ( const auto & td : dec.per_opponent )
    {
        w.StartObject();
        w.Key( "certificate_type" ); w.String( certificateTypeName( td.certificate ) );
        w.Key( "nominal_probability" ); w.Double( td.nominal_probability );
        w.Key( "certified_upper_probability" ); w.Double( td.certified_upper_probability );
        w.Key( "nodes_visited" ); w.Int( td.nodes_visited );
        w.Key( "max_depth" ); w.Int( td.max_depth );
        w.Key( "resolved_safe" ); w.Bool( td.resolved_safe );
        w.Key( "reason" ); w.String( td.threat_or_unresolved_reason.c_str() );
        w.EndObject();
    }
    w.EndArray();
    w.EndObject();
    std::cout << buf.GetString() << "\n";
    return 0;
}
