# Install script for directory: /home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/rcss

# Set the install prefix
if(NOT DEFINED CMAKE_INSTALL_PREFIX)
  set(CMAKE_INSTALL_PREFIX "/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited")
endif()
string(REGEX REPLACE "/$" "" CMAKE_INSTALL_PREFIX "${CMAKE_INSTALL_PREFIX}")

# Set the install configuration name.
if(NOT DEFINED CMAKE_INSTALL_CONFIG_NAME)
  if(BUILD_TYPE)
    string(REGEX REPLACE "^[^A-Za-z0-9_]+" ""
           CMAKE_INSTALL_CONFIG_NAME "${BUILD_TYPE}")
  else()
    set(CMAKE_INSTALL_CONFIG_NAME "Release")
  endif()
  message(STATUS "Install configuration: \"${CMAKE_INSTALL_CONFIG_NAME}\"")
endif()

# Set the component getting installed.
if(NOT CMAKE_INSTALL_COMPONENT)
  if(COMPONENT)
    message(STATUS "Install component: \"${COMPONENT}\"")
    set(CMAKE_INSTALL_COMPONENT "${COMPONENT}")
  else()
    set(CMAKE_INSTALL_COMPONENT)
  endif()
endif()

# Install shared libraries without execute permission?
if(NOT DEFINED CMAKE_INSTALL_SO_NO_EXE)
  set(CMAKE_INSTALL_SO_NO_EXE "1")
endif()

# Is this installation the result of a crosscompile?
if(NOT DEFINED CMAKE_CROSSCOMPILING)
  set(CMAKE_CROSSCOMPILING "FALSE")
endif()

# Set default install directory permissions.
if(NOT DEFINED CMAKE_OBJDUMP)
  set(CMAKE_OBJDUMP "/usr/bin/objdump")
endif()

if(CMAKE_INSTALL_COMPONENT STREQUAL "Unspecified" OR NOT CMAKE_INSTALL_COMPONENT)
  file(INSTALL DESTINATION "${CMAKE_INSTALL_PREFIX}/include/rcss" TYPE FILE FILES
    "/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/rcss/factory.hpp"
    "/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/rcss/parser.h"
    "/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-src/rcssserver-rcssserver-19.0.0/rcss/vector.h"
    )
endif()

if(NOT CMAKE_INSTALL_LOCAL_ONLY)
  # Include the install script for each subdirectory.
  include("/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-build/rcss/net/cmake_install.cmake")
  include("/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-build/rcss/conf/cmake_install.cmake")
  include("/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-build/rcss/gzip/cmake_install.cmake")
  include("/home/andrelcol/Desktop/pimentaoVerde/tools/rcssserver-19-audited-build/rcss/clang/cmake_install.cmake")

endif()

