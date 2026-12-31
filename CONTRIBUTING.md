# Contributing to LiveDiff

Start with a reproducible way the current tool could mislead an operator. Include the CPython version, optimization flags, a small synthetic function, the expected worker roster and the actual verdict. Remove private application code, production data, machine names and worker identifiers.

## Local checks

Use CPython 3.11+ and Git 2.28+. The checkout needs no runtime packages.

```sh
python3 -m livediff demo
python3 -m unittest discover -s tests -v
```

Target the layer that can produce the wrong answer. For example, change only a nested constant to check fingerprinting, omit one worker to check coverage, or replay a JSON document through both MCP and CLI. Keep fixture workers disposable, bounded and owned by the test. The routine suite does not request debug access.

## Review boundaries

- Keep candidate compilation separate from target code execution. Use already loaded bindings for runtime evidence.
- Keep unknowns in the denominator. Treat missing, identical and unrelated implementations as different outcomes.
- Do not collect source text, argument values or process variables in reports. Avoid adding implicit imports or arbitrary process controls.
- Changes to fingerprint semantics or the JSON contract need an explicit compatibility decision and a new comparison of the example fixtures.
- If a change affects the no-hook lab, report both successful and rejected attempts with their host conditions. Never test against a service process.

## Local release check

Build a source archive and wheel in a disposable environment with the Python build frontend installed. Install the wheel into a fresh environment. From outside the checkout, run `livediff demo`, replay the exported JSON and check that the roster still contains five workers. Extract the source archive separately and check its relative documentation and skill links. Keep the release local until a maintainer approves distribution and confirms the package name.
