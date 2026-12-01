# Notes for Claude working on Ultron

## Approved settings are locked
`tests/test_approved.py` checks everything Kyler has approved (clap sensitivity, small see-through start-up,
black background, smooth hand-over, mic permission remembered, the "Ultron British" voice, voice-only interface).
If one of those tests fails, the change undid something Kyler approved: fix the change, don't edit the test.
Only change a locked value when Kyler asks, and update the test in the same pull request.

Settings that matter must live in code defaults (and be locked by a test), not only in a file on Kyler's PC.
