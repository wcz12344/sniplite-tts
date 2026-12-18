# Code signing policy

Free code signing on Windows is provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## Scope

- Project: **sniplite-tts**, a fork of [MrTangLuyao/sniplite](https://github.com/MrTangLuyao/sniplite)
- Repository: https://github.com/wcz12344/sniplite-tts
- Signed artifact: `sniplite.exe` (Windows x64), the only executable built from this repository's own source.

## Build and signing flow

- Every signed binary is built from a tagged commit of this repository by the
  GitHub Actions workflow in `.github/workflows/build.yml`, running on
  GitHub-hosted `windows-latest` runners only.
- Only artifacts produced by that workflow from this repository are submitted
  to SignPath for signing. Signing requests are created by CI and reviewed and
  manually approved by the project maintainer for each release.
- Third-party binaries that are not part of this repository (CPython embeddable
  package, OCR runtime and models from the upstream project release) are not
  built or signed here.

## Roles

| Role | Member |
| --- | --- |
| Committer | wcz12344 |
| Reviewer | wcz12344 |
| Approver | wcz12344 |

The maintainer account has multi-factor authentication enabled on GitHub and
SignPath.io.

## License

The application source is MIT licensed. The read-aloud helper script contains
an algorithm derived from edge-tts under LGPL-3.0; see
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). There are no proprietary
components.
