"""构建录屏 WASAPI 宿主。运行方式：py -3.14 src/recording/build_audio_host.py。"""

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


NUGET = "https://api.nuget.org/v3-flatcontainer"
PACKAGES = (
    ("naudio.core", "2.2.1", "794645dbfd30e4880663d52d9d9224d55c301fa54228ff623c95d572c7887347",
     "lib/netstandard2.0/NAudio.Core.dll"),
    ("naudio.wasapi", "2.2.1", "c8396b8dbab86a2619edfd9158beaf18c21cb86677099b5594950fd8651b9d1a",
     "lib/netstandard2.0/NAudio.Wasapi.dll"),
    ("microsoft.netframework.referenceassemblies.net48", "1.0.3",
     "8a7e348538e7eb91351696911689f49e3d4f63f8bab517432bbe159b8b1104a2",
     "build/.NETFramework/v4.8/Facades/netstandard.dll"),
)
LICENSE_URL = "https://raw.githubusercontent.com/naudio/NAudio/v2.2.1/license.txt"
LICENSE_SHA256 = "303e01786b271eb464b3f43d18a375f2f17d37bc708a37c2fdf45b289fb5bfaa"


def download(url, expected_hash):
    with urlopen(url, timeout=60) as response:
        content = response.read()
    if hashlib.sha256(content).hexdigest() != expected_hash:
        raise RuntimeError(f"下载校验失败：{url}")
    return content


def main():
    from io import BytesIO

    source = Path(__file__).resolve().parent
    output = source.parents[1] / ".portable_build" / "recording"
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        work = Path(temporary)
        references = []
        for package, version, digest, filename in PACKAGES:
            data = download(f"{NUGET}/{package}/{version}/{package}.{version}.nupkg", digest)
            reference = work / Path(filename).name
            with ZipFile(BytesIO(data)) as archive:
                reference.write_bytes(archive.read(filename))
            references.append(reference)
        with (work / "RecorderHost.cs").open("wb") as file:
            file.write((source / "RecorderHost.cs").read_bytes())
        subprocess.run([
            str(compiler), "/nologo", "/codepage:65001", "/platform:x64", "/optimize+",
            "/out:RecorderHost.exe", *(f"/reference:{file.name}" for file in references), "RecorderHost.cs",
        ], cwd=work, check=True)
        license_file = work / "NAudio-LICENSE.txt"
        license_file.write_bytes(download(LICENSE_URL, LICENSE_SHA256))
        for file in [work / "RecorderHost.exe", license_file, *references[:2]]:
            shutil.copy2(file, output / file.name)
    print(output)


if __name__ == "__main__":
    main()
