"""Controller service; defaults to loopback, explicit LAN binding is unauthenticated."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from api import make_server
from scanner import Controller, migrate_legacy
from scheduler import Scheduler
from transport import ReceiverAdapter


def create_runtime(address, state_path, legacy_path, static_dir, receiver_port=17356):
    state_path, legacy_path, static_dir = Path(state_path), Path(legacy_path), Path(static_dir)
    if state_path.resolve() == legacy_path.resolve():
        raise ValueError('state and legacy paths must differ')
    for name in ('index.html', 'app.js', 'controller-adapter.js'):
        if not (static_dir/name).is_file(): raise ValueError('missing frontend asset: '+name)
    if not state_path.exists():
        # Validate the entire source before publishing; never rewrite the legacy file.
        config = migrate_legacy(json.loads(legacy_path.read_bytes()))
        state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.initial-scanner-', dir=state_path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as f:
                json.dump(config, f, allow_nan=False); f.flush(); os.fsync(f.fileno())
            try:
                os.link(temporary, state_path)  # fails rather than overwriting concurrent initialization
            except FileExistsError:
                pass
        finally:
            os.unlink(temporary)
    receiver = ReceiverAdapter(port=receiver_port)
    controller = Controller(receiver, state_path)
    return make_server(controller, address, static_dir), Scheduler(controller)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', required=True, help='separate persistent controller state JSON')
    p.add_argument('--legacy', required=True, help='original legacy preset JSON (never modified)')
    p.add_argument('--ui', required=True, help='dashboard frontend directory')
    p.add_argument('--port', type=int, default=18767)
    p.add_argument('--bind', default='127.0.0.1', help='explicit IPv4 interface address (default: 127.0.0.1); LAN access is unauthenticated')
    p.add_argument('--receiver-port', type=int, default=17356)
    args=p.parse_args()
    server, scheduler=create_runtime((args.bind,args.port),args.state,args.legacy,args.ui,args.receiver_port)
    scheduler.start()
    print('Controller listening on http://%s:%d' % server.server_address, flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        server.server_close(); scheduler.stop()

if __name__ == '__main__': main()
