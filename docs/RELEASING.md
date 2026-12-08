# Releasing and getting into the HACS default store

## Every release

1. Bump `version` in `custom_components/course_bridge/manifest.json` (and `course_bridge_app/config.yaml` plus its CHANGELOG if the app changed).
2. Make sure the **Tests** and **Validate** workflows are green.
3. Create a GitHub release with the tag `vX.Y.Z` and short release notes. HACS shows these to users.
   For v1.0.0 the notes are ready in [release-notes-v1.0.0.md](release-notes-v1.0.0.md).

## One-time steps for the HACS default store

1. Repository settings: add a **description** and **topics** (for example `home-assistant`, `hacs`, `hacs-integration`, `homeassistant-custom-component`, `moodle`, `mcp`, `education`). The HACS check needs both.
2. Publish at least one **release** (see above).
3. **Brand images**: open a pull request to [home-assistant/brands](https://github.com/home-assistant/brands) that adds
   `custom_integrations/course_bridge/icon.png` (256×256), `icon@2x.png` (512×512) and `logo.png` from the `images/` folder.
   Once it is merged, remove `ignore: brands` from `.github/workflows/validate.yml`.
4. Open a pull request to [hacs/default](https://github.com/hacs/default) that adds `nikpottbecker/course-bridge` to the `integration` list
   (alphabetical order) and fill in their template. The HACS team reviews it; this can take a while.

Only the integration can be in HACS. The app is installed by adding this repository to the Home Assistant app store.
