#!/bin/bash
# private runs of a snapshot: run_r3.sh <snapshot name> <label>: its items (m_try2) and its weekly check (m_try) at the same time
SP=/tmp/claude-0/s/878973820359/scratchpad; SNAP=$SP/$1; L=$2; cd $SNAP || exit 1
( python3 /root/rw-priv/tools/${ITEMS_TOOL:-items_now.py} $SNAP /root/rw-priv/m_try2 /root/rw-priv/m_try2/items_$L.json > /root/rw-priv/m_try2/items_$L.out 2>&1; echo "EXIT $?" >> /root/rw-priv/m_try2/items_$L.out ) &
( TODAY=2026-11-24 python3 /root/rw-priv/tools/audit_now.py $SNAP /root/rw-priv/m_try /root/rw-priv/m_try/audit_$L.json > /root/rw-priv/m_try/audit_$L.out 2>&1; echo "EXIT $?" >> /root/rw-priv/m_try/audit_$L.out ) &
wait
