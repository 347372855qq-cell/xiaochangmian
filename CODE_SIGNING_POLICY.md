# Code signing policy

**Planned free code signing via [SignPath.io](https://about.signpath.io) / [SignPath Foundation](https://signpath.org) (application declined on 2026-12-07 due to insufficient community signals; current 0.1.2 pre-release binaries are unsigned).**

This policy applies only to binaries built from the source code in this repository by the project's release workflow.

## Scope

Signed release artifacts may include:

- `XiaoChangMian-Setup-<version>.exe` (Windows installer)
- `小场面-server.exe`
- `xiaochangmian-launcher.exe`

Only binaries built from this repository are signed. Third-party OSS libraries bundled by PyInstaller/Inno Setup may remain unsigned; they are not represented as first-party binaries.

## Roles

The project is currently maintained by a single owner.

- **Authors / committers**: [@347372855qq-cell](https://github.com/347372855qq-cell)
- **Reviewers**: [@347372855qq-cell](https://github.com/347372855qq-cell)
- **Approvers** (approve each signing request): [@347372855qq-cell](https://github.com/347372855qq-cell)

All contributors and maintainers must enable multi-factor authentication for GitHub and SignPath.

## Signing process

1. A release is built from a tagged commit by a reproducible workflow.
2. The approver reviews the build and release notes.
3. Each signing request is manually approved in SignPath.
4. SignPath signs with the certificate issued to SignPath Foundation.
5. The signed artifact and SHA256 are published on the GitHub Release page.

No local machine build is signed without being derived from the repository's release workflow.

## Privacy policy

[Privacy policy](web/privacy.html) · [Privacy policy (rendered on GitHub)](https://github.com/347372855qq-cell/xiaochangmian/blob/main/web/privacy.html)

The app does not require an account. Interview records stay on the user's machine. Optional anonymous usage data, calibration uploads and feedback uploads are disabled by default and can be disabled at any time in Settings. Network services used by the app are listed in the privacy policy.

## Release artifacts

Only files attached to a GitHub Release are official. Do not redistribute unsigned local builds as official releases.
