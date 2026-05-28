import struct

MAGIC      = 0xAB
HEADER_FMT = "!BBH"           # ! = big-endian, B = uint8, H = uint16
HEADER_LEN = 4

# Packet types - just integer constants
PKT_DISCOVERY_BEACON = 1
PKT_JOIN_REQUEST     = 2
PKT_PEER_LIST        = 3
PKT_MATCH_START      = 4
PKT_POS_DELTA        = 5
PKT_FULL_STATE       = 6
PKT_FIRE             = 7
PKT_HIT              = 8
PKT_DEATH            = 9
PKT_SCORE            = 10
PKT_PING             = 11
PKT_PONG             = 12
PKT_ACK              = 13

# Names for debug printing
PKT_NAMES = {
    1: "DISCOVERY_BEACON", 2: "JOIN_REQUEST", 3: "PEER_LIST", 4: "MATCH_START",
    5: "POS_DELTA", 6: "FULL_STATE", 7: "FIRE", 8: "HIT", 9: "DEATH",
    10: "SCORE", 11: "PING", 12: "PONG", 13: "ACK",
}

# Encode:
# B - Unsigned Char      (1 byte)   Used for small unsigned numbers up to 255
# H - Unsigned Short     (2 bytes)  Used for numbers up to 65535
# I - Unsigned Int       (4 bytes)  Used for numbers up to 4.2 billion
# f -   (float)	         (4 bytes)
# Q - Unsigned Long Long (8 bytes)  Used for large numbers (timestamps)
# b - Signed Char        (1 byte)   Used for small signed numbers (-128 to 127)
# h - Signed Short       (2 bytes)  Used for positions and angles (-32,768 to 32,767)
# s - String/Char Array  Fixed-length string (must specify length)
# struct.pack("!4s", b"ABCD")  # b'\x41\x42\x43\x44'
# struct.pack("!3s", b"Bob")   # b'\x42\x6f\x62'

def encode_string(s: str) -> bytes:

    raw = s.encode("utf-8")
    if len(raw) > 255:
        raise ValueError(f"String too long: {len(raw)} bytes (max 255)")
    return bytes([len(raw)]) + raw

def encode_packet(ptype, seq, fields) -> bytes:
    header = struct.pack(HEADER_FMT, MAGIC, ptype, seq & 0xFFFF)

    if ptype == PKT_DISCOVERY_BEACON:
        body = struct.pack("!I", fields["player_id"])
        body += encode_string(fields["name"])

    elif ptype == PKT_JOIN_REQUEST:
        body = struct.pack("!IH", fields["player_id"], fields["game_port"])
        body += encode_string(fields["name"])

    elif ptype == PKT_PEER_LIST:
        peers = fields["peers"]
        body = bytes([len(peers)])
        for p in peers:
            ip_bytes = bytes(int(b) for b in p["ip"].split("."))
            body += struct.pack("!I4sH", p["player_id"], ip_bytes, p["game_port"])
            body += encode_string(p["name"])

    elif ptype == PKT_MATCH_START:
        body = struct.pack("!Q", fields["start_time_ms"])

    elif ptype == PKT_POS_DELTA:
        body = struct.pack("!Ibbb",fields["player_id"],fields["dx"], fields["dy"], fields["d_angle"])

    elif ptype == PKT_FULL_STATE:
        states = fields["states"]
        body = bytes([len(states)])
        for s in states:
            body += struct.pack("!IhhfBBB",s["player_id"], s["x"], s["y"],s["angle"], s["hp"], s["score"], s["alive"])

    elif ptype == PKT_FIRE:
        body = struct.pack("!IIhhfQ",fields["player_id"], fields["bullet_id"], fields["x"], fields["y"], fields["angle"], fields["timestamp_ms"])

    elif ptype == PKT_HIT:
        body = struct.pack("!IIIQ",fields["shooter_id"], fields["victim_id"],fields["bullet_id"], fields["timestamp_ms"])

    elif ptype == PKT_DEATH:
        body = struct.pack("!IIQ",fields["victim_id"], fields["killer_id"],fields["timestamp_ms"])

    elif ptype == PKT_SCORE:
        body = struct.pack("!IB", fields["player_id"], fields["kills"])

    elif ptype == PKT_PING:
        body = struct.pack("!Q", fields["timestamp_ms"])

    elif ptype == PKT_PONG:
        body = struct.pack("!Q", fields["echoed_timestamp_ms"])

    elif ptype == PKT_ACK:
        body = struct.pack("!H", fields["acked_seq"])

    else:
        body = b""

    return header + body

def decode_string(buf: bytes, offset: int):
    if offset >= len(buf):
        raise ValueError("Buffer too short for string length byte")
    length = buf[offset]
    start  = offset + 1
    end    = start + length
    if end > len(buf):
        raise ValueError(f"Buffer too short for string of {length} bytes")
    return buf[start:end].decode("utf-8"), end

def decode_packet(data):
    if len(data) < HEADER_LEN:
        return None
    magic, ptype, seq = struct.unpack(HEADER_FMT, data[:HEADER_LEN])
    if magic != MAGIC:
        return None
    p = data[HEADER_LEN:]

    try:
        if ptype == PKT_DISCOVERY_BEACON:
            (player_id,) = struct.unpack("!I", p[:4])
            name, _ = decode_string(p, 4)
            fields = {"player_id": player_id, "name": name}

        elif ptype == PKT_JOIN_REQUEST:
            player_id, game_port = struct.unpack("!IH", p[:6])
            name, _ = decode_string(p, 6)
            fields = {"player_id": player_id, "game_port": game_port, "name": name}

        elif ptype == PKT_PEER_LIST:
            count = p[0]
            peers = []
            offset = 1
            for _ in range(count):
                player_id, ip_bytes, game_port = struct.unpack("!I4sH", p[offset:offset + 10])
                offset += 10
                name, offset = decode_string(p, offset)

                # parts = []
                # for b in ip_bytes:
                #     parts.append(str(b))
                # ip_string = ".".join(parts)
                ip_string = ".".join(str(b) for b in ip_bytes)
                peers.append({
                    "player_id": player_id,
                    "ip": ip_string,
                    "game_port": game_port,
                    "name": name,
                })
            fields = {"peers": peers}

        elif ptype == PKT_MATCH_START:
            (ts,) = struct.unpack("!Q", p[:8])
            fields = {"start_time_ms": ts}

        elif ptype == PKT_POS_DELTA:
            player_id, dx, dy, d_angle = struct.unpack("!Ibbb", p[:7])
            fields = {"player_id": player_id, "dx": dx, "dy": dy, "d_angle": d_angle}

        elif ptype == PKT_FULL_STATE:
            count = p[0]
            states = []
            offset = 1
            for _ in range(count):
                pid, x, y, ang, hp, score, alive = struct.unpack("!IhhfBBB", p[offset:offset + 15])
                offset += 15
                states.append({"player_id": pid, "x": x, "y": y, "angle": ang, "hp": hp, "score": score, "alive": alive,})
            fields = {"states": states}

        elif ptype == PKT_FIRE:
            pid, bid, x, y, ang, ts = struct.unpack("!IIhhfQ", p[:24])
            fields = {"player_id": pid, "bullet_id": bid, "x": x, "y": y, "angle": ang, "timestamp_ms": ts}

        elif ptype == PKT_HIT:
            sid, vid, bid, ts = struct.unpack("!IIIQ", p[:20])
            fields = {"shooter_id": sid, "victim_id": vid, "bullet_id": bid, "timestamp_ms": ts}

        elif ptype == PKT_DEATH:
            vid, kid, ts = struct.unpack("!IIQ", p[:16])
            fields = {"victim_id": vid, "killer_id": kid, "timestamp_ms": ts}

        elif ptype == PKT_SCORE:
            pid, kills = struct.unpack("!IB", p[:5])
            fields = {"player_id": pid, "kills": kills}

        elif ptype == PKT_PING:
            (ts,) = struct.unpack("!Q", p[:8])
            fields = {"timestamp_ms": ts}

        elif ptype == PKT_PONG:
            (ts,) = struct.unpack("!Q", p[:8])
            fields = {"echoed_timestamp_ms": ts}

        elif ptype == PKT_ACK:
            (s,) = struct.unpack("!H", p[:2])
            fields = {"acked_seq": s}

        else:
            return None

    except Exception:
        return None

    return (ptype, seq, fields)