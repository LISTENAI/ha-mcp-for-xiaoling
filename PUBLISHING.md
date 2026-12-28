# GitHub and HACS publishing notes

This repository contains a Home Assistant custom integration and is distributed through HACS.

## Before the first public release

1. Create a public GitHub repository for this project.
2. Replace the placeholder owner, documentation URL, and issue tracker URL in `custom_components/xiaoling_mcp/manifest.json`.
3. Enable Issues and add a short repository description and useful topics on GitHub.
4. Push the repository and wait for the `Validate` and `Tests` workflows to pass.

## Install before HACS default listing

In HACS, add the public GitHub repository as a custom repository and select `Integration` as its type. This makes the integration installable before it is included in the HACS default catalog.

## Create a release

1. Sync the intended source commit to GitHub.
2. In GitHub Actions, run **Release** on that branch and enter the version once, for example `0.2.3`.
3. Confirm that the release page and the tagged `custom_components/xiaoling_mcp/manifest.json` both show the requested version.

The workflow prepares the manifest before tests, HACS validation and hassfest. The plugin reads that file for its HTTP user agent, WebSocket handshake and server metadata. When the version changes, the workflow creates a release-only commit for `v0.2.3` and leaves the mirrored branch at the source commit. A retry can reuse a tag only when its tree matches the prepared source.

Use the workflow for every release. Creating a release directly from a branch in the GitHub UI skips manifest preparation. Install the released tag through HACS and restart Home Assistant to load the updated integration.

## HACS default catalog

After the first release and successful validation, submit the repository to the `integration` list in [`hacs/default`](https://github.com/hacs/default). HACS reviews this separately from the repository CI. Until that pull request is merged, users must install the repository as a custom repository.
