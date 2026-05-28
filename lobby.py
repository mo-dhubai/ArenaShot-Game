import time, random
from transport import UDPSocket
import protocol as p


DISCOVERY_PORT = 50000
BEACON_INTERVAL = 0.5      # host sends a beacon every 0.5 seconds
HOST_TIMEOUT    = 2.0      # if a host hasn't beaconed in 2s, drop it from the list
MIN_PLAYERS     = 2
MAX_PLAYERS     = 4

# Lobby modes
MODE_IDLE   = 0
MODE_HOST   = 1
MODE_BROWSE = 2


class Lobby:
    def __init__(self, my_name, discovery_port):
        self.my_name = my_name
        self.discovery_port = discovery_port
        self.my_id = random.randint(1, 0xFFFFFFFF) # (1 to 4,294,967,295).

        self.mode = MODE_IDLE
        self.lobby_socket = None
        self.game_socket = None
        self.my_game_port = 0

        # peers in the lobby/match: {player_id: {"name": str, "addr": (ip, game_port)}}
        # NOTE: the addr stored here is the GAME address, not the lobby address.
        # Once the match starts, the game class uses these addresses directly.
        self.peers = {}
        # "peers": [{
        #     1: {"name": "Alice", "addr": ("self", 0)},      # This is ME (host)
        #     2: {"name": "Bob",   "addr": ("192.168.1.5", 50000)},
        #     3: {"name": "Carol", "addr": ("192.168.1.8", 50000)},
        # }]
        self.last_beacon_time = 0.0
        self.match_started = False
        self.start_time_ms = 0

        # Browse mode state:
        self.known_hosts = {}  # {(ip, port): {"player_id": int, "name": str, "last_seen": float}}
        # If we've sent a JOIN_REQUEST and are waiting for PEER_LIST:
        self.joining_addr = None
        self.joined = False         # set True once we receive PEER_LIST
        self.host_addr = None       # browser remembers the host's lobby addr

    # mode entry:
    def start_hosting(self):
        self._open_sockets()
        self.mode = MODE_HOST
        # Host's own entry uses the host's *own* game port.
        # We use ip="self" as a placeholder; we rewrite it when sending PEER_LIST.
        self.peers = {self.my_id: {"name": self.my_name, "addr": ("self", self.my_game_port)}}
        self.last_beacon_time = 0.0
        self.match_started = False

    def start_browsing(self):
        self._open_sockets()
        self.mode = MODE_BROWSE
        self.known_hosts = {}
        self.joining_addr = None
        self.joined = False
        # Both modes use the same port because:
        # Hosts need to send beacons and listen for join requests on the same port.
        # Browsers need to listen for beacons on the same port hosts broadcast to.
    def _open_sockets(self):
        if self.lobby_socket:
            self.lobby_socket.close()
            # why we lobby_socket.close()?:
            # 1. The lobby socket is bound to port 50000 — a fixed, well-known port.
            # While it's open, no other instance of the game on this machine could host (because port 50000 is already taken).
            # Closing it frees the discovery port so I could host a new lobby from the same process.
            # 2. Keeping the lobby socket open during the game would tempt us to receive lobby packets in the middle of the match,  which is a recipe for bugs.

        if self.game_socket:
            self.game_socket.close()
        self.lobby_socket = UDPSocket(bind_port=self.discovery_port)
        self.game_socket= UDPSocket(bind_port=0) # Game socket: bind_port=0 lets the OS pick a free port for us
        self.my_game_port = self.game_socket.bind_port
        print(f"[lobby] my game port = {self.my_game_port}")

    def stop(self):
        if self.lobby_socket:
            self.lobby_socket.close()
            self.lobby_socket = None
        if self.game_socket:
            self.game_socket.close()
            self.game_socket = None
        self.mode = MODE_IDLE

    def tick(self, now):
        if self.mode == MODE_IDLE:
            return

        # 1) Process incoming packets
        for data, addr in self.lobby_socket.recv_all():
            self._handle_packet(data, addr, now)

        if self.mode == MODE_HOST:
            # 2) Send a beacon every BEACON_INTERVAL seconds, keep updating the time
            if now - self.last_beacon_time >= BEACON_INTERVAL:
                self._send_beacon()
                self.last_beacon_time = now

        elif self.mode == MODE_BROWSE:
            # 3) Drop stale hosts, because if the host quits, they stop beaconing
            # moreover, they don't send a "goodbye" packet. We have to detect their absence.
            # UDP gives us no notification when a peer goes away; we have to time out their last contact.

            # stale = []
            # for a, info in self.known_hosts.items():
            #     if now - info["last_seen"] > HOST_TIMEOUT:
            #         stale.append(a)
            stale = [a for a, info in self.known_hosts.items() if now - info["last_seen"] > HOST_TIMEOUT]
            for a in stale:
                del self.known_hosts[a]

    # host actions:
    def _send_beacon(self):
        # Broadcast: every machine on the LAN listening on DISCOVERY_PORT will get it.
        data = p.encode_packet(p.PKT_DISCOVERY_BEACON, 0, {
            # seq = 0: lobby packets are not reliable, they use UDP with no retransmission or acknowledgment.
            "player_id": self.my_id,
            "name": self.my_name,
        })
        # Broadcast to a small range of ports so peers on different
        # discovery ports (e.g., during single-machine testing) can find us.
        for port in range(DISCOVERY_PORT, DISCOVERY_PORT + 4):
            self.lobby_socket.send(("255.255.255.255", port), data)

    #  browse actions
    def try_join(self, host_addr):
        if self.mode != MODE_BROWSE:
            return
        self.joining_addr = host_addr
        self.host_addr = host_addr
        data = p.encode_packet(p.PKT_JOIN_REQUEST, 0, {
            "player_id": self.my_id,
            "game_port": self.my_game_port,
            "name": self.my_name,
        })
        self.lobby_socket.send(host_addr, data)
        # print(f"[DEBUG] sent JOIN_REQUEST to {host_addr} (my game_port={self.my_game_port})")

    def start_match(self):
        if self.mode != MODE_HOST:
            return False
        if len(self.peers) < MIN_PLAYERS:
            return False
        self.start_time_ms = int(time.time() * 1000)
        self.match_started = True
        data = p.encode_packet(p.PKT_MATCH_START, 0, {
            "start_time_ms": self.start_time_ms,
        })
        for player_id, info in self.peers.items():
            if player_id == self.my_id: # skip sending the packet to yourself
                continue
            ip, _ = info["addr"]
            for port in range(DISCOVERY_PORT, DISCOVERY_PORT + 4):
                self.lobby_socket.send((ip, port), data)
        return True

    # packet handling
    def _handle_packet(self, data, addr, now):
        result = p.decode_packet(data)
        if result is None:
            return
        ptype, seq, fields = result
        # print(f"[DEBUG] mode={self.mode} got packet type={ptype} from {addr}")

        if self.mode == MODE_HOST:
            # Hosts only care about JOIN_REQUEST from joiners.
            if ptype == p.PKT_JOIN_REQUEST:
                player_id = fields["player_id"]
                joiner_ip = addr[0]
                joiner_game_port = fields["game_port"]
                if player_id not in self.peers and len(self.peers) < MAX_PLAYERS:
                    # print(f"[DEBUG] host accepting joiner: {fields['name']} from {addr}")
                    self.peers[player_id] = {"name": fields["name"], "addr": (joiner_ip, joiner_game_port)}
                    # The mesh's address book — every peer ends up with a complete dict of {peer_id → (ip, game_port)}. This is the foundation of P2P.

                # Reply with the current peer list (so the joiner knows everyone)
                self._send_peer_list_to(addr)

        elif self.mode == MODE_BROWSE:
            if ptype == p.PKT_DISCOVERY_BEACON:
                # Remember this host. Refresh last_seen if already known.
                self.known_hosts[addr] = {
                    "player_id": fields["player_id"],
                    "name": fields["name"],
                    "last_seen": now,
                }

            elif ptype == p.PKT_PEER_LIST:
                # The host's own entry has ip="0.0.0.0" - replace with the actual
                # source address of THIS packet (which IS the host).
                # this is called " tiple-step dance": This pattern is everywhere in distributed systems
                # The problem: Host doesn't know its own reachable IP address
                # The IP address that works is whatever IP the packet appears to come from. recvfrom() returns the PEER_LIST, it returns (data, source_addr)
                host_ip = addr[0]
                # host_player_id = None
                self.peers = {}
                for peer in fields["peers"]:
                    ip = peer["ip"]
                    if ip == "0.0.0.0": # place holder
                        ip = host_ip    # replace the placeholder with the real host_ip
                        host_pid = peer["player_id"]
                    self.peers[peer["player_id"]] = {
                        "name": peer["name"],
                        "addr": (ip, peer["game_port"]),
                    }
                # Make sure I'm in the list (host should have included me)
                if self.my_id in self.peers:
                    self.joined = True
            elif ptype == p.PKT_MATCH_START:
                # Host has started the match. Save the start time and flag it.
                self.start_time_ms = fields["start_time_ms"]
                self.match_started = True

    def _send_peer_list_to(self, addr):
        peers_for_wire = []
        for player_id, info in self.peers.items():
            ip, game_port = info["addr"]
            # The host's own "addr" is ("self", 0) - replace with something the
            # joiner can actually use. We use 0.0.0.0 here as a placeholder; the
            # joiner already knows the host's address from where the packet came.
            if ip == "self":
                ip = "0.0.0.0"
            peers_for_wire.append({
                "player_id": player_id,
                "ip": ip,
                "game_port": game_port,
                "name": info["name"],
            })
        data = p.encode_packet(p.PKT_PEER_LIST, 0, {"peers": peers_for_wire})
        self.lobby_socket.send(addr, data)
