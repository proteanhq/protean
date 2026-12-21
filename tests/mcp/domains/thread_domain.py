import threading
import time

from protean import Domain

domain = Domain(name="McpThread")

# A non-daemon thread keeps the interpreter from exiting until it ends.
threading.Thread(target=time.sleep, args=(60,)).start()
