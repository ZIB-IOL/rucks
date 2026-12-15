! rucks runtime — standalone work counter for Fortran.
module rucks_rt
    implicit none
    integer(8), save :: rucks_loop_count_ = 0
    integer(8), save :: rucks_func_count_ = 0
contains
    subroutine rucks_loop_inc()
        rucks_loop_count_ = rucks_loop_count_ + 1
    end subroutine rucks_loop_inc

    subroutine rucks_func_inc()
        rucks_func_count_ = rucks_func_count_ + 1
    end subroutine rucks_func_inc

    function rucks_loop_count() result(n)
        integer(8) :: n
        n = rucks_loop_count_
    end function rucks_loop_count

    function rucks_func_count() result(n)
        integer(8) :: n
        n = rucks_func_count_
    end function rucks_func_count

    function rucks_total_count() result(n)
        integer(8) :: n
        n = rucks_loop_count_ + rucks_func_count_
    end function rucks_total_count

    subroutine rucks_reset()
        rucks_loop_count_ = 0
        rucks_func_count_ = 0
    end subroutine rucks_reset

    subroutine rucks_report()
        write(0, '(A,I0)') 'RUCKS_LOOPS=', rucks_loop_count_
        write(0, '(A,I0)') 'RUCKS_FUNCS=', rucks_func_count_
        write(0, '(A,I0)') 'RUCKS_TOTAL=', rucks_loop_count_ + rucks_func_count_
    end subroutine rucks_report
end module rucks_rt
