#!/usr/bin/env bash
# Sequential autonomous task-loop driver. It deliberately starts at most one
# agent invocation at a time and passes heavyweight work through the
# cgroup-enforced 4 GiB wrapper. Implementation and heavyweight verification
# are separate phases so rustc does not share a cgroup with an active agent.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TASKFILE="$ROOT/.devin/taskfile.sh"
TASKS="$ROOT/.devin/TestOrchestrator-Task.md"
WORKLOG="$ROOT/.devin/WORKLOG.md"
PROMPT_DIR="$ROOT/.devin/prompts"
VERIFY_DIR="$ROOT/.devin/verification"
mkdir -p "$PROMPT_DIR" "$VERIFY_DIR"

MODE=once
DRY_RUN=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --once) MODE=once ;;
        --all) MODE=all ;;
        --dry-run|--print-next) DRY_RUN=1 ;;
        -h|--help)
            cat <<'USAGE'
usage: .devin/taskloop.sh [--once|--all] [--dry-run]

Picks the first pending/in_progress/verify/finalize row in
.devin/TestOrchestrator-Task.md and processes exactly that row. Rows normally move
through these phases:

  pending/in_progress -> implementation agent -> verify
  verify              -> external capped verification
  verification PASS   -> finalize agent -> done
  verification FAIL   -> repair agent -> verify again

--all repeats strictly sequentially until no runnable task remains. Nothing is
run in parallel. Implementation agents may use cheap cargo check feedback, but
workspace tests, release builds, static-analysis gates and quality gates run
only in the external verification phase or in their dedicated final rows.

Agent command: set TO_AGENT_CMD to a command prefix accepting the prompt as
its final argument. Default: "devin --model swe-2-1-medium --process-model in-process --permission-mode dangerous --respect-workspace-trust=false --print --".

Every agent/build/test command is wrapped by .devin/run-capped.sh, which
fails closed unless a user systemd scope can enforce TO_MEMORY_LIMIT (4G).
USAGE
            exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 64 ;;
    esac
    shift
done

cd "$ROOT"
DEFAULT_AGENT_BIN=devin
if ! command -v devin >/dev/null 2>&1 && [ -x /usr/share/devin-desktop/resources/app/extensions/windsurf/devin/bin/devin ]; then
    DEFAULT_AGENT_BIN=/usr/share/devin-desktop/resources/app/extensions/windsurf/devin/bin/devin
fi
AGENT_PREFIX=${TO_AGENT_CMD:-"$DEFAULT_AGENT_BIN --model swe-2-1-medium --process-model in-process --permission-mode dangerous --respect-workspace-trust=false --print --"}
# Prefixes are intentionally whitespace-split like a shell command line. Do
# not use shell evaluation; the prompt is always passed as one final argument.
# In-process mode is required so the agent and its children remain inside the
# memory-capped scope instead of delegating work to an uncapped daemon.
read -r -a AGENT_CMD <<<"$AGENT_PREFIX"

agent_available() {
    [ -n "${AGENT_CMD[0]:-}" ] && command -v "${AGENT_CMD[0]}" >/dev/null 2>&1
}

make_prompt() {
    local id=$1 out=$2 phase=$3 log=${4:-}
    case "$phase" in
        implement)
            cat >"$out" <<PROMPT
You are the implementation-phase autonomous coding agent processing exactly one row of the sequential TestOrchestrator task queue.

Repository: $ROOT
Task queue: .devin/TestOrchestrator-Task.md
Selected task ID: $id
Phase: implementation

Mandatory startup:
1. Read AGENTS.md, HANDOVER.md, REQUIREMENTS.md, and the complete task table row plus the detail section for $id.
2. Read docs/tm/TestManagement_Specification_Delta_1.md (sections referenced by the task row), docs/tm/TestManagement_Functional_Specification.md where referenced, docs/tm/DELTA1-IMPLEMENTATION-TRACKER.md, and all relevant source before editing. Do not rely on this prompt as a substitute for repository context.
3. Work only on $id. Do not start other task rows. Do not use subagents or run independent verification/build/test commands in parallel.

Hard resource/process constraints:
- Strictly sequential execution. Never use parallel shell jobs, parallel subagents, parallel cargo jobs, or parallel test executables.
- Use .devin/run-capped.sh for pytest and any other nontrivial command. It enforces a 4 GiB cgroup memory ceiling.
- If a command genuinely cannot run inside the cap, stop and mark the task blocked with the exact resource failure instead of bypassing the cap.
- Do not use sudo and do not modify system-installed software.

Implementation feedback boundaries:
- You may run .venv/bin/python -m py_compile on changed files and execute individual focused test files (one tests/test_tm_*.py or tests/bdd/test_bdd_*.py file at a time) for implementation feedback.
- Do NOT run the full TM test suite (multiple test files), tests/test_tm_*.py as a group, or any workspace-wide test invocation in this phase. Those heavyweight commands are executed by the task loop after this agent exits so they do not share memory with you.
- Write focused tests for the new behavior in a new or existing tests/test_tm_*.py file or pytest-bdd tests under tests/bdd/; running that one file is permitted.

Implementation rules:
- If this row was already in_progress or the working tree already contains relevant uncommitted changes, treat them as an interrupted prior attempt: inspect and continue that work rather than reverting or starting over. Do not discard any change until you understand whether it belongs to this task.
- Prefer a failing focused test before implementation where practical, even if the external phase will be the first to execute it.
- Implement the smallest coherent vertical slice that materially completes the task.
- Follow existing conventions in testorchestrator/tm/: models in models.py or feature modules, alembic migration with a unique revision id, blueprint routes, templates in tm/templates/tm/, focused tests in tests/.
- Migrations must be additive-only (new columns/tables with server defaults) and must apply cleanly on a fresh database.
- Update CHANGELOG.md in the 2.9.0 unreleased section (### Added) with the same level of detail as existing entries — this is mandatory for every task.
- Update docs/tm/DELTA1-IMPLEMENTATION-TRACKER.md statuses when finishing items.
- Never weaken permission checks; TM roles and project visibility rules are load-bearing.
- Update the task row through .devin/taskfile.sh only; do not edit task-table rows directly.

Completion protocol for this phase:
- When implementation is ready for independent heavyweight verification, run exactly: .devin/taskfile.sh set $id status=verify
- Add concise notes about what was implemented, but do not claim verification results you did not run.
- Do not commit yet. The finalize phase commits after external verification passes.
- If the requirement is impossible or architecturally blocked, do not fake completion. Set status=blocked through .devin/taskfile.sh with the precise reason and commit only documentation/task-state updates that are independently correct.
- After setting verify or blocked, stop. Do not continue to another task.
PROMPT
            ;;
        repair)
            cat >"$out" <<PROMPT
You are the repair-phase autonomous coding agent processing exactly one row of the sequential TestOrchestrator task queue.

Repository: $ROOT
Task queue: .devin/TestOrchestrator-Task.md
Selected task ID: $id
Phase: repair
External verification log: $log

External heavyweight verification failed after the implementation agent exited. Read the complete verification log first, identify the exact failing command and root cause, then repair the implementation. Do not merely suppress symptoms.

Mandatory constraints are unchanged:
- Work only on $id, strictly sequentially, with no subagents or parallel jobs.
- Use .devin/run-capped.sh for pytest or other nontrivial commands.
- You may run .venv/bin/python -m py_compile and individual focused test files for feedback.
- Do NOT rerun the failed heavyweight suite verification yourself. The task loop will rerun it externally after you exit.
- Preserve and continue existing uncommitted work; do not revert changes you do not understand.
- Update the task row only through .devin/taskfile.sh.

When the repair is ready for another independent verification pass, run exactly: .devin/taskfile.sh set $id status=verify
Do not commit. If the failure proves the requirement impossible or architecturally blocked, set status=blocked with exact evidence instead. Then stop.
PROMPT
            ;;
        finalize)
            cat >"$out" <<PROMPT
You are the finalize-phase autonomous coding agent processing exactly one row of the sequential TestOrchestrator task queue.

Repository: $ROOT
Task queue: .devin/TestOrchestrator-Task.md
Selected task ID: $id
Phase: finalize
External verification log: $log

External heavyweight verification has passed. Read the verification log and inspect the implementation. Do not rerun the standard workspace test/release verification unless you make a substantive code correction that invalidates it.

Finalize exactly this row:
1. Confirm the implementation satisfies the task detail section, including any row-specific evidence or platform-honesty requirements. If a small missing item remains, fix it now; if substantive code changes are needed, set status=in_progress instead and stop so implementation/verification can resume.
2. Update CHANGELOG.md (if not already complete for this row), docs/tm/DELTA1-IMPLEMENTATION-TRACKER.md, docs, and the row Notes where needed. Notes must state exact verification results and remaining caveats honestly.
3. Append a one-line outcome to .devin/WORKLOG.md.
4. Set the row status to done through .devin/taskfile.sh only when the final content is ready to commit.
5. Commit all relevant changes. Do not include unrelated generated reports, stale quality-gate artifacts, or changes belonging to other rows. The commit subject must be concise, and the commit body MUST describe everything done for this task: behavioral changes, important implementation details, files/areas changed, verification commands/results, platform limits, and remaining caveats. Vague one-line commit messages are forbidden because the user requires every task commit to contain the complete work description.
6. Push exactly with: git -c credential.helper=store push origin feature/2.9.0
7. After the commit/push, stop. Do not continue to another task.

If final review shows a precise architectural/manual blocker, set blocked or blocked-manual with exact evidence and commit only appropriate documentation/task-state updates. Never fake completion.
PROMPT
            ;;
        *) echo "unknown prompt phase: $phase" >&2; return 64 ;;
    esac
}

unit_out_of_memory() {
    # systemd reliably records cgroup OOM kills in the user journal even after
    # --collect removes the inactive unit. Journal flushing can lag slightly,
    # so retry briefly before declaring this an ordinary failure.
    local unit=$1 try
    for try in 1 2 3; do
        if journalctl --user -u "$unit.scope" --no-pager -n 100 2>/dev/null \
            | grep -Eiq 'oom-kill|OOM killer|out of memory'; then
            return 0
        fi
        sleep 1
    done
    return 1
}

run_agent() {
    local id=$1 phase=$2 prompt=$3
    local memory_restart_limit=${TO_MEMORY_RESTART_LIMIT:-3}
    local launch=0 rc unit
    while :; do
        launch=$((launch+1))
        "$TASKFILE" bump "$id"
        if [ "$phase" != finalize ]; then
            "$TASKFILE" set "$id" status=in_progress
        fi
        unit="to-task-${id}-${phase}-$$-${launch}"
        echo "taskloop: starting $id $phase launch $launch under ${TO_MEMORY_LIMIT:-4G} memory cap"
        rc=0
        TO_RUN_CAPPED_UNIT="$unit" "$ROOT/.devin/run-capped.sh" "${AGENT_CMD[@]}" "$(cat "$prompt")" || rc=$?
        if [ "$rc" -ne 0 ] && unit_out_of_memory "$unit"; then
            if [ "$launch" -le "$memory_restart_limit" ]; then
                echo "taskloop: $id $phase launch $launch was killed by the cgroup memory limit; restarting automatically" >&2
                sleep 2
                continue
            fi
            echo "taskloop: $id $phase remains memory-limited after $memory_restart_limit automatic restarts" >&2
        fi
        # transient agent errors (model ended turn, network resets) must
        # not kill the whole loop: bounded retry before giving up
        if [ "$rc" -ne 0 ] && [ "$launch" -le 3 ]; then
            echo "taskloop: $id $phase launch $launch failed rc=$rc; retrying transiently in 30s" >&2
            sleep 30
            continue
        fi
        return "$rc"
    done
}

run_verification() {
    local id=$1 round=$2 log=$3 unit rc
    unit="to-verify-${id}-$$-${round}"
    echo "taskloop: running external verification for $id round $round; log: $log"
    rc=0
    TO_RUN_CAPPED_UNIT="$unit" "$ROOT/.devin/run-capped.sh" "$ROOT/.devin/verify-task.sh" "$id" "$log" || rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "taskloop: external verification PASS for $id"
    else
        echo "taskloop: external verification FAIL($rc) for $id; last log lines:" >&2
        tail -80 "$log" >&2 2>/dev/null || true
    fi
    return "$rc"
}

run_finalizer() {
    local id=$1 log=$2 prompt status
    prompt="$PROMPT_DIR/$id.finalize.prompt.md"
    make_prompt "$id" "$prompt" finalize "$log"
    if ! run_agent "$id" finalize "$prompt"; then
        echo "taskloop: finalize agent failed for $id" >&2
        return 1
    fi
    status=$("$TASKFILE" get "$id" status || echo unknown)
    case "$status" in
        done|blocked|blocked-manual)
            echo "taskloop: $id finished with status $status"
            return 0 ;;
        *)
            echo "taskloop: finalize agent returned without completing status transition for $id (status=$status)" >&2
            return 3 ;;
    esac
}

# Memory gate for VM regression rows. Rows whose task text contains both
# "FINAL-REGRESSION" and "VM" may only launch when the host can afford the
# virtual machine while always keeping the free-memory floor (user directive
# 2026-12-26). The gate waits until the condition holds; after
# TO_VM_GATE_MAX_WAIT_SEC it stops the loop with a distinctive status rather
# than starting a run the machine cannot afford.
vm_memory_gate() {
    local id=$1 row need_gib floor_gib required_kb avail_kb waited max_wait
    row=$(grep -F "| $id |" "$TASKS" 2>/dev/null | head -1 || echo "")
    case "$row" in
        *FINAL-REGRESSION*VM*) ;;
        *) return 0 ;;
    esac
    need_gib=${TO_VM_NEED_GIB:-3}
    floor_gib=${TO_MEM_FLOOR_GIB:-2}
    required_kb=$(( (need_gib + floor_gib) * 1024 * 1024 ))
    max_wait=${TO_VM_GATE_MAX_WAIT_SEC:-86400}
    waited=0
    while :; do
        avail_kb=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
        if [ "$avail_kb" -ge "$required_kb" ]; then
            echo "taskloop: VM memory gate passed for $id (MemAvailable $((avail_kb/1024)) MiB >= required $((required_kb/1024)) MiB = VM ${need_gib}G + floor ${floor_gib}G)"
            return 0
        fi
        if [ "$waited" -eq 0 ] || [ $((waited % 1800)) -eq 0 ]; then
            echo "taskloop: VM memory gate holding $id: MemAvailable $((avail_kb/1024)) MiB < required $((required_kb/1024)) MiB (VM ${need_gib}G + floor ${floor_gib}G); waiting"
        fi
        if [ "$waited" -ge "$max_wait" ]; then
            echo "taskloop: VM memory gate timeout for $id after ${waited}s; stopping without starting the row" >&2
            return 44
        fi
        sleep 120
        waited=$((waited+120))
    done
}

run_one() {
    local id status prompt log verify_round verify_retry_limit
    id=$("$TASKFILE" next || true)
    if [ -z "$id" ]; then
        echo "taskloop: no runnable tasks"
        return 42
    fi
    status=$("$TASKFILE" get "$id" status || echo unknown)
    log="$VERIFY_DIR/$id.log"

    vm_memory_gate "$id" || return $?

    if [ "$DRY_RUN" = 1 ]; then
        prompt="$PROMPT_DIR/$id.prompt.md"
        make_prompt "$id" "$prompt" implement
        echo "taskloop: next task $id status=$status; implementation prompt written to $prompt"
        sed -n '1,28p' "$prompt"
        return 0
    fi
    if ! agent_available; then
        cat >&2 <<MSG
taskloop: agent command not found: ${AGENT_CMD[0]}
Install/provide the command-line agent or set TO_AGENT_CMD.
No task state was changed.
MSG
        return 69
    fi

    case "$status" in
        pending|in_progress)
            prompt="$PROMPT_DIR/$id.implement.prompt.md"
            make_prompt "$id" "$prompt" implement
            if ! run_agent "$id" implement "$prompt"; then
                echo "taskloop: implementation agent failed for $id" >&2
                return 1
            fi
            status=$("$TASKFILE" get "$id" status || echo unknown)
            case "$status" in
                done|blocked|blocked-manual)
                    echo "taskloop: $id finished with status $status"
                    return 0 ;;
                verify) ;;
                *)
                    echo "taskloop: implementation agent returned without setting verify for $id (status=$status)" >&2
                    return 3 ;;
            esac
            ;;
        verify)
            ;;
        finalize)
            run_finalizer "$id" "$log"
            return $?
            ;;
        *)
            echo "taskloop: unsupported runnable status for $id: $status" >&2
            return 65 ;;
    esac

    verify_retry_limit=${TO_VERIFY_RETRY_LIMIT:-10}
    verify_round=0
    : >"$log"
    while [ "$status" = verify ]; do
        verify_round=$((verify_round+1))
        if [ "$verify_round" -gt "$verify_retry_limit" ]; then
            echo "taskloop: $id still fails external verification after $verify_retry_limit repair rounds" >&2
            return 12
        fi
        if run_verification "$id" "$verify_round" "$log"; then
            "$TASKFILE" set "$id" status=finalize
            run_finalizer "$id" "$log"
            return $?
        fi

        prompt="$PROMPT_DIR/$id.repair.prompt.md"
        make_prompt "$id" "$prompt" repair "$log"
        if ! run_agent "$id" repair "$prompt"; then
            echo "taskloop: repair agent failed for $id" >&2
            return 1
        fi
        status=$("$TASKFILE" get "$id" status || echo unknown)
        case "$status" in
            done|blocked|blocked-manual)
                echo "taskloop: $id finished with status $status"
                return 0 ;;
            verify) ;;
            *)
                echo "taskloop: repair agent returned without setting verify for $id (status=$status)" >&2
                return 3 ;;
        esac
    done
}

bounced=0
while :; do
    # errexit is active: run_one must be invoked in a no-exit context or a
    # nonzero return kills the shell before rc is ever captured. The `||`
    # form exempts it, which is what the bounce-continue logic below needs.
    rc=0
    run_one || rc=$?
    if [ "$rc" -eq 0 ]; then
        bounced=0
    elif [ "$rc" -eq 3 ]; then
        # The agent exited cleanly but deliberately returned the row to a
        # runnable phase (for example a finalize review that found a gap
        # needing implementation). The row is still runnable, so continue;
        # bound consecutive bounces so a stuck row cannot spin forever.
        bounced=$((bounced+1))
        if [ "$bounced" -ge 3 ]; then
            echo "taskloop: row bounced back 3 times in a row; stopping" >&2
            exit 3
        fi
        echo "taskloop: row returned to a runnable phase; continuing (bounce $bounced/3)" >&2
    else
        exit "$rc"
    fi
    [ "$MODE" = all ] || exit 0
    # The loop naturally stops when next returns no runnable row. It remains
    # strictly sequential: the next phase/task starts only after the previous one exits.
done
