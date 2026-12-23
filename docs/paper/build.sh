#!/bin/bash
# Collect the results, regenerate tables and figures, compile build/paper/main.pdf.
# Needs pdflatex with IEEEtran, algorithms/algorithmicx, pgf; matplotlib for the figures.
set -e
here=$(cd "$(dirname "$0")" && pwd); root=$here/../..
[ "$1" = --no-collect ] || /usr/bin/python3 "$root/backend/desync/report.py" >/dev/null
/usr/bin/python3 "$here/tables.py" >/dev/null
/usr/bin/python3 "$here/figures.py" >/dev/null
out=$root/build/paper; mkdir -p "$out"; cd "$here"
tex() { pdflatex -interaction=nonstopmode -halt-on-error -output-directory "$out" main.tex >"$out/tex.log" || { grep -A3 '^!' "$out/tex.log"; exit 1; }; }
tex; (cd "$out" && BIBINPUTS="$here" bibtex main >bib.log || cat bib.log); tex; tex
grep -E 'undefined|Overfull \\hbox \([0-9]{2,}' "$out/tex.log" || true
grep 'Output written' "$out/tex.log"
