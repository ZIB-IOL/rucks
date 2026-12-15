# RucksInstrument.cmake — CMake module to instrument C/C++ targets with rucks
#
# Usage (auto-discover sources and language from the target):
#   include(/path/to/rucks/cmake/RucksInstrument.cmake)
#   add_executable(myapp src/main.cpp src/solver.cpp)
#   rucks_instrument(
#       TARGET myapp
#       PER_FUNCTION
#       EXCLUDE_FUNCS '*get*' '*set*'   # skip accessors' entries and loops
#       INJECT_REPORT src/main.cpp
#   )
#
# Usage (explicit SOURCES — instrument only a subset of a target's files;
# LANGUAGE is required here because we can't infer it from a partial list).
# LANGUAGE values follow CMake convention (C or CXX):
#   rucks_instrument(
#       TARGET myapp
#       LANGUAGE CXX
#       SOURCES src/hot_loop.cpp
#   )

if(_RUCKS_INSTRUMENT_INCLUDED)
    return()
endif()
set(_RUCKS_INSTRUMENT_INCLUDED TRUE)

# Capture the directory of THIS .cmake file at include time. CMAKE_CURRENT_LIST_DIR
# inside a function reflects the caller's listfile, not ours, so we'd lose this info.
set(_RUCKS_MODULE_DIR "${CMAKE_CURRENT_LIST_DIR}")

# Direct include() flow (no find_package). RucksConfig.cmake already
# sets RUCKS_EXECUTABLE before getting here, so this only kicks in for
# users who include this file from the source tree without going
# through find_package(Rucks).
if(NOT RUCKS_EXECUTABLE)
    find_program(RUCKS_EXECUTABLE rucks REQUIRED)
endif()

# Sanitize a CMake string into a valid C identifier suitable for use as
# a bucket name (lowercase alnum/underscore, must start with letter or _).
# Sets <out_var> in the caller's scope to the sanitized name, or empty
# string if no valid identifier can be produced.
function(_rucks_sanitize_bucket _raw _out_var)
    string(TOLOWER "${_raw}" _s)
    string(REGEX REPLACE "[^a-z0-9_]" "_" _s "${_s}")
    if(_s MATCHES "^[a-z_][a-z0-9_]*$")
        set(${_out_var} "${_s}" PARENT_SCOPE)
    else()
        set(${_out_var} "" PARENT_SCOPE)
    endif()
endfunction()

# Create the shared rucks_core static library exactly once per CMake build.
# Subsequent calls are no-ops; callers just target_link_libraries() against it.
#
# rucks_core.{h,c} are shipped as static templates with the rucks install —
# their content doesn't depend on any per-target bucket — so we read them
# from there directly rather than waiting for a `rucks init --bucket` to
# generate them. This lets the lib (and any associated install/export) be
# created at rucks_instrument() call time, not deferred.
function(_rucks_ensure_core_lib _language)
    if(TARGET rucks_core)
        return()
    endif()

    # Locate rucks_core.{h,c} in the python package next to this cmake module.
    # Layout for installed rucks:
    #   <prefix>/share/cmake/Rucks/RucksInstrument.cmake     (this file)
    #   <prefix>/lib/python*/site-packages/rucks/runtimes/extern/rucks_core.{h,c}
    # And for an in-tree dev checkout:
    #   <repo>/cmake/RucksInstrument.cmake
    #   <repo>/rucks/runtimes/extern/rucks_core.{h,c}
    set(_candidates
        "${_RUCKS_MODULE_DIR}/../../../lib/python3.11/site-packages/rucks/runtimes/extern"
        "${_RUCKS_MODULE_DIR}/../../../lib/python3.12/site-packages/rucks/runtimes/extern"
        "${_RUCKS_MODULE_DIR}/../../../lib/python3.13/site-packages/rucks/runtimes/extern"
        "${_RUCKS_MODULE_DIR}/../rucks/runtimes/extern")
    set(_core_h_src "")
    foreach(_dir IN LISTS _candidates)
        if(EXISTS "${_dir}/rucks_core.h" AND EXISTS "${_dir}/rucks_core.c")
            set(_core_h_src "${_dir}/rucks_core.h")
            set(_core_c_src "${_dir}/rucks_core.c")
            break()
        endif()
    endforeach()
    if(NOT _core_h_src)
        message(FATAL_ERROR
            "_rucks_ensure_core_lib: could not locate rucks_core.{h,c} in any "
            "of: ${_candidates}")
    endif()

    set(_core_dir "${CMAKE_BINARY_DIR}/_rucks_core")
    file(MAKE_DIRECTORY "${_core_dir}")

    configure_file("${_core_h_src}" "${_core_dir}/rucks_core.h" COPYONLY)

    if(_language STREQUAL "CXX")
        set(_core_c "${_core_dir}/rucks_core.cpp")
    else()
        set(_core_c "${_core_dir}/rucks_core.c")
    endif()
    configure_file("${_core_c_src}" "${_core_c}" COPYONLY)

    add_library(rucks_core STATIC "${_core_c}")
    target_include_directories(rucks_core
        PUBLIC
            $<BUILD_INTERFACE:${_core_dir}>)

    # The bucket runtime (rucks_rt_<bucket>.c, compiled into the *instrumented*
    # target — not into rucks_core) uses pthread for its thread registry, so
    # pthread has to reach that target. Every instrumented target links
    # rucks_core, so we hang the thread lib off rucks_core PUBLIC to propagate
    # it. We link the *resolved* plain link flag (CMAKE_THREAD_LIBS_INIT, e.g.
    # "-lpthread"; empty on macOS/Windows where pthread is in the C runtime)
    # rather than the Threads::Threads imported target on purpose: rucks_core
    # is frequently re-exported into a downstream's own install-export set
    # (e.g. SoPlex folds it into soplex-targets). A propagated imported target
    # would dangle there — the downstream's consumers would have to call
    # find_package(Threads) themselves just to resolve it. A plain flag is
    # self-contained and flows through any number of re-exports untouched.
    find_package(Threads QUIET)
    if(CMAKE_THREAD_LIBS_INIT)
        target_link_libraries(rucks_core PUBLIC "${CMAKE_THREAD_LIBS_INIT}")
    endif()
endfunction()


# Public entry point.
#   - If SOURCES is given: run synchronously and leave the target's existing
#     SOURCES untouched (caller is responsible for not listing them twice).
#   - If SOURCES is omitted: defer to end of directory processing, then read
#     the target's SOURCES property, filter by LANGUAGE, and replace them with
#     instrumented copies. Deferring means target_sources() calls made after
#     rucks_instrument() are still picked up.
function(rucks_instrument)
    cmake_parse_arguments(
        RUCKS
        "PER_FUNCTION;NO_LOOPS;NO_FUNCS;FUNCS;NO_DEFER;REPORT_AT_EXIT"
        "TARGET;LANGUAGE;INJECT_REPORT;BUCKET;BUCKET_LINK_STYLE;EXPORT_SET;HEADER_BASE"
        "SOURCES;EXCLUDE;EXCLUDE_FUNCS;HEADERS"
        ${ARGN}
    )

    if(NOT RUCKS_TARGET)
        message(FATAL_ERROR "rucks_instrument: TARGET is required")
    endif()

    # Record header-instrumentation metadata up front (not in the deferred
    # impl) so rucks_install_headers() can read it the moment the caller calls
    # it — the actual copy+instrument happens later in the deferred impl, but
    # the destination paths are deterministic and known now. The rel-path math
    # here MUST match the impl's (see _rucks_instrument_impl header block).
    if(RUCKS_HEADERS)
        set(_md_work_dir "${CMAKE_CURRENT_BINARY_DIR}/_rucks/${RUCKS_TARGET}")
        set(_md_inc_root "${_md_work_dir}/_rucks_include")
        if(RUCKS_HEADER_BASE)
            get_filename_component(_md_hbase "${RUCKS_HEADER_BASE}" ABSOLUTE
                BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
        else()
            set(_md_hbase "${CMAKE_CURRENT_SOURCE_DIR}")
        endif()
        set(_md_rels "")
        foreach(_md_hdr IN LISTS RUCKS_HEADERS)
            get_filename_component(_md_hdr_abs "${_md_hdr}" ABSOLUTE
                BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
            file(RELATIVE_PATH _md_rel "${_md_hbase}" "${_md_hdr_abs}")
            list(APPEND _md_rels "${_md_rel}")
        endforeach()
        # Runtime header name is bucket-aware (matches the impl).
        set(_md_rt_h "${_md_work_dir}/rucks_rt.h")
        if(RUCKS_BUCKET AND NOT RUCKS_BUCKET STREQUAL ""
           AND NOT RUCKS_BUCKET STREQUAL "NONE")
            _rucks_sanitize_bucket("${RUCKS_BUCKET}" _md_sb)
            if(_md_sb)
                set(_md_rt_h "${_md_work_dir}/rucks_rt_${_md_sb}.h")
            endif()
        endif()
        set_property(GLOBAL PROPERTY
            _RUCKS_INC_ROOT_${RUCKS_TARGET} "${_md_inc_root}")
        set_property(GLOBAL PROPERTY
            _RUCKS_HEADER_RELS_${RUCKS_TARGET} "${_md_rels}")
        set_property(GLOBAL PROPERTY
            _RUCKS_RT_H_${RUCKS_TARGET} "${_md_rt_h}")
    endif()

    # Bucketed: do the rucks_core lib creation, link, and (optional) export
    # install up front — NOT in the deferred handler. install(EXPORT ...) in
    # the caller's CMakeLists.txt validates its set against currently-known
    # install(TARGETS) calls; doing this immediately keeps that validation
    # passing even when the caller's install(EXPORT) follows our call.
    if(RUCKS_BUCKET AND NOT RUCKS_BUCKET STREQUAL "" AND NOT RUCKS_BUCKET STREQUAL "NONE")
        if(NOT TARGET ${RUCKS_TARGET})
            message(FATAL_ERROR
                "rucks_instrument: target '${RUCKS_TARGET}' must exist before "
                "rucks_instrument(BUCKET ...) is called.")
        endif()
        # Pick C or CXX for the rucks_core compile language. Prefer the
        # caller's LANGUAGE arg; otherwise inspect the target's LINKER_LANGUAGE
        # property (set if the user explicitly set it). Default to C.
        if(RUCKS_LANGUAGE)
            set(_core_lang ${RUCKS_LANGUAGE})
        else()
            get_target_property(_core_lang ${RUCKS_TARGET} LINKER_LANGUAGE)
            if(NOT _core_lang STREQUAL "C" AND NOT _core_lang STREQUAL "CXX")
                set(_core_lang C)
            endif()
        endif()
        _rucks_ensure_core_lib(${_core_lang})

        if(NOT RUCKS_BUCKET_LINK_STYLE)
            set(RUCKS_BUCKET_LINK_STYLE PRIVATE)
        endif()
        if(RUCKS_BUCKET_LINK_STYLE STREQUAL "PLAIN")
            target_link_libraries(${RUCKS_TARGET} rucks_core)
        else()
            target_link_libraries(${RUCKS_TARGET} ${RUCKS_BUCKET_LINK_STYLE} rucks_core)
        endif()

        if(RUCKS_EXPORT_SET)
            # Only install rucks_core into the user's export set if WE
            # created it. If it was imported from upstream (e.g. SCIP picks
            # up rucks_core from a find_package(SOPLEX) of an already-
            # rucks-installed soplex), the upstream install owns it.
            get_target_property(_rc_imported rucks_core IMPORTED)
            get_property(_done GLOBAL PROPERTY
                _RUCKS_CORE_INSTALLED_${RUCKS_EXPORT_SET})
            if(NOT _done AND NOT _rc_imported)
                install(TARGETS rucks_core EXPORT ${RUCKS_EXPORT_SET}
                    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR})
                set_property(GLOBAL PROPERTY
                    _RUCKS_CORE_INSTALLED_${RUCKS_EXPORT_SET} TRUE)
            endif()
        endif()
    endif()

    if(RUCKS_SOURCES)
        # Explicit SOURCES means we can't infer LANGUAGE from the target's
        # full source list — caller has to say which one to use.
        if(NOT RUCKS_LANGUAGE)
            message(FATAL_ERROR
                "rucks_instrument: LANGUAGE is required when SOURCES is given "
                "(C or CXX)")
        endif()
        _rucks_instrument_impl(${ARGN})
    else()
        # Stash args in a global property keyed by a counter, then pass the
        # counter through DEFER. Going through a property avoids quirks in how
        # cmake_language(DEFER CALL) preserves variadic argument lists.
        get_property(_counter GLOBAL PROPERTY _RUCKS_DEFER_COUNTER)
        if(NOT _counter)
            set(_counter 0)
        endif()
        math(EXPR _counter "${_counter} + 1")
        set_property(GLOBAL PROPERTY _RUCKS_DEFER_COUNTER ${_counter})
        set_property(GLOBAL PROPERTY _RUCKS_DEFER_ARGS_${_counter} "${ARGN}")
        # Use EVAL CODE to substitute _counter into the DEFER call literally.
        # DEFER inside a function loses variable expansion of its arguments
        # (they come out empty when the deferred call fires), so we bake the
        # counter into the scheduled command string directly.
        cmake_language(EVAL CODE
            "cmake_language(DEFER DIRECTORY \"${CMAKE_CURRENT_SOURCE_DIR}\" CALL _rucks_instrument_deferred ${_counter})")
    endif()
endfunction()

# Runs at end-of-directory. Reads the (now-final) target SOURCES, partitions by
# language, clears non-instrumentable entries off the target, and hands the
# matching sources to the impl function.
function(_rucks_instrument_deferred _counter)
    get_property(_stashed GLOBAL PROPERTY _RUCKS_DEFER_ARGS_${_counter})
    cmake_parse_arguments(
        RUCKS
        "PER_FUNCTION;NO_LOOPS;NO_FUNCS;FUNCS;NO_DEFER;REPORT_AT_EXIT"
        "TARGET;LANGUAGE;INJECT_REPORT;BUCKET;BUCKET_LINK_STYLE;EXPORT_SET;HEADER_BASE"
        "SOURCES;EXCLUDE;EXCLUDE_FUNCS;HEADERS"
        ${_stashed}
    )

    if(NOT TARGET ${RUCKS_TARGET})
        message(FATAL_ERROR "rucks_instrument: target '${RUCKS_TARGET}' does not exist")
    endif()

    get_target_property(_target_src_dir ${RUCKS_TARGET} SOURCE_DIR)
    get_target_property(_target_sources ${RUCKS_TARGET} SOURCES)

    if(NOT _target_sources)
        message(FATAL_ERROR
            "rucks_instrument: target '${RUCKS_TARGET}' has no sources to instrument")
    endif()

    # Infer LANGUAGE if not given. Prefer the target's LINKER_LANGUAGE if
    # the user explicitly set it (CMake only auto-computes that property at
    # generation time, so it's NOTFOUND here unless set). Otherwise scan
    # source extensions. Mixed C/C++ targets are ambiguous — we instrument
    # one or the other, not both at once — so require explicit LANGUAGE.
    if(NOT RUCKS_LANGUAGE)
        get_target_property(_link_lang ${RUCKS_TARGET} LINKER_LANGUAGE)
        if(_link_lang STREQUAL "CXX" OR _link_lang STREQUAL "C")
            set(RUCKS_LANGUAGE "${_link_lang}")
        endif()
    endif()
    if(NOT RUCKS_LANGUAGE)
        set(_has_c FALSE)
        set(_has_cpp FALSE)
        foreach(_src IN LISTS _target_sources)
            if(_src MATCHES "\\$<")
                continue()
            endif()
            get_filename_component(_ext "${_src}" EXT)
            string(REGEX REPLACE "^\\." "" _ext "${_ext}")
            if(_ext STREQUAL "c")
                set(_has_c TRUE)
            elseif(_ext MATCHES "^(cpp|cxx|cc|C|c\\+\\+)$")
                set(_has_cpp TRUE)
            endif()
        endforeach()
        if(_has_cpp AND _has_c)
            message(FATAL_ERROR
                "rucks_instrument: target '${RUCKS_TARGET}' has both C and C++ "
                "sources; pass LANGUAGE explicitly to pick one.")
        elseif(_has_cpp)
            set(RUCKS_LANGUAGE CXX)
        elseif(_has_c)
            set(RUCKS_LANGUAGE C)
        else()
            message(FATAL_ERROR
                "rucks_instrument: target '${RUCKS_TARGET}' has no C or C++ "
                "sources to infer LANGUAGE from.")
        endif()
    endif()

    if(RUCKS_LANGUAGE STREQUAL "CXX")
        set(_exts cpp cxx cc C c++)
        set(_rucks_cli_lang cpp)
    elseif(RUCKS_LANGUAGE STREQUAL "C")
        set(_exts c)
        set(_rucks_cli_lang c)
    else()
        message(FATAL_ERROR
            "rucks_instrument: LANGUAGE must be 'C' or 'CXX', got '${RUCKS_LANGUAGE}'")
    endif()

    set(_to_instrument "")
    set(_to_keep "")
    foreach(_src IN LISTS _target_sources)
        if(_src MATCHES "\\$<")
            message(FATAL_ERROR
                "rucks_instrument: generator expressions in target SOURCES are "
                "not supported (${_src}). Pass SOURCES explicitly to instrument "
                "a fixed subset of files.")
        endif()
        get_filename_component(_ext "${_src}" EXT)
        string(REGEX REPLACE "^\\." "" _ext "${_ext}")
        list(FIND _exts "${_ext}" _idx)
        if(_idx GREATER_EQUAL 0)
            get_filename_component(_src_abs "${_src}" ABSOLUTE
                BASE_DIR "${_target_src_dir}")
            list(APPEND _to_instrument "${_src_abs}")
        else()
            list(APPEND _to_keep "${_src}")
        endif()
    endforeach()

    if(NOT _to_instrument)
        message(FATAL_ERROR
            "rucks_instrument: target '${RUCKS_TARGET}' has no ${RUCKS_LANGUAGE} "
            "sources (checked extensions: ${_exts})")
    endif()

    # Replace the target's sources with just the non-instrumentable ones.
    # The impl function will target_sources(PRIVATE ...) the instrumented
    # copies and runtime files back on.
    set_target_properties(${RUCKS_TARGET} PROPERTIES SOURCES "${_to_keep}")

    # Rebuild argument list for the impl, substituting the discovered SOURCES.
    set(_impl_args
        TARGET ${RUCKS_TARGET}
        LANGUAGE ${RUCKS_LANGUAGE}
        SOURCES ${_to_instrument})
    if(RUCKS_PER_FUNCTION)
        list(APPEND _impl_args PER_FUNCTION)
    endif()
    if(RUCKS_NO_LOOPS)
        list(APPEND _impl_args NO_LOOPS)
    endif()
    if(RUCKS_NO_FUNCS)
        list(APPEND _impl_args NO_FUNCS)
    endif()
    if(RUCKS_FUNCS)
        list(APPEND _impl_args FUNCS)
    endif()
    if(RUCKS_NO_DEFER)
        list(APPEND _impl_args NO_DEFER)
    endif()
    if(RUCKS_REPORT_AT_EXIT)
        list(APPEND _impl_args REPORT_AT_EXIT)
    endif()
    if(RUCKS_INJECT_REPORT)
        get_filename_component(_inject_abs "${RUCKS_INJECT_REPORT}" ABSOLUTE
            BASE_DIR "${_target_src_dir}")
        list(APPEND _impl_args INJECT_REPORT "${_inject_abs}")
    endif()
    if(RUCKS_EXCLUDE)
        list(APPEND _impl_args EXCLUDE ${RUCKS_EXCLUDE})
    endif()
    if(RUCKS_EXCLUDE_FUNCS)
        list(APPEND _impl_args EXCLUDE_FUNCS ${RUCKS_EXCLUDE_FUNCS})
    endif()
    if(DEFINED RUCKS_BUCKET)
        list(APPEND _impl_args BUCKET "${RUCKS_BUCKET}")
    endif()
    if(DEFINED RUCKS_BUCKET_LINK_STYLE)
        list(APPEND _impl_args BUCKET_LINK_STYLE "${RUCKS_BUCKET_LINK_STYLE}")
    endif()
    if(DEFINED RUCKS_EXPORT_SET)
        list(APPEND _impl_args EXPORT_SET "${RUCKS_EXPORT_SET}")
    endif()
    if(RUCKS_HEADERS)
        list(APPEND _impl_args HEADERS ${RUCKS_HEADERS})
    endif()
    if(DEFINED RUCKS_HEADER_BASE)
        list(APPEND _impl_args HEADER_BASE "${RUCKS_HEADER_BASE}")
    endif()

    _rucks_instrument_impl(${_impl_args})
endfunction()

function(_rucks_instrument_impl)
    cmake_parse_arguments(
        RUCKS
        "PER_FUNCTION;NO_LOOPS;NO_FUNCS;FUNCS;NO_DEFER;REPORT_AT_EXIT"
        "TARGET;LANGUAGE;INJECT_REPORT;BUCKET;BUCKET_LINK_STYLE;EXPORT_SET;HEADER_BASE"
        "SOURCES;EXCLUDE;EXCLUDE_FUNCS;HEADERS"
        ${ARGN}
    )

    # --- Resolve bucket ---
    # Default: no bucket — use the single-runtime flow with the global
    # rucks_loop_count() / rucks_func_count() / rucks_total_count() API.
    # Pass BUCKET <name> to opt in to the multi-project bucket flow that
    # keeps two instrumented libraries in the same binary on separate
    # counters. BUCKET NONE is accepted as an explicit synonym for the
    # default (handy when you want to be explicit about not bucketing).
    if(NOT DEFINED RUCKS_BUCKET OR RUCKS_BUCKET STREQUAL ""
       OR RUCKS_BUCKET STREQUAL "NONE")
        set(_rucks_bucket "")
    else()
        _rucks_sanitize_bucket("${RUCKS_BUCKET}" _rucks_bucket)
        if(NOT _rucks_bucket)
            message(FATAL_ERROR
                "rucks_instrument: cannot derive a valid C identifier from "
                "BUCKET='${RUCKS_BUCKET}'. Pass BUCKET <name> explicitly.")
        endif()
    endif()


    # --- Translate LANGUAGE (CMake-style: C/CXX) to rucks CLI lang (c/cpp) ---
    if(RUCKS_LANGUAGE STREQUAL "CXX")
        set(_rucks_cli_lang cpp)
    elseif(RUCKS_LANGUAGE STREQUAL "C")
        set(_rucks_cli_lang c)
    else()
        message(FATAL_ERROR
            "rucks_instrument: LANGUAGE must be 'C' or 'CXX', got '${RUCKS_LANGUAGE}'")
    endif()

    # --- Work directory in build tree ---
    set(_rucks_work_dir "${CMAKE_CURRENT_BINARY_DIR}/_rucks/${RUCKS_TARGET}")

    # --- Copy sources preserving relative paths ---
    # Also collect each source's original directory; the C/C++ quoted-include
    # search rule looks in the source file's own directory first, and copying
    # to the build tree breaks that for sibling-style "#include "foo.h"". We
    # add those dirs to the target's include path below to compensate.
    set(_inst_sources "")
    set(_orig_dirs "")
    foreach(_src IN LISTS RUCKS_SOURCES)
        get_filename_component(_src_abs "${_src}" ABSOLUTE BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
        get_filename_component(_src_dir "${_src_abs}" DIRECTORY)
        list(APPEND _orig_dirs "${_src_dir}")
        file(RELATIVE_PATH _rel "${CMAKE_CURRENT_SOURCE_DIR}" "${_src_abs}")
        set(_dest "${_rucks_work_dir}/${_rel}")
        get_filename_component(_dest_dir "${_dest}" DIRECTORY)
        file(MAKE_DIRECTORY "${_dest_dir}")
        configure_file("${_src_abs}" "${_dest}" COPYONLY)
        list(APPEND _inst_sources "${_dest}")
    endforeach()
    list(REMOVE_DUPLICATES _orig_dirs)

    # --- rucks init: generate runtime ---
    set(_init_args init "${_rucks_work_dir}" -l ${_rucks_cli_lang} --force)
    if(RUCKS_REPORT_AT_EXIT)
        list(APPEND _init_args --atexit)
    endif()
    if(_rucks_bucket)
        list(APPEND _init_args --bucket ${_rucks_bucket})
    endif()

    execute_process(
        COMMAND ${RUCKS_EXECUTABLE} ${_init_args}
        RESULT_VARIABLE _rc
        ERROR_VARIABLE _err
    )
    if(NOT _rc EQUAL 0)
        message(FATAL_ERROR "rucks init failed: ${_err}")
    endif()

    # --- rucks inst: instrument copied sources ---
    set(_inst_args inst ${_inst_sources} -l ${_rucks_cli_lang} --inplace --no-include)
    if(RUCKS_PER_FUNCTION)
        list(APPEND _inst_args --per-function)
    endif()
    if(RUCKS_NO_LOOPS)
        list(APPEND _inst_args --no-loops)
    endif()
    if(RUCKS_NO_FUNCS)
        list(APPEND _inst_args --no-funcs)
    endif()
    if(RUCKS_FUNCS)
        list(APPEND _inst_args --funcs)
    endif()
    if(RUCKS_NO_DEFER)
        list(APPEND _inst_args --no-defer)
    endif()
    if(_rucks_bucket)
        list(APPEND _inst_args --bucket ${_rucks_bucket})
    endif()
    foreach(_excl IN LISTS RUCKS_EXCLUDE)
        list(APPEND _inst_args --exclude "${_excl}")
    endforeach()
    foreach(_xfunc IN LISTS RUCKS_EXCLUDE_FUNCS)
        list(APPEND _inst_args --exclude-funcs "${_xfunc}")
    endforeach()

    execute_process(
        COMMAND ${RUCKS_EXECUTABLE} ${_inst_args}
        WORKING_DIRECTORY "${_rucks_work_dir}"
        RESULT_VARIABLE _rc
        ERROR_VARIABLE _err
    )
    if(NOT _rc EQUAL 0)
        message(FATAL_ERROR "rucks inst failed: ${_err}")
    endif()

    # --- Per-function runtime files ---
    # Bucketed: rucks_pf_rt_<bucket>.{h,c}   Unbucketed: rucks_pf_rt.{h,c}
    if(RUCKS_PER_FUNCTION)
        if(_rucks_bucket)
            set(_pf_stem "rucks_pf_rt_${_rucks_bucket}")
        else()
            set(_pf_stem "rucks_pf_rt")
        endif()
        list(GET _inst_sources 0 _first_src)
        get_filename_component(_pf_dir "${_first_src}" DIRECTORY)
        set(_pf_h "${_pf_dir}/${_pf_stem}.h")
        set(_pf_c "${_pf_dir}/${_pf_stem}.c")

        if(RUCKS_LANGUAGE STREQUAL "CXX")
            set(_pf_src "${_pf_dir}/${_pf_stem}.cpp")
            file(RENAME "${_pf_c}" "${_pf_src}")
        else()
            set(_pf_src "${_pf_c}")
        endif()

        list(APPEND _inst_sources "${_pf_src}")
    endif()

    # --- Runtime source file ---
    # Bucketed: rucks_rt_<bucket>.c   Unbucketed: rucks_rt.c
    if(_rucks_bucket)
        set(_rt_c "${_rucks_work_dir}/rucks_rt_${_rucks_bucket}.c")
        set(_rt_h "${_rucks_work_dir}/rucks_rt_${_rucks_bucket}.h")
    else()
        set(_rt_c "${_rucks_work_dir}/rucks_rt.c")
        set(_rt_h "${_rucks_work_dir}/rucks_rt.h")
    endif()
    if(EXISTS "${_rt_c}")
        if(RUCKS_LANGUAGE STREQUAL "CXX")
            string(REGEX REPLACE "\\.c$" ".cpp" _rt_src "${_rt_c}")
            file(RENAME "${_rt_c}" "${_rt_src}")
        else()
            set(_rt_src "${_rt_c}")
        endif()
        list(APPEND _inst_sources "${_rt_src}")
    endif()

    # --- Instrument headers (optional) ---
    # Headers aren't translation units, so they never appear in the target's
    # SOURCES; the caller lists them explicitly via HEADERS. We mirror each
    # header into a private instrumented-include root, preserving its path
    # relative to HEADER_BASE (default: the current source dir), instrument the
    # copy, and below add that root to the target's include path with BEFORE so
    # the instrumented copy shadows the original. Unlike sources, headers KEEP
    # the runtime #include (no --no-include) so the same file is self-contained
    # both in this build and once installed for downstream consumers.
    set(_rucks_inc_root "")
    if(RUCKS_HEADERS)
        if(RUCKS_PER_FUNCTION)
            message(FATAL_ERROR
                "rucks_instrument: HEADERS and PER_FUNCTION are not yet "
                "composable. Drop one of them.")
        endif()
        if(RUCKS_HEADER_BASE)
            get_filename_component(_hbase "${RUCKS_HEADER_BASE}" ABSOLUTE
                BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
        else()
            set(_hbase "${CMAKE_CURRENT_SOURCE_DIR}")
        endif()
        set(_rucks_inc_root "${_rucks_work_dir}/_rucks_include")
        set(_inst_headers "")
        foreach(_hdr IN LISTS RUCKS_HEADERS)
            get_filename_component(_hdr_abs "${_hdr}" ABSOLUTE
                BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
            file(RELATIVE_PATH _hrel "${_hbase}" "${_hdr_abs}")
            if(_hrel MATCHES "^\\.\\.")
                message(FATAL_ERROR
                    "rucks_instrument: header '${_hdr}' is not under HEADER_BASE "
                    "'${_hbase}'. Pass HEADER_BASE pointing at the include root "
                    "those headers are included relative to.")
            endif()
            set(_hdest "${_rucks_inc_root}/${_hrel}")
            get_filename_component(_hdest_dir "${_hdest}" DIRECTORY)
            file(MAKE_DIRECTORY "${_hdest_dir}")
            configure_file("${_hdr_abs}" "${_hdest}" COPYONLY)
            list(APPEND _inst_headers "${_hdest}")
        endforeach()

        set(_hinst_args inst ${_inst_headers} -l ${_rucks_cli_lang} --inplace)
        if(RUCKS_NO_LOOPS)
            list(APPEND _hinst_args --no-loops)
        endif()
        if(RUCKS_NO_FUNCS)
            list(APPEND _hinst_args --no-funcs)
        endif()
        if(RUCKS_FUNCS)
            list(APPEND _hinst_args --funcs)
        endif()
        if(RUCKS_NO_DEFER)
            list(APPEND _hinst_args --no-defer)
        endif()
        if(_rucks_bucket)
            list(APPEND _hinst_args --bucket ${_rucks_bucket})
        endif()
        foreach(_xfunc IN LISTS RUCKS_EXCLUDE_FUNCS)
            list(APPEND _hinst_args --exclude-funcs "${_xfunc}")
        endforeach()
        execute_process(
            COMMAND ${RUCKS_EXECUTABLE} ${_hinst_args}
            WORKING_DIRECTORY "${_rucks_work_dir}"
            RESULT_VARIABLE _rc
            ERROR_VARIABLE _err
        )
        if(NOT _rc EQUAL 0)
            message(FATAL_ERROR "rucks inst (headers) failed: ${_err}")
        endif()

        # --- Warn when the instrumented headers cannot reach consumers ---
        # The instrumented copies shadow the originals via a PRIVATE include
        # root, so they apply to THIS target's translation units only. That is
        # right for a header whose loops expand inside the library itself (a
        # macro body, say). It is silently wrong for code the header *defines*
        # — templates and inline functions — because a consumer instantiates
        # those in its own TU, compiled against the original headers, and that
        # work goes uncounted with no diagnostic anywhere.
        #
        # Function-entry statements land only in function bodies defined in
        # the header, which is exactly the ODR-shared case, so their presence
        # is the signal. ACC_DECL counts too: a deferring function's entry is
        # the accumulator declaration alone, with no ENSURE. Header-only libraries are the ones that get burned:
        # SoPlex's simplex and LU live in .hpp bodies instantiated inside
        # SCIP's LPI translation units, and its bucket reported 1,861,362 loop
        # iterations against 215,474,089 function entries until the source
        # tree was instrumented in place instead.
        get_target_property(_rucks_ttype ${RUCKS_TARGET} TYPE)
        if(NOT _rucks_ttype STREQUAL "EXECUTABLE"
           AND NOT RUCKS_QUIET_HEADER_SCOPE)
            set(_rucks_body_headers "")
            foreach(_ih IN LISTS _inst_headers)
                file(READ "${_ih}" _ih_text)
                if(_ih_text MATCHES "RUCKS_(FUNC_INC|ENSURE|ACC_DECL)")
                    file(RELATIVE_PATH _ih_rel "${_rucks_inc_root}" "${_ih}")
                    list(APPEND _rucks_body_headers "${_ih_rel}")
                endif()
            endforeach()
            if(_rucks_body_headers)
                list(LENGTH _rucks_body_headers _rucks_nbody)
                string(REPLACE ";" "\n    " _rucks_body_list
                       "${_rucks_body_headers}")
                message(WARNING
                    "rucks_instrument(TARGET ${RUCKS_TARGET}): "
                    "${_rucks_nbody} instrumented header(s) define function "
                    "bodies:\n    ${_rucks_body_list}\n"
                    "The instrumented copies are private to ${RUCKS_TARGET}, "
                    "so any consumer that instantiates these templates or "
                    "inline functions compiles the ORIGINAL, uninstrumented "
                    "code — that work is counted nowhere and the counters "
                    "come back near-empty with no other symptom.\n"
                    "If the bodies are only ever instantiated inside "
                    "${RUCKS_TARGET} this is fine: silence it with "
                    "-DRUCKS_QUIET_HEADER_SCOPE=ON. If this is a header-only "
                    "or template library, instrument the source tree in "
                    "place instead (rucks inst over the headers, with the "
                    "bucket header self-included) so consumers compile the "
                    "instrumented bodies.")
            endif()
        endif()
    endif()

    # rucks_core lib + link + install were handled up front in
    # rucks_instrument() (before the defer), so nothing to do here.

    # --- Inject report calls before last return in the file ---
    if(RUCKS_INJECT_REPORT)
        get_filename_component(_report_abs "${RUCKS_INJECT_REPORT}" ABSOLUTE
            BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
        file(RELATIVE_PATH _report_rel "${CMAKE_CURRENT_SOURCE_DIR}" "${_report_abs}")
        set(_report_file "${_rucks_work_dir}/${_report_rel}")

        if(NOT EXISTS "${_report_file}")
            message(FATAL_ERROR
                "rucks_instrument: INJECT_REPORT file '${RUCKS_INJECT_REPORT}' "
                "was not found in the instrumented set (${_report_file}).")
        endif()

        file(READ "${_report_file}" _content)

        # A bucketed target reports through the registry, whose process-wide
        # entry point is rucks_core_report() — rucks_report() belongs to the
        # unbucketed runtime and isn't declared here. Per-function reporters
        # carry the bucket suffix for the same reason.
        if(_rucks_bucket)
            set(_report_call "    rucks_core_report();")
            if(RUCKS_PER_FUNCTION)
                string(APPEND _report_call
                    "\n    rucks_pf_report_${_rucks_bucket}();")
            endif()
        else()
            set(_report_call "    rucks_report();")
            if(RUCKS_PER_FUNCTION)
                string(APPEND _report_call "\n    rucks_pf_report();")
            endif()
        endif()

        # Insert before the last "return" statement
        string(FIND "${_content}" "return" _last_return REVERSE)
        if(_last_return GREATER -1)
            string(SUBSTRING "${_content}" 0 ${_last_return} _before)
            string(SUBSTRING "${_content}" ${_last_return} -1 _after)
            set(_content "${_before}${_report_call}\n    ${_after}")
            file(WRITE "${_report_file}" "${_content}")
        endif()
    endif()

    # --- Wire into CMake target ---
    target_sources(${RUCKS_TARGET} PRIVATE ${_inst_sources})

    # Force-include runtime headers
    if(MSVC)
        set(_fi "/FI")
    else()
        set(_fi "-include")
    endif()

    target_compile_options(${RUCKS_TARGET} PRIVATE "SHELL:${_fi} ${_rt_h}")

    if(RUCKS_PER_FUNCTION)
        target_compile_options(${RUCKS_TARGET} PRIVATE "SHELL:${_fi} ${_pf_h}")
        target_include_directories(${RUCKS_TARGET} PRIVATE "${_pf_dir}")
    endif()

    target_include_directories(${RUCKS_TARGET} PRIVATE "${_rucks_work_dir}")

    # Restore the source-file-dir search behavior that quoted #includes rely
    # on (`#include "foo.h"` resolving to a peer of the source file). The
    # original dirs are added as PRIVATE include paths so the now-relocated
    # build-tree copies still see their original siblings.
    foreach(_dir IN LISTS _orig_dirs)
        target_include_directories(${RUCKS_TARGET} PRIVATE "${_dir}")
    endforeach()

    # Instrumented headers must shadow the originals. The caller added their
    # own include dirs BEFORE calling us, so a plain append loses to them in
    # CMake's include ordering — BEFORE prepends our root to the front. The
    # root only holds the headers we instrumented; everything else falls
    # through to the original (lower-precedence) include dirs.
    if(_rucks_inc_root)
        target_include_directories(${RUCKS_TARGET} BEFORE PRIVATE "${_rucks_inc_root}")
    endif()
endfunction()


# Install the instrumented copies of the headers passed to
# rucks_instrument(TARGET <t> HEADERS ...), preserving their sub-paths under
# DESTINATION, plus the runtime header so the installed headers are
# self-contained. Use this INSTEAD of installing those headers yourself;
# install any non-instrumented public headers normally. Must be called after
# rucks_instrument() for the same target.
#
# Downstream consumers of the installed headers still need the rucks runtime
# (rucks_rt.h is installed alongside; link the runtime via the EXPORT_SET /
# find_package path) for the instrumented header bodies to compile and count.
function(rucks_install_headers)
    cmake_parse_arguments(RIH "" "TARGET;DESTINATION" "" ${ARGN})
    if(NOT RIH_TARGET)
        message(FATAL_ERROR "rucks_install_headers: TARGET is required")
    endif()
    if(NOT RIH_DESTINATION)
        message(FATAL_ERROR "rucks_install_headers: DESTINATION is required")
    endif()

    get_property(_inc_root GLOBAL PROPERTY _RUCKS_INC_ROOT_${RIH_TARGET})
    get_property(_rels     GLOBAL PROPERTY _RUCKS_HEADER_RELS_${RIH_TARGET})
    get_property(_rt_h     GLOBAL PROPERTY _RUCKS_RT_H_${RIH_TARGET})
    if(NOT _inc_root OR NOT _rels)
        message(FATAL_ERROR
            "rucks_install_headers: no instrumented headers recorded for target "
            "'${RIH_TARGET}'. Call rucks_instrument(TARGET ${RIH_TARGET} "
            "HEADERS ...) before rucks_install_headers().")
    endif()

    foreach(_rel IN LISTS _rels)
        get_filename_component(_subdir "${_rel}" DIRECTORY)
        if(_subdir)
            install(FILES "${_inc_root}/${_rel}"
                DESTINATION "${RIH_DESTINATION}/${_subdir}")
        else()
            install(FILES "${_inc_root}/${_rel}"
                DESTINATION "${RIH_DESTINATION}")
        endif()
    endforeach()

    # The runtime header is referenced by the instrumented headers' injected
    # #include, so it must travel with them.
    if(_rt_h)
        install(FILES "${_rt_h}" DESTINATION "${RIH_DESTINATION}")
    endif()
endfunction()
