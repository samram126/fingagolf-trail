#!/usr/bin/env python3
"""Writes FingaTracer.xcodeproj/project.pbxproj (kept in git; rerun after adding files)."""
import hashlib, os
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
def oid(*k): return hashlib.md5("/".join(k).encode()).hexdigest()[:24].upper()

SRC = ["FingaTracerApp.swift", "ContentView.swift", "CameraEngine.swift", "ModelStore.swift",
       "TrailPainter.swift", "FTTracker.mm", "Core/FingaCore.cpp"]
HDR = ["FTTracker.h", "FingaTracer-Bridging-Header.h", "Core/FingaCore.hpp", "Info.plist"]
RES = ["ball_model.json", "Assets.xcassets"]
TYPES = {".swift": "sourcecode.swift", ".mm": "sourcecode.cpp.objcpp", ".cpp": "sourcecode.cpp.cpp",
         ".h": "sourcecode.c.h", ".hpp": "sourcecode.cpp.h", ".json": "text.json", ".plist": "text.plist.xml",
         ".xcassets": "folder.assetcatalog"}
def ftype(p): return TYPES[os.path.splitext(p)[1]]

proj, target = oid("project"), oid("target")
main_group, app_group, core_group, products = oid("g", "main"), oid("g", "app"), oid("g", "core"), oid("g", "products")
app_ref = oid("product")
src_phase, res_phase, fw_phase = oid("phase", "src"), oid("phase", "res"), oid("phase", "fw")
proj_cfgs, tgt_cfgs = oid("cl", "proj"), oid("cl", "tgt")
cfg = {(k, n): oid("cfg", k, n) for k in ("proj", "tgt") for n in ("Debug", "Release")}

L = []
w = L.append
w("// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {\n\t};\n\tobjectVersion = 56;\n\tobjects = {\n")
w("\n/* Begin PBXBuildFile section */\n")
for f in SRC:
    w(f"\t\t{oid('bf', f)} /* {os.path.basename(f)} in Sources */ = {{isa = PBXBuildFile; fileRef = {oid('fr', f)} /* {os.path.basename(f)} */; }};\n")
for f in RES:
    w(f"\t\t{oid('bf', f)} /* {f} in Resources */ = {{isa = PBXBuildFile; fileRef = {oid('fr', f)} /* {f} */; }};\n")
w("/* End PBXBuildFile section */\n\n/* Begin PBXFileReference section */\n")
w(f"\t\t{app_ref} /* FingaTracer.app */ = {{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = FingaTracer.app; sourceTree = BUILT_PRODUCTS_DIR; }};\n")
for f in SRC + HDR + RES:
    b = os.path.basename(f)
    w(f"\t\t{oid('fr', f)} /* {b} */ = {{isa = PBXFileReference; lastKnownFileType = {ftype(f)}; path = \"{b}\"; sourceTree = \"<group>\"; }};\n")
w("/* End PBXFileReference section */\n\n/* Begin PBXFrameworksBuildPhase section */\n")
w(f"\t\t{fw_phase} /* Frameworks */ = {{\n\t\t\tisa = PBXFrameworksBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};\n")
w("/* End PBXFrameworksBuildPhase section */\n\n/* Begin PBXGroup section */\n")
def group(gid, name, children, path=None):
    ch = "".join(f"\t\t\t\t{c} /* {n} */,\n" for c, n in children)
    p = f"\t\t\tpath = {path};\n" if path else ""
    nm = f"\t\t\tname = {name};\n" if (name and not path) else ""
    w(f"\t\t{gid} /* {name or path} */ = {{\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n{ch}\t\t\t);\n{nm}{p}\t\t\tsourceTree = \"<group>\";\n\t\t}};\n")
group(main_group, None, [(app_group, "FingaTracer"), (products, "Products")])
top = [f for f in SRC + HDR + RES if not f.startswith("Core/")]
group(app_group, "FingaTracer", [(oid('fr', f), f) for f in top] + [(core_group, "Core")], path="FingaTracer")
group(core_group, "Core", [(oid('fr', f), os.path.basename(f)) for f in SRC + HDR if f.startswith("Core/")], path="Core")
group(products, "Products", [(app_ref, "FingaTracer.app")])
w("/* End PBXGroup section */\n\n/* Begin PBXNativeTarget section */\n")
w(f"""\t\t{target} /* FingaTracer */ = {{
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = {tgt_cfgs} /* Build configuration list for PBXNativeTarget "FingaTracer" */;
\t\t\tbuildPhases = (
\t\t\t\t{src_phase} /* Sources */,
\t\t\t\t{fw_phase} /* Frameworks */,
\t\t\t\t{res_phase} /* Resources */,
\t\t\t);
\t\t\tbuildRules = (
\t\t\t);
\t\t\tdependencies = (
\t\t\t);
\t\t\tname = FingaTracer;
\t\t\tproductName = FingaTracer;
\t\t\tproductReference = {app_ref} /* FingaTracer.app */;
\t\t\tproductType = "com.apple.product-type.application";
\t\t}};
""")
w("/* End PBXNativeTarget section */\n\n/* Begin PBXProject section */\n")
w(f"""\t\t{proj} /* Project object */ = {{
\t\t\tisa = PBXProject;
\t\t\tattributes = {{
\t\t\t\tBuildIndependentTargetsInParallel = 1;
\t\t\t\tLastSwiftUpdateCheck = 1500;
\t\t\t\tLastUpgradeCheck = 1500;
\t\t\t\tTargetAttributes = {{
\t\t\t\t\t{target} = {{
\t\t\t\t\t\tCreatedOnToolsVersion = 15.0;
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};
\t\t\tbuildConfigurationList = {proj_cfgs} /* Build configuration list for PBXProject "FingaTracer" */;
\t\t\tcompatibilityVersion = "Xcode 14.0";
\t\t\tdevelopmentRegion = en;
\t\t\thasScannedForEncodings = 0;
\t\t\tknownRegions = (
\t\t\t\ten,
\t\t\t\tBase,
\t\t\t);
\t\t\tmainGroup = {main_group};
\t\t\tproductRefGroup = {products} /* Products */;
\t\t\tprojectDirPath = "";
\t\t\tprojectRoot = "";
\t\t\ttargets = (
\t\t\t\t{target} /* FingaTracer */,
\t\t\t);
\t\t}};
""")
w("/* End PBXProject section */\n\n/* Begin PBXResourcesBuildPhase section */\n")
files = "".join(f"\t\t\t\t{oid('bf', f)} /* {f} in Resources */,\n" for f in RES)
w(f"\t\t{res_phase} /* Resources */ = {{\n\t\t\tisa = PBXResourcesBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n{files}\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};\n")
w("/* End PBXResourcesBuildPhase section */\n\n/* Begin PBXSourcesBuildPhase section */\n")
files = "".join(f"\t\t\t\t{oid('bf', f)} /* {os.path.basename(f)} in Sources */,\n" for f in SRC)
w(f"\t\t{src_phase} /* Sources */ = {{\n\t\t\tisa = PBXSourcesBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n{files}\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};\n")
w("/* End PBXSourcesBuildPhase section */\n\n/* Begin XCBuildConfiguration section */\n")
PROJ = {
    "ALWAYS_SEARCH_USER_PATHS": "NO", "CLANG_CXX_LANGUAGE_STANDARD": '"c++17"', "CLANG_CXX_LIBRARY": '"libc++"',
    "CLANG_ENABLE_MODULES": "YES", "CLANG_ENABLE_OBJC_ARC": "YES", "COPY_PHASE_STRIP": "NO",
    "ENABLE_STRICT_OBJC_MSGSEND": "YES", "GCC_C_LANGUAGE_STANDARD": "gnu17", "GCC_NO_COMMON_BLOCKS": "YES",
    "GCC_OPTIMIZATION_LEVEL": "3", "IPHONEOS_DEPLOYMENT_TARGET": "17.0", "SDKROOT": "iphoneos",
    "MTL_FAST_MATH": "YES",
}
DBG = {"DEBUG_INFORMATION_FORMAT": "dwarf", "ENABLE_TESTABILITY": "YES", "ONLY_ACTIVE_ARCH": "YES",
       "SWIFT_ACTIVE_COMPILATION_CONDITIONS": '"DEBUG $(inherited)"', "SWIFT_OPTIMIZATION_LEVEL": '"-Onone"',
       "GCC_PREPROCESSOR_DEFINITIONS": '"DEBUG=1 $(inherited)"'}
REL = {"DEBUG_INFORMATION_FORMAT": '"dwarf-with-dsym"', "ENABLE_NS_ASSERTIONS": "NO", "VALIDATE_PRODUCT": "YES",
       "SWIFT_COMPILATION_MODE": "wholemodule", "SWIFT_OPTIMIZATION_LEVEL": '"-O"'}
TGT = {"ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "CODE_SIGN_STYLE": "Automatic",
       "CURRENT_PROJECT_VERSION": "1", "DEVELOPMENT_TEAM": '""', "GENERATE_INFOPLIST_FILE": "NO",
       "INFOPLIST_FILE": "FingaTracer/Info.plist", "LD_RUNPATH_SEARCH_PATHS": '("$(inherited)", "@executable_path/Frameworks")',
       "MARKETING_VERSION": "1.0", "PRODUCT_BUNDLE_IDENTIFIER": "com.fingagolffan.fingatracer",
       "PRODUCT_NAME": '"$(TARGET_NAME)"', "SWIFT_EMIT_LOC_STRINGS": "NO",
       "SWIFT_OBJC_BRIDGING_HEADER": '"FingaTracer/FingaTracer-Bridging-Header.h"', "SWIFT_VERSION": "5.0",
       "TARGETED_DEVICE_FAMILY": '"1,2"'}
def conf(cid, name, settings):
    s = "".join(f"\t\t\t\t{k} = {v};\n" for k, v in sorted(settings.items()))
    w(f"\t\t{cid} /* {name} */ = {{\n\t\t\tisa = XCBuildConfiguration;\n\t\t\tbuildSettings = {{\n{s}\t\t\t}};\n\t\t\tname = {name};\n\t\t}};\n")
conf(cfg["proj", "Debug"], "Debug", {**PROJ, **DBG}); conf(cfg["proj", "Release"], "Release", {**PROJ, **REL})
conf(cfg["tgt", "Debug"], "Debug", TGT); conf(cfg["tgt", "Release"], "Release", TGT)
w("/* End XCBuildConfiguration section */\n\n/* Begin XCConfigurationList section */\n")
for lid, kind, label in [(proj_cfgs, "proj", 'PBXProject "FingaTracer"'), (tgt_cfgs, "tgt", 'PBXNativeTarget "FingaTracer"')]:
    w(f"\t\t{lid} /* Build configuration list for {label} */ = {{\n\t\t\tisa = XCConfigurationList;\n\t\t\tbuildConfigurations = (\n\t\t\t\t{cfg[kind,'Debug']} /* Debug */,\n\t\t\t\t{cfg[kind,'Release']} /* Release */,\n\t\t\t);\n\t\t\tdefaultConfigurationIsVisible = 0;\n\t\t\tdefaultConfigurationName = Release;\n\t\t}};\n")
w("/* End XCConfigurationList section */\n\t};\n\trootObject = " + proj + " /* Project object */;\n}\n")
out = os.path.join(ROOT, "FingaTracer.xcodeproj", "project.pbxproj")
os.makedirs(os.path.dirname(out), exist_ok=True)
open(out, "w").write("".join(L))
for f in SRC + HDR + RES:
    assert os.path.exists(os.path.join(ROOT, "FingaTracer", f)), f
print(out)
