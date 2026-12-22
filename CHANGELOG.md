# Changelog

Notable changes for users. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may contain breaking changes.

## Unreleased

### Changed

- The state database is upgraded on first open (schemas 4 and 5), so it can hold COBOL and PowerBuilder units, `COPY` includes, data access and cached parse results. The previous file is kept as `state.db.bak-v<old version>`.

### Fixed

- `init` no longer crashes when the target is on another Windows drive (#13, thanks @SARTH-SINGH).
- Text files are always read and written as UTF-8 (#12, thanks @SARTH-SINGH).
