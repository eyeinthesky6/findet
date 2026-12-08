# FinDet project instructions

## Local verification

- Start with the smallest check that exercises the change. Select one test or one test file and run it on its own. For example, for a Controller change, run `python -m unittest discover -s tests -p test_controller_audit.py -q`.
- If a focused check fails, investigate it and rerun it before adding another batch. Expand coverage only to workflows the change can affect. Before expanding, tell the user which checks you are adding and why.
- Run the full suite locally only when the user explicitly asks for it. This also applies to wrapper commands and parallel batches that together run the whole suite. Leave required CI checks in place.
- Use quiet output where available. Report the scope, pass or fail counts, and the first actionable failure. Show the relevant excerpt when needed and keep long logs out of chat.
