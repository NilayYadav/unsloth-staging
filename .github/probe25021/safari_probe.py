import json, subprocess, sys, time
from selenium import webdriver
from selenium.webdriver.common.by import By
ip, port = sys.argv[1], sys.argv[2]
def clip(): return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
drv = webdriver.Safari()
try:
    print("PROBE browser", drv.capabilities["browserName"], drv.capabilities["browserVersion"])
    for host in (ip, "localhost"):
        for name in ("real", "patched"):
            subprocess.run(["pbcopy"], input="OLD-CLIPBOARD", text=True)
            drv.get(f"http://{host}:{port}/index.html"); time.sleep(1)
            drv.find_element(By.ID, name).click(); time.sleep(1.5)
            page = drv.find_element(By.ID, "out").text
            drv.save_screenshot(f"/tmp/shots/{'lan' if host == ip else 'localhost'}-{name}.png")
            print("PROBE", "http://<LAN IP>" if host == ip else "http://localhost", page, "real clipboard:", json.dumps(clip()), flush=True)
finally:
    drv.quit()
print("PROBE_DONE")
