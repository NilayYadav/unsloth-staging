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
# The parent Managed directory contains complete legacy assemblies. Their
# modular counterparts, including the forwarding facades, live together here.
module_dir, = [
    p.parent for p in Path('.').rglob('UnityEngine.CoreModule.dll')
    if p.parent.parts[-4:] == ('Editor', 'Data', 'Managed', 'UnityEngine')
]
files = {p.stem: p for p in module_dir.glob('Unity*.dll')}
assert len(files)>50, f'Expected Unity reference assemblies, got {len(files)}'
for key,path in files.items():
    a=ET.SubElement(group,'Reference',Include=key)
    ET.SubElement(a,'HintPath').text=str(path.resolve())
    ET.SubElement(a,'Private').text='false'
ET.ElementTree(root).write(build/'probe.csproj')
print('Found',len(files),'official Unity assemblies',flush=True)
subprocess.run(['dotnet','build','-v:q'],cwd=build,check=True)
