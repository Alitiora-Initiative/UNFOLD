# Build the existing FastAPI application as a local desktop sidecar.
import os
from PyInstaller.utils.hooks import collect_submodules

project_root = os.path.abspath(os.path.join(SPECPATH, "../.."))
hidden = collect_submodules("app")
# The app only embeds the MCP server. Do not scan the SDK-wide optional CLI,
# which is a separate entry point and intentionally not a desktop dependency.
hidden += collect_submodules("mcp.server")
hidden += collect_submodules("mcp.shared")
hidden += ["mcp.types"]
hidden += collect_submodules("uvicorn") + collect_submodules("jwt")
analysis = Analysis(
    [project_root + "/scripts/desktop_server.py"],
    pathex=[project_root],
    binaries=[],
    datas=[(project_root + "/static", "static"), (project_root + "/config", "config")],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tests"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz, analysis.scripts, analysis.binaries, analysis.datas, [],
    name="unfold-server", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, console=False,
)
