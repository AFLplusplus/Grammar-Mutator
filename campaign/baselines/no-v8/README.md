# No V8 Builds

The image of the other fuzzers copies this folder when `run-campaign.sh` has
no `--v8-image`. The image then has no d8 of Fuzzilli, and a `v8-fuzzilli`
run cannot start (see doc/baselines.md).
