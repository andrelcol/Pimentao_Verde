#include "game_analysis_trainer_context.h"

#include <rapidjson/document.h>
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>

namespace {

bool
readTrainerMeta( rapidjson::Document & doc )
{
    const char * path = std::getenv( "PV_TRAINER_META_PATH" );
    if ( ! path || path[0] == '\0' )
    {
        return false;
    }

    std::ifstream in( path );
    if ( ! in )
    {
        return false;
    }

    std::string text( ( std::istreambuf_iterator< char >( in ) ),
                      std::istreambuf_iterator< char >() );
    if ( text.empty() )
    {
        return false;
    }

    doc.Parse( text.c_str() );
    return ! doc.HasParseError() && doc.IsObject();
}

void
writeStringIfPresent( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                      const char * key,
                      const rapidjson::Value & obj,
                      const char * member )
{
    if ( ! obj.HasMember( member ) || ! obj[member].IsString() )
    {
        return;
    }
    writer.Key( key );
    writer.String( obj[member].GetString() );
}

void
writeNumberIfPresent( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                      const char * key,
                      const rapidjson::Value & obj,
                      const char * member )
{
    if ( ! obj.HasMember( member ) )
    {
        return;
    }
    if ( obj[member].IsInt() )
    {
        writer.Key( key );
        writer.Int( obj[member].GetInt() );
    }
    else if ( obj[member].IsDouble() )
    {
        writer.Key( key );
        writer.Double( obj[member].GetDouble() );
    }
}

} // namespace

void
gameAnalysisWriteTrainerContext( rapidjson::Writer< rapidjson::StringBuffer > & writer )
{
    const char * scenario = std::getenv( "PV_TRAINER_SCENARIO" );
    if ( scenario && scenario[0] != '\0' )
    {
        writer.Key( "scenario_name" );
        writer.String( scenario );
    }

    const char * trainer_case = std::getenv( "PV_TRAINER_SHOOT_CASE" );
    if ( trainer_case && trainer_case[0] != '\0' )
    {
        writer.Key( "trainer_case" );
        writer.String( trainer_case );
    }

    rapidjson::Document doc;
    if ( readTrainerMeta( doc ) )
    {
        writeStringIfPresent( writer, "scenario_name", doc, "scenario_name" );
        writeStringIfPresent( writer, "trainer_case", doc, "trainer_case" );
        writeNumberIfPresent( writer, "forced_carrier_unum", doc, "forced_carrier_unum" );
        writeNumberIfPresent( writer, "scenario_start_cycle", doc, "scenario_start_cycle" );
        writeNumberIfPresent( writer, "cycle_since_scenario_start", doc, "cycle_since_scenario_start" );

        if ( doc.HasMember( "forced_carrier_pos" ) && doc["forced_carrier_pos"].IsObject() )
        {
            const rapidjson::Value & p = doc["forced_carrier_pos"];
            writer.Key( "forced_carrier_pos" );
            writer.StartObject();
            writer.Key( "x" );
            writer.Double( p.HasMember( "x" ) ? p["x"].GetDouble() : 0.0 );
            writer.Key( "y" );
            writer.Double( p.HasMember( "y" ) ? p["y"].GetDouble() : 0.0 );
            writer.EndObject();
        }
        if ( doc.HasMember( "forced_ball_pos" ) && doc["forced_ball_pos"].IsObject() )
        {
            const rapidjson::Value & p = doc["forced_ball_pos"];
            writer.Key( "forced_ball_pos" );
            writer.StartObject();
            writer.Key( "x" );
            writer.Double( p.HasMember( "x" ) ? p["x"].GetDouble() : 0.0 );
            writer.Key( "y" );
            writer.Double( p.HasMember( "y" ) ? p["y"].GetDouble() : 0.0 );
            writer.EndObject();
        }
        if ( doc.HasMember( "forced_opponent_layout" ) && doc["forced_opponent_layout"].IsString() )
        {
            writer.Key( "forced_opponent_layout" );
            writer.String( doc["forced_opponent_layout"].GetString() );
        }
    }
}
