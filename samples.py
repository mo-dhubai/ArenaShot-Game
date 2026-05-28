""" This file was made for building and debugging binary protocol as sample, it is not excutable"""

import protocol as p
import time

samples = [
    (p.PKT_DISCOVERY_BEACON, 0,
     {"player_id": 0xCAFEBABE, "name": "Mohamed"}),

    (p.PKT_JOIN_REQUEST, 1,
     {"player_id": 0xDEADBEEF, "name": "Bob"}),

    (p.PKT_PEER_LIST, 2, {
        "peers": [
            {"player_id": 1, "ip": "192.168.1.10", "port": 50001, "name": "Alice"},
            {"player_id": 2, "ip": "192.168.1.11", "port": 50002, "name": "Bob"},
            {"player_id": 3, "ip": "192.168.1.12", "port": 50003, "name": "Carol"},
        ]
    }),


    (p.PKT_MATCH_START, 3,
     {"start_time_ms": int(time.time() * 1000)}),

    (p.PKT_POS_DELTA, 0,
     {"player_id": 1, "dx": 5, "dy": -3, "d_angle": 12}),

    (p.PKT_FULL_STATE, 4, {
        "states": [
            {"player_id": 1, "x": 225, "y": 350, "angle": 0.5,
             "hp": 100, "score": 0, "alive": 1},
            {"player_id": 2, "x": 700, "y": 200, "angle": -1.2,
             "hp": 75, "score": 1, "alive": 1},
        ]
    }),

    (p.PKT_FIRE, 0, {
        "player_id": 1, "bullet_id": 42,
        "x": 225, "y": 350, "angle": 0.7853,
        "timestamp_ms": int(time.time() * 1000),
    }),

    (p.PKT_HIT, 5, {
        "shooter_id": 1, "victim_id": 2, "bullet_id": 42,
        "timestamp_ms": int(time.time() * 1000),
    }),

    (p.PKT_DEATH, 6, {
        "victim_id": 2, "killer_id": 1,
        "timestamp_ms": int(time.time() * 1000),
    }),

    (p.PKT_SCORE, 7, {"player_id": 1, "kills": 1}),

    (p.PKT_PING, 0, {"timestamp_ms": int(time.time() * 1000)}),
    (p.PKT_PONG, 0, {"echoed_timestamp_ms": int(time.time() * 1000)}),
    (p.PKT_ACK, 0, {"acked_seq": 5}),
]