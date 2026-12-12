#!/bin/bash

set -eu
set -o pipefail

CSL_ARG=""
if test -f gbt7714.csl; then
  CSL_ARG="--csl=gbt7714.csl"
fi

exec pandoc \
  --citeproc \
  --bibliography=ref.bib \
  $CSL_ARG \
  --number-sections=true \
  proposal.tex \
  -o ../proposal.docx