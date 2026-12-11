#!/bin/bash

set -eu
set -o pipefail

sudo apt-get update
sudo apt-get install -y libfontconfig1 perl wget --no-install-recommends
wget https://mirrors.rit.edu/CTAN/systems/texlive/tlnet/install-tl-unx.tar.gz -O tl.tgz
tar xzf tl.tgz
cd install-tl-*
test -f ../.github/workflows/tl.profile
./install-tl --no-interaction --profile=../.github/workflows/tl.profile
export PATH="$PATH:/tmp/texlive/bin:/tmp/texlive/bin/x86_64-linux"
tlmgr install pgf caption standalone footmisc preview pdftex xetex \
  libertinus-fonts lm-math siunitx psnfss url \
  bibtex biblatex biber biblatex-gb7714-2015 \
  ctex amsmath amsfonts xcolor colortbl natbib hyperref xits xstring
tlmgr update --self --all --no-auto-install --repository=https://mirrors.rit.edu/CTAN/systems/texlive/tlnet
