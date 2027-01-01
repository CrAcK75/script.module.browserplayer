# AGENTS.md - Browser Player (script.module.browserplayer)

Rules for AI assistants that modify this Kodi addon (Python). Developer documentation (Italian): [README.md](README.md).

## What this project is

Kodi module with which other addons play in Chrome or Edge, full screen, the web pages whose video Kodi cannot play. Windows only. One package for Kodi 21 (Omega) and 22 (Piers). The addon is in `src/`, the tests in `tests/`, the tools that build and publish it in `tools/`, the publish Action in `.github/workflows/publish.yml`. It is not a .NET project: of the global instructions only the rules that are not specific to .NET apply.

Modules of `src/lib/browserplayer/`:

1. `__init__.py`: the public API.
2. `player.py`: keeps the browser and Kodi together.
3. `browser.py`, `devtools.py`, `win32.py`: the browser, its protocol and Windows. Of Kodi, only `browser.py` uses the log.
4. `kodi.py`: texts, folders, log and JSON-RPC.

## Rules

1. The author, provider, company and copyright holder of this project is **CrAcK75**. This is the project exception to the default of the global instructions: never write another name in the files of the project.
2. The public API is `is_supported()`, `play()` and `play_resolved()` of `browserplayer`: other addons call them. Never rename them nor their arguments; a new argument has a default value.
3. The module knows neither a site nor an addon that uses it: what a site needs comes from the caller in `page_script`.
4. Use the official player of the site as it is: no login, no bypass of a DRM or of a geographic block.
5. `__init__.py` is imported on every system: import `player` only to play, because it needs `ctypes` and Windows (`tests/test_api.py` checks it).
6. Python 3.8 is the limit of syntax and library (Kodi 21 on Windows embeds it), and the code also runs on 3.14 and later: keep `from __future__ import annotations` (enforced by ruff); no `match`, `dataclass(slots=True)`, `removeprefix`, nor runtime-evaluated `X | Y`, `list[...]` or `collections.abc.Callable[...]`.
7. No dependencies on other addons: only `xbmc.python`.
8. Never add `--disable-component-update` to `OPTIONS` of `browser.py`: a new profile would have no Widevine. Never use the profile of the user nor close a browser that the module did not open. Speak with the browser only on `127.0.0.1`.
9. Keep the keys registered only while that browser is in front, and always release them, also after an error. They do what the keyboard map of Kodi gives them during a video. Leave the volume keys of Windows to Windows: it already obeys them.
10. The volume of the page is that of Kodi. Give it only to the video that is playing: a preview without sound must stay so.
11. Kodi plays `resources/black.avi` meanwhile, near `RESTING_SECONDS`, so that it never ends nor offers to resume. Make it again only with `tools/make_black_video.py`.
12. When the playback ends stop Kodi before closing the browser, never after: the user may have started another video meanwhile.
13. Log only with the functions of `kodi.py`, in English and never with f-strings. The address of a page goes only in the debug log: it may hold a token.
14. Every text shown to the user is a localized string, in both `strings.po` files.
15. Every module, class and function has an English docstring. Remove dead code instead of commenting it out. Add a test for every new behavior.
16. When a file is added to or removed from `src/`, update the `Compile` (`.py`) or `Content` (other files) items of `src/script.module.browserplayer.pyproj` (`tests/test_pyproj.py` checks it).
17. Publication: the Action publishes when a `v*` tag is pushed, so never create nor push tags. Run `tools/build.py publish` on the real clone of the site only when the user asks for it, otherwise use a temporary copy.
18. The tools use only the standard library. Import the publishing tools of World Live TV 2 (`../plugin.video.wltv/tools`) only in `tools/wltv_tools.py`, never copy them, and never change that repository from here. The addon in `src/` never depends on it.

## Commands

```
py -3.15 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
py -3.8 -m venv .venv\py38
.venv\py38\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m ruff check src tests tools
.venv\Scripts\python -m ruff format --check src tests tools
.venv\Scripts\python -m pyright
.venv\Scripts\python -m pytest -q
.venv\py38\Scripts\python -m pytest -q
.venv\Scripts\python tools\build.py --zip
```

`tools\build.py --deploy` overwrites the addon in the Kodi folder: run it only on explicit request. Never push.
