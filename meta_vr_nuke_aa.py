#!/usr/bin/env python3
"""
meta_vr_nuke_aa.py
──────────────────
Disable / Nuke Anti-Aliasing for Meta Quest VR development (UE5 / MULTITRAX)

Three attack vectors:
  1. ADB  — push device-level rendering props to the headset
  2. ODT  — patch OculusDebugTool.json (PC Link / Meta runtime)
  3. UE5  — patch Config/DefaultEngine.ini in the Unreal project

Usage:
  python meta_vr_nuke_aa.py                  # Run all three stages
  python meta_vr_nuke_aa.py --adb-only       # Only ADB device props
  python meta_vr_nuke_aa.py --odt-only       # Only Oculus Debug Tool config
  python meta_vr_nuke_aa.py --ue-only        # Only UE5 INI patch
  python meta_vr_nuke_aa.py --ue-path C:\\path\\to\\multitrax
  python meta_vr_nuke_aa.py --odt-config C:\\path\\to\\OculusDebugTool.json
  python meta_vr_nuke_aa.py --restore        # Restore all .bak files
"""

import os
import sys
import re
import json
import shutil
import argparse
import subprocess
from pathlib import Path

# ── ANSI colours ─────────────────────────────────────────────────────────────
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

def ok(msg):   print(f"  {GREEN}[✓]{RESET} {msg}")
def warn(msg): print(f"  {YELLOW}[!]{RESET} {msg}")
def err(msg):  print(f"  {RED}[✗]{RESET} {msg}")
def info(msg): print(f"  {CYAN}[i]{RESET} {msg}")
def hdr(msg):  print(f"\n{BOLD}{CYAN}══ {msg} ══{RESET}")


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  STAGE 1 — ADB : Device-level Meta Quest rendering props               ║
# ╚══════════════════════════════════════════════════════════════════════════╝

# What each prop does and how or why it helps with AA/shimmering
ADB_PROPS = [
    # FFR (Fixed Foveated Rendering) blurs edges of FOV — big shimmering culprit
    ("debug.oculus.foveation.level",          "0",    "Disable FFR (Fixed Foveated Rendering)"),
    ("debug.oculus.foveation.dynamic",        "0",    "Disable Dynamic FFR"),
    # Adaptive GPU scale can push render res down mid-frame → shimmer
    ("debug.oculus.adaScale",                 "0",    "Disable Adaptive GPU Scale"),
    # ASW (SpaceWarp) reconstructs frames → temporal edge artifacts
    ("debug.oculus.asyncEnable",              "0",    "Disable ASW / SpaceWarp"),
    # Render resolution multiplier — 1.0 = native, >1 = supersampled (no AA needed)
    ("debug.oculus.textureWidth",             "0",    "Reset texture width override to default"),
    ("debug.oculus.textureHeight",            "0",    "Reset texture height override to default"),
    # CPU / GPU to max so the runtime doesn't throttle and cause LOD-based shimmering
    ("debug.oculus.gpuLevel",                 "4",    "GPU Performance Level → max"),
    ("debug.oculus.cpuLevel",                 "4",    "CPU Performance Level → max"),
    # Compositor layers sharpening — can interact with app-level AA
    ("debug.oculus.enableLayerBlend",         "0",    "Disable compositor layer blending"),
]

def find_adb() -> str | None:
    if shutil.which("adb"):
        return "adb"
    candidates = [
        Path(os.environ.get("ANDROID_HOME",     "")) / "platform-tools" / "adb.exe",
        Path(os.environ.get("ANDROID_SDK_ROOT", "")) / "platform-tools" / "adb.exe",
        Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        # Meta Quest Developer Hub bundles adb
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Meta Quest Developer Hub" / "resources" / "android_platform" / "platform-tools" / "adb.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Oculus" / "Support" / "adb" / "adb.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def run_adb(cmd: str, adb_path: str) -> tuple[str, int]:
    try:
        result = subprocess.run(
            [adb_path] + cmd.split(),
            capture_output=True, text=True, timeout=15
        )
        return (result.stdout + result.stderr).strip(), result.returncode
    except FileNotFoundError:
        return "ADB executable not found", -1
    except subprocess.TimeoutExpired:
        return "Timeout waiting for device", -1


def check_connected_devices(adb_path: str) -> list[str]:
    out, _ = run_adb("devices", adb_path)
    devices = []
    for line in out.splitlines():
        if line.strip() and "List of devices" not in line and "offline" not in line:
            if "\tdevice" in line:
                devices.append(line.split("\t")[0].strip())
    return devices


def stage_adb(adb_path: str) -> bool:
    hdr("STAGE 1 — ADB: Meta Quest Device Props")

    devices = check_connected_devices(adb_path)
    if not devices:
        warn("No Quest device detected via ADB.")
        info("Make sure:")
        info("  • Headset is connected via USB-C")
        info("  • Developer Mode is enabled in the Meta Horizon app")
        info("  • USB Debugging is authorised inside the headset")
        info("Run `adb devices` to verify the connection.")
        return False

    ok(f"Connected device(s): {', '.join(devices)}")

    applied = 0
    for prop, value, label in ADB_PROPS:
        out, code = run_adb(f"shell setprop {prop} {value}", adb_path)
        if code == 0:
            ok(f"{label}")
            info(f"    setprop {prop}={value}")
            applied += 1
        else:
            warn(f"Could not set {prop}: {out}")

    info(f"\nApplied {applied}/{len(ADB_PROPS)} device props.")
    info("Reboot the headset or restart the VR app to apply.")
    return True


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  STAGE 2 — ODT : Oculus Debug Tool JSON config                         ║
# ╚══════════════════════════════════════════════════════════════════════════╝

ODT_SEARCH_PATHS = [
    Path(os.environ.get("ProgramFiles",      "C:/Program Files"))      / "Oculus"  / "Support" / "oculus-diagnostics",
    Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))/ "Oculus"  / "Support" / "oculus-diagnostics",
    Path(os.environ.get("LOCALAPPDATA",      ""))                       / "Oculus",
    Path(os.environ.get("APPDATA",           ""))                       / "Oculus",
    Path(os.environ.get("ProgramFiles",      "C:/Program Files"))      / "Meta"    / "Support" / "diagnostics",
    Path(os.environ.get("LOCALAPPDATA",      ""))                       / "Meta"   / "Horizon",
    Path(os.environ.get("LOCALAPPDATA",      ""))                       / "Meta"   / "OculusDebug",
]

# Settings to write into OculusDebugTool.json
ODT_PATCHES = {
    "FoveatedRenderingLevel":       0,       # 0 = completely off
    "FoveatedRenderingType":        0,       # 0 = off
    "DynamicFoveatedRendering":     False,
    "SuperSampleType":              "None",  # No forced supersample
    "SuperSampleScale":             1.0,     # 1:1 render scale
    "AdaptiveGpuPerformanceScale":  1.0,     # No dynamic scaling
    "DistortionCurvature":          "Low",   # Less edge warping
    "TextureMipmapsEnabled":        True,    # Keep mipmaps ON (avoid mip shimmer)
    "LayerLoadingColor":            False,
    "AppSpaceWarp":                 False,   # Disable SpaceWarp
}


def find_odt_config() -> Path | None:
    for base in ODT_SEARCH_PATHS:
        candidate = base / "OculusDebugTool.json"
        if candidate.exists():
            return candidate
        if base.exists():
            hits = list(base.glob("**/OculusDebugTool.json"))
            if hits:
                return hits[0]
    return None


def stage_odt(config_override: Path | None = None) -> bool:
    hdr("STAGE 2 — Oculus Debug Tool Config Patch")

    cfg_path = config_override or find_odt_config()
    if not cfg_path or not cfg_path.exists():
        warn("OculusDebugTool.json not found.")
        info("Launch OculusDebugTool.exe or Meta Quest Developer Hub at least once to generate it.")
        info("Then re-run this script, or pass: --odt-config <path>")
        return False

    ok(f"Config found: {cfg_path}")

    # Backup
    bak = cfg_path.with_suffix(".json.bak")
    shutil.copy2(cfg_path, bak)
    ok(f"Backup created: {bak.name}")

    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        err(f"Config is not valid JSON: {e}")
        return False

    changed = []
    for key, target_val in ODT_PATCHES.items():
        old = cfg.get(key, "<missing>")
        if old != target_val:
            cfg[key] = target_val
            changed.append((key, old, target_val))

    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    if changed:
        for key, old, new in changed:
            ok(f"{key}:  {old}  →  {new}")
    else:
        info("Config already had the desired values — no changes needed.")

    info("Restart the Oculus/Meta PC app or VR session to pick up the new settings.")
    return True


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  STAGE 3 — UE5 : DefaultEngine.ini AA patch                            ║
# ╚══════════════════════════════════════════════════════════════════════════╝

# INI sections and CVars that control AA in UE5
UE_INI_PATCHES: dict[str, dict[str, str]] = {
    # Project-wide renderer defaults
    "/Script/Engine.RendererSettings": {
        "r.DefaultFeature.AntiAliasing":        "0",  # 0=None,1=FXAA,2=TAA,3=MSAA,4=TSR
        "r.DefaultFeature.AntiAliasingMethod":  "0",
    },
    # Active scalability / system settings (overrides the above at runtime)
    "SystemSettings": {
        "r.AntiAliasingMethod":             "0",   # Master AA switch: OFF
        "r.MSAACount":                      "1",   # MSAA samples → 1 = effectively off
        "r.MSAA.CompositingSampleCount":    "1",
        "r.TemporalAA.Upscaler":            "0",   # Disable TAA upscaler
        "r.TSR.Quality":                    "0",   # TSR quality → 0 = off
        "r.Upscale.Quality":                "0",   # Spatial upscaler off
        "r.ScreenPercentage":               "100", # No hidden render-scale trickery
        # VR-specific
        "vr.PixelDensity":                  "1.0", # Native pixel density
        "r.VolumetricFog":                  "0",   # Fog often triggers TAA dependency
        # Temporal smoothing — causes ghosting/shimmer on moving edges
        "r.TemporalAACurrentFrameWeight":   "1.0",
        "r.TemporalAASamples":              "1",
        # Motion blur interacts badly with AA at low frame rates
        "r.MotionBlurQuality":              "0",
    },
}


def find_ue_project(hint: Path | None = None) -> Path | None:
    """Walk up from cwd (or hint) to find a .uproject file and return its folder."""
    search_starts = []
    if hint:
        search_starts.append(hint)
    search_starts.append(Path.cwd())

    for start in search_starts:
        for p in [start] + list(start.parents):
            hits = list(p.glob("*.uproject"))
            if hits:
                return hits[0].parent
    return None


def patch_ini_section(text: str, section: str, kvs: dict[str, str]) -> tuple[str, list[str]]:
    """Insert or overwrite keys in an INI section. Returns (new_text, list_of_changes)."""
    header = f"[{section}]"
    changes = []

    # Ensure section exists
    if header not in text:
        text += f"\n{header}\n"
        info(f"  Created missing section [{section}]")

    for key, val in kvs.items():
        new_line = f"{key}={val}"
        pattern = re.compile(rf"^{re.escape(key)}\s*=.*$", re.MULTILINE)
        if pattern.search(text):
            new_text, n = pattern.subn(new_line, text)
            if n and new_text != text:
                changes.append(f"  {key} → {val}")
                text = new_text
        else:
            # Append under the section header
            text = text.replace(header, f"{header}\n{new_line}", 1)
            changes.append(f"+ {key}={val}")

    return text, changes


def stage_ue(project_override: Path | None = None) -> bool:
    hdr("STAGE 3 — Unreal Engine 5: DefaultEngine.ini Patch")

    project_root = project_override or find_ue_project()
    if not project_root:
        warn("Could not auto-detect UE project root.")
        info("Run this script from inside your project folder, or pass: --ue-path <path>")
        return False

    ini_path = project_root / "Config" / "DefaultEngine.ini"
    if not ini_path.exists():
        warn(f"DefaultEngine.ini not found at: {ini_path}")
        return False

    ok(f"Project: {project_root.name}")
    ok(f"INI:     {ini_path}")

    # Backup
    bak = ini_path.with_suffix(".ini.bak")
    shutil.copy2(ini_path, bak)
    ok(f"Backup:  {bak.name}")

    text = ini_path.read_text(encoding="utf-8")
    all_changes = []

    for section, kvs in UE_INI_PATCHES.items():
        text, changes = patch_ini_section(text, section, kvs)
        all_changes.extend(changes)

    ini_path.write_text(text, encoding="utf-8")

    if all_changes:
        for c in all_changes:
            ok(c)
    else:
        info("INI already had the desired values — no changes needed.")

    info("Restart Unreal Editor for changes to take effect.")
    info("If running a packaged build, rebuild/cook the project.")
    return True


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  RESTORE — roll back all .bak files                                     ║
# ╚══════════════════════════════════════════════════════════════════════════╝

def restore_all(ue_root: Path | None = None, odt_cfg: Path | None = None):
    hdr("RESTORE — Rolling back .bak files")

    restored = 0

    # UE INI
    project_root = ue_root or find_ue_project()
    if project_root:
        bak = project_root / "Config" / "DefaultEngine.ini.bak"
        if bak.exists():
            shutil.copy2(bak, bak.with_suffix(""))
            bak.unlink()
            ok(f"Restored: DefaultEngine.ini")
            restored += 1

    # ODT config
    cfg_path = odt_cfg or find_odt_config()
    if cfg_path:
        bak = cfg_path.with_suffix(".json.bak")
        if bak.exists():
            shutil.copy2(bak, cfg_path)
            bak.unlink()
            ok(f"Restored: OculusDebugTool.json")
            restored += 1

    if restored == 0:
        warn("No .bak files found — nothing to restore.")
    else:
        ok(f"Restored {restored} file(s).")


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  MAIN                                                                   ║
# ╚══════════════════════════════════════════════════════════════════════════╝

BANNER = f"""
{BOLD}{CYAN}╔══════════════════════════════════════════════════╗
║   Meta VR Anti-Aliasing Nuker  v1.0              ║
║   MULTITRAX — Quest 3 / UE5 Debug Utility        ║
╚══════════════════════════════════════════════════╝{RESET}

  Targets:
    [1] ADB   — push device rendering props to headset
    [2] ODT   — patch OculusDebugTool.json (PC Link runtime)
    [3] UE5   — patch Config/DefaultEngine.ini (project-level)
"""


def main():
    parser = argparse.ArgumentParser(
        description="Disable Anti-Aliasing across Meta Quest + UE5 stack",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--adb-only",   action="store_true", help="Only run ADB stage")
    parser.add_argument("--odt-only",   action="store_true", help="Only patch OculusDebugTool.json")
    parser.add_argument("--ue-only",    action="store_true", help="Only patch DefaultEngine.ini")
    parser.add_argument("--ue-path",    type=str, default=None, metavar="PATH",
                        help="Path to UE project root (auto-detected if omitted)")
    parser.add_argument("--odt-config", type=str, default=None, metavar="PATH",
                        help="Path to OculusDebugTool.json (auto-detected if omitted)")
    parser.add_argument("--restore",    action="store_true",
                        help="Restore original files from .bak backups")
    args = parser.parse_args()

    print(BANNER)

    # ── Resolve paths ─────────────────────────────────────────────────────
    ue_root  = Path(args.ue_path).resolve()    if args.ue_path    else None
    odt_cfg  = Path(args.odt_config).resolve() if args.odt_config else None

    # ── Restore mode ──────────────────────────────────────────────────────
    if args.restore:
        restore_all(ue_root, odt_cfg)
        return

    run_all = not any([args.adb_only, args.odt_only, args.ue_only])

    # ── Stage 1: ADB ──────────────────────────────────────────────────────
    if run_all or args.adb_only:
        adb_path = find_adb()
        if adb_path:
            ok(f"ADB found: {adb_path}")
            stage_adb(adb_path)
        else:
            warn("ADB not found — skipping device stage.")
            info("Install Android SDK Platform Tools and add adb.exe to PATH.")
            info("Or install Meta Quest Developer Hub which bundles ADB.")

    # ── Stage 2: ODT ──────────────────────────────────────────────────────
    if run_all or args.odt_only:
        stage_odt(odt_cfg)

    # ── Stage 3: UE5 INI ──────────────────────────────────────────────────
    if run_all or args.ue_only:
        stage_ue(ue_root)

    # ── Summary ───────────────────────────────────────────────────────────
    print(f"""
{BOLD}{GREEN}══ All done! ══{RESET}

  What changed:
    • Quest device props  → FFR, ASW, AdaScale, SpaceWarp all disabled
    • OculusDebugTool     → Foveated rendering OFF, SuperSample = None
    • DefaultEngine.ini   → r.AntiAliasingMethod=0, MSAA=1, TSR/TAA off

  Next steps:
    1. Reboot the Quest headset (or restart the Link session)
    2. Relaunch UE5 Editor → VR Preview
    3. If packaging: recook the project

  To undo everything:
    python {Path(__file__).name} --restore
""")


if __name__ == "__main__":
    main()
