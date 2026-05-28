# ArenaShot

A small peer-to-peer top-down shooter for 2-4 players over a local network. Built as my final project for the **Computer Networks (X_400586)** course at Vrije Universiteit Amsterdam (2025–2026).

This was my A8 assignment. The whole point of the project was to learn about the **networking** side of online games (UDP, packet loss, lag, peer-to-peer connections) — not to make a pretty game. So the graphics are deliberately simple: colored circles in an arena. The interesting part is what's happening under the hood when you click "shoot."

**Demo video:** https://drive.google.com/file/d/1SU_p4ZHGeY7PrSuZoISN37QDSbSEtPQ6/view?usp=sharing

**Presentation Sides:** https://docs.google.com/presentation/d/1UQgOTVGt9i4IEvcLisvmH79T-hGZjimP/edit?usp=sharing&ouid=113666039187831231188&rtpof=true&sd=true

---

## Quick start

You'll need at least **2 terminals running the Game** on the same WiFi/hotspot. Testing all in one machine also works and it has been fixed by giving the port number as second argument in the command line. (watch the demo video mentioned above for more understanding)

```bash
# 1. Install pygame
pip install pygame

# 2. On each device, run:
python3 main.py YourName PortNumber
```

That's it. One person clicks "HOST a match" and waits, the others click "BROWSE for hosts" and pick the host that appears.

When 2+ people are in the lobby, the host presses **SPACE** to start.

### Controls

| Key | Action |
|---|---|
| W A S D | Move |
| Mouse | Aim |
| Left click | Shoot |
| Tab | Hold to see the scoreboard (kills + ping) |
| Esc | Quit |

### Important: testing tips

The VU campus network blocks UDP and puts devices on different subnets, so **discovery won't work on VU-Campusnet**. Use a phone hotspot or home WiFi instead — that's what we used for testing and recording the demo.

---

## What the game has to do (assignment requirements)

The assignment listed a bunch of networking features we had to implement. Here's each one and where you can find it in the code:

| Requirement | Where it's implemented |
|---|---|
| UDP transport (no TCP) | `transport.py` — `socket.SOCK_DGRAM` everywhere |
| Peer-to-peer (no central server) | `game.py` — every peer sends directly to every other peer; no peer is a referee |
| LAN discovery | `lobby.py` — host broadcasts `DISCOVERY_BEACON` to `255.255.255.255` every 0.5s |
| Party size ≥ 2 | `lobby.py` — `start_match()` refuses to start with fewer than 2 |
| Ping tracking | `game.py` — `PingTracker` class; PING/PONG every 1s; rolling average |
| Packet loss handling (retransmission) | `reliable.py` — sequence numbers, ACKs, 200ms timeout, 5 retries |
| Delta compression | `game.py` — `_send_delta` sends 1-byte position changes; FULL_STATE every 1s as a checkpoint |
| Binary protocol with proper framing | `protocol.py` — 4-byte header `[magic][type][seq]`, struct-defined payloads, length-prefixed strings |
| Dead reckoning | `game.py` — `RemotePlayer.DR_tick` extrapolates target position by velocity, smoothly interpolates render position toward target |
| Ping arbitration | `game.py` — `_validate_hit` rewinds the victim to where they were at shot time (using ping/2), checks plausibility |
| Interest management | `game.py` — `_is_interested` filters POS_DELTA recipients by area-of-interest radius |

---

## How the code is organized

```
arenashot/
├── main.py        # entry point: runs the lobby UI, then launches the game
├── lobby.py       # host/browse modes, LAN discovery, peer list exchange
├── game.py        # the actual game: players, bullets, networking, rendering
├── protocol.py    # encode/decode for all 13 packet types
├── transport.py   # tiny wrapper around a non-blocking UDP socket
└── reliable.py    # sequence numbers + ACKs + retransmission
```
---

## Design choices and trade-offs

Most of the interesting work in this assignment is in the choices I made, not just the code itself. Here are the big ones:

### Authority for hit detection: shooter-authoritative

When my bullet hits someone, **my computer** decides it hit. I send a HIT packet, the victim trusts me (with a sanity check), and they take damage.

I considered three options:

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| Shooter decides | Shooting feels instant | "Shot behind cover" — victim can die from a bullet they think they dodged | Picked this |
| Victim decides | More fair from the victim's view | Shooting feels laggy — every shot waits for confirmation | - |
| Everyone votes | No single cheater | Slow + frequent disagreements due to network delay | - |

Industry shooters (Counter-Strike, Valorant, Apex) all favor the shooter. I'm copying their approach but without a central server.

To soften the "I trust the shooter blindly" problem, I added **ping arbitration**: when a HIT arrives, I look up where I was at roughly the time the shot was fired (using `ping/2` as the one-way estimate), and reject the hit if the math is wildly implausible (the shooter claims I was somewhere physics couldn't have placed me).

### Packet loss handling: retransmission, not redundancy

The spec gave two options: TCP-style retransmission (resend lost packets) or redundancy (send everything multiple times). I picked retransmission because:
- Reliable events in my game (HIT/DEATH/SCORE) happen a few times per match
- Sending each one twice or three times by default would waste bandwidth most of the time
- Retransmission only pays the bandwidth cost when packets are actually lost
- The cost is one round-trip of delay (~200ms) on a lost packet — imperceptible for things like kill counts

### Delta compression: full state every 1s as a checkpoint

Sending the full state 30 times per second is wasteful. So I send a tiny **3-byte position delta** 29 times per second, and a 20-byte full state once per second. The full state is the "anchor" — if some deltas got lost and a peer drifted, the next full state corrects them.

This is the same pattern as keyframes in video compression: most frames are tiny diffs, occasional frames are complete pictures so you can never get permanently lost.

### Spectator mode instead of respawn

When you die, you become a spectator and just watch the rest of the match. I picked this over respawning because respawning would have meant:
- Syncing respawn positions
- Handling "invulnerability frames" so you don't die again immediately
- A "did I respawn before or after they shot me?" race condition
- More reliable-state packets to lose

For a first-year project, simpler was better.

### Interest management: implemented but mostly a no-op on this map

My arena is 900×700 pixels. The AoI radius is 800. So almost everyone is in range of everyone else, almost always. The filter is implemented correctly — it would meaningfully save bandwidth on a bigger map or with more players — but on this map, the practical bandwidth savings are small. I was honest about this in the game plan, and the TA approved.

---

## License & credits

Built by **Mohamed Aldhubai** for the Computer Networks course at VU Amsterdam, 2025–2026.

PyGame for the graphics layer, Python standard library for everything else.

The structure of the game (top-down P2P shooter) is mine. Several design decisions were informed by reading about how Counter-Strike, Quake 3, and Valorant handle their networking — the spec's "Ping Arbitration" idea is essentially their server-side lag compensation, adapted for a P2P setting.
