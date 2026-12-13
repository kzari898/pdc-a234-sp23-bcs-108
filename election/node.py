"""Part II - one cluster node running the Bully leader-election algorithm over XML-RPC.
Start 5 of them:  python election/node.py --id 0 ... --id 4   (port = 9000 + id)

RPC methods each node serves:
  heartbeat(sender)   -> True          (only meaningful on the leader)
  election(sender)    -> "OK"          (I am alive and higher: I take over the election)
  coordinator(leader) -> True          (announcement of the new leader)
  get_leader()        -> leader id or -1
Every ELECTION / OK / COORDINATOR sent or received is appended to election_log.txt."""
import argparse, datetime, os, socketserver, sys, threading, time
import xmlrpc.client
from xmlrpc.server import SimpleXMLRPCServer

HEARTBEAT_EVERY = 1.0   # seconds between heartbeats to the leader
MISSES_ALLOWED = 3      # missed heartbeats in a row before starting an election
RPC_TIMEOUT = 0.5       # an unreachable node counts as dead after this long
OK_WAIT = 3.0           # after an OK, wait this long for COORDINATOR before retrying


class _Timeout(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self.timeout
        return conn


class _Server(socketserver.ThreadingMixIn, SimpleXMLRPCServer):
    daemon_threads = True


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _append_locked(path, who, msg):
    """Several processes append to the same file: lock it so lines never interleave, and
    take the timestamp inside the lock so the file stays in time order. Returns the line."""
    with open(path, "a", encoding="utf-8") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            while True:  # LK_LOCK would sleep a whole second per retry; spin briefly instead
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.001)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            line = f"{_now()} | {who} | {msg}\n"
            f.seek(0, os.SEEK_END)
            f.write(line)
            f.flush()
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)
    return line


class Node:
    def __init__(self, nid, n, host, base_port, log_path):
        self.id, self.host, self.base_port, self.log_path = nid, host, base_port, log_path
        self.peers = [i for i in range(n) if i != nid]
        self.leader = None
        self.lock = threading.Lock()
        self.electing = False
        self.coordinator_seen = threading.Event()

    # ---- helpers ----
    def log(self, msg):
        print(_append_locked(self.log_path, f"node {self.id}", msg), end="", flush=True)

    def call(self, peer, method, *args):
        """RPC to a peer; returns None if it is unreachable (dead) within RPC_TIMEOUT."""
        url = f"http://{self.host}:{self.base_port + peer}"
        try:
            proxy = xmlrpc.client.ServerProxy(url, transport=_Timeout(RPC_TIMEOUT), allow_none=True)
            return getattr(proxy, method)(*args)
        except (OSError, xmlrpc.client.Error):
            return None

    # ---- RPC handlers ----
    def rpc_heartbeat(self, sender):
        return True

    def rpc_get_leader(self):
        return -1 if self.leader is None else self.leader

    def rpc_election(self, sender):
        self.log(f"RECV ELECTION from node {sender}")
        self.log(f"SENT OK -> node {sender}")
        if self.leader == self.id and not self.electing:
            # already the leader: just tell the sender again instead of a whole new election
            threading.Thread(target=self.announce, args=([sender],), daemon=True).start()
        else:
            threading.Thread(target=self.start_election, args=(f"ELECTION from node {sender}",),
                             daemon=True).start()
        return "OK"

    def rpc_coordinator(self, leader):
        self.log(f"RECV COORDINATOR from node {leader} (new leader = node {leader})")
        self.leader = leader
        self.coordinator_seen.set()
        if leader < self.id:  # a lower node claimed leadership while I am alive: bully it
            threading.Thread(target=self.start_election, args=("lower node claimed leadership",), daemon=True).start()
        return True

    # ---- Bully algorithm ----
    def announce(self, peers):
        for p in peers:
            ok = self.call(p, "coordinator", self.id) is not None
            self.log(f"SENT COORDINATOR -> node {p}" + ("" if ok else " (unreachable)"))

    def start_election(self, reason):
        with self.lock:
            if self.electing:
                return
            self.electing = True
        try:
            while True:
                self.log(f"START ELECTION ({reason})")
                self.coordinator_seen.clear()
                got_ok = False
                for p in [p for p in self.peers if p > self.id]:
                    self.log(f"SENT ELECTION -> node {p}")
                    if self.call(p, "election", self.id) == "OK":
                        self.log(f"RECV OK from node {p}")
                        got_ok = True
                    else:
                        self.log(f"NO REPLY from node {p} (timeout / unreachable)")
                if not got_ok:  # nobody higher is alive: I win
                    self.leader = self.id
                    self.log("ELECTED: I am the new leader")
                    self.announce(self.peers)
                    return
                # a higher node took over: wait for its COORDINATOR, else retry
                if self.coordinator_seen.wait(OK_WAIT) and self.leader is not None and self.leader > self.id:
                    return
                reason = "no COORDINATOR after OK"
        finally:
            with self.lock:
                self.electing = False

    def heartbeat_loop(self):
        misses = 0
        while True:
            time.sleep(HEARTBEAT_EVERY)
            leader = self.leader
            if leader is None:
                self.start_election("no leader known")
                continue
            if leader == self.id or self.electing:
                misses = 0
                continue
            if self.call(leader, "heartbeat", self.id):
                misses = 0
                continue
            misses += 1
            self.log(f"MISSED HEARTBEAT {misses}/{MISSES_ALLOWED} from leader node {leader}")
            if misses >= MISSES_ALLOWED and self.leader == leader:
                misses = 0
                self.log(f"FAILURE DETECTED: leader node {leader} unreachable")
                self.start_election(f"leader node {leader} failed")

    def serve(self):
        srv = _Server((self.host, self.base_port + self.id), logRequests=False, allow_none=True)
        for name in ("heartbeat", "election", "coordinator", "get_leader"):
            srv.register_function(getattr(self, f"rpc_{name}"), name)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.log(f"UP on port {self.base_port + self.id}, peers {self.peers}")
        time.sleep(1.0)  # let the other nodes bind their ports
        self.start_election("startup")
        self.heartbeat_loop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--base-port", type=int, default=9000)
    ap.add_argument("--log", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                  "election_log.txt"))
    a = ap.parse_args()
    if not 0 <= a.id < a.n:
        sys.exit("--id must be in [0, n)")
    try:
        Node(a.id, a.n, a.host, a.base_port, a.log).serve()
    except KeyboardInterrupt:
        pass
