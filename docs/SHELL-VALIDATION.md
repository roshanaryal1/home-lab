# Shell script checks

Tracked in #432 under the supply-chain milestone #341.

The `shell-lint` GitHub Actions workflow checks every tracked `*.sh`
file on pull requests to `main` and pushes to `main`.

- Git enumerates only tracked shell scripts. CI checks that enumeration
  succeeds before reading the list.
- The first line determines whether `bash -n` or `sh -n` performs the
  syntax check. An unrecognized interpreter fails instead of being guessed.
- ShellCheck v0.11.0 performs static analysis at warning severity or higher.
  The checks ignore ShellCheck configuration files and `SHELLCHECK_OPTS`.
- CI verifies a pinned SHA-256 before extracting the downloaded Linux x86_64
  archive, then invokes the extracted binary by its absolute path. Action
  dependencies are also pinned by full commit SHA.
- The script paths are printed. CI never executes a project's setup,
  restore, or maintenance script. Syntax checks parse but do not run them.

## Running locally

Run this from the repository root on Linux with a trusted ShellCheck v0.11.0
installed and a Bash shell.

```bash
(
  set -euo pipefail
  file_list=$(mktemp)
  trap 'rm -f -- "$file_list"' EXIT
  git ls-files -z -- '*.sh' > "$file_list"
  files=()
  while IFS= read -r -d '' path; do
    safe_path="./$path"
    case "$(head -n 1 -- "$safe_path")" in
      '#!/bin/bash'|'#!/usr/bin/bash'|'#!/usr/bin/env bash')
        bash -n "$safe_path" ;;
      '#!/bin/sh'|'#!/usr/bin/sh'|'#!/usr/bin/env sh')
        sh -n "$safe_path" ;;
      *) echo "unsupported shell interpreter: $safe_path" >&2; exit 1 ;;
    esac
    files+=("$safe_path")
  done < "$file_list"
  if [ "${#files[@]}" -eq 0 ]; then
    echo "no tracked shell scripts" >&2
    exit 1
  fi
  SHELLCHECK_OPTS= shellcheck --norc --severity=warning -- "${files[@]}"
)
```

**Merge protection:** Adding a workflow does not automatically make it a
required branch-protection check. The repository owner must add the
`shellcheck` job to `main`'s required status checks before this can be
considered a merge-blocking safety control (see #434).

This validates only tracked `*.sh` files and their static structure.
It cannot prove that a script's privileged operations are safe on the
Mac mini or that an interrupted restore works. The owner must still perform
the Mac-only validation steps in `docs/STATUS.md` and the runbooks.
