# Changelog

Notable changes for users. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may contain breaking changes.

## Unreleased

### Fixed

- `init` no longer crashes when the target is on another Windows drive (#13, thanks @SARTH-SINGH).
- Text files are always read and written as UTF-8 (#12, thanks @SARTH-SINGH).
- `install` stops instead of overwriting an `mcp.json` it cannot parse, and backs up files before changing them (#6).
- The supported `mcp` version is now 2.x. The server never worked with 1.x (#7).
- Output no longer crashes on consoles that cannot display a symbol.
