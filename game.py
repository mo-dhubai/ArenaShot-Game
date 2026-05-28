import pygame, math, time
from reliable import  ReliableSender, send_ack
import protocol as p

# Configuration constants:
SCREEN_W, SCREEN_H = 900, 700
FPS = 60                            # the game logic updates 60 times per second
NETWORK_HZ = 30
NETWORK_INTERVAL = 1.0 / NETWORK_HZ #  0.03333 seconds (33.3 ms)
FULL_STATE_INTERVAL = 1.0
# PING/PONG:
PING_INTERVAL = 1.0                 # industry games standard
POSITION_HISTORY_SEC = 0.5          # fiar enough (guess)
HIT_TOLERANCE_BASE_PX = 30          # base PLAYER_RADIUS * 2
HIT_TOLERANCE_PER_PING_MS = 0.24    # extra px allowed per ms of shooter's ping, PLAYER_SPEED = 240 px/s = 0.24 px/ms
# Player Properties:
PLAYER_RADIUS = 16
PLAYER_SPEED  = 240                 # pixels per second
PLAYER_COLOR  = (60, 180, 255)
PLAYER_POINTER_COLOR = (255, 255, 255)
PLAYER_MAX_HP = 100                 # player full HEALTH
PLAYER_COLORS = [
    (60, 180, 255),    # 0: cyan-blue
    (255, 120, 120),   # 1: red
    (130, 230, 130),   # 2: green
    (240, 200, 100),   # 3: gold
]
# Spawn positions: 4 corners of the arena
SPAWNS = [
    (120, 120),
    (SCREEN_W - 120, 120),
    (120, SCREEN_H - 120),
    (SCREEN_W - 120, SCREEN_H - 120),
]
# Bullet Properties:
BULLET_RADIUS = 4                   # size
BULLET_SPEED  = 600                 # pixels per second
BULLET_COLOR  = (255, 230, 100)
BULLET_LIFETIME_SEC = 1.5           # bullets disappear after this long
BULLET_DAMAGE = 25
# Target Properties:
# TARGET_RADIUS = 18
# TARGET_COLOR  = (220, 80, 80)
# TARGET_MAX_HP = 100
KILLS_TO_WIN = 3
# Other Properties:
WALL_COLOR = (90, 90, 110)
BG_COLOR   = (24, 24, 32)
TEXT_COLOR = (255, 255, 255)
DIM_COLOR  = (140, 140, 160)
# Score Board Properties:
SCORE_BOARD_BG = (0, 0, 0)
TRANSPARENCY = 200
# Dead Reckoning
DR_MAX_EXTRAPOLATE_SEC = 0.5
DR_SMOOTH_TIME = 0.15
AOI_RADIUS = 800


def normalize(x, y):
    L = math.hypot(x, y)
    if L == 0:
        return 0.0, 0.0
    return x / L, y / L

def circle_rect_collide(cx, cy, cr, rect) -> bool:
    nearest_x = max(rect.left, min(cx, rect.right))
    nearest_y = max(rect.top, min(cy, rect.bottom))
    # This gives us a vector from the nearest point to the circle center.
    diff_x = cx - nearest_x
    diff_y = cy - nearest_y
    return (pow(diff_x, 2) + pow(diff_y, 2)) <= pow(cr, 2)


def circle_circle_collide(x1, y1, r1, x2, y2, r2) -> bool:
    diff_x = x1 - x2
    diff_y = y1 - y2
    r_sum = r1 + r2
    return (pow(diff_x, 2) + pow(diff_y, 2)) <= pow(r_sum, 2)

class PingTracker:
    # measures network latency RTT(round-trip time) to each peer and smooths the values to avoid jitter
    def __init__(self):
        self.RTT_ms = {}              # {peer_id: latest smoothed RTT in ms}
        self.last_ping_time = 0.0     # when we last broadcast PINGs

    def get_ping(self, peer_id):
        return self.RTT_ms.get(peer_id, 0)

    def record_pong(self, peer_id, sent_timestamp_ms, now_ms):
        RTT = now_ms - sent_timestamp_ms
        if RTT < 0:
            return # clock weirdness, If PONG arrives before PING was sent (impossible), ignore it
        prev = self.RTT_ms.get(peer_id)
        if prev is None:
            self.RTT_ms[peer_id] = RTT
        else:
            # Exponential moving average: 30% new, 70% old# Each new measurement is weighted:
            self.RTT_ms[peer_id] = int(0.3 * RTT + 0.7 * prev)

class LocalPlayer:
    def __init__(self, x, y, name, color):
        self.x = float(x); self.y = float(y)
        self.vx = 0.0; self.vy = 0.0
        self.angle = 0.0
        self.hp = PLAYER_MAX_HP
        self.alive = True
        self.kills = 0
        self.name = name
        self.color = color
        self.history = [] # short history of (time, x, y) for ping arbitration

    def record_history_buffer(self, now): #
        self.history.append((now, self.x, self.y))
        cutoff = now - POSITION_HISTORY_SEC
        # while len(self.history) > 0:
        #     if self.history[0][0] < cutoff: # history[0][0] = time
        #         self.history.pop(0)
        #     else:
        #         break
        while self.history and self.history[0][0] < cutoff:
            self.history.pop(0) # drop entries older than POSITION_HISTORY_SEC.

    def position_at(self, target_time):
        # finds the closest historical position to a target time - answers "where was this player at time X?
        # When you receive a "FIRE" packet from a shooter, it includes a timestamp of when they shot.
        # But due to network lag, you receive it later. To check if the bullet hit,
        # you need to know where the victim was at that exact moment (not where they are now).
        if not self.history:
            return (self.x, self.y)
        best_entry = self.history[0]
        diff_best_time = abs(best_entry[0] - target_time)
        for entry in self.history:
            diff_entry_time = abs(entry[0] - target_time)
            if diff_entry_time < diff_best_time:
                best_entry = entry
                diff_best_time = diff_entry_time
        return (best_entry[1], best_entry[2]) # return (x, y)

    def update(self, dt, walls):
        # Try X movement, undo if it causes a collision
        new_x = self.x + self.vx * dt
        if not any(circle_rect_collide(new_x, self.y, PLAYER_RADIUS, w) for w in walls):
            self.x = new_x
        # Try Y movement, undo if it causes a collision
        new_y = self.y + self.vy * dt
        if not any(circle_rect_collide(self.x, new_y, PLAYER_RADIUS, w) for w in walls):
            self.y = new_y
        # Keep inside the screen bounds too
        self.x = max(PLAYER_RADIUS, min(SCREEN_W - PLAYER_RADIUS, int(self.x)))
        self.y = max(PLAYER_RADIUS, min(SCREEN_H - PLAYER_RADIUS, int(self.y)))

    def take_damage(self, amount):
        self.hp -= amount
        if self.hp <= 0:
            self.hp = 0
            self.alive = False

    def draw(self, surface, font):
        # Body
        center = (int(self.x), int(self.y))
        if not self.alive:
            pygame.draw.circle(surface, DIM_COLOR, center, PLAYER_RADIUS, 2)
        else:
            pygame.draw.circle(surface, PLAYER_COLOR, center, PLAYER_RADIUS)
            # Aim line (a short stick pointing where we're facing)
            end_x = self.x + math.cos(self.angle) * (PLAYER_RADIUS + 10)
            end_y = self.y + math.sin(self.angle) * (PLAYER_RADIUS + 10)
            end_pos_aim_line = (end_x, end_y)
            pygame.draw.line(surface, PLAYER_POINTER_COLOR, center, end_pos_aim_line, 3)
            # Name label
            tage = self.name + " (you)" if self.alive else " (you, dead)"
            label = font.render(tage, True, TEXT_COLOR)
            surface.blit(label, (self.x - label.get_width() // 2, self.y - PLAYER_RADIUS - 22))


class RemotePlayer:
    def __init__(self, x, y, name, color, player_id):
        self.x = float(x); self.y = float(y)
        self.angle = 0.0
        self.target_x = float(x); self.target_y = float(y)   # DR(latest received truth)
        self.target_angle = 0.0
        self.vx = 0.0; self.vy = 0.0     # estimated velocity (px/s), computed from packet pairs
        self.time_since_correction = 0.0 # smoothing timer (how long since last packet arrived)
        self._prev_target_x = float(x); self._prev_target_y = float(y) # remember previous packet for velocity estimation
        self._prev_packet_receive_time = 0.0
        self.hp = PLAYER_MAX_HP
        self.alive = True
        self.kills = 0
        self.name = name
        self.color = color
        self.player_id = player_id
        self.last_update = 0.0  # Track when we last heard from this peer - useful later for timeouts
        self.has_anchor = False # FULL_STATE tracker

    def apply_state(self, x, y, angle, hp, alive, now):
        if self.has_anchor:
            diff_receive_time = now - self._prev_packet_receive_time
            if diff_receive_time > 0.001: # solve ZeroDivisionError (0.001) small enough to ignore only sensitive gaps, large enough to catch float fuzz
                diff_pos_x = x - self._prev_target_x
                diff_pox_y = y - self._prev_target_y
                self.vx = diff_pos_x / diff_receive_time
                self.vy = diff_pox_y / diff_receive_time
        # Remember this packet for next time's packet (velocity calculation)
        self._prev_packet_receive_time = now
        self._prev_target_x = float(x)
        self._prev_target_y = float(y)
        # New target position (we'll glide toward it)
        self.target_x = float(x)
        self.target_y = float(y)
        self.target_angle = float(angle)
        self.time_since_correction = 0.0 # Reset smoothing timer

        self.hp = hp
        self.alive = bool(alive)
        self.last_update = now
        self.has_anchor = True

    def apply_delta(self, dx, dy, d_angle, now):
        if not self.has_anchor:
            return  # POS_DELTA doesn't give actual position, it only gives how much they moved
        # Apply deltas on top of the last authoritative network anchor, not extrapolated target.
        # Using target_x/target_y here can double-count predicted movement and create jitter.
        new_target_x = self._prev_target_x + dx
        new_target_y = self._prev_target_y + dy
        diff_receive_time = now - self._prev_packet_receive_time
        if diff_receive_time > 0.001:
            # Velocity must be computed from absolute target positions, not raw deltas.
            diff_pos_x = new_target_x - self._prev_target_x
            diff_pox_y = new_target_y - self._prev_target_y
            self.vx = diff_pos_x / diff_receive_time
            self.vy = diff_pox_y / diff_receive_time
        # Remember this packet for next time's packet (velocity calculation)
        self._prev_packet_receive_time = now
        self._prev_target_x = new_target_x
        self._prev_target_y = new_target_y
        # New target position (we'll glide toward it)
        self.target_x = new_target_x
        self.target_y = new_target_y
        self.target_angle += math.radians(d_angle)
        self.time_since_correction = 0.0
        self.last_update = now

    def draw(self, surface, font):
        if not self.alive:
            center = (int(self.x), int(self.y))
            pygame.draw.circle(surface, DIM_COLOR, center, PLAYER_RADIUS, 2)
            label = font.render(self.name + " (dead)", True, DIM_COLOR)
            surface.blit(label, (self.x - label.get_width() // 2, self.y - PLAYER_RADIUS - 22))
            return
        center = (int(self.x), int(self.y))
        pygame.draw.circle(surface, self.color, center, PLAYER_RADIUS)
        end_x = self.x + math.cos(self.angle) * (PLAYER_RADIUS + 10)
        end_y = self.y + math.sin(self.angle) * (PLAYER_RADIUS + 10)
        center = (self.x, self.y)
        gun_end_pos = (end_x, end_y)
        pygame.draw.line(surface, BULLET_COLOR, center, gun_end_pos, 3)
        label = font.render(self.name, True, TEXT_COLOR)
        surface.blit(label, (self.x - label.get_width() // 2, self.y - PLAYER_RADIUS - 22))
        # get_width() returns the width of the rendered text surface in pixels.

    def DR_tick(self, dt, now):
        """spring system (render position vs target position) can be implemented by 1.Extrapolation and 2.Interpolation"""
        if not self.has_anchor:
            return
        # 1) Target moves with estimated velocity (prediction)/(Extrapolation)
        diff_update_time = now - self.last_update
        if diff_update_time < DR_MAX_EXTRAPOLATE_SEC: # cap the time to avoid Disconnected player form keeps moving off screen endlessly
            # If we haven't heard from this peer in a long time, stop extrapolating so their character doesn't drift off into the void.
            self.target_x += self.vx * dt
            self.target_y += self.vy * dt
            self.target_x = max(PLAYER_RADIUS, min(SCREEN_W - PLAYER_RADIUS, self.target_x))
            self.target_y = max(PLAYER_RADIUS, min(SCREEN_H - PLAYER_RADIUS, self.target_y))

        # 2) we render position smoothly toward the target (Interpolation)
        self.time_since_correction += dt
        blend = min(1.0, dt / DR_SMOOTH_TIME)   # Clamped to 1.0 to prevent overshoot on large dt.
        # normally blend formula is (1 - math.exp(-dt / DR_SMOOTH_TIME)) but because FPS is fixed, The proper frame-rate-independent version would use an exponential decay.
        diff_pos_x = self.target_x - self.x
        diff_pox_y = self.target_y - self.y
        self.x += diff_pos_x * blend
        self.y += diff_pox_y * blend
        diff_angle = self.target_angle - self.angle
        # clamped angle between [-π, π] to Prevent the Long Way Around, 350 != -10 in packets, shots pass through player
        while diff_angle > math.pi:
            diff_angle -= 2 * math.pi # Full Rotation
        while diff_angle < -math.pi:
            diff_angle += 2 * math.pi
        self.angle += diff_angle * blend


class Bullet:
    def __init__(self, owner_id, bullet_id,  x, y, angle, fired_at):
        self.x = float(x); self.y = float(y)
        self.owner_id = owner_id
        self.bullet_id = bullet_id
        # Direction from angle: cos = horizontal, sin = vertical (pygame's Y goes DOWN)
        self.vx = math.cos(angle) * BULLET_SPEED
        self.vy = math.sin(angle) * BULLET_SPEED
        self.fired_at = fired_at
        self.alive = True
        self.hit_already = False       # whoever fired it (so we don't shoot ourselves)

    def update(self, dt, walls):
        self.x += self.vx * dt; self.y += self.vy * dt
        self.fired_at += dt
        # advance the position by velocity × time_elapsed."
        # if you instead wrote self.x += vx (without dt), then on a faster computer that runs 120 frames per second the player would move twice as fast as on a 60-FPS computer.
        # The same game would be unplayable on different hardware. Using dt makes the game speed-independent of frame rate.

        # Die from age
        if time.time() - self.fired_at >= BULLET_LIFETIME_SEC:
            self.alive = False
            return
        # Die from leaving the screen
        if not (0 <= self.x <= SCREEN_W and 0 <= self.y <= SCREEN_H):
            self.alive = False
            return
        # Die from leaves the screen to prevent memory leak
        if not (0 <= self.x <= SCREEN_W and 0 <= self.y <= SCREEN_H):
            self.alive = False
            return
        # Die from hitting a wall
        for w in walls:
            if circle_rect_collide(self.x, self.y, BULLET_RADIUS, w):
                self.alive = False
                return

    def draw(self, surface):
        center = (int(self.x), int(self.y))
        pygame.draw.circle(surface, BULLET_COLOR, center, BULLET_RADIUS)


# class Target:
#     def __init__(self, x, y, game):     # ← pass the GAME, not separate fields
#         self.x = float(x); self.y = float(y)
#         self.hp = TARGET_MAX_HP
#         self.alive = True
#         self.game = game                # ← keep a reference to the game
#
#     def take_damage(self, amount):
#         self.hp -= amount
#         if self.hp <= 0:
#             self.hp = 0
#             self.alive = False
#             self.game.local_player.kills += 1
#             # Match over only when all targets are dead
#             if all(not t.alive for t in self.game.targets):
#                 self.game.match_over = True
#                 self.game.winner_id = self.game.local_player  # whatever your win-display logic uses
#
#
#     def draw(self, surface):
#         if not self.alive:
#             return
#         pygame.draw.circle(surface, TARGET_COLOR, (int(self.x), int(self.y)), TARGET_RADIUS)
#         # HP bar above the target
#         bar_w, bar_h = 40, 5
#         bar_x = int(self.x) - bar_w // 2
#         bar_y = int(self.y) - TARGET_RADIUS - 10
#         pygame.draw.rect(surface, (60, 60, 60), (bar_x, bar_y, bar_w, bar_h))
#         pygame.draw.rect(surface, (80, 220, 80), (bar_x, bar_y, int(bar_w * self.hp / TARGET_MAX_HP), bar_h))

class Game:
    def __init__(self, my_id, peers, game_socket):
        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        pygame.display.set_caption(f"ArenaShot — {peers[my_id]['name']}")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("Arial", 14)
        self.font_big = pygame.font.SysFont("Arial", 28)
        self.my_id = my_id
        self.peers = peers
        self.socket = game_socket
        self.reliable = ReliableSender(self.socket, self.my_id) # reliable sender for HIT/DEATH/SCORE packets
        # reverse lookup so we can map an incoming addr to peer_id.
        # This is needed because ACK packets don't carry sender id
        # we have to figure out who sent the ACK by their address.
        self.addr_to_peer = {}
        for player_id, info in peers.items():
            if player_id != my_id:
                self.addr_to_peer[info["addr"]] = player_id
        # Sort peer IDs so every machine assigns the same color/spawn to the same player
        sorted_ids = sorted(peers.keys())
        # peers = {
        #     0x1a2b: {"name": "Alice", "addr": ("192.168.1.10", 50001)},
        #     0x3c4d: {"name": "Bob", "addr": ("192.168.1.11", 50002)},
        #     0x5e6f: {"name": "Charlie", "addr": ("192.168.1.12", 50003)}
        # }
        # sorted_ids = [0x1a2b, 0x3c4d, 0x5e6f]  # sorted numerically
        # Without sorting, each computer would iterate through peers.keys() in arbitrary order
        self.local_player = None
        self.remotes = {}    # {player_id: RemotePlayer}

        for slot_index, player_id in enumerate(sorted_ids):
            # enumerate() assign each id to one index, like:
            # Iteration 1: slot_index=0, player_id=0x1a2b
            # Iteration 2: slot_index=1, player_id=0x3c4d
            # Iteration 3: slot_index=2, player_id=0x5e6f
            # why enumerate?
            # As a result, making sure everyone agrees on who's who without consulting a server.
            info = peers[player_id]
            slot_x, slot_y = SPAWNS[slot_index % len(SPAWNS)]
            color = PLAYER_COLORS[slot_index % len(PLAYER_COLORS)]
            if player_id == my_id:
                self.local_player = LocalPlayer(slot_x, slot_y, info["name"], color)
            else:
                self.remotes[player_id] = RemotePlayer(slot_x, slot_y, info["name"], color, player_id)

        # Build the world
        # self.player  = LocalPlayer(SCREEN_W // 4, SCREEN_H // 2)
        # self.targets = [
        #     Target(700, 200, self),
        #     Target(700, 500, self),
        #     Target(500, 350, self),
        # ]
        self.walls = [
            # Outer obstacles to demonstrate "cover"
            pygame.Rect(350, 150, 30, 200),
            pygame.Rect(350, 450, 30, 150),
            pygame.Rect(600, 300, 150, 30),
        ]

        self.bullets = []                 # all bullets currently flying
        self.next_bullet_id = 1           # my own bullet counter
        self.last_send_time = 0.0         # When we last sent our state (for the 30 Hz pacing)
        self.last_full_state_time = 0.0
        self.last_send_delta_x = 0
        self.last_send_delta_y = 0
        self.last_send_delta_angle = 0.0
        self.ping_tracker = PingTracker()
        self.show_scoreboard = False
        self.match_over = False
        self.winner_id = None
        self.running = False
        self.play_sound = False

    # ------------------------------------ network ------------------------------------
    def receive_packets(self, now):
        # Drain incoming packets and update remote players.
        for data, addr in self.socket.recv_all():
            result = p.decode_packet(data)
            if result is None:
                continue
            ptype, seq, fields = result
            sender_id = self.addr_to_peer.get(addr)

            if ptype == p.PKT_FULL_STATE:
                # Each entry in 'states' is one player's snapshot.
                for s in fields["states"]:
                    player_id = s["player_id"]
                    if player_id == self.my_id:
                        # Don't apply my own state to myself
                        continue
                    if player_id in self.remotes:
                        # if I receive state for an unknown player ID, I ignore it. This protects against weird states
                        # like "a 5th player snuck in" or "old packet from a previous match arrived late."
                        self.remotes[player_id].apply_state(s["x"], s["y"], s["angle"], s["hp"], s["alive"], now)

            elif ptype == p.PKT_POS_DELTA:
                player_id = fields["player_id"]
                if player_id == self.my_id:
                    continue
                if player_id in self.remotes:
                    self.remotes[player_id].apply_delta(fields["dx"], fields["dy"], fields["d_angle"], now)

            elif ptype == p.PKT_FIRE:
                # Someone shot. Add the bullet to my world so I can render it.
                if fields["player_id"] == self.my_id:
                    continue                 # Skip if it's claiming to be my own bullet (I already added it).
                b = Bullet(
                    owner_id=fields["player_id"],
                    bullet_id=fields["bullet_id"],
                    x=fields["x"],
                    y=fields["y"],
                    angle=fields["angle"],
                    fired_at=now,            # use my local time, not theirs
                )
                self.bullets.append(b)

            elif ptype == p.PKT_HIT: # Someone declares a hit. If I'm the victim, take damage.
                send_ack(self.socket, addr, seq)
                if fields["victim_id"] == self.my_id and self.local_player.alive:
                    if self._validate_hit(fields, sender_id, now):
                        self.local_player.take_damage(BULLET_DAMAGE)
                        if not self.local_player.alive:
                            self._send_death_reliable(killer_id=fields["shooter_id"], now=now) # I just died - tell everyone.
                    else:
                        print(f"[arbitration] rejected hit from "
                              f"{fields['shooter_id']:08x} (implausible)")

            elif ptype == p.PKT_DEATH:
                send_ack(self.socket, addr, seq)
                victim_id = fields["victim_id"]; killer_id = fields["killer_id"]
                if victim_id in self.remotes:
                    self.remotes[victim_id].alive = False
                    self.remotes[victim_id].hp = 0
                if killer_id == self.my_id:
                    self.local_player.kills += 1
                elif killer_id in self.remotes:
                    self.remotes[killer_id].kills += 1
                self._check_match_over()

            elif ptype == p.PKT_SCORE:
                send_ack(self.socket, addr, seq)
                player_id = fields["player_id"]; kills = fields["kills"]
                if player_id in self.remotes:
                    self.remotes[player_id].kills = kills

            elif ptype == p.PKT_ACK: # hand the ack to the reliable sender so it can drop the matching pending packet.
                if sender_id is not None:
                    self.reliable.handle_ack(sender_id, fields["acked_seq"])

            elif ptype == p.PKT_PING:
                pong = p.encode_packet(p.PKT_PONG, 0, {"echoed_timestamp_ms": int(fields["timestamp_ms"]),})
                self.socket.send(addr, pong)

            elif ptype == p.PKT_PONG: # this is PING bouncing back - compute RTT
                if sender_id is not None:
                    now_ms = int(now * 1000)
                    self.ping_tracker.record_pong(sender_id, fields["echoed_timestamp_ms"], now_ms)

    def _send_full_state(self, now):
        my_state = {
            "player_id": int(self.my_id),
            "x": int(self.local_player.x),
            "y": int(self.local_player.y),
            "angle": float(self.local_player.angle),
            "hp": int(self.local_player.hp),
            "score": int(self.local_player.kills),
            "alive": 1 if self.local_player.alive else 0,
        }
        data = p.encode_packet(p.PKT_FULL_STATE, 0, {"states": [my_state]})
        for player_id, info in self.peers.items():
            if player_id == self.my_id:
                continue
            self.socket.send(info["addr"], data)

    def _send_fire(self, bullet, now):
        fire = {
            "player_id": int(self.my_id),
            "bullet_id": int(bullet.bullet_id),
            "x": int(bullet.x),
            "y": int(bullet.y),
            "angle": float(math.atan2(bullet.vy, bullet.vx)),
            "timestamp_ms": int(now * 1000),
        }
        data = p.encode_packet(p.PKT_FIRE, 0, fire)
        for player_id, info in self.peers.items():
            if player_id == self.my_id:
                continue
            self.socket.send(info["addr"], data)

    def _send_hit_reliable(self, victim_id, bullet_id, now):
        hit = {
            "shooter_id": int(self.my_id),
            "victim_id":  int(victim_id),
            "bullet_id":  int(bullet_id),
            "timestamp_ms": int(now * 1000),
        }
        for player_id, info in self.peers.items():
            if player_id == self.my_id:
                continue
            self.reliable.send(player_id, info["addr"], p.PKT_HIT, hit)

    def _send_death_reliable(self, killer_id, now):
        death = {
            "victim_id": int(self.my_id),
            "killer_id": int(killer_id),
            "timestamp_ms": int(now * 1000),
        }
        for player_id, infor in self.peers.items():
            if player_id == self.my_id:
                continue
            self.reliable.send(player_id, infor["addr"], p.PKT_DEATH, death)

    def _send_delta(self, now):
        '''Delta encoding: Instead of sending "I'm at (500, 300)" every time you send "I moved +2 pixels right and -1 pixel up".'''
        cur_x = int(self.local_player.x)
        cur_y = int(self.local_player.y)
        cur_angle_deg = int(math.degrees(self.local_player.angle)) # convert radian to degree
        # Last sent position: (500, 300), angle: 45
        # Current position:    (508, 298), angle: 47
        # Difference: dx=+8, dy=-2, d_angle=+2
        delta_x = cur_x - self.last_send_delta_x
        delta_y = cur_y - self.last_send_delta_y
        delta_angle = cur_angle_deg - int(math.degrees(self.last_send_delta_angle))
        # At max speed (240 px/s) and 30 Hz, max movement per tick is ~8px which is 1-byte "b" fall in range (-128, 127)
        # PKT_POS_DELTA: bytes formate "!Ibbb"
        clamped_dx = max(-128, min(127, delta_x))
        clamped_dy = max(-128, min(127, delta_y))
        clamped_d_angle = max(-128, min(127, delta_angle))
        # why clamp? A lag spike, paused window, or bad input could produce a delta of 200, 500, or even negative due to integer overflow.
        delta = {"player_id": int(self.my_id), "dx": clamped_dx, "dy": clamped_dy, "d_angle": clamped_d_angle,}
        data = p.encode_packet(p.PKT_POS_DELTA, 0, delta)
        for player_id, info in self.peers.items():
            if player_id == self.my_id:
                continue
            if not self._is_interested(player_id):
                continue
            self.socket.send(info["addr"], data)

        # store what we just sent int() so the next delta is computed against it
        self.last_send_delta_x = cur_x
        self.last_send_delta_y = cur_y
        self.last_send_delta_angle = self.local_player.angle

    def _is_interested(self, peer_id): # interest management
        remote_player = self.remotes.get(peer_id)
        if remote_player is None:
            return True            # unknown
        if not remote_player.alive:
            return True            # spectator
        dx = remote_player.x - self.local_player.x
        dy = remote_player.y - self.local_player.y
        return (pow(dx, 2) + pow(dy, 2)) <= (pow(AOI_RADIUS, 2)) # player within AOI Area

    def send_state(self, now):
        """Send my own state to everyone, max 30 times per second in  0.03333... seconds (33.3 ms)."""
        diff_send_time = now - self.last_send_time
        if diff_send_time < NETWORK_INTERVAL:
            return
        self.last_send_time = now
        diff_full_state_time = now - self.last_full_state_time
        if diff_full_state_time >= FULL_STATE_INTERVAL:
            self.last_full_state_time = now
            self._send_full_state(now)
            # Reset our delta values to the position we just sent
            self.last_send_delta_x = int(self.local_player.x)
            self.last_send_delta_y = int(self.local_player.y)
            self.last_send_delta_angle = self.local_player.angle
        else:
            self._send_delta(now)

    def send_pings(self, now): # ping every peer in every PING_INTERVAL seconds .
        diff_ping_time = now - self.ping_tracker.last_ping_time
        if diff_ping_time < PING_INTERVAL:
            return
        self.ping_tracker.last_ping_time = now
        ping_pkt = p.encode_packet(p.PKT_PING, 0, { "timestamp_ms": int(now * 1000),})
        for player_id, info in self.peers.items():
            if player_id == self.my_id:
                continue
            self.socket.send(info["addr"], ping_pkt)

    def handle_input(self, now):
        # Movement: read held keys (continuous, not events)
        if self.local_player.alive:
            keys = pygame.key.get_pressed()
            dx = (1 if keys[pygame.K_d] else 0) - (1 if keys[pygame.K_a] else 0)
            dy = (1 if keys[pygame.K_s] else 0) - (1 if keys[pygame.K_w] else 0)
            nx, ny = normalize(dx, dy)
            self.local_player.vx = nx * PLAYER_SPEED
            self.local_player.vy = ny * PLAYER_SPEED

            # get the cursor coordinates
            mx, my = pygame.mouse.get_pos()
            # difference distance between the cursor and player's position
            dx = mx - self.local_player.x
            dy = my - self.local_player.y
            # calculate the angle Tan():
            self.local_player.angle = math.atan2(dy, dx)
            # why atan2()? because it gives full -180 to +180, unlike atan() which only gives angles from -90 to +90
        else:
            self.local_player.vx = 0
            self.local_player.vy = 0

        # Discrete events (clicks, key presses, window close)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_TAB:
                self.show_scoreboard = True
            elif event.type == pygame.KEYUP and event.key == pygame.K_TAB:
                self.show_scoreboard = False
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._fire_bullet(now)

    def _fire_bullet(self, now):
        # Spawn just outside the body so we don't immediately self-hit
        spawn_x = self.local_player.x + math.cos(self.local_player.angle) * (PLAYER_RADIUS + 6)
        spawn_y = self.local_player.y + math.sin(self.local_player.angle) * (PLAYER_RADIUS + 6)
        b = Bullet(
            owner_id = self.my_id,
            bullet_id = self.next_bullet_id,
            x = spawn_x, y = spawn_y,
            angle = self.local_player.angle,
            fired_at = now,
        )
        self.next_bullet_id += 1
        self.bullets.append(b)
        self._send_fire(b, now)

    def update(self, dt, now):
        """Advance the world by `dt` seconds."""
        # Move player
        if self.local_player.alive:
            self.local_player.update(dt, self.walls)
            self.local_player.record_history_buffer(now) # record this frame's position for ping arbitration

        # Move all bullets locally (everyone simulates them)
        for bullet in self.bullets:
            bullet.update(dt, self.walls)
        # Dead Reckoning
        for remote_player in self.remotes.values():
            remote_player.DR_tick(dt, now)

        # SHOOTER-AUTHORITATIVE hit detection: only my own bullets check
        # collisions, only against players who aren't me.
        for bullet in self.bullets:
            if not bullet.alive or bullet.hit_already:
                continue
            if bullet.owner_id != self.my_id:
                continue                 # not my bullet, not my call

            for player_id, remote_player in self.remotes.items():
                if not remote_player.alive:
                    continue
                if circle_circle_collide(bullet.x, bullet.y, BULLET_RADIUS, remote_player.x, remote_player.y, PLAYER_RADIUS):
                    # I declare a hit on remote_player.
                    bullet.hit_already = True
                    bullet.alive = False
                    self._send_hit_reliable(victim_id = player_id, bullet_id = bullet.bullet_id, now = now)
                    break

            # for t in self.targets:
            #     if not t.alive:
            #         continue
            #     if circle_circle_collide(bullet.x, bullet.y, BULLET_RADIUS,t.x, t.y, TARGET_RADIUS):
            #         t.take_damage(BULLET_DAMAGE)
            #         bullet.alive = False
            #         break

        # remove dead bullets
        # new_bullets = []
        # for b in self.bullets:
        #     if b.alive:
        #         new_bullets.append(b)
        # self.bullets = new_bullets
        self.bullets = [b for b in self.bullets if b.alive]

    def _validate_hit(self, fields, shooter_id, now): # ping arbitration, answer question "Did this bullet REALLY hit me, or did lag make it look like a hit?"
        # 1. Look up where I was at roughly the shooter's send time.
        shot_time_ms = fields["timestamp_ms"]
        shot_time_sec = shot_time_ms / 1000.0
        # The shot was fired ping/2 ms before it arrived here.
        #  We don't know exact one-way latency, so use ping/2 as a fair estimate.
        ping_ms = self.ping_tracker.get_ping(shooter_id) if shooter_id else 0 # two-ways ms
        one_way_sec = (ping_ms / 2.0) / 1000.0  # Half of ping
        target_time = now - one_way_sec
        old_pos_x, old_pos_y = self.local_player.position_at(target_time) # my old position at the given time

        # 2. Compute a tolerance proportional to the shooter's ping, (how much error to allow)
        tolerance_px = HIT_TOLERANCE_BASE_PX + HIT_TOLERANCE_PER_PING_MS * ping_ms

        # 3. Has my current position drifted unreasonably far from where I was at shot time? If yes, reject as implausible.
        dx = self.local_player.x - old_pos_x
        dy = self.local_player.y - old_pos_y
        claimed_distance = math.sqrt(pow(dx, 2) + pow(dy, 2)) # Pythagorean distance

        # max_legitimate_distance: In the time it took the packet to arrive, you could only move so far.
        max_legitimate_distance = PLAYER_SPEED * (ping_ms / 1000.0) + tolerance_px
        if claimed_distance > max_legitimate_distance:
            return False
        return True

    def _check_match_over(self):
        if self.match_over:
            return
        # Win condition 1: someone reached KILLS_TO_WIN
        all_players = [(self.my_id, self.local_player.kills, self.local_player.alive)] # starting from me
        for player_id, remote_player in self.remotes.items():
            all_players.append((player_id, remote_player.kills, remote_player.alive)) # then the rest of players
        for player_id, kills, alive in all_players:
            if kills >= KILLS_TO_WIN:
                self.match_over = True
                self.winner_id = player_id
                return
        # Win condition 2: only one player alive
        # alive_players = []
        # for player_id, _, alive in all_players:
        #     if alive:
        #         alive_players.append(player_id)
        alive_players = [player_id for player_id, _, alive in all_players if alive]
        if len(alive_players) == 1:
            self.match_over = True
            self.winner_id = alive_players[0]

    def render(self):
        self.screen.fill(BG_COLOR)
        # Walls
        for wall in self.walls:
            pygame.draw.rect(self.screen, WALL_COLOR, wall)

        # for t in self.targets:
        #     t.draw(self.screen)
        # Bullets
        for bullet in self.bullets:
            bullet.draw(self.screen)
        # Remote Players
        for remote_player in self.remotes.values():
            remote_player.draw(self.screen, self.font)
        # Local Player
        self.local_player.draw(self.screen, self.font)

        # Target alive summation:
        # count = 0
        # for t in self.targets:
        #     if t.alive:
        #         count += 1
        # count = sum(1 for t in self.remotes.values() if t.alive)

        # Heads-up display: hp + bullet count + alive targets
        hud = f"HP: {self.local_player.hp}   Kills: {self.local_player.kills}/{KILLS_TO_WIN}   " \
              f"my_port={self.socket.bind_port}"
        text_surface = self.font.render(hud, True, TEXT_COLOR)
        self.screen.blit(text_surface, (10, 10))
        # draw text onto a new Surface object. Because Pygame cannot draw text directly onto an existing window,
        # you must first "render" the text into an image (the Surface) and then "blit" (copy) that image onto your main display

        # Tiny scoreboard
        y = 30
        line = f"  {self.local_player.name}: {self.local_player.kills} kills  " \
               f"({'alive' if self.local_player.alive else 'dead'})"
        self.screen.blit(self.font.render(line, True, DIM_COLOR), (10, y))
        y += 18
        for player_id, remote_player in self.remotes.items():
            line = f"  {remote_player.name}: {remote_player.kills} kills  " \
                   f"({'alive' if remote_player.alive else 'dead'})"
            self.screen.blit(self.font.render(line, True, DIM_COLOR), (10, y))
            y += 1

        if self.match_over:
            winner_name = self._name_of(self.winner_id)
            text = self.font_big.render(f"{winner_name} WINS!", True, (255, 220, 80))
            rect = text.get_rect(center=(SCREEN_W // 2, SCREEN_H // 2))
            pygame.draw.rect(self.screen, (0, 0, 0), rect.inflate(40, 20))
            self.screen.blit(text, rect)

        if self.show_scoreboard:
            self._draw_scoreboard()
        pygame.display.flip() # Updates display (double buffering - swaps back buffer to front)

    def _draw_scoreboard(self):
        rows = []
        rows.append((self.local_player.name + " (you)", self.local_player.kills, self.local_player.alive, 0))
        for player_id, remote_player in self.remotes.items():
            RTT = self.ping_tracker.get_ping(player_id)
            status = remote_player.alive
            number_kills = remote_player.kills
            rp_name = remote_player.name
            rows.append((rp_name, number_kills, status, RTT))

        box_w = 480
        box_h = 70 + 28 * len(rows)
        box_x = (SCREEN_W - box_w) // 2
        box_y = (SCREEN_H - box_h) // 2

        # Background
        overlay = pygame.Surface((box_w, box_h))
        overlay.set_alpha(TRANSPARENCY)
        overlay.fill(SCORE_BOARD_BG)
        self.screen.blit(overlay, (box_x, box_y))
        pygame.draw.rect(self.screen, (200, 200, 230), (box_x, box_y, box_w, box_h), 2)

        # Title
        title = self.font_big.render("SCOREBOARD", True, TEXT_COLOR)
        self.screen.blit(title, (box_x + 20, box_y + 14))

        # Header
        hdr = self.font.render(f"{'Player':30s}{'Kills':>8s}{'Status':>10s}{'Ping':>10s}",True, DIM_COLOR)
        self.screen.blit(hdr, (box_x + 20, box_y + 56))

        # Rows
        y = box_y + 80
        for name, kills, alive, ping in rows:
            status = "alive" if alive else "dead"
            line = self.font.render( f"{name:22s}{kills:>6d}{status:>12s}{ping:>10d}ms", True, TEXT_COLOR)
            self.screen.blit(line,(box_x + 20, y))
            y += 24

    def _name_of(self, player_id):
        if player_id == self.my_id:
            return self.local_player.name
        if player_id in self.remotes:
            return self.remotes[player_id].name
        return f"player {player_id}"

    def run(self):
        self.running = True
        while self.running:
            now = time.time()
            dt = self.clock.tick(FPS) / 1000.0
            # 1000.0: convert to seconds because tick clock returns in ms
            # dt = time elapsed since last frame, in seconds
            # tick(FPS) sleeps as needed to cap the frame rate at FPS
            # Delta time (dt) — making physics frame-rate independent
            self.handle_input(now)
            self.receive_packets(now)
            self.update(dt, now)
            # tick the reliable sender; handle peer deaths
            died = self.reliable.tick(now)
            for player_id in died:
                if player_id in self.remotes:
                    self.remotes[player_id].alive = False
                self._check_match_over()
            self.send_state(now)
            self.send_pings(now)
            self.render()
        pygame.quit()

