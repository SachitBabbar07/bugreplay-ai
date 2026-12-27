# Replay a cart removal

This folder contains one pytest regression, its reviewed JSON case, a synthetic local shop and the browser helpers. No BugReplay installation or service is needed. Use Python 3.12 and uv. Run the commands from this extracted directory on Windows.

```powershell
uv venv --python 3.12
uv pip sync requirements.txt
.\.venv\Scripts\python.exe -I -m playwright install chromium --only-shell
.\.venv\Scripts\python.exe -I -B -m pytest -q --shop-build reference
.\.venv\Scripts\python.exe -I -B -m pytest -q --shop-build original
```

The first three commands prepare a fresh environment and may download packages. The tests run locally. Use `--shop-build` with `original`, `reference`, `partial` or `alternative`. Each run starts its own loopback shop and Chromium process and closes them at the end. There is no option to supply a URL. The alias is resolved in the pytest fixture.

Read `case.json` to see the quantity and action order. The test reads the displayed rows, verifies the starting conditions and removal, then compares the visible subtotal with the retained line value in paise. A `RetainedSumMismatch` means that last assertion failed. Check other failures separately, including a missing button, a browser error or an unexpected starting cart.

The uncorrected shop should fail this assertion. The reference and alternative should pass. The partial repair works for one unit and leaves an excess for larger quantities. These are controlled examples. Use the same archive for all builds.

`manifest.json` lists the plan identity and file hashes. Compare the archive SHA-256 with the separately supplied validation record before running. A checksum identifies bytes and cannot authenticate the author. Only run bundles from a trusted source.
