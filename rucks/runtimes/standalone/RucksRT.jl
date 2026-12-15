"""rucks runtime — work counter for Julia.

When RUCKS_LIB is set (or a librucks_rt shared library is found), counters
are shared with C/C++ code in the same process via the pointer API.
Otherwise, falls back to pure-Julia counters (standalone mode).
"""
module RucksRT

# ── try to load the C runtime for cross-language counting ────────────
const _lib = Ref{Ptr{Nothing}}(C_NULL)
const _loop_ptr = Ref{Ptr{UInt64}}(C_NULL)
const _func_ptr = Ref{Ptr{UInt64}}(C_NULL)

function _try_load_lib()
    candidates = String[]
    env = get(ENV, "RUCKS_LIB", "")
    if !isempty(env)
        push!(candidates, env)
    end
    ext = Sys.isapple() ? "dylib" : Sys.iswindows() ? "dll" : "so"
    push!(candidates, "librucks_rt.$ext")
    push!(candidates, joinpath(".", "librucks_rt.$ext"))
    for path in candidates
        try
            lib = Libdl.dlopen(path)
            _lib[] = lib
            lp = ccall(Libdl.dlsym(lib, :rucks_loop_counter_ptr),
                       Ptr{UInt64}, ())
            fp = ccall(Libdl.dlsym(lib, :rucks_func_counter_ptr),
                       Ptr{UInt64}, ())
            _loop_ptr[] = lp
            _func_ptr[] = fp
            return
        catch
            continue
        end
    end
end

function __init__()
    _try_load_lib()
end

# ── fallback: pure-Julia counters ────────────────────────────────────
const _jl_loop_count = Ref{UInt64}(0)
const _jl_func_count = Ref{UInt64}(0)

function loop_inc(n::UInt64 = UInt64(1))
    if _loop_ptr[] != C_NULL
        unsafe_store!(_loop_ptr[], unsafe_load(_loop_ptr[]) + n)
        return unsafe_load(_loop_ptr[])
    end
    _jl_loop_count[] += n
    return _jl_loop_count[]
end

function func_inc()
    if _func_ptr[] != C_NULL
        unsafe_store!(_func_ptr[], unsafe_load(_func_ptr[]) + 1)
        return unsafe_load(_func_ptr[])
    end
    _jl_func_count[] += 1
    return _jl_func_count[]
end

function loop_count()
    if _lib[] != C_NULL
        return ccall(Libdl.dlsym(_lib[], :rucks_loop_count), UInt64, ())
    end
    return _jl_loop_count[]
end

function func_count()
    if _lib[] != C_NULL
        return ccall(Libdl.dlsym(_lib[], :rucks_func_count), UInt64, ())
    end
    return _jl_func_count[]
end

total_count() = loop_count() + func_count()

function reset()
    if _lib[] != C_NULL
        ccall(Libdl.dlsym(_lib[], :rucks_reset), Cvoid, ())
    else
        _jl_loop_count[] = 0
        _jl_func_count[] = 0
    end
end

function report()
    if _lib[] != C_NULL
        ccall(Libdl.dlsym(_lib[], :rucks_report), Cvoid, ())
    else
        println(stderr, "RUCKS_LOOPS=$(_jl_loop_count[])")
        println(stderr, "RUCKS_FUNCS=$(_jl_func_count[])")
        println(stderr, "RUCKS_TOTAL=$(_jl_loop_count[] + _jl_func_count[])")
    end
end

using Libdl

export loop_inc, func_inc, loop_count, func_count, total_count, reset, report

end # module
