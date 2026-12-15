# RucksConfig.cmake — find_package(Rucks) entry point.
#
# Sets:
#   Rucks_FOUND       — TRUE if the rucks executable was located
#   RUCKS_EXECUTABLE  — absolute path to the rucks binary
#
# Defines:
#   rucks_instrument(...)   — see RucksInstrument.cmake
#
# This file is installed to <prefix>/share/cmake/Rucks/RucksConfig.cmake
# alongside the rucks binary at <prefix>/bin/rucks. Both share the same
# install prefix regardless of how rucks was installed (pip into venv,
# pip --user, uv tool install, conda env, system pip), so the binary's
# absolute path can be derived from this file's own location with no
# PATH lookup. If find_package(Rucks) succeeds, RUCKS_EXECUTABLE is
# guaranteed to point at a real binary.

get_filename_component(_rucks_install_prefix
    "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
set(_rucks_candidate "${_rucks_install_prefix}/bin/rucks")

if(NOT EXISTS "${_rucks_candidate}")
    set(Rucks_FOUND FALSE)
    set(Rucks_NOT_FOUND_MESSAGE
        "RucksConfig.cmake at ${CMAKE_CURRENT_LIST_DIR} expected the "
        "rucks binary at ${_rucks_candidate} but it isn't there. The "
        "install layout looks broken — try reinstalling rucks.")
    return()
endif()

set(RUCKS_EXECUTABLE "${_rucks_candidate}" CACHE FILEPATH
    "Path to the rucks executable")

include("${CMAKE_CURRENT_LIST_DIR}/RucksInstrument.cmake")

set(Rucks_FOUND TRUE)
