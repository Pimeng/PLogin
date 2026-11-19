#!/usr/bin/env python3
"""Build a production Fabric jar for Minecraft 1.21.10 with javac and Tiny Remapper."""

import argparse
from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent.parent
MC_VERSION = "1.21.10"
MOJANG = "https://piston-data.mojang.com/v1/objects"
FABRIC = "https://maven.fabricmc.net/net/fabricmc"
SERVER_SHA1 = "95495a7f485eedd84ce928cef5e223b757d2f764"
MAPPINGS_SHA1 = "c5440743411a6fd7490fa18a4b6c5d8edf36d88b"


def file_digest(path, algorithm):
    digest = hashlib.new(algorithm)
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url, destination, checksum, algorithm="sha256"):
    if destination.is_file() and file_digest(destination, algorithm) == checksum:
        return destination

    print(f"下载 {destination.name}", flush=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temporary = Path(directory) / destination.name
        with urlopen(url, timeout=120) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        if file_digest(temporary, algorithm) != checksum:
            raise ValueError(f"校验失败：{url}")
        temporary.replace(destination)
    return destination


def fabric_jar(cache, coordinate, checksum, classifier=""):
    artifact, version = coordinate.split(":")
    name = f"{artifact.rsplit('/', 1)[-1]}-{version}{classifier}.jar"
    return download(f"{FABRIC}/{artifact}/{version}/{name}", cache / name, checksum)


def jdk_tool(name):
    java_home = os.environ.get("JAVA_HOME")
    if not java_home:
        return name
    executable = name + ".exe" if os.name == "nt" else name
    return Path(java_home) / "bin" / executable


def extract_entry(bundle, entry, destination):
    with bundle.open(entry) as source, destination.open("wb") as output:
        shutil.copyfileobj(source, output)
    return destination


def api_classes(artifact, destination):
    # javac 需要嵌套模块的 class 文件。合成一个只在编译时使用的 classpath jar。
    with ZipFile(artifact) as bundle, ZipFile(destination, "w", ZIP_DEFLATED) as output:
        modules = [entry for entry in bundle.namelist() if entry.startswith("META-INF/jars/")
                   and entry.endswith(".jar")]
        if not modules:
            raise ValueError(f"Fabric API 缺少嵌套模块：{artifact}")
        for module in modules:
            with ZipFile(io.BytesIO(bundle.read(module))) as inner:
                for entry in inner.namelist():
                    if entry.endswith(".class"):
                        output.writestr(entry, inner.read(entry))


def remap(tool, source, destination, mappings, from_namespace, to_namespace, classpath, *options):
    subprocess.run([jdk_tool("java"), "-jar", tool, source, destination, mappings,
                    from_namespace, to_namespace, *classpath, *options], check=True)


def compile_mod(work, version, classpath):
    source_dir = ROOT / "src"
    patched_dir = work / "src"
    classes = work / "classes"
    classes.mkdir()
    sources = []
    for original in sorted(source_dir.rglob("*.java")):
        copy = patched_dir / original.relative_to(source_dir)
        copy.parent.mkdir(parents=True, exist_ok=True)
        text = original.read_text(encoding="utf-8")
        text = re.sub(r"\bIdentifier\b", "ResourceLocation", text)
        text = text.replace("import net.minecraft.server.permissions.Permissions;\n", "")
        text = text.replace("source.permissions().hasPermission(Permissions.COMMANDS_ADMIN)",
                            "source.hasPermission(3)")
        copy.write_text(text, encoding="utf-8")
        sources.append(copy.as_posix())

    args = ["-proc:none", "--release", "21", "-encoding", "UTF-8", "-cp",
            os.pathsep.join(path.as_posix() for path in classpath), "-d", classes.as_posix(), *sources]
    args_file = work / "javac.args"
    quoted_args = ['"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"' for arg in args]
    args_file.write_text("\n".join(quoted_args) + "\n", encoding="utf-8")
    subprocess.run([jdk_tool("javac"), f"@{args_file}"], check=True)

    named_mod = work / "plogin-mojmap.jar"
    with ZipFile(named_mod, "w", ZIP_DEFLATED) as jar:
        for compiled in sorted(classes.rglob("*.class")):
            jar.write(compiled, compiled.relative_to(classes).as_posix())
        for resource in sorted(source_dir.rglob("*")):
            if resource.is_file() and resource.suffix != ".java" and resource.name != "fabric.mod.json":
                jar.write(resource, resource.relative_to(source_dir).as_posix())
        metadata = json.loads((source_dir / "fabric.mod.json").read_text(encoding="utf-8"))
        baseline = metadata["depends"]["minecraft"]
        metadata["description"] = metadata["description"].replace(f"Minecraft {baseline}", f"Minecraft {MC_VERSION}")
        metadata["depends"]["minecraft"] = MC_VERSION
        metadata["version"] = version
        jar.writestr("fabric.mod.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    return named_mod


def build(cache, work, output, version):
    bundler = download(f"{MOJANG}/{SERVER_SHA1}/server.jar", cache / "server-bundler.jar", SERVER_SHA1, "sha1")
    mojang = download(f"{MOJANG}/{MAPPINGS_SHA1}/server.txt", cache / "server-mappings.txt", MAPPINGS_SHA1, "sha1")
    intermediary = fabric_jar(cache, f"intermediary:{MC_VERSION}",
                             "3e62afb37aded204166ffdc23ec2eea86f5e9119f11c89d670fa7dd44e00369e", "-v2")
    loader = fabric_jar(cache, "fabric-loader:0.19.5",
                       "93044e4dd46de5d8136701292f05e868da096d2c9fddb4793e4fdbcc63efc695")
    mixin = fabric_jar(cache, "sponge-mixin:0.17.4+mixin.0.8.7",
                      "1f0ae44db7295f8626f33b1dc0ad7f043d8954a8d6847247875fcc5dfcecc934")
    api = fabric_jar(cache, f"fabric-api/fabric-api:0.138.4+{MC_VERSION}",
                    "4dd5d07067d5cf3e874d2780806c3da223819d39b28d6296c1005a36f2d0a5e4")
    tool = fabric_jar(cache, "tiny-remapper:0.15.0",
                     "ca93f562ab05daea928c7b89a355188c068d6154c9f7f485e8704dbaf35bfd44", "-fat")

    print("[1/3] 准备 Mojmap 服务端和 Fabric API 编译依赖", flush=True)
    with ZipFile(bundler) as bundle:
        server = extract_entry(bundle, f"META-INF/versions/{MC_VERSION}/server-{MC_VERSION}.jar",
                               work / "server-official.jar")
        libraries = [extract_entry(bundle, entry, work / Path(entry).name) for entry in bundle.namelist()
                     if entry.startswith("META-INF/libraries/") and entry.endswith(".jar")]
    with ZipFile(intermediary) as bundle:
        fabric_mappings = extract_entry(bundle, "mappings/mappings.tiny", work / "intermediary.tiny")
    mappings = work / "mappings.tiny"
    subprocess.run([jdk_tool("java"), "-cp", tool, ROOT / "scripts/ComposeMinecraftMappings.java",
                    fabric_mappings, mojang, mappings], check=True)
    named_server = work / "server-mojmap.jar"
    remap(tool, server, named_server, mappings, "official", "mojmap", libraries)
    intermediary_server = work / "server-intermediary.jar"
    remap(tool, server, intermediary_server, mappings, "official", "intermediary", libraries)
    intermediary_api = work / "fabric-api-intermediary.jar"
    api_classes(api, intermediary_api)
    named_api = work / "fabric-api-mojmap.jar"
    remap(tool, intermediary_api, named_api, mappings, "intermediary", "mojmap", [intermediary_server, *libraries])

    print("[2/3] javac 编译 PLogin", flush=True)
    classpath = [named_server, named_api, loader, mixin, *libraries]
    named_mod = compile_mod(work, version, classpath)

    print("[3/3] 将 PLogin 和 Mixin 映射到 intermediary", flush=True)
    production_jar = work / output.name
    remap(tool, named_mod, production_jar, mappings, "mojmap", "intermediary", classpath, "--mixin")
    production_jar.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mod-version", help="覆盖 src/fabric.mod.json 中的模组版本")
    parser.add_argument("--deps-dir", type=Path, default=ROOT / f".mcserver-{MC_VERSION}", help="依赖缓存目录")
    parser.add_argument("--keep-sources", action="store_true", help="保留构建临时目录")
    args = parser.parse_args()
    version = args.mod_version
    if version is None:
        version = json.loads((ROOT / "src/fabric.mod.json").read_text(encoding="utf-8"))["version"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version):
        parser.error("--mod-version 含有无效字符")

    cache = args.deps_dir.resolve() / "plogin-build"
    cache.mkdir(parents=True, exist_ok=True)
    output = ROOT / "build" / f"PLogin-{MC_VERSION}-v{version}.jar"
    output.parent.mkdir(exist_ok=True)
    temporary_options = {"dir": output.parent, "prefix": f"plogin-{MC_VERSION}-"}
    if args.keep_sources:
        workspace = nullcontext(tempfile.mkdtemp(**temporary_options))
    else:
        workspace = tempfile.TemporaryDirectory(**temporary_options)
    with workspace as directory:
        if args.keep_sources:
            print(f"构建临时目录：{directory}", flush=True)
        build(cache, Path(directory), output, version)
    print(f"built {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(f"构建失败：{error}")
