# Troubleshooting an installation safely

This is a companion to [INSTALL.md](INSTALL.md) and the deployed-Mac
[runbook](../ops/runbook-lab-account-and-daemons.md). It describes diagnosis,
not a successful install test. The remaining fresh-account acceptance check is
[#188](https://github.com/roshanaryal1/home-lab/issues/188).

**Safety rule:** start with read-only commands. Do not make the agent an admin,
disable FileVault, remove operator-key checks, put the model server on the LAN,
turn off the sandbox or bypass a failed audit to make a check green. While
diagnosing, do not run the deployed build in `/opt/homelab` as yourself or as
root (step 1 of "On the deployed Mac" says why). Never run cleanup or restore
commands against data you have not backed up.

## Start here: collect a local diagnosis

Run the diagnosis that matches where you are. Every command in this section
only reads.

### In your checkout, before or during installation

Use the environment that
[INSTALL.md section 3](INSTALL.md#3-create-the-python-environment) built,
through its own interpreter. Do not use `uv run` for this: it locks and syncs
the project before it runs anything, so it can change the environment you are
diagnosing. `REPO` is your clone, as in INSTALL.md section 2.

```sh
PY="$REPO/.venv/bin/python"
if [ -x "$PY" ]; then
  "$PY" -I -B -m lab.cli --version
  LAB_OPERATOR_PUBKEY="$HOME/.lab-operator/operator.pub" "$PY" -I -B -m lab.cli doctor
  LAB_OPERATOR_PUBKEY=/etc/homelab/operator.pub "$PY" -I -B -m lab.cli security-audit
else
  echo "STOP: no environment at $PY; finish INSTALL.md section 3 first"
fi
```

A `STOP` line means a prerequisite is missing. Complete INSTALL.md section 3 as
written rather than letting another command build the environment.

`doctor` here opens its default database, `~/.local/share/home-lab/lab.db`,
not one in the checkout, and nothing in INSTALL.md sections 1 to 5 creates it.
So `database` fails with `no database at`, and `selftest` and `audit_chain`
fail with `cannot read`. That is expected: do not create a database to clear
it. `lab_account` and `permissions` look at that database's folder, so they say
nothing about the lab account here. After `setup-plan --apply`, `services`
lists every `com.homelab` job as not loaded until runbook step 5 starts them.
The lines that tell you something at this stage are `operator_key` (the key
from section 4, or `/etc/homelab/operator.pub` once setup has installed it),
`disk` and `versions`.

`security-audit` checks the deployed paths and the key the services use,
`/etc/homelab/operator.pub`. Which findings fail depends on how far the
installation has got:

| Stage | Your run, from the checkout | The `lab` run of the deployed build (below) |
|---|---|---|
| Before `setup-plan --apply` (INSTALL.md sections 1 to 4) | `deploy`, `services`, `config`, `data` and `public_key` fail: `/opt/homelab`, `/opt/homelab-python`, the `com.homelab` plists, `/etc/homelab` and `/var/homelab` do not exist yet. Once section 4 has made the key, `private_key` fails too: without `/var/homelab` it cannot show that the key belongs to another account than the lab's. | Not possible yet. |
| After `setup-plan --apply` (INSTALL.md section 5, runbook step 2) | Only `deploy` fails, because runbook step 3 creates the two deployed folders. `data` is skipped. Setup installed everything else, so any other `FAIL` is real. | Not possible yet. |
| Deployed (runbook steps 3 and 4) | Every finding is `ok`, and `data` is skipped. | Only `data` fails, for `/var/homelab/lab.db` alone: the supervisor creates it when step 5 starts it. `private_key` is skipped. A build older than #404 also fails `config` (see the permissions row below). |
| Running (runbook step 5 on) | Every finding is `ok`, and `data` is skipped. | Every finding is `ok`, and `private_key` is skipped. The #404 note applies here too. |

Treat a `FAIL` as expected only after checking what it names. Run the audit
again with `--details` in your own Terminal because it prints paths. Check
each path with `ls -ld PATH` as the operator. Before setup, check the parent
with `ls -ld /var/homelab`. If that reports `No such file or directory`, it
accounts for both paths named by `data` because the `lab` account and the
directory have yet to be created. Once setup has closed the directory, check
an individual database finding with `sudo -u lab /bin/ls -ld /var/homelab/lab.db`.
Treat missing paths as expected only at the stage named in the table. The
pathless `services` failure before setup requires confirming that there are
no `com.homelab` plists in `/Library/LaunchDaemons`.

Before setup, dismiss a `private_key` failure only if `/var/homelab` is absent
and you have checked the key itself. Run `/bin/ls -lde "$HOME/.lab-operator/operator.key"`
and compare the owner with `id -un`. Require a regular file owned by the
operator, with no group or other mode bits and no ACL granting access to
anyone else. A normal listing starts with `-rw-------`. Stop setup if the
file is a symlink, the owner or permissions are wrong, or you cannot establish
that the key is private. Treat possible exposure as a security finding and
follow [SECURITY.md](../SECURITY.md). Investigate other unexpected findings
using the permissions row below.

### On the deployed Mac

Diagnose the deployed build as the `lab` account, with the settings the
services actually use. The checkout's code can differ from the deployed commit
(for example, newer migrations make `doctor` report a false schema failure),
and the deployed data folder is closed to every account but `lab`, so your own
account cannot read `/var/homelab/lab.db`. Do the three steps in order, in one
Terminal window.

**1. Check the deployment before running it.** Run the checkout audit above, as
yourself. It reads the owners and modes under `/opt/homelab` and
`/opt/homelab-python` without running any of that code, and the checkout is
yours, so the lab account cannot have changed it. Go on only when `deploy` and
`services` both say `ok`. If either fails, the code or a service definition may
have been writable by an account other than root, so stop. Do not run
the interpreter in the deployed virtual environment as yourself or as root: code that `lab` could
change would then run with access to your files, `operator.key` included.
Python's `-I` does not prevent that. It keeps your environment and the current
folder out of the interpreter; it does not check what is installed. Look at the
reported paths with `--details` and `ls -ld`:

- `deploy` names a path owned by you, with no group or other write bit: that is
  what the ownership block of the
  [update runbook](../ops/runbook-lab-account-and-daemons.md#updating-the-deployed-code)
  leaves when it stops half way. Record the path and see [Service recovery](#service-recovery).
- `services` names a definition owned by you, with no group or other write bit:
  record the definition and see [Service recovery](#service-recovery).
- Anything owned by `lab`, or writable by a group or others: the lab account
  may have changed what it runs. Leave it as it is, so the evidence stays, and
  report it as [SECURITY.md](../SECURITY.md) says. Giving it back to root would
  make the audit pass without making the code trustworthy.

This guide never runs the deployed build as you. Running it as `lab`, which
runs it anyway, gives it nothing new.

**2. Read each service's settings, and stop at any that cannot be read.**

The block lints the installed definitions, then diagnoses the supervisor and
the loop (`tick`) with their own settings. Both jobs use the local model. The
backup directory comes from the backup job's definition.

```sh
(
P=/Library/LaunchDaemons
plutil -lint "$P/com.homelab.supervisor.plist" "$P/com.homelab.tick.plist" \
  "$P/com.homelab.backup.plist" || exit 1

lab_setting() {
  # Keep trailing whitespace too, so exact paths and revisions compare correctly.
  if value=$(plutil -extract "EnvironmentVariables.$1" raw -expect string -n -o - "$P/com.homelab.$2.plist" && printf '.'); then
    value=${value%.}
    case "$value" in
      *[![:space:]]*) return 0 ;;
    esac
  fi
  printf 'STOP: com.homelab.%s has no usable %s\n' "$2" "$1" >&2
  return 1
}
lab_diagnose() (
  lab_setting LAB_OPERATOR_PUBKEY "$1" || return 1
  KEY=$value
  if [ "$KEY" != /etc/homelab/operator.pub ]; then
    printf 'STOP: com.homelab.%s must select /etc/homelab/operator.pub\n' "$1" >&2
    return 1
  fi
  lab_setting LAB_MODEL_URL "$1" || return 1
  URL=$value
  lab_setting LAB_MODEL_NAME "$1" || return 1
  NAME=$value
  lab_setting LAB_MODEL_REVISION "$1" || return 1
  REV=$value
  case "$REV" in
    *[!0123456789abcdef]*) REV= ;;
  esac
  if [ "${#REV}" -ne 40 ] && [ "${#REV}" -ne 64 ]; then
    printf 'STOP: com.homelab.%s needs a full 40- or 64-digit lowercase hex model revision\n' "$1" >&2
    return 1
  fi
  echo "== with the settings of com.homelab.$1"
  result=0
  sudo -u lab /usr/bin/env LAB_OPERATOR_PUBKEY="$KEY" LAB_MODEL_URL="$URL" LAB_MODEL_NAME="$NAME" \
    LAB_MODEL_REVISION="$REV" LAB_BACKUP_DIR="$BDIR" \
    /opt/homelab/.venv/bin/python -I -B -m lab.cli --db /var/homelab/lab.db doctor || result=1
  sudo -u lab /usr/bin/env LAB_OPERATOR_PUBKEY="$KEY" LAB_MODEL_URL="$URL" LAB_MODEL_NAME="$NAME" \
    LAB_MODEL_REVISION="$REV" LAB_BACKUP_DIR="$BDIR" \
    /opt/homelab/.venv/bin/python -I -B -m lab.cli security-audit || result=1
  return "$result"
)

lab_setting LAB_BACKUP_DIR backup || exit 1
BDIR=$value
failed=0
lab_diagnose supervisor || failed=1
lab_diagnose tick || failed=1
exit "$failed"
)
```

`sudo` starts the command in a fresh environment (`env_reset`, `man sudoers`),
so the settings are passed through `/usr/bin/env`. Record any lint failure or
`STOP` line. Missing, non-string or whitespace-only settings prevent the
affected diagnosis. The block runs both checks for every job with usable
settings and returns nonzero if either job or either check fails. With no
backup disk yet the folder can still be `PASTE_BACKUP_DIR`, as allowed in
INSTALL.md section 6. The `backup` check correctly reports `still the placeholder`.

**3. Compare with what launchd has loaded.** The values above come from the
files. launchd keeps the job definition it loaded at bootstrap. Read the
loaded jobs' environment locally:

```sh
sudo launchctl print system/com.homelab.supervisor
sudo launchctl print system/com.homelab.tick
sudo launchctl print system/com.homelab.backup
```

Inspect the output by hand because Apple may change its format (`man launchctl`).
Use `plutil -p` to read the corresponding installed definition. For supervisor
and tick, compare `LAB_MODEL_URL`, `LAB_MODEL_NAME`, `LAB_MODEL_REVISION` and
`LAB_OPERATOR_PUBKEY` separately for each job. Require the installed and loaded
key paths both to equal `/etc/homelab/operator.pub`. Doctor prefers that file
when it exists, and the audit checks ownership and mode, so a green pair of
checks can miss a job pointing at a different key. Require each installed and
loaded model revision to match `MODEL_REV` from
[INSTALL.md section 2](INSTALL.md#2-choose-your-local-variables).
Doctor's `/models` request checks the model ID and cannot verify the revision.
For backup, compare the loaded `LAB_BACKUP_DIR` with its installed value before
using doctor's backup result to judge the scheduled job.

Record any mismatch, absent job, or value you cannot verify as a finding.
Diagnosis ends with those findings. See [Service recovery](#service-recovery)
for an already loaded job whose settings need correcting.

### Reading the results

`doctor` checks the state visible to **the account and environment running
it**. Use the service's `LAB_*` settings (listed in
[INSTALL.md](INSTALL.md#7-first-run), section 7), or a model or backup check
may be marked `not configured` even when the service is configured differently.

- `ok`: the named check passed *as implemented*. For a model or backup
  reported as `not configured`, this does not prove the service works.
- `FAIL`: stop and investigate that named check. The command returns 1 if
  any check fails. Use the remedies below before attempting a deployment.
- `skip`: the check could not be performed in this environment, or does not
  apply. It does not fail `doctor`, but **it does not demonstrate success**.

`security-audit` is a separate read-only check of file owners and modes, the
operator public key and the model URL, with `ok`, `FAIL` and `skip` findings.
It reads `LAB_OPERATOR_PUBKEY` and `LAB_MODEL_URL` from **the environment of
the command**, not from the launchd plists. Without the service's values,
`public_key` fails even on a correct install, and `loopback` reports `ok`
because there is no URL to check, which proves nothing about the service's
endpoint. That is why the checkout run says nothing about the model URL and
step 2 runs the audit once per job. It can also return different findings when
run as the owner or as `lab`: `data` is skipped for an account that cannot see
into the closed data folder, and `private_key` for one that cannot see your
key. Use `--details` only locally: it prints paths for failed findings. The
command does not repair them.

If doctor says `the audit chain breaks at event N`, the chain was read and
failed verification: treat the database and logs as **evidence**. Stop
automated work through the documented operator controls, preserve the
database, and follow the verified backup/restore runbook. Do not edit the
audit chain, reset the queue or blindly rerun non-idempotent tasks. `cannot
read the audit log` is different: the chain was not checked at all (see the
`audit_chain` row).

## Interpret common checks

A deployed build prints only the checks it has. Doctor's `versions`,
`lab_account`, `permissions` and `services` came after `5105422`, the
deployment [STATUS.md](STATUS.md) records (#416).

| Output or symptom | First read-only check | Next action or reference |
|---|---|---|
| `FAIL database`: missing, unreadable or schema mismatch | Confirm which `--db` path, account and interpreter you used. In a checkout before the first run, `no database at` is expected (see Start here). On the deployed Mac, `cannot read ... as a lab database` from the owner account is expected: run it as `lab`, as in Start here. | A missing DB is not repaired by touching a file. If the deployed build says the schema is behind, do not follow its hint to run `lab tasks`: opening the database migrates it, and a migration can be undone only from a backup. Follow the [update runbook](../ops/runbook-lab-account-and-daemons.md#updating-the-deployed-code), which takes a backup, stops the jobs that write the database, and then runs `sudo -u lab /opt/homelab/.venv/bin/python -m lab.cli --db /var/homelab/lab.db migrate --check`. That tries the new migrations on its own private copy and leaves the database unchanged. A newer schema needs the build that wrote it. |
| `FAIL operator_key` | Check that the public key exists at the configured path and cannot be written by other accounts. | Follow [INSTALL.md](INSTALL.md), sections 4 and 5. Never give `operator.key` to the `lab` account or disable signature enforcement. |
| `FAIL model` | Note which job's settings the failing run used (step 2 runs one per job). Check the server window and its loopback `GET /models` response. `doctor` checks the configured model ID against that list. | See the locally pinned model in [INSTALL.md](INSTALL.md), section 8. Record any incorrect `LAB_MODEL_NAME` or `LAB_MODEL_REVISION` for [Service recovery](#service-recovery). Keep the listener on loopback. |
| `FAIL disk` | Check available space on the database volume. Doctor's minimum is 5 GB. | Free space without deleting lab state. The install guide asks for more free space initially because model weights also use disk. |
| `FAIL backup` | Compare the installed and loaded `LAB_BACKUP_DIR` as in step 3. The destination should be an absolute directory with a recent manifest. Doctor flags backups older than 36 hours. `still the placeholder` means the backup folder block of runbook step 4 was skipped, which INSTALL.md section 6 allows until there is a backup disk. | Record any mismatch or missing manifest for the operator's backup maintenance. For a removable volume, check the Full Disk Access entry for `/opt/homelab-backup/lab-backup` in System Settings. A normal Terminal command may lack the launcher's access. Keep Full Disk Access scoped to the launcher. |
| `FAIL selftest` | Check both paths with `sudo -u lab /bin/ls -ld /var/log/homelab/selftest.log /var/log/homelab/selftest.err`. If both are regular files, read them with `sudo -u lab /usr/bin/tail -n 20 /var/log/homelab/selftest.log /var/log/homelab/selftest.err`. Record access errors and any symlink or other file type as findings. Keep the reader as `lab`. Until the first 03:17 run, doctor says `no selftest has been recorded yet`. | See the scheduled selftest procedure in [Service recovery](#rerun-the-scheduled-selftest). |
| `FAIL audit_chain` | Read the whole line. `cannot read the audit log` means the chain was not read at all, for example because there is no database at that path: resolve the `database` line first (which `--db`, which account, whether the file exists). Only `the audit chain breaks at event N` is a chain that was read and failed verification. | For a break at event N, preserve the failing database and do not attempt to rewrite history. Refer to [backup restoration](../ops/runbook-lab-account-and-daemons.md#putting-a-backup-back-into-service) and [incident records](INCIDENTS.md) before recovery. Never restore over a database whose chain was only unreadable. |
| doctor `FAIL services` or `skip services` | Read the labels after `not loaded:` or inspect a skipped job with `sudo launchctl print system/com.homelab.NAME`. Before runbook step 5 every job is unloaded. `com.homelab.chat` stays unloaded until the pairing step in [ops/mac-mini-setup.md](../ops/mac-mini-setup.md#23-chat-through-the-broker-and-retiring-the-raw-shell-bot-239) section 23. `com.homelab.weekly-eval` is optional and needs its four `PASTE_` values first. | Record missing or unverifiable jobs for the operator. Leave activation of missing jobs to the separate deployment procedure, including `com.homelab.watchdog`, which runs the deployed interpreter as root at load, and older root-run `com.homelab.keepawake` definitions. A security-audit `services` FAIL concerns file ownership and modes. See the next row. |
| `FAIL permissions`, `FAIL lab_account`, or a security-audit `deploy`, `services`, `config`, `data`, `public_key` or `private_key` FAIL | Compare with the stage table in Start here first. Then list the paths with `--details` and look at each with `ls -ld`. | A `deploy` or `services` FAIL after deployment: follow step 1 of "On the deployed Mac", and do not run the deployed build as yourself or as root. A `config` FAIL naming only `/etc/homelab/heartbeat-url` or `/etc/homelab/telegram-alert.json`, each a regular file owned by `lab` with mode `-rw-------`, from a deployed build older than #404 (such as `5105422`): a known bug in that build's audit (#403), not a permission fault ([STATUS.md](STATUS.md#waiting-on-the-owner-needs-sudo-hardware-or-a-decision), item 3). Leave the files as they are, since jobs running as `lab` read them, and run the audit again after the next update. Anything else: follow the [lab account isolation steps](../ops/runbook-lab-account-and-daemons.md#step-2-the-lab-account-directories-and-service-files-sudo). Do not use broad `chmod -R` or make `lab` an administrator. |
| security-audit `loopback: FAIL` | Note which job's run failed. Compare each job's `LAB_MODEL_URL` with what launchd has loaded (step 3). The permitted hosts are `127.0.0.1`, `localhost` and `::1`. | Record the incorrect setting for [Service recovery](#service-recovery). Runbook step 4 uses `http://127.0.0.1:8080/v1`. Keep the model server off the LAN. |
| `FAIL versions` | Read doctor's own line: it names the Python that ran it. To ask that interpreter directly, use the path of the failing command: `"$REPO/.venv/bin/python" -V` in a checkout, `sudo -u lab /opt/homelab/.venv/bin/python -V` on the deployed Mac. The project requires Python 3.13 or later (`requires-python` in `pyproject.toml`). | In a checkout, build the environment as INSTALL.md section 3 says (`uv sync --locked`), which uses a Python that uv manages. On the deployed Mac the environment comes from runbook step 3 and the update runbook. Do not replace or upgrade the system Python to make the check pass. |
| Supervisor will not start | Check `sudo -u lab /bin/ls -ld /var/log/homelab/supervisor.err`. If it is a regular file, read it with `sudo -u lab /usr/bin/tail -n 20 /var/log/homelab/supervisor.err`. Record access errors and any symlink or other file type as findings. | Verify the deployment and both public-key settings as in steps 1 to 3. Keep signature enforcement enabled. |
| Model runs out of unified memory | Check the server's cache size and other apps' memory use. | The measured 32 GB setup requires `--prompt-cache-size 1`. Follow the model selection limits in [INSTALL.md](INSTALL.md); the 16 GB and 64 GB tiers are not validated. |
| Update or rollback is needed | Review the current deployed commit, available backup, and queued work first. | From the operator's checkout, use `"$REPO/.venv/bin/python" -I -B -m lab.cli update --plan COMMIT` with a known full commit hash. This prints the operator steps. [The runbook](../ops/runbook-lab-account-and-daemons.md#updating-the-deployed-code) distinguishes rollback before and after a database migration. |

## Service recovery

Use these steps after diagnosis on a running installation. Before restarting
any job here, require deployed `doctor` results of `ok` for `database` and
`audit_chain`, and resolve unexpected account, ownership and permission
findings from both diagnostics. An unreadable or broken chain stops recovery.
Stop here if `doctor` reports a missing or unreadable database or a schema mismatch.
Use the [update runbook](../ops/runbook-lab-account-and-daemons.md#updating-the-deployed-code)
for planned migrations, with a verified backup, database writers stopped,
and `migrate --check` passing on a copy before any writer starts. An idle
queue alone cannot prevent the supervisor or tick from migrating the database
at startup.

For an already loaded `supervisor` or `tick` with stale settings, verify the
definition that you would bootstrap:

1. Require `deploy` and `services` to pass the operator's checkout
   `security-audit`. Lint the installed plist with `plutil -lint`.
2. Use `plutil -p` to compare the installed plist with the corresponding
   definition under `/opt/homelab/ops/launchd` from the trusted deployed
   commit. Require `Label` to equal `com.homelab.NAME`, `UserName` to equal
   `lab`, the full ordered `ProgramArguments` to match, and the executable
   selection to match, including any `Program` or `BundleProgram` key. Stop
   if the definition is missing or any identity or executable check fails.
3. If the installed value needs changing, use the expected values from
   [runbook step 4](../ops/runbook-lab-account-and-daemons.md#step-4-settings-the-service-files-need-sudo).
   Use `sudo plutil -replace EnvironmentVariables.KEY -string VALUE PLIST`
   for an existing key, or `-insert` for an absent key. If only the loaded
   value is stale, leave the file as it is. Repeat checks 1 and 2 after an edit.
   Rerun the installed-settings diagnostics and require the key, loopback and
   model checks to pass, and the installed revision to match `MODEL_REV`.
   Resolve any other finding that affects the job before proceeding.
4. Before stopping the supervisor or tick, check that the queue is idle with
   `sudo -u lab /opt/homelab/.venv/bin/python -I -B -m lab.cli --db /var/homelab/lab.db status`.
   Require a successful command and no queued, leased or running work.

After those checks, set `NAME` to the verified loaded job (`supervisor` or
`tick`). Reload its installed definition:

```sh
sudo launchctl bootout "system/com.homelab.$NAME" &&
  sudo launchctl bootstrap system "/Library/LaunchDaemons/com.homelab.$NAME.plist"
```

Read `launchctl print` again to confirm the loaded user, program and settings,
then repeat the deployed diagnosis. Keep root-run jobs and activation of
unloaded jobs in the operator's deployment procedure.

### Rerun the scheduled selftest

Apply the database, audit-chain and permission checks above first. Run
`sudo launchctl print system/com.homelab.selftest` and verify the **loaded**
job's effective user is `lab`, its program and complete arguments match the
trusted deployed `ops/launchd/com.homelab.selftest.plist`, and it uses the
expected database (`/var/homelab/lab.db`) and alert configuration
(`/etc/homelab/alert.json`). Compare the working directory and environment
with the expected definition too. The installed file alone cannot establish
what launchd will run. Stop if any value differs or if the output does not
establish the user, executable or arguments.

Once verified, `sudo launchctl kickstart system/com.homelab.selftest` runs
the loaded job. It adds a result to the database's event log and can send an
alert. Read both logs again as `lab`.

## When not to continue

Stop before any new privileged operation, external connector or release if an
operator signature is missing, any audit-chain check fails, an unexpected
permission change is observed, or a restore has not been verified. A passing
CLI command is not a substitute for the end-to-end drills on the target Mac.

The owner-only follow-ups and the exact deployed commit known to the project
are tracked in [STATUS.md](STATUS.md). This guide is not proof those steps
have been performed. In particular, #70 (database/account boundary), #77
(power/FileVault) and #91 (recovery drills) remain separate acceptance gates.

## Share a diagnostic report without exposing data

Keep raw command output on your own Mac. Before sharing even a short report:

1. Record the affected **check names and outcomes**, not complete logs.
2. Include the non-sensitive operating-system major version, memory tier,
   expected versus observed behavior, and the Git commit identifier.
3. Replace local usernames, home directories and machine-specific paths with
   placeholders. Do not publish database paths that expose identity.
4. Remove tokens, authorization headers, bot and chat IDs, private/public-key
   contents, signed approvals, model request payloads, raw task text,
   customer content, secrets and callback URLs. Never upload the database,
   `.env`, operator-key files, `launchctl print` output or the complete service
   configuration.
5. If a security boundary might be involved, use the reporting instructions
   in [SECURITY.md](../SECURITY.md) instead of posting exploit detail to a
   public issue.

Do not assume that a command is safe to share merely because it was read-only.
Read-only diagnostics can still disclose sensitive paths and metadata.

## Fresh-install verification

Only an actual test on a separate, suitable Apple silicon Mac or fresh user
can finish [#188](https://github.com/roshanaryal1/home-lab/issues/188).
Follow [ops/install-validation.md](../ops/install-validation.md) in its existing
order and fill out the [validation record
template](../ops/install-validation-template.md). Mark skipped steps as
not demonstrated. No CI result or review of this document replaces that test.
