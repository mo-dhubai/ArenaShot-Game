import time
import protocol as p

ACK_TIMEOUT  = 0.2     # seconds before retransmitting
MAX_RETRIES  = 5       # then we declare the peer dead


class ReliableSender:
    def __init__(self, socket, my_id):
        self.socket = socket
        self.my_id = my_id
        self.next_seq = {} # {peer_id: int}
        self.pending = {}  # {peer_id: {seq: {"addr": addr, "data": bytes, "send_time": float, "tries": int}}}
        self.dead_peers = set() # Peers that have failed too many retries

    def send(self, peer_id, addr, ptype, fields):
        if peer_id in self.dead_peers:
            return None
        seq = self.next_seq.get(peer_id, 1)
        # Increment but keep within 16 bits (0-65535), Because sequence numbers are transmitted in 16-bit fields "!BH" in the network protocol
        # next_seq = seq + 1
        # if next_seq >= 65536:
        #     next_seq = 0
        # self.next_seq[peer_id] = next_seq
        self.next_seq[peer_id] = (seq + 1) & 0xFFFF # 0xFFFF = 65535 = 2^16
                                         # & 0xFFFF is a bitmask that wraps around at 65535
        if seq == 0: # Sequence number 0 is often reserved (means "no seq" or special case)
            seq = 1
            self.next_seq[peer_id] = 2
        data = p.encode_packet(ptype, seq, fields)
        self.socket.send(addr, data)
        if peer_id not in self.pending:
            self.pending[peer_id] = {}
        self.pending[peer_id][seq] = {"addr": addr,"data": data,"send_time": time.time(),"tries": 1,}
        return seq

    def handle_ack(self, peer_id, seq):
        if peer_id in self.pending and seq in self.pending[peer_id]:
            del self.pending[peer_id][seq]

    def tick(self, now):
        died = []
        # pending = {peer_id: {seq: {"addr": addr, "data": bytes, "send_time": float, "tries": int}}}
        for peer_id, packets in list(self.pending.items()):
            for seq, info in list(packets.items()):
                if now - info["send_time"] >= ACK_TIMEOUT:
                    if info["tries"] >= MAX_RETRIES:
                        # Give up on this peer entirely
                        if peer_id not in self.dead_peers:
                            self.dead_peers.add(peer_id)
                            died.append(peer_id)
                            print(f"[reliable] peer {peer_id:08x} declared dead "
                                  f"after {MAX_RETRIES} retries")
                        # Drop all pending packets for this peer
                        self.pending[peer_id] = {}
                        break
                    # Retransmit
                    self.socket.send(info["addr"], info["data"])
                    info["send_time"] = now     # update send time
                    info["tries"] += 1
                    print(f"[reliable] retransmit seq={seq} to "
                          f"{peer_id:08x} (try {info['tries']})")
        return died


def send_ack(socket, addr, acked_seq):
    data = p.encode_packet(p.PKT_ACK, 0, {"acked_seq": acked_seq})
    socket.send(addr, data)
