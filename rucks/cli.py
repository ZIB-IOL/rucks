"""Command-line interface for rucks."""

import argparse
import difflib
import glob
import os
import subprocess
import sys

from .engine import process_source
from .language import LANGUAGES, language_for_file
from .runtimes import (
    DEFAULT_RUNTIMES, generate_pf_header, generate_pf_source,
    inject_atexit, render_bucket_runtime, validate_bucket_name,
)
from .threading_detect import warn_if_threaded


# ─────────────────────────────────────────────────────────────────────
# File collection helpers
# ─────────────────────────────────────────────────────────────────────

def _collect_files(args):
    """Collect files from positional args, expanding directories."""
    paths = list(args.paths) if hasattr(args, 'paths') else []
    lang = getattr(args, 'lang', None)
    if lang:
        all_exts = LANGUAGES[lang].extensions
    else:
        all_exts = set()
        for cfg in LANGUAGES.values():
            all_exts |= cfg.extensions

    files = []
    for p in paths:
        if os.path.isdir(p):
            for ext in sorted(all_exts):
                pattern = os.path.join(p, '**/*' + ext)
                files.extend(sorted(glob.glob(pattern, recursive=True)))
        else:
            files.append(p)

    exclude = getattr(args, 'exclude', []) or []
    if exclude:
        files = [f for f in files if not any(ex in f for ex in exclude)]
    return files


_HEADER_EXTS = {'.h', '.hpp', '.hh', '.hxx', '.H', '.hpp', '.inc'}


def _is_header(filepath):
    """True if *filepath* is a C/C++ header (compiled across many TUs)."""
    return os.path.splitext(filepath)[1] in _HEADER_EXTS


def _resolve_lang(filepath, args):
    """Resolve the Language for a file, applying CLI overrides."""
    lang = getattr(args, 'lang', None)
    if lang:
        return LANGUAGES[lang]
    if getattr(args, 'h_as_cpp', False) and filepath.endswith('.h'):
        return LANGUAGES['cpp']
    return language_for_file(filepath)


def _compute_outpath(filepath, args):
    """Compute output path for a file. Returns None for inplace."""
    if getattr(args, 'inplace', False):
        return None
    outdir = getattr(args, 'output', None) or 'rucks_out'
    relpath = os.path.relpath(filepath) if os.path.isabs(filepath) else filepath
    parts = [p for p in os.path.normpath(relpath).split(os.sep) if p != '..']
    return os.path.join(outdir, *parts)


# ─────────────────────────────────────────────────────────────────────
# Commands
# ─────────────────────────────────────────────────────────────────────

def _find_setjmp_users(files, args):
    """Files that reference setjmp/longjmp, for the deferred-counting guard.

    Only languages that actually defer are checked; everything else is
    unaffected by the accumulator and should not be blocked by it.
    """
    hits = []
    for f in files:
        try:
            lang = _resolve_lang(f, args)
        except ValueError:
            continue
        if not getattr(lang, 'supports_accumulator', False):
            continue
        try:
            with open(f, 'rb') as fh:
                blob = fh.read()
        except OSError:
            continue
        if b'setjmp' in blob or b'longjmp' in blob:
            hits.append(f)
    return hits


def cmd_instrument(args):
    """Instrument source files with work counters."""
    files = _collect_files(args)
    if not files:
        print("No files to instrument.", file=sys.stderr)
        return 1

    inplace = getattr(args, 'inplace', False)
    patch = getattr(args, 'patch', False)
    dry_run = getattr(args, 'dry_run', False)
    add_include = not getattr(args, 'no_include', False)
    track_loops = not getattr(args, 'no_loops', False)
    # Function-entry counting is opt-in. On real C++ codebases most entries
    # come from trivial accessors and constructors, where the counter costs
    # more than the function body does and the count reflects C++ boilerplate
    # rather than work. --funcs turns it on; --no-loops implies it, since
    # otherwise there would be nothing left to instrument.
    track_funcs = getattr(args, 'funcs', False) or not track_loops
    if getattr(args, 'no_funcs', False):
        track_funcs = False
    per_function = getattr(args, 'per_function', False)
    bucket = getattr(args, 'bucket', None)

    if not track_loops and not track_funcs:
        print("Error: --no-loops and --no-funcs cannot both be specified.",
              file=sys.stderr)
        return 1
    if bucket:
        try:
            validate_bucket_name(bucket)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1

    # Deferred loop counting keeps a loop's count in a local accumulator
    # and flushes it when the function returns. longjmp() discards the
    # frames it jumps over WITHOUT running destructors or cleanup
    # handlers, so any count still pending in them is lost — and not just
    # in the function that calls longjmp, but in every frame between it
    # and the matching setjmp. Those intermediate frames never name
    # longjmp themselves, so there is nothing reliable to detect
    # per-function. Refuse rather than under-report silently.
    defer = not getattr(args, 'no_defer', False)
    if defer:
        offenders = _find_setjmp_users(files, args)
        if offenders:
            shown = '\n'.join(f'    {f}' for f in offenders[:5])
            more = (f'\n    ... and {len(offenders) - 5} more'
                    if len(offenders) > 5 else '')
            print(
                'Error: deferred loop counting is unsafe in code that uses '
                'setjmp/longjmp.\n'
                '  A longjmp discards intervening stack frames without '
                'running the\n'
                '  cleanup that flushes pending loop counts, so counts would '
                'be too low.\n'
                f'  Found in:\n{shown}{more}\n'
                '  Re-run with --no-defer to count directly into the counter '
                'instead.',
                file=sys.stderr)
            return 1

    total = 0
    file_count = 0
    patch_lines = []
    all_sources = []
    shared_func_map = {} if per_function else None

    for f in files:
        try:
            lang = _resolve_lang(f, args)
        except ValueError as e:
            print(f"  skip  {f} ({e})", file=sys.stderr)
            continue

        with open(f, 'rb') as fh:
            source = fh.read()
        all_sources.append(source)

        pf_prefix = ''
        if per_function:
            prefix_map = getattr(args, 'pf_prefix_map', None)
            if prefix_map:
                for mapping in prefix_map:
                    substr, _, name = mapping.partition('=')
                    if substr and name and substr in f:
                        pf_prefix = f'{name}::'
                        break
            if not pf_prefix and getattr(args, 'pf_prefix', 'file') == 'file':
                stem = os.path.splitext(os.path.basename(f))[0]
                pf_prefix = f'{stem}::'

        # A bucketed header carries bucket-suffixed macros that must be
        # defined wherever it is #included — including foreign-bucket TUs
        # that don't force-include this bucket's runtime. So header files
        # always self-include their bucket runtime, even under
        # --no-include (which only governs the force-include .c path).
        file_add_include = add_include
        if bucket and not add_include and _is_header(f):
            file_add_include = True

        result, n, func_map = process_source(
            source, lang, add_include=file_add_include,
            track_loops=track_loops, track_funcs=track_funcs,
            per_function=per_function, func_map=shared_func_map,
            pf_prefix=pf_prefix, bucket=bucket, defer=defer,
            exclude_funcs=getattr(args, 'exclude_funcs', []), source_path=f)

        if n > 0:
            orig_lines = source.decode().splitlines(keepends=True)
            new_lines = result.decode().splitlines(keepends=True)
            diff = list(difflib.unified_diff(
                orig_lines, new_lines,
                fromfile=f'a/{f}', tofile=f'b/{f}'))
            patch_lines.extend(diff)

            if not patch and not dry_run:
                if inplace:
                    with open(f, 'wb') as fh:
                        fh.write(result)
                else:
                    outpath = _compute_outpath(f, args)
                    os.makedirs(os.path.dirname(outpath) or '.', exist_ok=True)
                    with open(outpath, 'wb') as fh:
                        fh.write(result)

            if not patch:
                symbol = "~" if dry_run else "+"
                dest = f if (inplace or dry_run) else _compute_outpath(f, args)
                print(f"  {symbol} {dest}  ({n} sites, {lang.name})")
            file_count += 1
        total += n

    if per_function and shared_func_map and not dry_run and not patch:
        pf_header = generate_pf_header(shared_func_map, bucket=bucket)
        pf_source = generate_pf_source(shared_func_map, bucket=bucket)
        sfx = f'_{bucket}' if bucket else ''
        if inplace:
            pf_dir = os.path.dirname(files[0]) or '.'
        else:
            pf_dir = getattr(args, 'output', None) or 'rucks_out'
        os.makedirs(pf_dir, exist_ok=True)
        for name, content in [(f'rucks_pf_rt{sfx}.h', pf_header),
                              (f'rucks_pf_rt{sfx}.c', pf_source)]:
            path = os.path.join(pf_dir, name)
            with open(path, 'w') as fh:
                fh.write(content)
            print(f"  + {path}")
        print(f"  ({len(shared_func_map)} functions tracked)")

    if patch:
        sys.stdout.writelines(patch_lines)
    elif total == 0:
        print("No instrumentation sites found.")
    else:
        verb = "Would instrument" if dry_run else "Instrumented"
        print(f"\n{verb} {total} sites across {file_count} files.")
        if not dry_run and not inplace:
            outdir = getattr(args, 'output', None) or 'rucks_out'
            print(f"Output: {outdir}/")

    if not dry_run and not patch and patch_lines:
        patch_dir = '.rucks'
        os.makedirs(patch_dir, exist_ok=True)
        patch_path = os.path.join(patch_dir, 'patch')
        with open(patch_path, 'w') as fh:
            fh.writelines(patch_lines)
        print(f"Saved patch to {patch_path} (use `rucks clean` to reverse)")

    if total > 0 and not patch:
        warn_if_threaded(all_sources)

    return 0


def cmd_check(args):
    """Dry-run: show what would be instrumented."""
    args.dry_run = True
    args.inplace = True
    args.patch = False
    return cmd_instrument(args)


def cmd_clean(args):
    """Remove rucks instrumentation by reversing the saved patch."""
    patch_path = os.path.join('.rucks', 'patch')
    if not os.path.exists(patch_path):
        print("No saved patch found (.rucks/patch).", file=sys.stderr)
        print("Run `rucks inst` first — it saves a patch for reversal.",
              file=sys.stderr)
        return 1
    try:
        result = subprocess.run(
            ['patch', '-R', '-p1', '-i', patch_path],
            capture_output=True, text=True)
    except FileNotFoundError:
        print("Error: 'patch' command not found. Install it and retry.",
              file=sys.stderr)
        return 1
    if result.returncode != 0:
        print("Patch could not be applied cleanly.", file=sys.stderr)
        if result.stderr:
            print(result.stderr.rstrip(), file=sys.stderr)
        return 1
    patched = [l for l in result.stdout.splitlines()
               if l.startswith('patching file')]
    for line in patched:
        print(f"  - {line.removeprefix('patching file ')}")
    os.remove(patch_path)
    print(f"\nReversed {len(patched)} files from saved patch.")
    return 0


def cmd_init(args):
    """Generate runtime files for a project."""
    lang = args.lang
    outdir = args.dir or '.'
    atexit_report = getattr(args, 'atexit', False)
    bucket = getattr(args, 'bucket', None)

    if bucket:
        if lang and lang not in ('c', 'cpp', 'fortran'):
            print(f"Error: --bucket is only supported for C/C++/Fortran "
                  f"(got --lang {lang}).", file=sys.stderr)
            return 1
        try:
            validate_bucket_name(bucket)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return _cmd_init_bucket(
            bucket, outdir, args.force, atexit_report, lang or 'c')

    if lang:
        files_to_write = [lang]
        if lang in ('c', 'cpp'):
            files_to_write.append('c_source')
    else:
        files_to_write = [k for k in DEFAULT_RUNTIMES if k != 'cpp']

    written = []
    for key in files_to_write:
        rt = DEFAULT_RUNTIMES[key]
        content = rt['content']
        path = os.path.join(outdir, rt['filename'])
        if os.path.exists(path) and not args.force:
            print(f"  exists  {path} (use --force to overwrite)", file=sys.stderr)
            continue
        if atexit_report and key == 'c_source':
            content = inject_atexit(content, is_source=True)
        os.makedirs(outdir, exist_ok=True)
        with open(path, 'w') as f:
            f.write(content)
        print(f"  + {path}")
        written.append(path)

    if written:
        print(f"\nWrote {len(written)} runtime file(s).")
        if any(f.endswith('rucks_rt.c') for f in written):
            print(f"Compile and link rucks_rt.c with your project "
                  f"(or use: cc -c {outdir}/rucks_rt.c -lpthread)")
    else:
        print("Nothing to write.")
    return 0


def _cmd_init_bucket(bucket, outdir, force, atexit_report, lang='c'):
    """Emit a bucket runtime, plus its shared C registry backend."""
    files = render_bucket_runtime(bucket, language=lang)
    if atexit_report:
        files[f'rucks_rt_{bucket}.c'] = inject_atexit(
            files[f'rucks_rt_{bucket}.c'], is_source=True,
            report='rucks_core_report')
    os.makedirs(outdir, exist_ok=True)
    written = []
    for filename, content in files.items():
        path = os.path.join(outdir, filename)
        if os.path.exists(path) and not force:
            print(f"  exists  {path} (use --force to overwrite)", file=sys.stderr)
            continue
        with open(path, 'w') as f:
            f.write(content)
        print(f"  + {path}")
        written.append(path)
    if written:
        print(f"\nWrote {len(written)} runtime file(s) for bucket '{bucket}'.")
        if lang == 'fortran':
            print(f"Compile {outdir}/rucks_rt_{bucket}.c and "
                  f"{outdir}/rucks_core.c with a C compiler, compile "
                  f"{outdir}/rucks_rt_{bucket}_fortran.f90 before instrumented "
                  f"Fortran sources, then link all objects with -lpthread.")
        else:
            print(f"Compile and link rucks_rt_{bucket}.c and rucks_core.c with your project "
                  f"(or use: cc -c {outdir}/rucks_rt_{bucket}.c {outdir}/rucks_core.c "
                  f"-lpthread)")
    else:
        print("Nothing to write.")
    return 0


def cmd_languages(args):
    """List supported languages."""
    for name, lang in sorted(LANGUAGES.items()):
        exts = ', '.join(sorted(lang.extensions))
        loops = ', '.join(sorted(lang.loop_types))
        funcs = ', '.join(sorted(lang.func_types))
        print(f"  {name:6s}  extensions: {exts}")
        print(f"          loops: {loops}")
        print(f"          functions: {funcs}")
        print(f"          counters: {lang.loop_counter} / {lang.func_counter}")
        print()
    return 0


def cmd_version(args):
    """Print version."""
    from . import __version__
    print(f"rucks {__version__}")
    return 0


# ─────────────────────────────────────────────────────────────────────
# argparse plumbing
# ─────────────────────────────────────────────────────────────────────

USAGE = """\
rucks — Multi-language work counter using tree-sitter.

commands:
  inst [paths...]    Instrument source files (copies to rucks_out/ by default)
  check [paths...]   Dry-run: show what would be instrumented
  clean              Reverse instrumentation using saved patch
  init [dir]         Generate runtime files
  langs              List supported languages
  version            Print version

options:
  -l, --lang LANG    Force language (c, cpp, rust, python)
  -o, --output DIR   Output directory (default: rucks_out/)
  -i, --inplace      Modify files in place instead of copying
  -p, --patch        Output a unified diff instead of writing files
  --exclude STR      Exclude paths containing STR (repeatable)
  --exclude-funcs G  Skip functions matching GLOB (repeatable)
  -n, --dry-run      Preview without modifying files

examples:
  rucks inst src/                          # copies to rucks_out/src/...
  rucks inst src/ -o build/                # copies to build/src/...
  rucks inst src/ --inplace                # modifies originals
  rucks inst src/ --patch > changes.patch  # generate a patch file
  rucks inst src/ --patch | git apply      # apply directly
  rucks check .
  rucks clean                              # reverse last instrumentation
  rucks init src/                          # default (multi-TU, thread-safe)
"""


def _add_file_args(parser):
    """Add the common paths/lang/exclude arguments to a subparser."""
    parser.add_argument('paths', nargs='*',
                        help='Files or directories (dirs are expanded recursively)')
    parser.add_argument('-l', '--lang', choices=list(LANGUAGES.keys()),
                        help='Force language (default: auto-detect)')
    parser.add_argument('--exclude', action='append', default=[],
                        help='Exclude paths containing this substring (repeatable)')


def main():
    parser = argparse.ArgumentParser(
        prog='rucks',
        description='rucks — Multi-language work counter using tree-sitter.',
        usage=USAGE,
    )
    sub = parser.add_subparsers(dest='command')

    p_inst = sub.add_parser('instrument', aliases=['inst'],
                            help='Instrument source files with work counters')
    _add_file_args(p_inst)
    p_inst.add_argument('-o', '--output', metavar='DIR',
                        help='Output directory (default: rucks_out/)')
    p_inst.add_argument('-i', '--inplace', action='store_true',
                        help='Modify files in place instead of copying')
    p_inst.add_argument('-p', '--patch', action='store_true',
                        help='Output a unified diff instead of writing files')
    p_inst.add_argument('-n', '--dry-run', action='store_true',
                        help='Show what would change without modifying files')
    p_inst.add_argument('--no-include', action='store_true',
                        help='Skip adding #include/import for runtime header '
                             '(useful when header is provided via compiler flags)')
    p_inst.add_argument('--no-loops', action='store_true',
                        help='Skip loop instrumentation (function calls only)')
    p_inst.add_argument('--funcs', action='store_true',
                        help='Also count function entries (off by default: on '
                             'C++ codebases most entries are trivial accessors '
                             'and constructors, which cost more to count than '
                             'to run)')
    p_inst.add_argument('--no-funcs', action='store_true',
                        help='Skip function call instrumentation (the default; '
                             'kept for compatibility)')
    p_inst.add_argument('--exclude-funcs', action='append', default=[],
                        metavar='GLOB',
                        help='Skip functions whose name matches GLOB (fnmatch '
                             'glob, repeatable). Both the entry counter and '
                             'the loops inside a skipped function are left '
                             'uninstrumented.')
    p_inst.add_argument('--no-defer', action='store_true',
                        help='Count each loop iteration straight into the '
                             'counter instead of accumulating locally and '
                             'flushing at function exit. Required for code '
                             'using setjmp/longjmp, and for counts that must '
                             'be exact while a call is still on the stack')
    p_inst.add_argument('--per-function', '--pf', action='store_true',
                        help='Track loop iterations per enclosing function (C/C++ only)')
    p_inst.add_argument('--pf-prefix', choices=['file', 'none'], default='file',
                        help='Per-function name prefix: "file" (default) uses the source file stem, '
                             '"none" uses bare function names')
    p_inst.add_argument('--pf-prefix-map', action='append', metavar='SUBSTR=NAME',
                        help='Map path substring to a project prefix (e.g. /soplex_src/=soplex). '
                             'Overrides --pf-prefix for matching files. Repeatable.')
    p_inst.add_argument('--bucket', metavar='NAME',
                        help='Per-project bucket. Counters for these sources go into a '
                             '"bucket"; multiple projects can be linked together and read '
                             'each other\'s counts via rucks_loops("name") / rucks_funcs("name"). '
                             'Pair with `rucks init --bucket NAME`. Supports C/C++/Fortran.')
    p_inst.add_argument('--h-as-cpp', dest='h_as_cpp', action='store_true',
                        help='Parse .h files as C++ instead of C. Use for C++ '
                             'projects where headers contain namespaces, '
                             'templates, or other C++ constructs that the C '
                             'parser misclassifies.')
    p_inst.set_defaults(func=cmd_instrument)

    p_check = sub.add_parser('check',
                             help='Dry-run: show what would be instrumented')
    _add_file_args(p_check)
    p_check.add_argument('--no-loops', action='store_true',
                         help='Skip loop instrumentation (function calls only)')
    p_check.add_argument('--funcs', action='store_true',
                         help='Also count function entries (off by default)')
    p_check.add_argument('--no-funcs', action='store_true',
                         help='Skip function call instrumentation (the default; '
                              'kept for compatibility)')
    p_check.add_argument('--exclude-funcs', action='append', default=[],
                         metavar='GLOB',
                         help='Skip functions whose name matches GLOB (fnmatch '
                              'glob, repeatable); entry counter and loops inside '
                              'are left uninstrumented')
    p_check.add_argument('--no-defer', action='store_true',
                         help='Count directly instead of deferring to a '
                              'function-scoped accumulator')
    p_check.add_argument('--per-function', '--pf', action='store_true',
                         help='Track loop iterations per enclosing function (C/C++ only)')
    p_check.add_argument('--h-as-cpp', dest='h_as_cpp', action='store_true',
                         help='Parse .h files as C++ instead of C.')
    p_check.set_defaults(func=cmd_check)

    p_clean = sub.add_parser('clean',
                             help='Reverse instrumentation using saved patch')
    p_clean.set_defaults(func=cmd_clean)

    p_init = sub.add_parser('init',
                            help='Generate runtime files for your project')
    p_init.add_argument('dir', nargs='?', default='.',
                        help='Output directory (default: current directory)')
    p_init.add_argument('-l', '--lang', choices=list(LANGUAGES.keys()),
                        help='Language to generate runtime for (default: all)')
    p_init.add_argument('-f', '--force', action='store_true',
                        help='Overwrite existing files')
    p_init.add_argument('--atexit', action='store_true',
                        help='Auto-report counters on process exit via atexit()')
    p_init.add_argument('--bucket', metavar='NAME',
                        help='Generate a bucketed runtime (rucks_rt_NAME.{h,c}) plus '
                             'rucks_core.{h,c}. Lets multiple projects in one binary '
                             'keep separate counters; read others via rucks_loops("name"). '
                             'Supports C/C++/Fortran.')
    p_init.set_defaults(func=cmd_init)

    p_langs = sub.add_parser('languages', aliases=['langs'],
                             help='List supported languages')
    p_langs.set_defaults(func=cmd_languages)

    p_ver = sub.add_parser('version', help='Print version')
    p_ver.set_defaults(func=cmd_version)

    args = parser.parse_args()
    if not hasattr(args, 'func'):
        print(USAGE)
        return 1
    return args.func(args)
