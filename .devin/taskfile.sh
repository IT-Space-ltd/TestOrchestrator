#!/usr/bin/env bash
# flock-serialized accessor for TestOrchestrator-Task.md. Direct row edits are
# discouraged because the task loop and an agent can otherwise lose updates.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
FILE=${TO_TASK_FILE:-$ROOT/.devin/TestOrchestrator-Task.md}
LOCK="$ROOT/.devin/.taskfile.lock"

usage() {
    cat >&2 <<'USAGE'
usage:
  taskfile.sh next
  taskfile.sh get <ID> [field]
  taskfile.sh set <ID> field=value
  taskfile.sh bump <ID>
  taskfile.sh add <ID> <task text>   # append a pending row to the task table
  taskfile.sh insert-after <after-ID> <ID> <task text>   # insert a pending row after an existing row
  taskfile.sh append-detail <ID>     # markdown on stdin
  taskfile.sh list
fields: task|status|attempts|notes
USAGE
    exit 64
}

[ -f "$FILE" ] || { echo "taskfile: missing $FILE" >&2; exit 66; }
mkdir -p "$(dirname -- "$LOCK")"
exec 9>>"$LOCK"

py_next() {
python3 - "$FILE" <<'PY'
import sys
path=sys.argv[1]
for line in open(path, encoding='utf-8'):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if not (text.startswith('|') and text.endswith('|')):
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)!=5 or cells[0] in ('ID','----') or cells[0].startswith('---'):
        continue
    if cells[2] in ('in_progress','pending','verify','finalize'):
        print(cells[0])
        break
PY
}

py_list() {
python3 - "$FILE" <<'PY'
import sys
for line in open(sys.argv[1], encoding='utf-8'):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if not (text.startswith('|') and text.endswith('|')):
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)==5 and cells[0] not in ('ID','----') and not cells[0].startswith('---'):
        print('\t'.join(cells))
PY
}

py_get() {
python3 - "$FILE" "$1" "${2:-}" <<'PY'
import sys
path,want,field=sys.argv[1:4]
idx={'task':1,'status':2,'attempts':3,'notes':4}
for line in open(path, encoding='utf-8'):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if not (text.startswith('|') and text.endswith('|')):
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)==5 and cells[0]==want:
        if field:
            print(cells[idx[field]])
        else:
            print('\t'.join(cells))
        break
else:
    raise SystemExit(1)
PY
}

py_set() {
python3 - "$FILE" "$1" "$2" <<'PY'
import sys
path,want,assignment=sys.argv[1:4]
field,value=assignment.split('=',1)
idx={'task':1,'status':2,'attempts':3,'notes':4}.get(field)
if idx is None:
    raise SystemExit('unknown field '+field)
lines=open(path, encoding='utf-8').read().splitlines(keepends=True)
found=False
for n,line in enumerate(lines):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if not (text.startswith('|') and text.endswith('|')):
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)==5 and cells[0]==want:
        cells[idx]=' '.join(value.replace('|','/').split())
        ending='\n' if line.endswith('\n') else ''
        lines[n]='| ' + ' | '.join(cells) + ' |' + ending
        found=True
        break
if not found:
    raise SystemExit('task not found '+want)
with open(path,'w',encoding='utf-8') as out:
    out.writelines(lines)
PY
}

py_add() {
python3 - "$FILE" "$1" "$2" <<'PY'
import re
import sys
path,want,task=sys.argv[1:4]
if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', want):
    raise SystemExit('invalid task id '+want)
task=' '.join(task.replace('|','/').split())
if not task:
    raise SystemExit('empty task text')
lines=open(path, encoding='utf-8').read().splitlines(keepends=True)
header=None
for n,line in enumerate(lines):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if text.startswith('|') and text.endswith('|'):
        cells=[c.strip() for c in text.strip('|').split('|')]
        if cells==['ID','Task','Status','Attempts','Notes']:
            header=n
            break
if header is None:
    raise SystemExit('task table header not found')
insert_at=None
for n in range(header+1, len(lines)):
    text=lines[n].strip()
    row=text.startswith('|') and text.endswith('|')
    if not row:
        if insert_at is not None:
            break
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)!=5 or cells[0].startswith('---'):
        continue
    if cells[0]==want:
        raise SystemExit('task already exists '+want)
    insert_at=n+1
if insert_at is None:
    raise SystemExit('task table rows not found')
lines.insert(insert_at, '| {} | {} | pending | 0 |  |\n'.format(want, task))
with open(path,'w',encoding='utf-8') as out:
    out.writelines(lines)
PY
}

py_insert_after() {
python3 - "$FILE" "$1" "$2" "$3" <<'PY'
import re
import sys
path,after,want,task=sys.argv[1:5]
if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', want):
    raise SystemExit('invalid task id '+want)
task=' '.join(task.replace('|','/').split())
if not task:
    raise SystemExit('empty task text')
lines=open(path, encoding='utf-8').read().splitlines(keepends=True)
header=None
for n,line in enumerate(lines):
    if line.startswith('## Task details'):
        break
    text=line.strip()
    if text.startswith('|') and text.endswith('|'):
        cells=[c.strip() for c in text.strip('|').split('|')]
        if cells==['ID','Task','Status','Attempts','Notes']:
            header=n
            break
if header is None:
    raise SystemExit('task table header not found')
seen_want=False
insert_at=None
for n in range(header+1, len(lines)):
    text=lines[n].strip()
    row=text.startswith('|') and text.endswith('|')
    if not row:
        if insert_at is not None:
            break
        continue
    cells=[c.strip() for c in text.strip('|').split('|')]
    if len(cells)!=5 or cells[0].startswith('---'):
        continue
    if cells[0]==want:
        seen_want=True
    if cells[0]==after:
        insert_at=n+1
if seen_want:
    raise SystemExit('task already exists '+want)
if insert_at is None:
    raise SystemExit('anchor task not found '+after)
lines.insert(insert_at, '| {} | {} | pending | 0 |  |\n'.format(want, task))
with open(path,'w',encoding='utf-8') as out:
    out.writelines(lines)
PY
}

append_detail() {
addition=$(cat)
SNM_TASK_DETAIL_ADDITION="$addition" python3 - "$FILE" "$1" <<'PY'
import os
import sys
path,want=sys.argv[1:3]
addition=os.environ.get('SNM_TASK_DETAIL_ADDITION', '')
if addition and not addition.endswith('\n'):
    addition += '\n'
text=open(path, encoding='utf-8').read()
marker='### '+want
pos=text.find(marker)
if pos < 0:
    if not text.endswith('\n'):
        text += '\n'
    text += '\n### '+want+'\n'
    pos=text.rfind(marker)
nextpos=text.find('\n### ', pos+1)
if nextpos < 0:
    nextpos=len(text)
block=text[pos:nextpos].rstrip()+'\n\n'+addition.rstrip()+'\n'
text=text[:pos]+block+text[nextpos:]
open(path,'w',encoding='utf-8').write(text)
PY
}

cmd=${1:-}
[ -n "$cmd" ] || usage
case "$cmd" in
    next)
        flock 9; py_next ;;
    list)
        flock 9; py_list ;;
    get)
        shift; [ $# -ge 1 ] || usage; flock 9; py_get "$@" ;;
    set)
        [ $# -eq 3 ] || usage; flock 9; py_set "$2" "$3" ;;
    bump)
        [ $# -eq 2 ] || usage; flock 9
        old=$(py_get "$2" attempts || echo 0)
        case "$old" in ''|*[!0-9]*) old=0;; esac
        py_set "$2" "attempts=$((old+1))" ;;
    add)
        [ $# -eq 3 ] || usage; flock 9; py_add "$2" "$3" ;;
    insert-after)
        [ $# -eq 4 ] || usage; flock 9; py_insert_after "$2" "$3" "$4" ;;
    append-detail)
        [ $# -eq 2 ] || usage; flock 9; append_detail "$2" ;;
    with-lock)
        shift; [ "$#" -gt 0 ] || usage; flock 9; "$@" ;;
    *) usage ;;
esac
