# Dot GitHub workflow smoke test

Disposable, synthetic source for testing GitHub Actions and draft pull requests.
No production code, private data, credentials, dependencies, or paid services.

Run locally: `python3 -B -m unittest discover -s tests -v`.

On a push to `main` or `dot/smoke-test`, the workflow runs tests and packages tracked files from
the exact commit into `source.zip`, with `SOURCE_COMMIT.txt` and a SHA-256
checksum. The Actions artifact is named `source-<full commit SHA>` and expires
after one day. Pull requests run the tests without publishing an artifact.
