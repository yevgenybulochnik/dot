#!/usr/bin/env bash
# Set up a new machine: uv, dot and my dotfiles. Safe to run again.
set -euo pipefail

# The branch or tag of dot to install. To try another one: DOT_REF=my-branch ./bootstrap.sh
DOT_REF="${DOT_REF:-main}"

if ! command -v git >/dev/null; then
    echo "bootstrap: git is missing. Install it first, then run this again." >&2
    exit 1
fi

if ! command -v uv >/dev/null; then
    curl -LsSf https://astral.sh/uv/install.sh | sh

    # uv adds ~/.local/bin to PATH for new shells; this does it for the current script.
    # There's no env file if ~/.local/bin was already on PATH.
    if [ -f "$HOME/.local/bin/env" ]; then
        . "$HOME/.local/bin/env"
    fi
fi

uv tool install "git+https://github.com/yevgenybulochnik/dot@$DOT_REF"

if [ ! -d "$HOME/dotfiles" ]; then
    git clone https://github.com/yevgenybulochnik/dotfiles.git "$HOME/dotfiles"
fi

dot init "$HOME/dotfiles"
# --yes: files in the way are moved aside without asking, and dot unlink puts them back.
dot link --all --yes
