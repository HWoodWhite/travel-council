"""Run the local test backend while the launcher's anonymous pipe is open."""

from contextlib import suppress
import json
import logging
import os
import sys
from threading import Thread
import time


PORT = 8000


def main() -> None:
    control = sys.stdin.buffer
    message = control.readline()
    if not message:
        return

    deepseek_key, amap_key = json.loads(message)
    os.environ.update(
        DEEPSEEK_API_KEY=deepseek_key,
        B_PLANNER_BACKEND='deepseek' if deepseek_key else 'deterministic',
        AMAP_WEB_SERVICE_KEY=amap_key,
        B_PLANNER_ALLOW_ONLINE='1' if amap_key else '0',
    )
    del message, deepseek_key, amap_key

    import uvicorn

    # AMap passes its Key in the request URL, which HTTPX logs at INFO.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    config = uvicorn.Config('app.main:app', host='127.0.0.1', port=PORT, workers=1,
                            timeout_graceful_shutdown=5)
    server = uvicorn.Server(config)

    def stop_on_pipe_close() -> None:
        # Use the descriptor so a blocked read can't hold a buffered IO lock at exit.
        with suppress(OSError):
            os.read(control.fileno(), 1)
        server.should_exit = True
        # An in-flight request must not keep the credential-bearing process alive.
        time.sleep(8)
        os._exit(0)

    Thread(target=stop_on_pipe_close, daemon=True).start()
    server.run()


if __name__ == '__main__':
    main()
