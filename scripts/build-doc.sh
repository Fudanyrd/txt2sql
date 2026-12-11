#!/bin/bash

set -eu
set -o pipefail
export PATH="$PATH:/tmp/texlive/bin:/tmp/texlive/bin/x86_64-linux"
latex_flags="-halt-on-error -interaction=nonstopmode"
xelatex $latex_flags proposal.tex
bibtex proposal.aux
for i in 1 2; do 
  xelatex $latex_flags proposal.tex; 
done
