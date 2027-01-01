# StudioAssistant dependency review

Reviewed 1 January 2027 for the Package Control build. The project's MIT license
covers its original code. Third-party components keep their licenses. No
conflict with releasing the original code under MIT was identified for this
distribution. The scope is the package produced by `scripts/build_package.py`.
A separately distributed installer containing wheels or a Qt runtime needs
its own review.

## Code in the package

The UI build reads `assistant_ui/package-lock.json` and collects upstream license
and notice files from installed production packages into
`THIRD-PARTY-NOTICES.txt`. This includes transitive dependencies even when
bundling removes some exports. Keep the notices alongside the desktop pages.

| Inspected npm lock entries | Count | Treatment |
| --- | ---: | --- |
| MIT production packages, including React, React DOM and react-markdown | 86 | Include the copyright and license text |
| ISC production packages, lucide-react and @ungap/structured-clone | 2 | Include the upstream notices, including the MIT portion derived from Feather |
| MIT development dependencies, including esbuild platform packages | 28 | Build tools only |
| Apache-2.0 development dependencies, TypeScript and playwright-core | 2 | Build and test tools only |

The build stops on undeclared or previously unreviewed npm license categories
or missing production notices. For an upgrade, review changed packages as well
as their declared identifiers. See [MIT](https://opensource.org/license/mit),
[ISC](https://opensource.org/license/isc), [Lucide](https://lucide.dev/license)
and [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0).

## Python dependencies installed separately

The portable archive contains source, pinned requirements, and prebuilt UI
pages. Setup uses pip in a private environment. It includes no Python
interpreter, wheel, native library, provider binary or virtual environment.
The inventory below covers all 30 pins in `requirements.txt` using the
installed Windows Python 3.13 distribution metadata and license files.

| License or upstream terms | Packages |
| --- | --- |
| MIT | annotated-types, anyio, attrs, h11, httpx-sse, jsonschema, jsonschema-specifications, mcp, pydantic, pydantic-settings, pydantic-core, PyJWT, referencing, rpds-py, typing-inspection |
| MIT-0 | cffi |
| BSD-3-Clause | click, httpcore, httpx, idna, pycparser, python-dotenv, sse-starlette, starlette, uvicorn |
| Apache-2.0 | python-multipart |
| Apache-2.0 OR BSD-3-Clause | cryptography |
| PSF-2.0 | typing_extensions |
| MPL-2.0 | certifi |
| Multiple licenses | pywin32, Windows only |

- **certifi 2026.11.20** contains Mozilla-derived certificate data. The
  [MPL FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) describes file-level
  terms. Keep the notice, license and corresponding source available when
  distributing covered files. Changes to those files remain under the MPL.
- **pywin32 312** reports PSF in its metadata, but its individual components
  have separate terms. The wheel includes BSD-style notices, Scintilla,
  Microsoft MIT code and [adodbapi under LGPL 2.1](https://github.com/mhammond/pywin32/blob/main/adodbapi/license.txt).
  StudioAssistant uses Windows API and COM integration. Do not classify the
  full wheel as MIT or PSF-only.

## Optional desktop installations

- pywebview 6.2.1 uses BSD-3-Clause. The Windows environment also has
  bottle 0.13.5, proxy_tools 0.1.0, pythonnet 3.2.1 and clr_loader 0.3.1
  under MIT. The pywebview distribution includes Microsoft WebView2 components.
  Check [Microsoft's deployment terms](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
  before bundling them or the runtime.
- macOS uses [PyObjC](https://github.com/ronaldoussoren/pyobjc/blob/main/pyobjc-framework-Cocoa/LICENSE.txt)
  and system frameworks. PyObjC's MIT terms distinguish libffi and its notices.
- Linux selects [QtPy](https://github.com/spyder-ide/qtpy/blob/master/LICENSE.txt)
  and PySide6. Review [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html),
  [LGPL obligations](https://www.qt.io/licensing/open-source-lgpl-obligations)
  and [WebEngine and Chromium terms](https://doc.qt.io/qt-6/qtwebengine-licensing.html)
  for the exact modules distributed. Keep users able to replace LGPL libraries.
  Some Qt modules are GPL-only or commercial. The portable build includes no Qt binaries.

macOS and Linux transitive wheel versions are resolved by pip on the target
system. Those platforms were reviewed at the project level. Their binary
contents were not inspected locally.

## Development tools and other distributions

Black and isort are MIT. Pylint 3.3.8 is GPL-2.0-or-later and astroid 3.3.11
is LGPL-2.1-or-later. They run as development tools and are excluded from the
package. Git, Sublime, external AI agents, hosted providers and CI actions
are separate tools or services with their own terms.

Before distributing an offline wheelhouse, inventory the exact wheel files
and embedded libraries for each platform. Preserve all component notices,
document the sources for covered code and meet applicable source-access and
replacement requirements. Check cryptography's native components, pywin32,
certifi and any added renderer separately. The source package's MIT notice
alone does not cover those files. Review the provenance of project artwork
and any vendor trademarks separately from software dependency licensing.
