import bpy, os, sys
from pathlib import Path
sys.path.insert(0,os.environ['PROBE_ADAPTER_DIR'])
import unsloth_preview as preview

def start():
    w=bpy.context.window_manager.windows[0]
    area=next(a for a in w.screen.areas if a.type=='VIEW_3D')
    preview.connect(os.environ['PROBE_PAIRING'],area,scene_directory=Path(os.environ['RUNNER_TEMP'])/'blender-scenes')
    print('review paired',bpy.app.version_string,flush=True)
    return None
bpy.app.timers.register(start,first_interval=1)
