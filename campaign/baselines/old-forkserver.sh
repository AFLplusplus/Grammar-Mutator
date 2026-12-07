#!/bin/sh
# Start a target of Nautilus. Nautilus starts its target with only two
# variables of its own, so this script sets the variable that makes the
# AFL++ fork server of the target speak the old AFL protocol. Then it runs
# the target with the arguments of the script.
AFL_OLD_FORKSERVER=1
export AFL_OLD_FORKSERVER
exec "$@"
