// -*-c++-*-
/*!
  \file k0_v212_parity_replay_main.cpp
  \brief JSON replay for K0 V2.1.2 shared gate. Prefers hex: fields when present.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v212_gate.h"

#include <rapidjson/document.h>
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cfenv>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>

using namespace P9PressureReliefTouchK0V212;

static bool parseHexDouble( const char * s, double * out )
{
    if ( ! s || std::strncmp( s, "hex:", 4 ) != 0 ) return false;
    unsigned long long u = 0;
    if ( std::sscanf( s + 4, "%llx", &u ) != 1 ) return false;
    union { double d; unsigned long long u; } conv;
    conv.u = u;
    *out = conv.d;
    return true;
}

static double getDHexPrefer( const rapidjson::Value & v, const char * k,
                             const char * k_hex, double def = 0.0 )
{
    if ( k_hex && v.HasMember( k_hex ) && v[k_hex].IsString() )
    {
        double x = 0;
        if ( parseHexDouble( v[k_hex].GetString(), &x ) ) return x;
    }
    if ( v.HasMember( k ) && v[k].IsNumber() ) return v[k].GetDouble();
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
        std::cerr << "usage: k0_v212_parity_replay <json>\n";
        return 2;
    }
    if ( std::fegetround() != FE_TONEAREST )
        std::fesetround( FE_TONEAREST );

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
        sp.tackle_dist = getDHexPrefer( p, "tackle_dist", "tackle_dist_hex", 2.0 );
        sp.tackle_back_dist = getDHexPrefer( p, "tackle_back_dist", "tackle_back_dist_hex", 0.0 );
        sp.tackle_width = getDHexPrefer( p, "tackle_width", "tackle_width_hex", 1.25 );
        sp.tackle_exponent = getDHexPrefer( p, "tackle_exponent", "tackle_exponent_hex", 6.0 );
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
    if ( doc.HasMember( "ball_x_hex" ) && doc["ball_x_hex"].IsString() )
    {
        double x = 0;
        if ( parseHexDouble( doc["ball_x_hex"].GetString(), &x ) ) world.ball.pos.x = x;
    }
    if ( doc.HasMember( "ball_y_hex" ) && doc["ball_y_hex"].IsString() )
    {
        double y = 0;
        if ( parseHexDouble( doc["ball_y_hex"].GetString(), &y ) ) world.ball.pos.y = y;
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
            if ( ov.HasMember( "x_hex" ) && ov["x_hex"].IsString() )
            {
                double x = 0;
                if ( parseHexDouble( ov["x_hex"].GetString(), &x ) ) o.pos.x = x;
            }
            if ( ov.HasMember( "y_hex" ) && ov["y_hex"].IsString() )
            {
                double y = 0;
                if ( parseHexDouble( ov["y_hex"].GetString(), &y ) ) o.pos.y = y;
            }
            o.pos_count = getI( ov, "pos_count", getI( ov, "posCount", 0 ) );
            o.ghost = getB( ov, "ghost", false );
            o.valid = getB( ov, "valid", true );
            o.body_deg = getDHexPrefer( ov, "body_deg", "body_deg_hex", 0.0 );
            world.opponents.push_back( o );
        }
    }

    K0V1Lite v1;
    v1.eligible = getB( doc, "v1_eligible", true );
    v1.candidate_id = doc.HasMember( "candidate_id" ) && doc["candidate_id"].IsString()
        ? doc["candidate_id"].GetString() : "";

    const K0V212Decision dec = evaluateP9PressureReliefTouchK0V212( v1, world, sp );

    rapidjson::StringBuffer buf;
    rapidjson::Writer<rapidjson::StringBuffer> w( buf );
    w.StartObject();
    w.Key( "v1_eligible" ); w.Bool( dec.v1_eligible );
    w.Key( "v212_eligible" ); w.Bool( dec.v212_eligible );
    w.Key( "reject" ); w.Bool( dec.reject );
    w.Key( "certificate" ); w.String( certificateTypeName( dec.certificate ) );
    w.Key( "evaluated_valid_opponent_count" ); w.Int( dec.evaluated_valid_opponent_count );
    w.Key( "limiting_opponent_unum" );
    if ( dec.limiting_opponent_unum >= 0 ) w.Int( dec.limiting_opponent_unum );
    else w.Null();
    w.Key( "failure_opponent_unum" );
    if ( dec.failure_opponent_unum >= 0 ) w.Int( dec.failure_opponent_unum );
    else w.Null();
    w.Key( "has_limiting_margin" ); w.Bool( dec.has_limiting_margin );
    if ( dec.has_limiting_margin )
    {
        w.Key( "limiting_lower_d2" ); w.Double( dec.limiting_lower_d2 );
        w.Key( "limiting_lower_d2_hex" ); w.String( doubleToHex( dec.limiting_lower_d2 ).c_str() );
        w.Key( "limiting_upper_threshold_d2" ); w.Double( dec.limiting_upper_threshold_d2 );
        w.Key( "limiting_upper_threshold_d2_hex" );
        w.String( doubleToHex( dec.limiting_upper_threshold_d2 ).c_str() );
        w.Key( "certificate_margin_lower_d2_minus_upper_T2" );
        w.Double( dec.certificate_margin_lower_d2_minus_upper_T2 );
        w.Key( "certificate_margin_hex" );
        w.String( doubleToHex( dec.certificate_margin_lower_d2_minus_upper_T2 ).c_str() );
    }
    else
    {
        w.Key( "limiting_lower_d2" ); w.Null();
        w.Key( "limiting_lower_d2_hex" ); w.Null();
        w.Key( "limiting_upper_threshold_d2" ); w.Null();
        w.Key( "limiting_upper_threshold_d2_hex" ); w.Null();
        w.Key( "certificate_margin_lower_d2_minus_upper_T2" ); w.Null();
        w.Key( "certificate_margin_hex" ); w.Null();
    }
    w.Key( "exclusion_reason" ); w.String( dec.exclusion_reason.c_str() );
    w.Key( "Lmax" ); w.Double( dec.Lmax );
    w.Key( "Lmax_hex" ); w.String( doubleToHex( dec.Lmax ).c_str() );
    w.Key( "R_conservative" ); w.Double( dec.R_conservative );
    w.Key( "R_conservative_hex" ); w.String( doubleToHex( dec.R_conservative ).c_str() );
    w.Key( "rounding_mode" ); w.Int( dec.rounding_mode );
    w.Key( "rounding_ok" ); w.Bool( dec.rounding_ok );
    w.Key( "gate_runtime_us" ); w.Double( dec.gate_runtime_us );
    w.Key( "per_opponent" );
    w.StartArray();
    for ( const auto & p : dec.per_opponent )
    {
        w.StartObject();
        w.Key( "unum" ); w.Int( p.unum );
        w.Key( "evaluated" ); w.Bool( p.evaluated );
        w.Key( "skipped_invalid" ); w.Bool( p.skipped_invalid );
        w.Key( "inclusion_or_exclusion" ); w.String( p.inclusion_or_exclusion.c_str() );
        w.Key( "certificate" ); w.String( certificateTypeName( p.certificate ) );
        w.Key( "pos_radius" ); w.Double( p.pos_radius );
        w.Key( "pos_radius_hex" ); w.String( doubleToHex( p.pos_radius ).c_str() );
        w.Key( "threshold" ); w.Double( p.threshold );
        w.Key( "threshold_hex" ); w.String( doubleToHex( p.threshold ).c_str() );
        w.Key( "lower_d2" ); w.Double( p.lower_d2 );
        w.Key( "lower_d2_hex" ); w.String( doubleToHex( p.lower_d2 ).c_str() );
        w.Key( "upper_threshold_d2" ); w.Double( p.upper_threshold_d2 );
        w.Key( "upper_threshold_d2_hex" ); w.String( doubleToHex( p.upper_threshold_d2 ).c_str() );
        w.Key( "has_signed_margin" ); w.Bool( p.has_signed_margin );
        if ( p.has_signed_margin )
        {
            w.Key( "signed_margin_d2" ); w.Double( p.signed_margin_d2 );
            w.Key( "signed_margin_d2_hex" ); w.String( doubleToHex( p.signed_margin_d2 ).c_str() );
        }
        else
        {
            w.Key( "signed_margin_d2" ); w.Null();
            w.Key( "signed_margin_d2_hex" ); w.Null();
        }
        w.EndObject();
    }
    w.EndArray();
    w.EndObject();
    std::cout << buf.GetString() << "\n";
    return 0;
}
