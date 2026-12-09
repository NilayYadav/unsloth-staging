from pathlib import Path
from xml.etree import ElementTree as ET
import shutil,subprocess
build=Path('compile')
build.mkdir()
shutil.copy('UnslothLivePreview.cs',build)
root=ET.Element('Project',Sdk='Microsoft.NET.Sdk')
g=ET.SubElement(root,'PropertyGroup')
for k,v in dict(TargetFramework='netstandard2.1',LangVersion='latest',NoWarn='0649').items():
    ET.SubElement(g,k).text=v
group=ET.SubElement(root,'ItemGroup')
files={}
for p in sorted(Path('.').rglob('Unity*.dll'),key=lambda p:len(str(p))):
    if p.name.startswith(('UnityEditor','UnityEngine')):
        files.setdefault(p.stem,p)
assert len(files)>50, f'Expected Unity reference assemblies, got {len(files)}'
for key,path in files.items():
    a=ET.SubElement(group,'Reference',Include=key)
    ET.SubElement(a,'HintPath').text=str(path.resolve())
    ET.SubElement(a,'Private').text='false'
ET.ElementTree(root).write(build/'probe.csproj')
print('Found',len(files),'official Unity assemblies',flush=True)
subprocess.run(['dotnet','build','-v:q'],cwd=build,check=True)
