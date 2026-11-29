import subprocess
import sys
import time

child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(600)", "child-sleeper"],
    stdin=subprocess.DEVNULL,
)
time.sleep(600)
