# Package Control release checklist

The development checkout builds one standalone package named StudioAssistant.
The target distribution repository is `suekieza/StudioAssistant`. The default
build is local and leaves the public channel unchanged.

## Preview

From a fresh checkout with Python 3.11+, Git and Node 22, run

```sh
npm --prefix assistant_ui ci
npm --prefix assistant_ui run build
python -m scripts.build_package --export build/package-root
python -m unittest tests.test_package_control
```

Use an empty export directory or omit `--export` to rebuild the archive alone.
The generated directory contains the exact package root, including a
Python 3.8 Sublime plugin, backend manifest, installer, bundled source,
prebuilt HTML, MIT license and third-party notices. No machine-specific
configuration or provider secrets should be present.

1. In a clean Sublime Text 4 profile, place `build/StudioAssistant.sublime-package`
   in Installed Packages. Check **Text Assistant: Set Up** and the first chat.
2. Try fresh desktop setup, native setup and connecting an existing backend.
   Verify cancellation leaves the old connection in place. Test provider
   selection, chat, optional Merge menus and the optional editor bridge.
3. Check upgrades and removal using the [package guide](../package_control/README.md).
   Check Windows, Linux and macOS before advertising support. Confirm that
   the plugin's name, artwork and screenshots are cleared for publication.
4. Run the repository tests, formatting, secret scan and [license review](dependency-licenses.md).
   Only attach the portable build to the public channel. Offline archives have
   a different third-party dependency inventory.

## Publication

The **StudioAssistant package** workflow starts manually. Leave **publish**
off to download a review artifact. The publishing path expects a dedicated
public repository with a main branch initialized with only a README, or a
previous generated release. It refuses deleted paths and existing tags.
Use a repository-scoped token with contents write access only to that target
as `STUDIOASSISTANT_PUBLISH_TOKEN`. Keep credentials out of this checkout.

Once approved, run the workflow from the development repository's default
branch, choose **publish**, and supply a fresh semantic version such as
`1.0.0`. It pushes the generated package tree and version tag together.
It never creates the public repository or opens a channel pull request.
Check the tag and install it from the distribution repo before submission.

## Channel submission

Check for similar packages and naming conflicts again. Follow the
[submission guide](https://docs.sublimetext.io/guide/package-control/submitting.html)
and [channel instructions](https://github.com/sublimehq/package_control_channel).
The maintainer adds the object from [channel-entry.json](../package_control/channel-entry.json)
to the packages array in `repository/s.json` in alphabetical order, then opens
a single-package pull request and completes the checklist. The entry is a
draft until the repository exists and has a tested version tag. Subsequent
releases use new tags in the distribution repository.
