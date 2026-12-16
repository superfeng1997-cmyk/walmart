"""Release a foreground Serve session even if the workbench exits without cleanup.

This child only sees the Tailscale command. Its anonymous input pipe is owned by Harbor.
Use a separate process for Windows, where closing a windowless parent can skip finally.
"""

import os
import subprocess
import sys
import threading


def run(command):
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as child:

        def watch():
            try:
                os.read(0, 1)
            finally:
                if child.poll() is None:
                    try:
                        child.terminate()
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                    except ProcessLookupError:
                        pass

        threading.Thread(target=watch, daemon=True).start()
        return child.wait()


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
